"""Catalyst Radar v1 REST endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response

from app.api.v1.earnings import get_earnings_service
from app.api.v1.macro import get_macro_service
from app.models.radar import RadarResponse
from app.services.radar_service import RadarService
from app.services.warmup import is_warmup_in_progress

PUBLIC_CACHE_CONTROL = "public, max-age=60, s-maxage=300, stale-while-revalidate=600"

router = APIRouter(prefix="/radar", tags=["Catalyst Radar"])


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
