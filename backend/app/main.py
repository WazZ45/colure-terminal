"""FastAPI application entry point."""

from __future__ import annotations

from pathlib import Path

from contextlib import asynccontextmanager
import logging
import os
import re
import threading
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from app.api.v1.auth import router as auth_router
from app.api.v1.calendar_export import router as calendar_export_router
from app.api.v1.cards import router as cards_router
from app.api.v1.earnings import get_earnings_service, router as earnings_router
from app.api.v1.fundamentals import router as fundamentals_router
from app.api.v1.legal_pages import router as legal_pages_router
from app.api.v1.logos import router as logos_router
from app.api.v1.macro import get_macro_service, router as macro_router
from app.api.v1.macro_cards import router as macro_cards_router
from app.api.v1.radar import router as radar_router
from app.api.v1.watchlists import router as watchlists_router
from app.config import settings
from app.middleware.security import RateLimitMiddleware, SecurityHeadersMiddleware
from app.models.earnings import HealthResponse
from app.services.assets import (
    SelectiveGZipMiddleware,
    get_bundled_css,
    get_index_html_template,
    rewrite_asset_links,
)
from app.services.observability import (
    RequestIdMiddleware,
    configure_logging,
    get_uptime_seconds,
    init_sentry_if_configured,
)
from app.services.providers.yahoo_direct import warmup_yahoo_direct_crumb
from app.services.rust_bridge import get_rust_engine
from app.services.warmup import (
    get_warmup_status,
    mark_warmup_finished,
    mark_warmup_started,
    set_warmup_phase,
)
from app.services.seo import (
    build_robots_txt,
    build_seo_context,
    build_seo_head_tags,
    build_sitemap_xml,
    render_dashboard_html,
    resolve_public_base_url,
)

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).resolve().parent / "static"

_OG_TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,9}$")
_DEFAULT_OG_TITLE = "Colure — Institutional Earnings & Macro Analytics"
_DEFAULT_OG_DESC = (
    "Event-driven historical earnings memory, Black-Scholes options implied move "
    "decomposition, and macroeconomic catalyst backtests for US equities."
)


def _warmup_yfinance_session() -> None:
    """Pre-establish IPv4 Keep-Alive Yahoo Finance cookie/crumb session in background."""
    crumb = warmup_yahoo_direct_crumb()
    if crumb:
        logger.info("Direct Yahoo IPv4 crumb session warm-up complete")


def _startup_background_warmup() -> None:
    """Radar-first background warmup: Yahoo crumb -> Radar equities -> Macro Pulse -> Directory -> SEC bulk."""
    from app.services.memory import trim_process_memory

    try:
        try:
            _warmup_yfinance_session()
        except Exception as exc:
            logger.warning("Startup Yahoo crumb warm-up failed: %s", exc)
        try:
            set_warmup_phase("warming_radar")
            summary = get_earnings_service().prewarm_cold_cache()
            logger.info("Startup cold-cache pre-warm complete: %s", summary)
        except Exception as exc:
            logger.warning("Startup cold-cache pre-warm failed: %s", exc)
        trim_process_memory()
        try:
            set_warmup_phase("warming_macro")
            macro_summary = get_macro_service().prewarm_radar_macro()
            logger.info("Startup SPY macro pulse warm-up complete: %s", macro_summary)
        except Exception as exc:
            logger.warning("Startup macro pulse warm-up failed: %s", exc)
        trim_process_memory()
        try:
            set_warmup_phase("warming_directory")
            count = get_earnings_service().warm_market_directory()
            logger.info("Startup Nasdaq market directory warm-up complete (%d equities)", count)
        except Exception as exc:
            logger.warning("Startup market directory warm-up failed: %s", exc)
        trim_process_memory()
        try:
            set_warmup_phase("warming_fundamentals")
            from app.services.sec_bulk_frames import warm_sec_bulk_fundamentals

            bulk_cnt = warm_sec_bulk_fundamentals(get_earnings_service().cache)
            logger.info("Startup SEC bulk fundamentals warm-up complete (%d tickers)", bulk_cnt)
        except Exception as exc:
            logger.warning("Startup SEC bulk fundamentals warm-up failed: %s", exc)
        trim_process_memory()
        try:
            get_earnings_service().cache.flush_remote(timeout=15.0)
        except Exception as exc:
            logger.warning("Startup remote L2 cache flush failed: %s", exc)
    finally:
        mark_warmup_finished()


def _resolve_public_base_url(request: Request) -> str:
    return resolve_public_base_url(request)


def _build_og_meta_tags(
    *,
    base_url: str,
    ticker: str | None = None,
    tab: str | None = None,
    event: str | None = None,
    asset: str | None = None,
    quarters: str | None = None,
) -> str:
    """Build strictly escaped Open Graph, canonical, Twitter Card, and JSON-LD tags."""
    meta = build_seo_context(
        base_url=base_url,
        ticker=ticker,
        tab=tab,
        event=event,
        asset=asset,
        quarters=quarters,
    )
    return build_seo_head_tags(meta)


_TRUTHY_ENV = frozenset({"1", "true", "yes", "on"})


def _is_docs_disabled() -> bool:
    raw = os.getenv("DISABLE_DOCS")
    if raw is None:
        return settings.disable_docs
    return raw.strip().lower() in _TRUTHY_ENV


def _assert_persistent_db_guardrail() -> None:
    raw_req = os.getenv("REQUIRE_PERSISTENT_DB")
    required = settings.require_persistent_db if raw_req is None else raw_req.strip().lower() in _TRUTHY_ENV
    if not required:
        return
    db_url = (os.getenv("DATABASE_URL") if os.getenv("DATABASE_URL") is not None else settings.database_url).strip()
    if not db_url.lower().startswith(("postgres://", "postgresql://")):
        raise RuntimeError(
            "REQUIRE_PERSISTENT_DB is enabled, but DATABASE_URL is not a PostgreSQL URL. "
            "Refusing to start with ephemeral SQLite."
        )


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    _assert_persistent_db_guardrail()
    if os.getenv("PYTEST_CURRENT_TEST") is None and os.getenv("CATALYST_DISABLE_WARMUP") != "1":
        mark_warmup_started("hydrating_remote")
        hydrated = 0
        try:
            hydrated = get_earnings_service().cache.hydrate_from_remote()
            if hydrated > 0:
                logger.info("Boot L2 cache hydration complete (%d rows loaded from PostgreSQL)", hydrated)
        except Exception as exc:
            logger.warning("Boot L2 cache hydration skipped: %s", exc)
        set_warmup_phase("warming_radar", hydrated_rows=hydrated)
        threading.Thread(
            target=_startup_background_warmup,
            name="catalyst-warmup",
            daemon=True,
        ).start()
    yield


class RevalidatingStaticFiles(StaticFiles):
    """Force browsers to revalidate JS/CSS assets via ETag instead of heuristic caching."""

    async def get_response(self, path: str, scope: dict) -> Response:
        response = await super().get_response(path, scope)
        if path.lower().endswith((".js", ".css")):
            response.headers["Cache-Control"] = "no-cache"
        return response


def _serve_spa_page(
    request: Request,
    *,
    route_tab: str | None = None,
    ticker: str | None = None,
    tab: str | None = None,
    event: str | None = None,
    asset: str | None = None,
    quarters: str | None = None,
) -> HTMLResponse:
    index_html = get_index_html_template(STATIC_DIR)
    _, css_hash = get_bundled_css(STATIC_DIR)
    meta = build_seo_context(
        base_url=resolve_public_base_url(request),
        route_tab=route_tab,
        ticker=ticker,
        tab=tab,
        event=event,
        asset=asset,
        quarters=quarters,
    )
    rendered = render_dashboard_html(index_html, meta)
    rendered = rewrite_asset_links(rendered, css_hash=css_hash)
    return HTMLResponse(content=rendered, headers={"Cache-Control": "no-cache"})


def create_app(*, disable_docs: bool | None = None) -> FastAPI:
    configure_logging()
    init_sentry_if_configured()

    docs_disabled = _is_docs_disabled() if disable_docs is None else bool(disable_docs)
    instance = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Event-driven historical earnings & macroeconomic catalyst analytics API "
            "for US equities and options markets."
        ),
        docs_url=None if docs_disabled else "/docs",
        redoc_url=None if docs_disabled else "/redoc",
        openapi_url=None if docs_disabled else "/openapi.json",
        lifespan=lifespan,
    )

    instance.add_middleware(RateLimitMiddleware)
    instance.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "HEAD", "OPTIONS"],
        allow_headers=["*"],
    )
    instance.add_middleware(SelectiveGZipMiddleware)
    instance.add_middleware(RequestIdMiddleware)
    instance.add_middleware(SecurityHeadersMiddleware)

    instance.include_router(auth_router, prefix="/api/v1")
    instance.include_router(calendar_export_router, prefix="/api/v1")
    instance.include_router(earnings_router, prefix="/api/v1")
    instance.include_router(cards_router, prefix="/api/v1")
    instance.include_router(fundamentals_router, prefix="/api/v1")
    instance.include_router(logos_router, prefix="/api/v1")
    instance.include_router(macro_router, prefix="/api/v1")
    instance.include_router(macro_cards_router, prefix="/api/v1")
    instance.include_router(radar_router, prefix="/api/v1")
    instance.include_router(watchlists_router, prefix="/api/v1")
    instance.include_router(legal_pages_router)

    @instance.get("/static/bundle.css", include_in_schema=False)
    def serve_bundle_css(request: Request, v: str | None = None) -> Response:
        bundle_css, css_hash = get_bundled_css(STATIC_DIR)
        etag = f'"{css_hash}"'
        cache_ctrl = (
            "public, max-age=31536000, immutable" if v == css_hash else "no-cache"
        )
        inm = request.headers.get("if-none-match", "")
        candidates = {
            tag.strip().removeprefix("W/").strip()
            for tag in inm.split(",")
            if tag.strip()
        }
        if etag in candidates:
            return Response(
                status_code=304,
                headers={"ETag": etag, "Cache-Control": cache_ctrl},
            )
        return Response(
            content=bundle_css,
            media_type="text/css; charset=utf-8",
            headers={"ETag": etag, "Cache-Control": cache_ctrl},
        )

    @instance.get("/manifest.webmanifest", include_in_schema=False)
    def serve_webmanifest() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "manifest.webmanifest",
            media_type="application/manifest+json; charset=utf-8",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    @instance.get("/sw.js", include_in_schema=False)
    def serve_service_worker() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "sw.js",
            media_type="application/javascript; charset=utf-8",
            headers={
                "Cache-Control": "no-cache",
                "Service-Worker-Allowed": "/",
            },
        )

    instance.mount("/static", RevalidatingStaticFiles(directory=str(STATIC_DIR)), name="static")

    @instance.get("/", include_in_schema=False)
    def serve_dashboard(
        request: Request,
        ticker: str | None = None,
        tab: str | None = None,
        event: str | None = None,
        asset: str | None = None,
        quarters: str | None = None,
    ) -> HTMLResponse:
        return _serve_spa_page(
            request,
            ticker=ticker,
            tab=tab,
            event=event,
            asset=asset,
            quarters=quarters,
        )

    @instance.get("/earnings/{ticker}", include_in_schema=False)
    def serve_earnings_page(
        ticker: str,
        request: Request,
        quarters: str | None = None,
    ) -> HTMLResponse:
        return _serve_spa_page(request, route_tab="earnings", ticker=ticker, quarters=quarters)

    @instance.get("/macro/{event_type}", include_in_schema=False)
    def serve_macro_page(
        event_type: str,
        request: Request,
        asset: str | None = None,
    ) -> HTMLResponse:
        return _serve_spa_page(request, route_tab="macro", event=event_type, asset=asset)

    @instance.get("/radar", include_in_schema=False)
    def serve_radar_page(request: Request) -> HTMLResponse:
        return _serve_spa_page(request, route_tab="radar")

    @instance.get("/screener", include_in_schema=False)
    def serve_screener_page(request: Request) -> HTMLResponse:
        return _serve_spa_page(request, route_tab="screener")

    @instance.get("/calendar", include_in_schema=False)
    def serve_calendar_page(request: Request) -> HTMLResponse:
        return _serve_spa_page(request, route_tab="calendar")

    @instance.get("/watchlist", include_in_schema=False)
    def serve_watchlist_page(request: Request) -> HTMLResponse:
        return _serve_spa_page(request, route_tab="watchlist")

    @instance.get("/sitemap.xml", include_in_schema=False)
    def sitemap_xml(request: Request) -> Response:
        xml_body = build_sitemap_xml(
            resolve_public_base_url(request),
            cache=get_earnings_service().cache,
        )
        return Response(
            content=xml_body,
            media_type="application/xml; charset=utf-8",
            headers={"Cache-Control": "public, max-age=900"},
        )

    @instance.get("/robots.txt", include_in_schema=False)
    def robots_txt(request: Request) -> PlainTextResponse:
        return PlainTextResponse(
            build_robots_txt(resolve_public_base_url(request)),
            media_type="text/plain",
        )

    @instance.get("/health", response_model=HealthResponse, tags=["System"])
    def health_check() -> HealthResponse:
        warmup = get_warmup_status()
        cache_remote = False
        cache_hit_rate: float | None = None
        try:
            stats = get_earnings_service().cache.get_stats()
            cache_remote = bool(stats.get("remote_enabled"))
            raw_hit_rate = stats.get("hit_rate_pct")
            if isinstance(raw_hit_rate, (int, float)):
                cache_hit_rate = float(raw_hit_rate)
        except Exception:
            cache_remote = False
            cache_hit_rate = None
        return HealthResponse(
            status="ok",
            version=settings.app_version,
            rust_engine=get_rust_engine() is not None,
            uptime_seconds=get_uptime_seconds(),
            warmup_phase=str(warmup["phase"]),
            warmup_ready=bool(warmup["completed"] or not warmup["in_progress"]),
            cache_backend="sqlite+postgres" if cache_remote else "sqlite",
            cache_hit_rate_pct=cache_hit_rate,
        )

    return instance


app = create_app()
