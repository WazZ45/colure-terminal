"""Shareable PNG Earnings Card REST endpoints with lightweight in-memory PNG cache."""

from __future__ import annotations

from collections import OrderedDict
import logging
import re
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.api.v1.earnings import get_earnings_service
from app.services.card_renderer import (
    BrowserNotFoundError,
    CardRenderError,
    render_card_png_bytes,
)
from app.services.earnings_service import EarningsService, TickerNotFoundError
from app.services.providers import ProviderError

router = APIRouter(prefix="/earnings", tags=["Cards"])
logger = logging.getLogger(__name__)

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]")
_INTERNAL_PATH_RE = re.compile(
    r"(?:[A-Za-z]:\\[^\s'\",;]+|/(?:usr|app|home|tmp|var|etc|opt|root|bin|lib)[^\s'\",;]*)"
)
_PNG_CACHE_MAX = 32
_PNG_CACHE_TTL_SECONDS = 1800
_PNG_CACHE_LOCK = threading.Lock()
_PNG_CACHE: OrderedDict[tuple[str, int, str, float, str, str], tuple[bytes, float]] = OrderedDict()


def _sanitize_error_detail(message: str, fallback: str) -> str:
    """Avoid leaking raw filesystem paths in HTTP 503 error details."""
    text = (message or "").strip()
    if not text or _INTERNAL_PATH_RE.search(text):
        return fallback
    return text


def _clear_png_cache() -> None:
    with _PNG_CACHE_LOCK:
        _PNG_CACHE.clear()


def _safe_filename_ticker(ticker: str) -> str:
    cleaned = _SAFE_FILENAME_RE.sub("", ticker.upper())
    return cleaned or "CARD"


@router.get(
    "/{ticker}/card.png",
    summary="Render a 2400x1350 retina PNG Earnings Memory Card",
    responses={
        200: {
            "content": {"image/png": {}},
            "description": "High-resolution PNG earnings summary card",
        },
        400: {"description": "Invalid ticker symbol"},
        404: {"description": "Ticker not found"},
        503: {"description": "Headless browser unavailable for PNG rendering"},
    },
)
def get_earnings_card_png(
    ticker: str,
    quarters: int = Query(default=12, ge=1, le=20, description="Number of historical quarters to analyze"),
    theme: str = Query(default="light", description="Card color theme ('light' or 'dark')"),
    lang: str = Query(default="en", description="Card language ('en' or 'tr')"),
    refresh: bool = Query(default=False, description="Bypass cache and fetch fresh market data"),
    download: bool = Query(default=False, description="Return Content-Disposition as attachment"),
    service: EarningsService = Depends(get_earnings_service),
) -> Response:
    try:
        report = service.get_earnings_report(
            raw_ticker=ticker,
            quarters=quarters,
            force_refresh=refresh,
        )
    except TickerNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ProviderError as exc:
        logger.warning("Upstream market data unavailable for earnings card %s: %s", ticker, exc)
        raise HTTPException(
            status_code=503,
            detail="Upstream market data temporarily unavailable.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    clean_theme = "dark" if theme.strip().lower() == "dark" else "light"
    clean_lang = "tr" if lang.strip().lower() == "tr" else "en"
    png_key = (report.ticker, quarters, report.as_of, float(report.spot_price), clean_theme, clean_lang)
    png_bytes: bytes | None = None
    now = time.time()

    if not refresh:
        with _PNG_CACHE_LOCK:
            cached = _PNG_CACHE.get(png_key)
            if cached is not None and cached[1] > now:
                _PNG_CACHE.move_to_end(png_key)
                png_bytes = cached[0]

    if png_bytes is None:
        try:
            # Keep 1-arg call when theme=='light' and lang=='en' so existing unit-test monkeypatches stay compatible.
            if clean_theme == "light" and clean_lang == "en":
                png_bytes = render_card_png_bytes(report.model_dump())
            elif clean_lang == "en":
                png_bytes = render_card_png_bytes(report.model_dump(), theme=clean_theme)
            else:
                png_bytes = render_card_png_bytes(report.model_dump(), theme=clean_theme, lang=clean_lang)
        except BrowserNotFoundError as exc:
            logger.warning("Earnings card renderer browser unavailable: %s", exc)
            raise HTTPException(
                status_code=503,
                detail=_sanitize_error_detail(
                    str(exc), "Earnings card renderer is temporarily unavailable."
                ),
            ) from exc
        except CardRenderError as exc:
            logger.warning("Earnings card PNG render failed: %s", exc)
            raise HTTPException(
                status_code=503,
                detail=_sanitize_error_detail(str(exc), "Unable to render earnings card."),
            ) from exc

        with _PNG_CACHE_LOCK:
            _PNG_CACHE[png_key] = (png_bytes, now + _PNG_CACHE_TTL_SECONDS)
            _PNG_CACHE.move_to_end(png_key)
            while len(_PNG_CACHE) > _PNG_CACHE_MAX:
                _PNG_CACHE.popitem(last=False)

    disposition = "attachment" if download else "inline"
    lang_suffix = "_tr" if clean_lang == "tr" else ""
    filename = f"{_safe_filename_ticker(report.ticker)}_earnings_card{lang_suffix}.png"
    headers = {
        "Content-Disposition": f'{disposition}; filename="{filename}"',
        "Cache-Control": "no-cache" if refresh else "public, max-age=300",
    }
    return Response(content=png_bytes, media_type="image/png", headers=headers)
