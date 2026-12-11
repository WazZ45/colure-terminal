"""
Pure macroeconomic catalyst event-study analytics (zero external I/O).

Architectural note:
    Mirrors `app.services.analytics`: every function operates strictly on
    in-memory data structures for deterministic unit testing and clean FFI
    separation. VIX regime filtering strictly uses the prior trading day's VIX
    close (`T-1`, strictly before reaction day `T0`) to prevent look-ahead bias.
"""

from __future__ import annotations

from bisect import bisect_right
from datetime import date
from typing import Literal, Mapping, Sequence

import numpy as np

from app.models.macro import (
    MacroEventReaction,
    MacroEventType,
    MacroSummary,
    MacroUpcomingItem,
)
from app.services.analytics import DailyBar


def find_macro_reaction_day_index(
    trading_dates: Sequence[date],
    date_to_idx: Mapping[date, int],
    event_date: date,
) -> int | None:
    """
    Map a macro release date to the index of the first regular trading session
    reacting to the announcement (T0).

    FOMC (14:00 ET), CPI (08:30 ET), and NFP (08:30 ET) are all released prior
    to the 16:00 ET regular equity close, so T0 is `event_date` itself when the
    market is open, or the next available trading session strictly after
    `event_date` when the release falls on a market holiday (e.g., Good Friday NFP).
    """
    if event_date in date_to_idx:
        return date_to_idx[event_date]

    idx = bisect_right(trading_dates, event_date)
    if idx < len(trading_dates):
        return idx
    return None


def lookup_prior_vix_close(
    vix_close_by_date: Mapping[date, float],
    sorted_vix_dates: Sequence[date],
    prior_trading_date: date,
    max_lookback_days: int = 5,
) -> float | None:
    """
    Retrieve the VIX closing level on `prior_trading_date` (strictly T-1),
    falling back at most `max_lookback_days` calendar days earlier if VIX is
    missing on that exact date. Never reads T0 or later dates.
    """
    if prior_trading_date in vix_close_by_date:
        val = vix_close_by_date[prior_trading_date]
        return round(val, 2) if val > 0 else None

    pos = bisect_right(sorted_vix_dates, prior_trading_date) - 1
    if pos < 0:
        return None

    candidate_date = sorted_vix_dates[pos]
    if (prior_trading_date - candidate_date).days > max_lookback_days:
        return None

    val = vix_close_by_date[candidate_date]
    return round(val, 2) if val > 0 else None


def lookup_fred_observation(
    fred_by_date: Mapping[date, float],
    sorted_fred_dates: Sequence[date],
    event_date: date,
) -> float | None:
    """
    Return the most recent FRED observation dated on or before `event_date`
    (zero look-ahead bias).
    """
    if not sorted_fred_dates:
        return None
    pos = bisect_right(sorted_fred_dates, event_date) - 1
    if pos < 0:
        return None
    return round(fred_by_date[sorted_fred_dates[pos]], 4)


def compute_macro_reactions(
    bars: Sequence[DailyBar],
    event_dates: Sequence[date],
    *,
    vix_bars: Sequence[DailyBar] | None = None,
    vix_min: float | None = None,
    vix_max: float | None = None,
    fred_series_values: Mapping[date, float] | None = None,
    move_mode: Literal["pct", "bps"] = "pct",
) -> list[MacroEventReaction]:
    """
    Compute historical asset reactions on macro release dates with optional
    prior-close VIX regime filtering (inclusive bounds).

    Returns events sorted most recent first.
    """
    if vix_min is not None and vix_max is not None and vix_min > vix_max:
        raise ValueError("vix_min cannot be greater than vix_max.")

    if not bars or not event_dates:
        return []

    ordered_bars = sorted(bars, key=lambda b: b.trading_date)
    trading_dates = [b.trading_date for b in ordered_bars]
    date_to_idx = {d: i for i, d in enumerate(trading_dates)}

    vix_close_by_date: dict[date, float] = {}
    if vix_bars:
        for vb in vix_bars:
            if vb.close > 0:
                vix_close_by_date[vb.trading_date] = vb.close
    sorted_vix_dates = sorted(vix_close_by_date.keys())

    fred_map = dict(fred_series_values) if fred_series_values else {}
    sorted_fred_dates = sorted(fred_map.keys())

    vix_filter_active = vix_min is not None or vix_max is not None

    events: list[MacroEventReaction] = []
    for ev_date in sorted(set(event_dates), reverse=True):
        t0_idx = find_macro_reaction_day_index(trading_dates, date_to_idx, ev_date)
        if t0_idx is None or t0_idx == 0:
            continue

        prev_bar = ordered_bars[t0_idx - 1]
        t0_bar = ordered_bars[t0_idx]
        if prev_bar.close <= 0 or t0_bar.close <= 0:
            continue

        # Strictly prior trading day (T-1) VIX close — never T0!
        vix_prior = lookup_prior_vix_close(
            vix_close_by_date=vix_close_by_date,
            sorted_vix_dates=sorted_vix_dates,
            prior_trading_date=prev_bar.trading_date,
        )

        if vix_filter_active:
            if vix_prior is None:
                continue
            if vix_min is not None and vix_prior < vix_min:
                continue
            if vix_max is not None and vix_prior > vix_max:
                continue

        if move_mode == "bps":
            day1_move = round((t0_bar.close - prev_bar.close) * 100.0, 1)
            drift_5d: float | None = None
            if t0_idx + 5 < len(ordered_bars) and ordered_bars[t0_idx + 5].close > 0:
                drift_5d = round((ordered_bars[t0_idx + 5].close - t0_bar.close) * 100.0, 1)
        else:
            day1_move = round((t0_bar.close - prev_bar.close) / prev_bar.close * 100.0, 2)
            drift_5d = None
            if t0_idx + 5 < len(ordered_bars) and ordered_bars[t0_idx + 5].close > 0:
                drift_5d = round(
                    (ordered_bars[t0_idx + 5].close - t0_bar.close) / t0_bar.close * 100.0,
                    2,
                )

        fred_val = lookup_fred_observation(fred_map, sorted_fred_dates, ev_date)

        events.append(
            MacroEventReaction(
                event_date=ev_date.isoformat(),
                reaction_date=t0_bar.trading_date.isoformat(),
                day1_move_pct=day1_move,
                drift_5d_pct=drift_5d,
                vix_prior_close=vix_prior,
                fred_value=fred_val,
            )
        )

    return events


def compute_macro_summary(events: Sequence[MacroEventReaction]) -> MacroSummary:
    """Aggregate macro event reactions into summary statistics."""
    if not events:
        return MacroSummary(events_analyzed=0)

    moves = [e.day1_move_pct for e in events]
    abs_moves = [abs(m) for m in moves]
    up_count = sum(1 for m in moves if m > 0)
    drifts_5d = [e.drift_5d_pct for e in events if e.drift_5d_pct is not None]

    return MacroSummary(
        events_analyzed=len(events),
        avg_move_pct=round(float(np.mean(moves)), 2),
        median_move_pct=round(float(np.median(moves)), 2),
        avg_abs_move_pct=round(float(np.mean(abs_moves)), 2),
        up_rate_pct=round(up_count / len(moves) * 100.0, 1),
        avg_drift_5d_pct=round(float(np.mean(drifts_5d)), 2) if drifts_5d else None,
    )


def filter_upcoming_macro_events(
    calendar_events: Mapping[MacroEventType, Mapping[str, object]],
    as_of: date,
    days: int,
) -> list[MacroUpcomingItem]:
    """Return scheduled macro events occurring within [as_of, as_of + days]."""
    if days < 0:
        raise ValueError("days must be non-negative.")

    items: list[MacroUpcomingItem] = []
    for event_type, meta in calendar_events.items():
        event_name = str(meta.get("name", event_type))
        release_time_et = str(meta.get("release_time_et", "08:30"))
        raw_dates = meta.get("dates", [])
        if not isinstance(raw_dates, list):
            continue

        for raw_d in raw_dates:
            ev_date = date.fromisoformat(str(raw_d))
            delta = (ev_date - as_of).days
            if 0 <= delta <= days:
                items.append(
                    MacroUpcomingItem(
                        event_type=event_type,
                        event_name=event_name,
                        event_date=ev_date.isoformat(),
                        release_time_et=release_time_et,
                        days_until=delta,
                    )
                )

    items.sort(key=lambda item: (item.days_until, item.event_type))
    return items
