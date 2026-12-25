"""Macroeconomic catalyst backtest v1 REST endpoints."""

from __future__ import annotations

import logging
import math

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.models.macro import MacroReportResponse, MacroUpcomingResponse
from app.services.macro_service import (
    MacroAssetNotFoundError,
    MacroDataUnavailableError,
    MacroService,
)

PUBLIC_MACRO_CACHE_CONTROL = "public, max-age=60, s-maxage=300, stale-while-revalidate=600"
router = APIRouter(prefix="/macro", tags=["Macro Catalysts"])
logger = logging.getLogger(__name__)

_default_service = MacroService()


def get_macro_service() -> MacroService:
    return _default_service


def _parse_optional_vix(raw_value: str | None, param_name: str) -> float | None:
    """Parse an optional VIX query string, treating empty strings as omitted."""
    if raw_value is None or raw_value.strip() == "":
        return None
    try:
        val = float(raw_value)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid numeric value for '{param_name}': '{raw_value}'",
        ) from exc
    if not math.isfinite(val) or val < 0.0 or val > 150.0:
        raise HTTPException(
            status_code=400,
            detail=f"'{param_name}' must be a finite number between 0 and 150.",
        )
    return val


# IMPORTANT: Define /upcoming BEFORE /{event_type} so FastAPI does not match "upcoming" as an event_type.
@router.get(
    "/upcoming",
    response_model=MacroUpcomingResponse,
    summary="Upcoming US macroeconomic catalyst releases (FOMC, CPI, NFP)",
)
def get_upcoming_macro(
    response: Response,
    days: int = Query(default=60, ge=1, le=365, description="Lookahead window in calendar days"),
    refresh: bool = Query(default=False, description="Bypass cache and reload calendar"),
    service: MacroService = Depends(get_macro_service),
) -> MacroUpcomingResponse:
    try:
        result = service.get_upcoming_macro(days=days, force_refresh=refresh)
        response.headers["Cache-Control"] = (
            "no-store" if (refresh or not result.items) else PUBLIC_MACRO_CACHE_CONTROL
        )
        return result
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get(
    "/{event_type}",
    response_model=MacroReportResponse,
    summary="Historical macro catalyst reaction backtest with optional prior-close VIX regime filter",
)
def get_macro_report(
    event_type: str,
    response: Response,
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
    refresh: bool = Query(
        default=False,
        description="Bypass cache and fetch fresh market data",
    ),
    service: MacroService = Depends(get_macro_service),
) -> MacroReportResponse:
    parsed_vix_min = _parse_optional_vix(vix_min, "vix_min")
    parsed_vix_max = _parse_optional_vix(vix_max, "vix_max")
    try:
        result = service.get_macro_report(
            event_type=event_type,
            asset=asset,
            vix_min=parsed_vix_min,
            vix_max=parsed_vix_max,
            force_refresh=refresh,
        )
        response.headers["Cache-Control"] = (
            "no-store" if refresh else PUBLIC_MACRO_CACHE_CONTROL
        )
        return result
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except MacroAssetNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except MacroDataUnavailableError as exc:
        logger.warning("Macro report upstream error for %s/%s: %s", event_type, asset, exc)
        raise HTTPException(
            status_code=503,
            detail="Macroeconomic market data is temporarily unavailable. Please try again shortly.",
        ) from exc
