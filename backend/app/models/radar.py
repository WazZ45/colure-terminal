"""Pydantic response schemas for the Catalyst Radar discovery workspace."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class RadarUpcomingMacroItem(BaseModel):
    event_type: str
    event_name: str
    release_date: str
    days_until: int
    release_time_et: str


class RadarMacroPulse(BaseModel):
    event_type: str
    event_name: str
    release_date: str
    days_until: int
    release_time_et: str
    asset: str = "SPY"
    current_vix: float | None = None
    vix_regime: Literal["low", "normal", "elevated", "high", "unknown"] = "unknown"
    vix_regime_range: str | None = None
    regime_sample_size: int = 0
    regime_avg_day1_pct: float | None = None
    regime_avg_abs_pct: float | None = None
    regime_up_rate_pct: float | None = None
    regime_avg_drift_5d_pct: float | None = None
    overall_sample_size: int = 0
    overall_avg_abs_pct: float | None = None
    overall_up_rate_pct: float | None = None
    has_cached_study: bool = False


class RadarOptionEdgeItem(BaseModel):
    ticker: str
    company_name: str | None = None
    sector: str = "Other"
    spot_price: float
    next_earnings_date: str | None = None
    days_until_earnings: int | None = None
    implied_move_pct: float
    is_pure_implied: bool = False
    avg_realized_move_pct: float
    premium_pct: float = Field(..., description="(implied - avg_realized) / avg_realized * 100")
    valuation_vs_history: Literal["Rich", "Fair", "Cheap", "N/A"]
    atm_iv_pct: float | None = None
    exceed_rate_pct: float | None = None
    straddle_theta_daily: float | None = None


class RadarStreakItem(BaseModel):
    ticker: str
    company_name: str | None = None
    sector: str = "Other"
    next_earnings_date: str | None = None
    days_until_earnings: int | None = None
    streak_type: Literal["eps_beat", "gap_fade", "gap_go", "green_run", "red_run", "drift_5d"]
    streak_count: int
    sample_size: int
    rate_pct: float
    metric_value: float | None = None
    avg_realized_move_pct: float | None = None


class RadarScorecardItem(BaseModel):
    ticker: str
    company_name: str | None = None
    sector: str = "Other"
    earnings_date: str
    reaction_date: str
    session: Literal["BMO", "AMC"]
    days_ago: int
    eps_surprise_pct: float | None = None
    expected_move_pct: float | None = None
    expected_source: Literal["pre_earnings_options", "historical_avg"] = "historical_avg"
    actual_move_pct: float
    actual_abs_move_pct: float
    move_ratio: float | None = None
    verdict: Literal["exceeded", "inline", "contained", "n_a"] = "n_a"
    gap_behavior: str
    drift_5d_pct: float | None = None


class RadarSummary(BaseModel):
    studied_tickers: int = 0
    upcoming_in_window: int = 0
    rich_count: int = 0
    cheap_count: int = 0
    streaks_count: int = 0
    scorecard_count: int = 0
    avg_move_ratio: float | None = None
    exceeded_rate_pct: float | None = None


class RadarResponse(BaseModel):
    as_of: str
    quarters: int
    window_days: int
    window_fallback: bool = False
    scorecard_window_days: int = 45
    scorecard_fallback: bool = False
    warming_up: bool = False
    summary: RadarSummary
    macro_pulse: RadarMacroPulse | None = None
    upcoming_macro: list[RadarUpcomingMacroItem] = Field(default_factory=list)
    rich_options: list[RadarOptionEdgeItem] = Field(default_factory=list)
    cheap_options: list[RadarOptionEdgeItem] = Field(default_factory=list)
    streaks: list[RadarStreakItem] = Field(default_factory=list)
    recent_scorecard: list[RadarScorecardItem] = Field(default_factory=list)
