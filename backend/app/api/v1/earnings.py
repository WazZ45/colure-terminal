"""Earnings analytics v1 REST endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from app.models.earnings import (
    EarningsReportResponse,
    ScreenerResponse,
    TickerSearchItem,
    TickerSearchResponse,
    UpcomingEarningsResponse,
)
from app.services.earnings_service import EarningsService, TickerNotFoundError
from app.services.providers import ProviderError
from app.services.providers.sec_earnings_fast import search_cached_tickers

router = APIRouter(prefix="/earnings", tags=["Earnings Analytics"])

_default_service = EarningsService(stale_while_revalidate=True)


def get_earnings_service() -> EarningsService:
    return _default_service


@router.get(
    "/upcoming",
    response_model=UpcomingEarningsResponse,
    summary="Upcoming earnings calendar for tracked liquid US equities",
)
def get_upcoming_earnings(
    days: int = Query(default=60, ge=1, le=120, description="Lookahead window in calendar days"),
    refresh: bool = Query(default=False, description="Bypass cache and refresh calendar"),
    service: EarningsService = Depends(get_earnings_service),
) -> UpcomingEarningsResponse:
    return service.get_upcoming_earnings(days=days, force_refresh=refresh)


@router.get(
    "/screener",
    response_model=ScreenerResponse,
    summary="Zero-latency catalyst screener across cached watchlist tickers",
)
def get_earnings_screener(
    quarters: int = Query(default=12, ge=1, le=20, description="Number of historical quarters bucket"),
    service: EarningsService = Depends(get_earnings_service),
) -> ScreenerResponse:
    return service.get_screener(quarters=quarters)


@router.get(
    "/search",
    response_model=TickerSearchResponse,
    summary="Instant zero-network ticker & company name autocomplete",
)
def search_tickers(
    q: str = Query(default="", max_length=32, description="Ticker prefix or company name fragment"),
    limit: int = Query(default=8, ge=1, le=20, description="Maximum suggestions to return"),
    service: EarningsService = Depends(get_earnings_service),
) -> TickerSearchResponse:
    matches = search_cached_tickers(q, service.cache, limit=limit)
    return TickerSearchResponse(
        query=q.strip(),
        items=[TickerSearchItem(ticker=sym, company_name=name) for sym, name in matches],
    )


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
    except ProviderError as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Upstream market data temporarily unavailable: {exc}",
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
