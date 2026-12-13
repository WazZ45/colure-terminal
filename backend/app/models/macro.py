"""Pydantic v2 response schemas for macroeconomic catalyst backtest endpoints."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field

MACRO_ASSET_REGEX = r"^[A-Z][A-Z0-9.\-]{0,9}$"


def _reject_dot_segments(value: str) -> str:
    if ".." in value:
        raise ValueError("Invalid asset symbol: consecutive dots are not permitted.")
    return value


MacroEventType = Literal["FOMC", "CPI", "NFP", "PCE"]
MacroPresetAsset = Literal["SPY", "QQQ", "DIA", "TLT", "GLD", "IWM", "US10Y"]
MacroAsset = Annotated[str, Field(pattern=MACRO_ASSET_REGEX), AfterValidator(_reject_dot_segments)]


class MacroEventReaction(BaseModel):
    event_date: str = Field(..., description="Scheduled macro release date (YYYY-MM-DD, US/Eastern)")
    reaction_date: str = Field(..., description="First regular trading day reacting to the release (T0)")
    day1_move_pct: float = Field(
        ...,
        description="Close-to-close Day-1 reaction: (Close[T0] - Close[T-1]) / Close[T-1] * 100",
    )
    drift_5d_pct: float | None = Field(
        None,
        description="5-trading-day post-event drift from T0 close to T0+5 close (%)",
    )
    vix_prior_close: float | None = Field(
        None,
        description="^VIX closing level on the trading day strictly prior to T0 (zero look-ahead bias)",
    )
    fred_value: float | None = Field(
        None,
        description="Optional FRED macro series observation on or prior to event_date",
    )


class MacroSummary(BaseModel):
    events_analyzed: int = Field(0, description="Number of historical macro events passing filters")
    avg_move_pct: float | None = Field(None, description="Mean signed Day-1 move (%)")
    median_move_pct: float | None = Field(None, description="Median signed Day-1 move (%)")
    avg_abs_move_pct: float | None = Field(None, description="Mean absolute Day-1 move (%)")
    up_rate_pct: float | None = Field(None, description="Percentage of events with positive Day-1 move (%)")
    avg_drift_5d_pct: float | None = Field(None, description="Average 5-trading-day post-event drift (%)")


class MacroReportResponse(BaseModel):
    event_type: MacroEventType
    event_name: str
    asset: MacroAsset
    unit: Literal["pct", "bps"] = Field(
        "pct",
        description="Reaction measurement unit: 'pct' for price returns (%) or 'bps' for Treasury yield changes (basis points)",
    )
    as_of: str = Field(..., description="Most recent asset trading date available (YYYY-MM-DD)")
    vix_min: float | None = Field(None, description="Applied minimum prior-close VIX filter (inclusive)")
    vix_max: float | None = Field(None, description="Applied maximum prior-close VIX filter (inclusive)")
    fred_series: str | None = Field(None, description="Paired FRED series ID for per-event context")
    latest_fred_values: dict[str, float | None] = Field(
        default_factory=dict,
        description="Latest available keyless FRED public CSV observations (CPIAUCSL, DFF, DGS10)",
    )
    cached: bool = False
    summary: MacroSummary
    events: list[MacroEventReaction]


class MacroUpcomingItem(BaseModel):
    event_type: MacroEventType
    event_name: str
    event_date: str = Field(..., description="Scheduled release date (YYYY-MM-DD, US/Eastern)")
    release_time_et: str = Field(..., description="Scheduled release time in US/Eastern (HH:MM)")
    days_until: int = Field(..., description="Calendar days from as_of until release date")


class MacroUpcomingResponse(BaseModel):
    as_of: str
    window_days: int
    cached: bool = False
    items: list[MacroUpcomingItem]
