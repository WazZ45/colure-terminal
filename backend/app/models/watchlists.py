"""Pydantic v2 models for multi-watchlist CRUD and enriched earnings summary responses."""

from __future__ import annotations

from pydantic import BaseModel, Field


class WatchlistMeta(BaseModel):
    id: str
    name: str
    is_default: bool
    position: int
    item_count: int
    created_at: str
    updated_at: str


class WatchlistPublic(WatchlistMeta):
    tickers: list[str] = Field(default_factory=list)


class WatchlistListResponse(BaseModel):
    watchlists: list[WatchlistPublic]


class CreateWatchlistRequest(BaseModel):
    name: str


class RenameWatchlistRequest(BaseModel):
    name: str


class WatchlistResponse(BaseModel):
    watchlist: WatchlistPublic


class DeleteWatchlistResponse(BaseModel):
    deleted: bool = True
    id: str


class WatchlistItemPublic(BaseModel):
    id: str
    ticker: str
    note: str = ""
    position: int
    added_at: str


class AddWatchlistItemRequest(BaseModel):
    ticker: str
    note: str = ""


class AddWatchlistItemResponse(BaseModel):
    item: WatchlistItemPublic
    tickers: list[str]


class UpdateWatchlistItemRequest(BaseModel):
    note: str | None = None
    position: int | None = None


class UpdateWatchlistItemResponse(BaseModel):
    item: WatchlistItemPublic


class DeleteWatchlistItemResponse(BaseModel):
    deleted: bool = True
    ticker: str
    tickers: list[str]


class ReorderWatchlistRequest(BaseModel):
    tickers: list[str] = Field(default_factory=list)


class ReorderWatchlistResponse(BaseModel):
    tickers: list[str]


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
