"""FastAPI application entry point."""

from __future__ import annotations

from pathlib import Path

from contextlib import asynccontextmanager
import html
import logging
import os
import re
import threading
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from app.api.v1.auth import router as auth_router
from app.api.v1.cards import router as cards_router
from app.api.v1.earnings import get_earnings_service, router as earnings_router
from app.api.v1.fundamentals import router as fundamentals_router
from app.api.v1.legal_pages import router as legal_pages_router
from app.api.v1.logos import router as logos_router
from app.api.v1.macro import router as macro_router
from app.api.v1.macro_cards import router as macro_cards_router
from app.api.v1.watchlists import router as watchlists_router
from app.config import settings
from app.middleware.security import RateLimitMiddleware, SecurityHeadersMiddleware
from app.models.earnings import HealthResponse
from app.services.macro_service import MACRO_ASSET_PATTERN, SUPPORTED_EVENT_TYPES
from app.services.providers.yahoo_direct import warmup_yahoo_direct_crumb
from app.services.rust_bridge import get_rust_engine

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
    """Pre-establish Yahoo crumb and politely warm cold SQLite cache for Screener & Quick Watch."""
    from app.services.memory import trim_process_memory

    try:
        _warmup_yfinance_session()
    except Exception as exc:
        logger.warning("Startup Yahoo crumb warm-up failed: %s", exc)
    try:
        count = get_earnings_service().warm_market_directory()
        logger.info("Startup Nasdaq market directory warm-up complete (%d equities)", count)
    except Exception as exc:
        logger.warning("Startup market directory warm-up failed: %s", exc)
    trim_process_memory()
    try:
        from app.services.sec_bulk_frames import warm_sec_bulk_fundamentals

        bulk_cnt = warm_sec_bulk_fundamentals(get_earnings_service().cache)
        logger.info("Startup SEC bulk fundamentals warm-up complete (%d tickers)", bulk_cnt)
    except Exception as exc:
        logger.warning("Startup SEC bulk fundamentals warm-up failed: %s", exc)
    trim_process_memory()
    try:
        summary = get_earnings_service().prewarm_cold_cache()
        logger.info("Startup cold-cache pre-warm complete: %s", summary)
    except Exception as exc:
        logger.warning("Startup cold-cache pre-warm failed: %s", exc)
    trim_process_memory()


def _resolve_public_base_url(request: Request) -> str:
    base_url = str(request.base_url).rstrip("/")
    fwd_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    if fwd_proto == "https" and base_url.startswith("http://"):
        base_url = "https://" + base_url[len("http://") :]
    return base_url


def _parse_og_quarters(raw_quarters: str | None) -> int:
    if not raw_quarters:
        return 12
    cleaned = raw_quarters.strip()
    if not cleaned.isdigit():
        return 12
    val = int(cleaned)
    return val if 1 <= val <= 20 else 12


def _build_og_meta_tags(
    *,
    base_url: str,
    ticker: str | None = None,
    tab: str | None = None,
    event: str | None = None,
    asset: str | None = None,
    quarters: str | None = None,
) -> str:
    """Build strictly escaped Open Graph & Twitter Card `<meta>` tags with safe defaults."""
    og_title = _DEFAULT_OG_TITLE
    og_description = _DEFAULT_OG_DESC
    og_image = f"{base_url}/api/v1/earnings/NVDA/card.png?quarters=12"

    norm_tab = (tab or "").strip().lower()
    q = _parse_og_quarters(quarters)

    if norm_tab == "macro":
        raw_ev = (event or "").strip().upper()
        raw_asset = (asset or "").strip().upper()
        ev_valid = raw_ev in SUPPORTED_EVENT_TYPES if raw_ev else True
        asset_valid = (
            bool(MACRO_ASSET_PATTERN.fullmatch(raw_asset) and ".." not in raw_asset)
            if raw_asset
            else True
        )
        if ev_valid and asset_valid:
            ev = raw_ev or "FOMC"
            ast = raw_asset or "SPY"
            og_title = f"{ev} × {ast} Macro Study — Colure"
            og_description = (
                f"Historical {ev} macro catalyst reactions, Day-1 moves, 5D drift, "
                f"and prior-close VIX regime breakdown for {ast}."
            )
            og_image = f"{base_url}/api/v1/macro/{ev}/card.png?asset={ast}"
    elif ticker is not None and ticker.strip():
        norm_ticker = ticker.strip().upper()
        if _OG_TICKER_RE.fullmatch(norm_ticker) and ".." not in norm_ticker:
            og_title = f"{norm_ticker} Earnings Memory — Colure"
            og_description = (
                f"Historical {norm_ticker} earnings reactions, options implied move vs realized "
                f"volatility, gap-and-fade rates, and ATM Greeks over {q} quarters."
            )
            og_image = f"{base_url}/api/v1/earnings/{norm_ticker}/card.png?quarters={q}"

    esc_type = html.escape("website", quote=True)
    esc_title = html.escape(og_title, quote=True)
    esc_desc = html.escape(og_description, quote=True)
    esc_image = html.escape(og_image, quote=True)
    esc_tw_card = html.escape("summary_large_image", quote=True)

    return "\n".join(
        [
            f'  <meta property="og:type" content="{esc_type}" />',
            f'  <meta property="og:title" content="{esc_title}" />',
            f'  <meta property="og:description" content="{esc_desc}" />',
            f'  <meta property="og:image" content="{esc_image}" />',
            f'  <meta name="twitter:card" content="{esc_tw_card}" />',
            f'  <meta name="twitter:title" content="{esc_title}" />',
            f'  <meta name="twitter:description" content="{esc_desc}" />',
            f'  <meta name="twitter:image" content="{esc_image}" />',
        ]
    )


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


def create_app(*, disable_docs: bool | None = None) -> FastAPI:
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
    instance.add_middleware(SecurityHeadersMiddleware)

    instance.include_router(auth_router, prefix="/api/v1")
    instance.include_router(earnings_router, prefix="/api/v1")
    instance.include_router(cards_router, prefix="/api/v1")
    instance.include_router(fundamentals_router, prefix="/api/v1")
    instance.include_router(logos_router, prefix="/api/v1")
    instance.include_router(macro_router, prefix="/api/v1")
    instance.include_router(macro_cards_router, prefix="/api/v1")
    instance.include_router(watchlists_router, prefix="/api/v1")
    instance.include_router(legal_pages_router)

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
        index_html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        meta_tags = _build_og_meta_tags(
            base_url=_resolve_public_base_url(request),
            ticker=ticker,
            tab=tab,
            event=event,
            asset=asset,
            quarters=quarters,
        )
        if "</head>" in index_html:
            rendered = index_html.replace("</head>", f"{meta_tags}\n</head>", 1)
        else:
            rendered = f"{meta_tags}\n{index_html}"
        return HTMLResponse(content=rendered, headers={"Cache-Control": "no-cache"})

    @instance.get("/robots.txt", include_in_schema=False)
    def robots_txt() -> PlainTextResponse:
        return PlainTextResponse(
            "User-agent: *\nAllow: /\nDisallow: /api/\nDisallow: /docs\nDisallow: /redoc\nDisallow: /openapi.json\n",
            media_type="text/plain",
        )

    @instance.get("/health", response_model=HealthResponse, tags=["System"])
    def health_check() -> HealthResponse:
        return HealthResponse(
            status="ok",
            version=settings.app_version,
            rust_engine=get_rust_engine() is not None,
        )

    return instance


app = create_app()
