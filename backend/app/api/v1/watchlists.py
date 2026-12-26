"""HTTP API route for zero-account guest watchlist enriched earnings summaries."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response

from app.api.v1.earnings import get_earnings_service
from app.models.watchlists import WatchlistSummaryResponse
from app.services.earnings_service import EarningsService
from app.services.watchlist_service import WatchlistService

router = APIRouter(prefix="/watchlists", tags=["Watchlists"])


def get_guest_watchlist_service(
    earnings_service: EarningsService = Depends(get_earnings_service),
) -> WatchlistService:
    """Return a cache-only WatchlistService for browser Quick Watch summaries."""
    return WatchlistService(earnings_service=earnings_service)


@router.get("/guest/summary", response_model=WatchlistSummaryResponse)
def get_guest_watchlist_summary(
    response: Response,
    tickers: str = Query(default="", max_length=1024, description="Comma-separated ticker symbols (max 50)"),
    quarters: int = Query(default=12, ge=1, le=20, description="Number of historical quarters bucket"),
    service: WatchlistService = Depends(get_guest_watchlist_service),
) -> WatchlistSummaryResponse:
    response.headers["Cache-Control"] = "no-store"
    return service.get_guest_summary(raw_tickers=tickers, quarters=quarters)
