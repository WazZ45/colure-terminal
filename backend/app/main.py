"""FastAPI application entry point."""

from __future__ import annotations

from pathlib import Path

from contextlib import asynccontextmanager
import hashlib
import html
import logging
import os
import re
import threading
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.calendar_export import router as calendar_export_router
from app.api.v1.cards import router as cards_router
from app.api.v1.earnings import get_earnings_service, router as earnings_router
from app.api.v1.fundamentals import router as fundamentals_router
from app.api.v1.legal_pages import get_legal_runtime_meta, router as legal_pages_router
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
    get_bundled_css_gzip,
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
    build_sitemap_xml,
    render_dashboard_html,
    resolve_public_base_url,
)

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).resolve().parent / "static"


def _render_not_found_html(lang: str) -> str:
    """Render a branded, CSP-safe bilingual 404 page matching the app aesthetic."""
    is_tr = lang == "tr"
    html_lang = "tr" if is_tr else "en"
    title = "Sayfa Bulunamadı — Colure" if is_tr else "Page Not Found — Colure"
    eyebrow = "HATA 404" if is_tr else "ERROR 404"
    heading = "Sayfa bulunamadı" if is_tr else "Page not found"
    body = (
        "Aradığınız sayfa taşınmış, silinmiş veya hiç var olmamış olabilir."
        if is_tr
        else "The page you are looking for may have moved, been removed, or never existed."
    )
    radar_label = "Radar'a dön" if is_tr else "Back to Radar"
    home_label = "Ana sayfa" if is_tr else "Home"
    return f"""<!DOCTYPE html>
<html lang="{html_lang}">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="robots" content="noindex" />
  <title>{title}</title>
  <style>
    :root {{
      color-scheme: light dark;
      --bg: #F6F8FB;
      --card: #FFFFFF;
      --border: #E4E8F0;
      --text: #0F172A;
      --muted: #64748B;
      --btn-bg: #0F172A;
      --btn-fg: #FFFFFF;
      --ghost-bg: #F1F4F9;
    }}
    @media (prefers-color-scheme: dark) {{
      :root {{
        --bg: #0B101B;
        --card: #111827;
        --border: #233046;
        --text: #F1F5F9;
        --muted: #94A3B8;
        --btn-bg: #2563EB;
        --btn-fg: #FFFFFF;
        --ghost-bg: #1A2334;
      }}
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      min-height: 100vh;
      display: grid;
      place-items: center;
      padding: 24px;
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }}
    main {{
      width: 100%;
      max-width: 480px;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 36px 32px;
      text-align: center;
    }}
    .brand {{
      font-family: Georgia, serif;
      font-size: 26px;
      font-weight: 700;
      letter-spacing: -0.02em;
      margin-bottom: 20px;
    }}
    .dot {{ color: #2563EB; }}
    .eyebrow {{
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 12px;
      font-weight: 600;
      letter-spacing: 0.08em;
      color: var(--muted);
      margin: 0 0 8px;
    }}
    h1 {{ margin: 0 0 10px; font-size: 26px; letter-spacing: -0.02em; }}
    p {{ margin: 0 0 24px; color: var(--muted); line-height: 1.55; font-size: 15px; }}
    .actions {{ display: flex; gap: 10px; justify-content: center; flex-wrap: wrap; }}
    a {{
      text-decoration: none;
      font-size: 14px;
      font-weight: 600;
      padding: 10px 18px;
      border-radius: 9px;
      border: 1px solid var(--border);
    }}
    .primary {{ background: var(--btn-bg); color: var(--btn-fg); border-color: var(--btn-bg); }}
    .secondary {{ background: var(--ghost-bg); color: var(--text); }}
  </style>
</head>
<body>
  <main>
    <div class="brand">colure<span class="dot">.</span></div>
    <p class="eyebrow">{eyebrow}</p>
    <h1>{heading}</h1>
    <p>{body}</p>
    <div class="actions">
      <a class="primary" href="/radar">{radar_label}</a>
      <a class="secondary" href="/">{home_label}</a>
    </div>
  </main>
</body>
</html>
"""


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
    """Force browsers to revalidate JS/CSS assets via ETag and cache WOFF2 fonts immutably."""

    async def get_response(self, path: str, scope: dict) -> Response:
        response = await super().get_response(path, scope)
        low_path = path.lower()
        if low_path.endswith(".woff2"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif low_path.endswith((".js", ".css")):
            response.headers["Cache-Control"] = "no-cache"
        return response


def _resolve_geo_lang(request: Request) -> str:
    """Resolve default UI language from Cloudflare's CF-IPCountry header."""
    cf_country = (request.headers.get("cf-ipcountry") or "").strip().upper()
    if cf_country == "TR":
        return "tr"
    if len(cf_country) == 2 and cf_country.isalpha() and cf_country != "XX":
        return "en"
    return ""


_CF_BEACON_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")


def _get_cf_web_analytics_token() -> str:
    token = os.getenv("CF_WEB_ANALYTICS_TOKEN", "").strip()
    if token and _CF_BEACON_TOKEN_RE.fullmatch(token):
        return token
    return ""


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
        lang=request.query_params.get("lang"),
    )
    rendered = render_dashboard_html(index_html, meta)
    rendered = rewrite_asset_links(rendered, css_hash=css_hash)
    legal_meta = get_legal_runtime_meta()
    esc_email = html.escape(str(legal_meta["contact_email"]), quote=True)
    esc_controller = html.escape(str(legal_meta["data_controller"]), quote=True)
    esc_source = html.escape(str(legal_meta["source_repo_url"]), quote=True)
    rendered = rendered.replace(
        '<div id="legal-modal"',
        (
            f'<div id="legal-modal" '
            f'data-contact-email="{esc_email}" data-controller-name="{esc_controller}" '
            f'data-source-repo-url="{esc_source}"'
        ),
        1,
    )
    rendered = rendered.replace(
        'href="https://github.com/WazZ45/colure-terminal" id="footer-source-link"',
        f'href="{esc_source}" id="footer-source-link"',
        1,
    )
    geo_lang = _resolve_geo_lang(request)
    if geo_lang == "tr":
        rendered = rendered.replace(
            '<html lang="en" data-theme="light">',
            '<html lang="tr" data-theme="light" data-geo-lang="tr">',
            1,
        )
    elif geo_lang == "en":
        rendered = rendered.replace(
            '<html lang="en" data-theme="light">',
            '<html lang="en" data-theme="light" data-geo-lang="en">',
            1,
        )
    cf_beacon_token = _get_cf_web_analytics_token()
    if cf_beacon_token:
        beacon_tag = (
            '  <script defer src="https://static.cloudflareinsights.com/beacon.min.js" '
            f'data-cf-beacon=\'{{"token": "{cf_beacon_token}"}}\'></script>\n'
        )
        rendered = rendered.replace("</body>", f"{beacon_tag}</body>", 1)
    etag = f'W/"{hashlib.sha256(rendered.encode("utf-8")).hexdigest()[:16]}"'
    inm = request.headers.get("if-none-match", "")
    strong_target = etag.removeprefix("W/")
    candidates = {
        tag.strip().removeprefix("W/").strip()
        for tag in inm.split(",")
        if tag.strip()
    }
    if strong_target in candidates:
        return Response(
            status_code=304,
            headers={"ETag": etag, "Cache-Control": "no-cache", "Vary": "CF-IPCountry"},
        )
    return HTMLResponse(
        content=rendered,
        headers={"Cache-Control": "no-cache", "ETag": etag, "Vary": "CF-IPCountry"},
    )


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
                headers={"ETag": etag, "Cache-Control": cache_ctrl, "Vary": "Accept-Encoding"},
            )
        accept_encoding = request.headers.get("accept-encoding", "").lower()
        if "gzip" in accept_encoding:
            gzipped_css, _ = get_bundled_css_gzip(STATIC_DIR)
            return Response(
                content=gzipped_css,
                media_type="text/css; charset=utf-8",
                headers={
                    "ETag": etag,
                    "Cache-Control": cache_ctrl,
                    "Content-Encoding": "gzip",
                    "Vary": "Accept-Encoding",
                },
            )
        return Response(
            content=bundle_css,
            media_type="text/css; charset=utf-8",
            headers={"ETag": etag, "Cache-Control": cache_ctrl, "Vary": "Accept-Encoding"},
        )

    @instance.api_route("/favicon.ico", methods=["GET", "HEAD"], include_in_schema=False)
    def serve_favicon() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "icons" / "favicon.ico",
            media_type="image/x-icon",
            headers={"Cache-Control": "public, max-age=86400, s-maxage=604800"},
        )

    @instance.api_route("/apple-touch-icon.png", methods=["GET", "HEAD"], include_in_schema=False)
    @instance.api_route("/apple-touch-icon-precomposed.png", methods=["GET", "HEAD"], include_in_schema=False)
    def serve_apple_touch_icon() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "icons" / "apple-touch-icon.png",
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=86400, s-maxage=604800"},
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

    @instance.head("/", include_in_schema=False)
    def serve_dashboard_head() -> Response:
        return Response(
            status_code=200,
            headers={"Cache-Control": "no-cache", "Vary": "CF-IPCountry"},
        )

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

    @instance.head("/health", include_in_schema=False)
    def health_check_head() -> Response:
        return Response(status_code=200, headers={"Cache-Control": "no-store"})

    @instance.get("/health", response_model=HealthResponse, tags=["System"])
    def health_check(response: Response) -> HealthResponse:
        response.headers["Cache-Control"] = "no-store"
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

    @instance.exception_handler(StarletteHTTPException)
    async def custom_http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> Response:
        path = request.url.path
        accept = request.headers.get("accept", "").lower()
        if (
            exc.status_code == 404
            and "text/html" in accept
            and not path.startswith(("/api/", "/docs", "/redoc", "/openapi.json"))
        ):
            q_lang = (request.query_params.get("lang") or "").strip().lower()
            if q_lang in ("tr", "en"):
                lang = q_lang
            else:
                geo_lang = _resolve_geo_lang(request)
                if geo_lang:
                    lang = geo_lang
                else:
                    accept_lang = request.headers.get("accept-language", "").strip().lower()
                    lang = "tr" if accept_lang.startswith("tr") else "en"
            return HTMLResponse(
                content=_render_not_found_html(lang),
                status_code=404,
                headers={"Cache-Control": "no-store", "Vary": "CF-IPCountry"},
            )
        return await http_exception_handler(request, exc)

    return instance


app = create_app()
