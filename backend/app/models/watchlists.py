"""Pydantic v2 models for guest watchlist enriched earnings summary responses."""

from __future__ import annotations

from pydantic import BaseModel


class WatchlistMeta(BaseModel):
    id: str
    name: str
    is_default: bool
    position: int
    item_count: int
    created_at: str
    updated_at: str


class WatchlistSummaryStats(BaseModel):
    total_tickers: int
    upcoming_7d: int
    upcoming_30d: int
    avg_implied_move_pct: float | None = None
    avg_realized_move_pct: float | None = None
    avg_beat_rate_pct: float | None = None


class WatchlistSummaryItem(BaseModel):
    ticker: str
    company_name: str | None = None
    sector: str
    note: str = ""
    position: int
    added_at: str = ""
    spot_price: float | None = None
    change_pct: float | None = None
    market_cap_musd: float | None = None
    next_earnings_date: str | None = None
    next_earnings_session: str | None = None
    days_until_earnings: int | None = None
    implied_move_pct: float | None = None
    avg_realized_move_pct: float | None = None
    median_realized_move_pct: float | None = None
    implied_vs_realized_ratio: float | None = None
    beat_rate_pct: float | None = None
    avg_drift_5d_pct: float | None = None
    has_cached_study: bool = False


class WatchlistSummaryResponse(BaseModel):
    as_of: str
    quarters: int
    watchlist: WatchlistMeta | None = None
    stats: WatchlistSummaryStats
    items: list[WatchlistSummaryItem]
