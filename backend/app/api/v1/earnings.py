"""Earnings analytics v1 REST endpoints."""

from __future__ import annotations

import calendar as py_calendar
from datetime import date
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.models.earnings import (
    CalendarEarningsResponse,
    EarningsReportResponse,
    ScreenerResponse,
    TickerSearchItem,
    TickerSearchResponse,
    UpcomingEarningsResponse,
)
from app.services.earnings_service import EarningsService, TickerNotFoundError, us_market_today
from app.services.providers import ProviderError
from app.services.providers.sec_earnings_fast import search_cached_tickers
from app.services.warmup import is_warmup_in_progress

PUBLIC_CACHE_CONTROL = "public, max-age=60, s-maxage=300, stale-while-revalidate=600"

logger = logging.getLogger(__name__)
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
    response: Response,
    days: int = Query(default=60, ge=1, le=120, description="Lookahead window in calendar days"),
    refresh: bool = Query(default=False, description="Bypass cache and refresh calendar"),
    service: EarningsService = Depends(get_earnings_service),
) -> UpcomingEarningsResponse:
    result = service.get_upcoming_earnings(days=days, force_refresh=refresh)
    if refresh or is_warmup_in_progress() or not result.items:
        response.headers["Cache-Control"] = "no-store"
    else:
        response.headers["Cache-Control"] = PUBLIC_CACHE_CONTROL
    return result


@router.get(
    "/calendar",
    response_model=CalendarEarningsResponse,
    summary="Market-wide US earnings calendar across a date range (up to 45 days)",
)
def get_earnings_calendar(
    response: Response,
    start: str | None = Query(default=None, description="Start date (YYYY-MM-DD); defaults to 1st of current month"),
    end: str | None = Query(default=None, description="End date (YYYY-MM-DD); defaults to end of current month"),
    refresh: bool = Query(default=False, description="Bypass per-day cache and re-fetch"),
    service: EarningsService = Depends(get_earnings_service),
) -> CalendarEarningsResponse:
    today_et = us_market_today()
    try:
        if start:
            start_dt = date.fromisoformat(start.strip())
        else:
            start_dt = date(today_et.year, today_et.month, 1)
        if end:
            end_dt = date.fromisoformat(end.strip())
        else:
            last_day = py_calendar.monthrange(start_dt.year, start_dt.month)[1]
            end_dt = date(start_dt.year, start_dt.month, last_day)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid start/end date format. Expected YYYY-MM-DD.") from exc

    if end_dt < start_dt:
        raise HTTPException(status_code=400, detail="'end' date must be on or after 'start' date.")
    if (end_dt - start_dt).days > 45:
        raise HTTPException(status_code=400, detail="Calendar range cannot exceed 45 calendar days.")

    result = service.get_earnings_calendar(
        start_date=start_dt,
        end_date=end_dt,
        force_refresh=refresh,
    )
    if refresh or is_warmup_in_progress() or not result.items:
        response.headers["Cache-Control"] = "no-store"
    else:
        response.headers["Cache-Control"] = PUBLIC_CACHE_CONTROL
    return result


@router.get(
    "/screener",
    response_model=ScreenerResponse,
    summary="Zero-latency equity & catalyst screener across 5,000+ US stocks",
)
def get_earnings_screener(
    response: Response,
    quarters: int = Query(default=12, ge=1, le=20, description="Number of historical quarters bucket"),
    universe: str = Query(default="catalyst", description="'catalyst' (deep studies) or 'all' (5,000+ US equities)"),
    page: int | None = Query(default=None, ge=1, description="Page number (1-indexed)"),
    page_size: int | None = Query(default=None, ge=1, le=250, description="Rows per page"),
    search: str = Query(default="", max_length=32, description="Filter by ticker, company, sector, or industry"),
    tickers: str = Query(default="", max_length=256, description="Optional comma-separated ticker subset (e.g. Watchlist)"),
    preset: str = Query(default="all", max_length=32),
    sector: str = Query(default="", max_length=48),
    country: str = Query(default="", max_length=48),
    mcap: str = Query(default="", max_length=16),
    price: str = Query(default="", max_length=16),
    chg: str = Query(default="", max_length=16),
    vol: str = Query(default="", max_length=16),
    pe: str = Query(default="", max_length=16),
    ps: str = Query(default="", max_length=16),
    yoy: str = Query(default="", max_length=16),
    nm: str = Query(default="", max_length=16),
    gm: str = Query(default="", max_length=16),
    om: str = Query(default="", max_length=16),
    trend: str = Query(default="", max_length=24),
    window: str = Query(default="", max_length=8),
    min_implied: str = Query(default="", max_length=8),
    iv: str = Query(default="", max_length=16),
    min_beat: str = Query(default="", max_length=8),
    drift: str = Query(default="", max_length=16),
    sort: str = Query(default="", max_length=32),
    dir: str = Query(default="", max_length=8),
    service: EarningsService = Depends(get_earnings_service),
) -> ScreenerResponse:
    ticker_set = (
        {s.strip().upper() for s in tickers.split(",") if s.strip()}
        if tickers.strip()
        else None
    )
    api_universe = "all" if universe.strip().lower() == "all" else "catalyst"
    result = service.get_screener(
        quarters=quarters,
        universe=api_universe,
        page=page,
        page_size=page_size,
        search=search,
        tickers=ticker_set,
        preset=preset,
        sector=sector,
        country=country,
        mcap=mcap,
        price=price,
        chg=chg,
        vol=vol,
        pe=pe,
        ps=ps,
        yoy=yoy,
        nm=nm,
        gm=gm,
        om=om,
        trend=trend,
        window=window,
        min_implied=min_implied,
        iv=iv,
        min_beat=min_beat,
        drift=drift,
        sort=sort,
        sort_dir=dir,
    )
    warming = is_warmup_in_progress()
    result.warming_up = warming
    if warming or result.total_universe == 0 or (api_universe != "all" and result.cached_count == 0):
        response.headers["Cache-Control"] = "no-store"
    else:
        response.headers["Cache-Control"] = PUBLIC_CACHE_CONTROL
    return result


@router.get(
    "/search",
    response_model=TickerSearchResponse,
    summary="Instant zero-network ticker & company name autocomplete",
)
def search_tickers(
    response: Response,
    q: str = Query(default="", max_length=32, description="Ticker prefix or company name fragment"),
    limit: int = Query(default=8, ge=1, le=20, description="Maximum suggestions to return"),
    service: EarningsService = Depends(get_earnings_service),
) -> TickerSearchResponse:
    matches = search_cached_tickers(q, service.cache, limit=limit)
    if is_warmup_in_progress() or not matches:
        response.headers["Cache-Control"] = "no-store"
    else:
        response.headers["Cache-Control"] = PUBLIC_CACHE_CONTROL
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
    response: Response,
    quarters: int = Query(default=12, ge=1, le=20, description="Number of historical quarters to analyze"),
    refresh: bool = Query(default=False, description="Bypass cache and fetch fresh market data"),
    service: EarningsService = Depends(get_earnings_service),
) -> EarningsReportResponse:
    try:
        result = service.get_earnings_report(
            raw_ticker=ticker,
            quarters=quarters,
            force_refresh=refresh,
        )
        response.headers["Cache-Control"] = "no-store" if refresh else PUBLIC_CACHE_CONTROL
        return result
    except TickerNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ProviderError as exc:
        logger.warning("Upstream market data provider error for ticker=%s: %s", ticker, exc)
        raise HTTPException(
            status_code=503,
            detail="Upstream market data is temporarily unavailable. Please try again shortly.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
