"""Catalyst Radar v1 REST endpoint."""

from __future__ import annotations

from collections import OrderedDict
import logging
import threading
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.api.v1.earnings import get_earnings_service
from app.api.v1.macro import get_macro_service
from app.models.radar import RadarResponse
from app.services.pillow_card_renderer import render_radar_card_png_pillow
from app.services.radar_service import RadarService
from app.services.warmup import is_warmup_in_progress

PUBLIC_CACHE_CONTROL = "public, max-age=60, s-maxage=300, stale-while-revalidate=600"
logger = logging.getLogger(__name__)

_RADAR_PNG_CACHE_MAX = 16
_RADAR_PNG_CACHE_TTL_SECONDS = 600
_RADAR_PNG_CACHE_LOCK = threading.Lock()
_RADAR_PNG_CACHE: OrderedDict[tuple[Any, ...], tuple[bytes, float]] = OrderedDict()

router = APIRouter(prefix="/radar", tags=["Catalyst Radar"])


def _clear_radar_png_cache() -> None:
    with _RADAR_PNG_CACHE_LOCK:
        _RADAR_PNG_CACHE.clear()


def get_radar_service() -> RadarService:
    return RadarService(
        earnings_service=get_earnings_service(),
        macro_service=get_macro_service(),
    )


@router.get(
    "",
    response_model=RadarResponse,
    summary="Zero-latency Catalyst Radar: Rich/Cheap options anomalies, streaks, macro pulse, and recent scorecard",
)
def get_radar_snapshot(
    response: Response,
    window_days: int = Query(default=14, ge=0, le=90, description="Lookahead window in calendar days (0 = all)"),
    quarters: int = Query(default=12, ge=1, le=20, description="Historical quarters bucket"),
    scorecard_days: int = Query(default=45, ge=7, le=180, description="Lookback window for recent earnings scorecard"),
    service: RadarService = Depends(get_radar_service),
) -> RadarResponse:
    result = service.get_radar(
        window_days=window_days,
        quarters=quarters,
        scorecard_days=scorecard_days,
    )
    warming = is_warmup_in_progress()
    result.warming_up = warming
    macro_incomplete = result.macro_pulse is not None and not result.macro_pulse.has_cached_study
    if warming or result.summary.studied_tickers == 0 or macro_incomplete:
        response.headers["Cache-Control"] = "no-store"
    else:
        response.headers["Cache-Control"] = PUBLIC_CACHE_CONTROL
    return result


@router.get(
    "/card.png",
    summary="Render a 2400x1350 retina PNG Catalyst Radar Snapshot Card",
    responses={
        200: {
            "content": {"image/png": {}},
            "description": "High-resolution PNG Catalyst Radar summary card",
        },
        503: {"description": "Unable to render Catalyst Radar card"},
    },
)
def get_radar_card_png(
    window_days: int = Query(default=14, ge=0, le=90, description="Lookahead window in calendar days (0 = all)"),
    quarters: int = Query(default=12, ge=1, le=20, description="Historical quarters bucket"),
    scorecard_days: int = Query(default=45, ge=7, le=180, description="Lookback window for recent earnings scorecard"),
    theme: str = Query(default="light", description="Card color theme ('light' or 'dark')"),
    lang: str = Query(default="en", description="Card language ('en' or 'tr')"),
    download: bool = Query(default=False, description="Return Content-Disposition as attachment"),
    service: RadarService = Depends(get_radar_service),
) -> Response:
    result = service.get_radar(
        window_days=window_days,
        quarters=quarters,
        scorecard_days=scorecard_days,
    )
    clean_theme = "dark" if theme.strip().lower() == "dark" else "light"
    clean_lang = "tr" if lang.strip().lower() == "tr" else "en"
    warming = is_warmup_in_progress()
    macro_fp = (
        (result.macro_pulse.event_type, result.macro_pulse.current_vix, result.macro_pulse.has_cached_study)
        if result.macro_pulse is not None
        else None
    )
    png_key: tuple[Any, ...] = (
        window_days,
        quarters,
        scorecard_days,
        clean_theme,
        clean_lang,
        result.as_of,
        result.summary.studied_tickers,
        tuple((it.ticker, it.premium_pct) for it in result.rich_options),
        tuple((it.ticker, it.premium_pct) for it in result.cheap_options),
        macro_fp,
    )

    png_bytes: bytes | None = None
    now = time.time()
    with _RADAR_PNG_CACHE_LOCK:
        cached = _RADAR_PNG_CACHE.get(png_key)
        if cached is not None and cached[1] > now:
            _RADAR_PNG_CACHE.move_to_end(png_key)
            png_bytes = cached[0]

    if png_bytes is None:
        try:
            png_bytes = render_radar_card_png_pillow(result.model_dump(), theme=clean_theme, lang=clean_lang)
        except Exception as exc:
            logger.warning("Radar card PNG render failed: %s", exc)
            raise HTTPException(status_code=503, detail="Unable to render Catalyst Radar card.") from exc
        with _RADAR_PNG_CACHE_LOCK:
            _RADAR_PNG_CACHE[png_key] = (png_bytes, now + _RADAR_PNG_CACHE_TTL_SECONDS)
            _RADAR_PNG_CACHE.move_to_end(png_key)
            while len(_RADAR_PNG_CACHE) > _RADAR_PNG_CACHE_MAX:
                _RADAR_PNG_CACHE.popitem(last=False)

    disposition = "attachment" if download else "inline"
    win_label = "all" if window_days == 0 else f"{window_days}d"
    lang_suffix = "_tr" if clean_lang == "tr" else ""
    filename = f"colure_radar_{win_label}_card{lang_suffix}.png"
    cache_control = (
        "no-store"
        if (warming or result.summary.studied_tickers == 0)
        else "public, max-age=300, s-maxage=300"
    )
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={
            "Content-Disposition": f'{disposition}; filename="{filename}"',
            "Cache-Control": cache_control,
        },
    )
