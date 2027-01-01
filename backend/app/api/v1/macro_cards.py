"""Shareable PNG Macro Catalysts Card REST endpoints with lightweight in-memory PNG cache."""

from __future__ import annotations

from collections import OrderedDict
import logging
import re
import threading
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.api.v1.macro import _parse_optional_vix, get_macro_service
from app.services.card_renderer import BrowserNotFoundError, CardRenderError
from app.services.macro_card_renderer import render_macro_card_png_bytes
from app.services.macro_service import (
    MacroAssetNotFoundError,
    MacroDataUnavailableError,
    MacroService,
)

router = APIRouter(prefix="/macro", tags=["Macro Cards"])
logger = logging.getLogger(__name__)

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]")
_MACRO_PNG_CACHE_MAX = 32
_MACRO_PNG_CACHE_TTL_SECONDS = 1800
_MACRO_PNG_CACHE_LOCK = threading.Lock()
_MACRO_PNG_CACHE: OrderedDict[tuple[Any, ...], tuple[bytes, float]] = OrderedDict()


def _clear_macro_png_cache() -> None:
    with _MACRO_PNG_CACHE_LOCK:
        _MACRO_PNG_CACHE.clear()


def _safe_filename_part(raw: str, fallback: str) -> str:
    cleaned = _SAFE_FILENAME_RE.sub("", raw.upper())
    return cleaned or fallback


@router.get(
    "/{event_type}/card.png",
    summary="Render a 2400x1350 retina PNG Macro Catalyst Backtest Card",
    responses={
        200: {
            "content": {"image/png": {}},
            "description": "High-resolution PNG macro catalyst summary card",
        },
        400: {"description": "Invalid event type, asset, or VIX filter parameters"},
        404: {"description": "No historical market data found for requested asset"},
        503: {"description": "Upstream macro data or headless browser unavailable"},
    },
)
def get_macro_card_png(
    event_type: str,
    asset: str = Query(
        default="SPY",
        description="Target asset preset (SPY, QQQ, DIA, TLT, GLD, IWM, US10Y) or US equity/ETF ticker (e.g. NVDA)",
    ),
    vix_min: str | None = Query(
        default=None,
        description="Minimum prior-close ^VIX level (inclusive, 0-150; blank treated as unset)",
    ),
    vix_max: str | None = Query(
        default=None,
        description="Maximum prior-close ^VIX level (inclusive, 0-150; blank treated as unset)",
    ),
    theme: str = Query(
        default="light",
        description="Card color theme ('light' or 'dark')",
    ),
    lang: str = Query(
        default="en",
        description="Card language ('en' or 'tr')",
    ),
    refresh: bool = Query(
        default=False,
        description="Bypass cache and fetch fresh market data",
    ),
    download: bool = Query(
        default=False,
        description="Return Content-Disposition as attachment",
    ),
    service: MacroService = Depends(get_macro_service),
) -> Response:
    parsed_vix_min = _parse_optional_vix(vix_min, "vix_min")
    parsed_vix_max = _parse_optional_vix(vix_max, "vix_max")

    try:
        report = service.get_macro_report(
            event_type=event_type,
            asset=asset,
            vix_min=parsed_vix_min,
            vix_max=parsed_vix_max,
            force_refresh=refresh,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except MacroAssetNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except MacroDataUnavailableError as exc:
        logger.warning("Macro card upstream error for %s/%s: %s", event_type, asset, exc)
        raise HTTPException(
            status_code=503,
            detail="Macroeconomic market data is temporarily unavailable. Please try again shortly.",
        ) from exc

    clean_theme = "dark" if theme.strip().lower() == "dark" else "light"
    clean_lang = "tr" if lang.strip().lower() == "tr" else "en"
    fred_fingerprint = tuple(sorted((k, v) for k, v in report.latest_fred_values.items()))
    png_key: tuple[Any, ...] = (
        report.event_type,
        report.asset,
        report.as_of,
        report.vix_min,
        report.vix_max,
        report.summary.events_analyzed,
        fred_fingerprint,
        clean_theme,
        clean_lang,
    )

    png_bytes: bytes | None = None
    now = time.time()

    if not refresh:
        with _MACRO_PNG_CACHE_LOCK:
            cached = _MACRO_PNG_CACHE.get(png_key)
            if cached is not None and cached[1] > now:
                _MACRO_PNG_CACHE.move_to_end(png_key)
                png_bytes = cached[0]

    if png_bytes is None:
        try:
            # Keep 1-arg call when theme=='light' and lang=='en' so existing unit-test monkeypatches stay compatible.
            if clean_theme == "light" and clean_lang == "en":
                png_bytes = render_macro_card_png_bytes(report.model_dump())
            elif clean_lang == "en":
                png_bytes = render_macro_card_png_bytes(report.model_dump(), theme=clean_theme)
            else:
                png_bytes = render_macro_card_png_bytes(report.model_dump(), theme=clean_theme, lang=clean_lang)
        except BrowserNotFoundError as exc:
            logger.warning("Macro card renderer browser unavailable: %s", exc)
            raise HTTPException(
                status_code=503,
                detail="Macro card renderer is temporarily unavailable.",
            ) from exc
        except CardRenderError as exc:
            logger.warning("Macro card PNG render failed: %s", exc)
            raise HTTPException(
                status_code=503,
                detail="Unable to render macro catalyst card.",
            ) from exc

        with _MACRO_PNG_CACHE_LOCK:
            _MACRO_PNG_CACHE[png_key] = (png_bytes, now + _MACRO_PNG_CACHE_TTL_SECONDS)
            _MACRO_PNG_CACHE.move_to_end(png_key)
            while len(_MACRO_PNG_CACHE) > _MACRO_PNG_CACHE_MAX:
                _MACRO_PNG_CACHE.popitem(last=False)

    disposition = "attachment" if download else "inline"
    ev_part = _safe_filename_part(report.event_type, "MACRO")
    asset_part = _safe_filename_part(report.asset, "ASSET")
    lang_suffix = "_tr" if clean_lang == "tr" else ""
    filename = f"{ev_part}_{asset_part}_macro_card{lang_suffix}.png"
    headers = {
        "Content-Disposition": f'{disposition}; filename="{filename}"',
        "Cache-Control": "no-cache" if refresh else "public, max-age=300",
    }
    return Response(content=png_bytes, media_type="image/png", headers=headers)
