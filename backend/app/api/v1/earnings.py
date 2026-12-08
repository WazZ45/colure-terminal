"""Earnings analytics v1 REST endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from app.models.earnings import EarningsReportResponse
from app.services.earnings_service import EarningsService, TickerNotFoundError

router = APIRouter(prefix="/earnings", tags=["Earnings Analytics"])

_default_service = EarningsService()


def get_earnings_service() -> EarningsService:
    return _default_service


@router.get(
    "/{ticker}",
    response_model=EarningsReportResponse,
    summary="Historical earnings reaction & options implied move report",
)
def get_ticker_earnings(
    ticker: str,
    quarters: int = Query(default=12, ge=1, le=20, description="Number of historical quarters to analyze"),
    refresh: bool = Query(default=False, description="Bypass cache and fetch fresh market data"),
    service: EarningsService = Depends(get_earnings_service),
) -> EarningsReportResponse:
    try:
        return service.get_earnings_report(
            raw_ticker=ticker,
            quarters=quarters,
            force_refresh=refresh,
        )
    except TickerNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
