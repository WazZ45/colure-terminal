"""Pydantic response schemas for earnings analytics endpoints."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class EarningsEvent(BaseModel):
    earnings_date: str = Field(..., description="Announcement date (YYYY-MM-DD, US/Eastern)")
    session: Literal["BMO", "AMC"] = Field(..., description="Before Market Open or After Market Close")
    reaction_date: str = Field(..., description="First regular trading day reacting to the release (T0)")
    eps_estimate: float | None = Field(None, description="Consensus EPS estimate")
    eps_actual: float | None = Field(None, description="Reported EPS")
    eps_surprise_pct: float | None = Field(None, description="EPS surprise percentage")
    gap_pct: float = Field(..., description="Overnight open gap: (Open[T0] - Close[T-1]) / Close[T-1] * 100")
    intraday_pct: float = Field(..., description="Regular-session move: (Close[T0] - Open[T0]) / Open[T0] * 100")
    day1_move_pct: float = Field(..., description="Close-to-close Day-1 reaction (%)")
    abs_move_pct: float = Field(..., description="Absolute Day-1 realized move (%)")
    gap_behavior: Literal[
        "Gap-Up & Go",
        "Gap-Up & Fade",
        "Gap-Down & Go",
        "Gap-Down & Bounce",
        "Flat Open",
    ]
    drift_5d_pct: float | None = Field(None, description="Post-earnings drift from T0 close to T0+5 close (%)")
    drift_20d_pct: float | None = Field(None, description="Post-earnings drift from T0 close to T0+20 close (%)")


class EarningsSummary(BaseModel):
    avg_realized_move_pct: float | None = Field(None, description="Mean absolute Day-1 earnings move (%)")
    median_realized_move_pct: float | None = Field(None, description="Median absolute Day-1 earnings move (%)")
    eps_beat_rate_pct: float | None = Field(None, description="Percentage of quarters beating EPS consensus")
    gap_up_count: int = Field(0, description="Number of gap-up opens (>= +0.5%)")
    gap_up_fade_rate_pct: float | None = Field(None, description="% of gap-ups that closed below their open")
    gap_down_count: int = Field(0, description="Number of gap-down opens (<= -0.5%)")
    gap_down_bounce_rate_pct: float | None = Field(None, description="% of gap-downs that closed above their open")
    avg_drift_5d_pct: float | None = Field(None, description="Average 5-trading-day post-earnings drift (%)")
    avg_drift_20d_pct: float | None = Field(None, description="Average 20-trading-day post-earnings drift (%)")


class OptionGreeks(BaseModel):
    price: float
    delta: float
    gamma: float
    vega_per_1pct: float
    theta_daily: float


class AtmOptionsGreeks(BaseModel):
    call: OptionGreeks
    put: OptionGreeks
    straddle_theta_daily: float
    straddle_vega_per_1pct: float
    engine: Literal["rust", "python"]


class OptionsImpliedMove(BaseModel):
    spot_price: float
    next_earnings_date: str | None = None
    selected_expiry: str = Field(..., description="Options expiration date used (YYYY-MM-DD)")
    dte_days: int = Field(..., description="Calendar days to selected expiration")
    is_earnings_expiry: bool = Field(..., description="Whether selected expiry falls on/after next earnings")
    atm_strike: float
    call_mid: float
    put_mid: float
    straddle_price: float
    straddle_pct: float = Field(..., description="Raw ATM straddle cost as % of spot")
    total_expiry_implied_move_pct: float = Field(
        ...,
        description="Total implied move through selected expiry (~0.85 * ATM straddle %)",
    )
    pre_earnings_expiry: str | None = Field(
        None, description="Pre-earnings expiry used as baseline for term-structure decomposition"
    )
    pre_earnings_atm_iv: float | None = Field(None, description="Annualized ATM IV of pre-earnings expiry")
    post_earnings_atm_iv: float | None = Field(None, description="Annualized ATM IV of post-earnings expiry")
    iv_source: Literal["black_scholes_solver", "market_feed", "unavailable"] = Field(
        "unavailable",
        description="Whether ATM IV was solved from option mid prices via Black-Scholes or read from feed",
    )
    pure_earnings_implied_move_pct: float | None = Field(
        None,
        description="Isolated 1-SD single-event earnings implied move (%) via forward variance decomposition or near-term straddle",
    )
    valuation_vs_history: Literal["Rich", "Fair", "Cheap", "N/A"] = Field(
        "N/A",
        description="Comparison of pure earnings implied move vs historical avg realized move",
    )
    note: str | None = Field(None, description="Methodological context for options implied move calculation")
    atm_greeks: AtmOptionsGreeks | None = Field(
        None,
        description="ATM Call/Put Black-Scholes Greeks & daily straddle theta burn",
    )


class TickerContext(BaseModel):
    """Lightweight valuation, profitability, profile, and 52W range context for the Earnings hero."""

    sector: str | None = None
    industry: str | None = None
    country: str | None = None
    ipo_year: int | None = None
    change_pct: float | None = None
    market_cap_musd: float | None = None
    volume: int | None = None
    pe_ratio: float | None = None
    ps_ratio: float | None = None
    revenue_yoy_pct: float | None = None
    net_margin_pct: float | None = None
    gross_margin_pct: float | None = None
    operating_margin_pct: float | None = None
    cash_musd: float | None = None
    ttm_revenue_musd: float | None = None
    ttm_net_income_musd: float | None = None
    week52_high: float | None = None
    week52_low: float | None = None
    pct_from_52w_high: float | None = None
    return_1y_pct: float | None = None


class EarningsReportResponse(BaseModel):
    ticker: str
    company_name: str | None = None
    as_of: str
    spot_price: float
    quarters_analyzed: int
    cached: bool = False
    summary: EarningsSummary
    options_implied: OptionsImpliedMove | None = None
    context: TickerContext | None = None
    events: list[EarningsEvent]


class UpcomingEarningsItem(BaseModel):
    ticker: str
    earnings_date: str = Field(..., description="Expected next earnings date (YYYY-MM-DD)")
    session: Literal["BMO", "AMC", "TBD"] = "TBD"
    days_until: int = Field(..., description="Calendar days until earnings release")
    eps_estimate: float | None = None


class UpcomingEarningsResponse(BaseModel):
    as_of: str
    window_days: int
    watchlist_size: int
    cached: bool = False
    items: list[UpcomingEarningsItem]


class CalendarEarningsItem(BaseModel):
    ticker: str
    company_name: str | None = None
    earnings_date: str = Field(..., description="Scheduled or reported earnings date (YYYY-MM-DD)")
    session: Literal["BMO", "AMC", "TBD"] = "TBD"
    days_until: int = Field(..., description="Calendar days relative to today (negative for past)")
    eps_estimate: float | None = None
    eps_actual: float | None = None
    market_cap_musd: float | None = None
    source: Literal["nasdaq", "watchlist"] = "nasdaq"


class CalendarEarningsResponse(BaseModel):
    as_of: str
    start_date: str
    end_date: str
    total_count: int
    cached: bool = False
    items: list[CalendarEarningsItem]


class ScreenerRow(BaseModel):
    ticker: str
    company_name: str | None = None
    sector: str = "Other"
    industry: str | None = None
    country: str | None = None
    ipo_year: int | None = None
    as_of: str
    spot_price: float
    change_pct: float | None = None
    market_cap_musd: float | None = None
    volume: int | None = None
    pe_ratio: float | None = None
    ps_ratio: float | None = None
    quarters_analyzed: int = 0
    has_catalyst_study: bool = False
    next_earnings_date: str | None = None
    days_until_earnings: int | None = None
    implied_move_pct: float | None = None
    is_pure_implied: bool = False
    atm_iv_pct: float | None = None
    avg_realized_move_pct: float | None = None
    median_realized_move_pct: float | None = None
    valuation_vs_history: Literal["Rich", "Fair", "Cheap", "N/A"] = "N/A"
    eps_beat_rate_pct: float | None = None
    up_rate_pct: float | None = None
    exceed_rate_pct: float | None = None
    follow_through_pct: float | None = None
    intraday_style: Literal["Momentum", "Mean-Rev", "Balanced", "N/A"] = "N/A"
    gap_up_fade_rate_pct: float | None = None
    avg_drift_5d_pct: float | None = None
    avg_drift_20d_pct: float | None = None
    straddle_theta_daily: float | None = None
    latest_revenue_musd: float | None = None
    net_income_musd: float | None = None
    cash_musd: float | None = None
    revenue_yoy_pct: float | None = None
    net_margin_pct: float | None = None
    gross_margin_pct: float | None = None
    operating_margin_pct: float | None = None
    revenue_trend: str | None = None
    stale: bool = False


class ScreenerResponse(BaseModel):
    as_of: str
    quarters: int
    universe: Literal["catalyst", "all"] = "catalyst"
    watchlist_size: int
    cached_count: int
    catalyst_count: int = 0
    total_universe: int = 0
    filtered_count: int = 0
    page: int = 1
    page_size: int = 50
    total_pages: int = 1
    warming_up: bool = False
    items: list[ScreenerRow]


class TickerSearchItem(BaseModel):
    ticker: str
    company_name: str


class TickerSearchResponse(BaseModel):
    query: str
    items: list[TickerSearchItem]


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    rust_engine: bool = False
    uptime_seconds: int = 0
    warmup_phase: str = "idle"
    warmup_ready: bool = False
    cache_backend: Literal["sqlite+postgres", "sqlite"] = "sqlite"
    cache_hit_rate_pct: float | None = None
