"""
Pure financial analytics & event-study calculations (zero external I/O).

Architectural note:
    Every function in this module operates strictly on in-memory data structures.
    This makes unit testing deterministic and establishes a clean FFI boundary
    for migrating performance-critical routines to Rust (PyO3) in Phase 2.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal, Sequence

import numpy as np

from app.models.earnings import EarningsEvent, EarningsSummary

GapBehavior = Literal[
    "Gap-Up & Go",
    "Gap-Up & Fade",
    "Gap-Down & Go",
    "Gap-Down & Bounce",
    "Flat Open",
]


@dataclass(frozen=True)
class DailyBar:
    trading_date: date
    open: float
    close: float
    high: float | None = None
    low: float | None = None


def compute_price_context(bars: Sequence[DailyBar]) -> dict[str, float | None]:
    """Compute trailing 52-week high/low range and 1-year return from daily OHLC bars."""
    if not bars:
        return {
            "week52_high": None,
            "week52_low": None,
            "pct_from_52w_high": None,
            "return_1y_pct": None,
        }

    latest = bars[-1]
    spot = latest.close
    cutoff_52w = latest.trading_date - timedelta(days=365)
    window = [b for b in bars if b.trading_date >= cutoff_52w]
    if not window:
        window = list(bars)

    highs = [
        b.high if (b.high is not None and math.isfinite(b.high) and b.high > 0) else b.close
        for b in window
        if math.isfinite(b.close) and b.close > 0
    ]
    lows = [
        b.low if (b.low is not None and math.isfinite(b.low) and b.low > 0) else b.close
        for b in window
        if math.isfinite(b.close) and b.close > 0
    ]

    w52_high = round(max(highs), 2) if highs else None
    w52_low = round(min(lows), 2) if lows else None
    pct_from_high: float | None = None
    if w52_high is not None and w52_high > 0 and math.isfinite(spot) and spot > 0:
        # Avoid tiny positive floating noise when spot slightly equals adjusted close
        raw_dist = (spot - w52_high) / w52_high * 100.0
        pct_from_high = round(min(0.0, raw_dist), 2)

    return_1y: float | None = None
    base_candidates = [b for b in bars if b.trading_date <= cutoff_52w and math.isfinite(b.close) and b.close > 0]
    ref_bar = base_candidates[-1] if base_candidates else (window[0] if len(window) >= 180 else None)
    if ref_bar is not None and ref_bar.close > 0 and math.isfinite(spot) and spot > 0:
        return_1y = round((spot - ref_bar.close) / ref_bar.close * 100.0, 2)

    return {
        "week52_high": w52_high,
        "week52_low": w52_low,
        "pct_from_52w_high": pct_from_high,
        "return_1y_pct": return_1y,
    }


@dataclass(frozen=True)
class RawEarningsRelease:
    earnings_date: date
    session: Literal["BMO", "AMC"]
    eps_estimate: float | None
    eps_actual: float | None
    eps_surprise_pct: float | None


def classify_gap_behavior(gap_pct: float, intraday_pct: float, threshold: float = 0.5) -> GapBehavior:
    if gap_pct >= threshold:
        return "Gap-Up & Go" if intraday_pct >= 0 else "Gap-Up & Fade"
    if gap_pct <= -threshold:
        return "Gap-Down & Go" if intraday_pct <= 0 else "Gap-Down & Bounce"
    return "Flat Open"


def find_reaction_day_index(
    trading_dates: Sequence[date],
    date_to_idx: dict[date, int],
    earnings_date: date,
    session: Literal["BMO", "AMC"],
) -> int | None:
    """
    Map an earnings release date + session to the index of the first regular
    trading session reacting to the announcement (T0).

    - BMO (Before Market Open): T0 is `earnings_date` itself (or the next trading day if market was closed).
    - AMC (After Market Close): T0 is the first trading day strictly AFTER `earnings_date`.
    """
    if session == "BMO":
        if earnings_date in date_to_idx:
            return date_to_idx[earnings_date]
        for idx, d in enumerate(trading_dates):
            if d > earnings_date:
                return idx
        return None

    for idx, d in enumerate(trading_dates):
        if d > earnings_date:
            return idx
    return None


def compute_earnings_events(
    bars: Sequence[DailyBar],
    releases: Sequence[RawEarningsRelease],
    max_quarters: int = 12,
) -> list[EarningsEvent]:
    """Compute historical reaction metrics for each earnings release."""
    if not bars or not releases:
        return []

    trading_dates = [b.trading_date for b in bars]
    date_to_idx = {d: i for i, d in enumerate(trading_dates)}

    events: list[EarningsEvent] = []
    for rel in releases:
        t0_idx = find_reaction_day_index(trading_dates, date_to_idx, rel.earnings_date, rel.session)
        if t0_idx is None or t0_idx == 0:
            continue

        prev_close = bars[t0_idx - 1].close
        t0_open = bars[t0_idx].open
        t0_close = bars[t0_idx].close

        if prev_close <= 0 or t0_open <= 0 or t0_close <= 0:
            continue

        gap_pct = (t0_open - prev_close) / prev_close * 100.0
        intraday_pct = (t0_close - t0_open) / t0_open * 100.0
        day1_move_pct = (t0_close - prev_close) / prev_close * 100.0
        abs_move_pct = abs(day1_move_pct)

        drift_5d: float | None = None
        if t0_idx + 5 < len(bars) and bars[t0_idx + 5].close > 0:
            drift_5d = round((bars[t0_idx + 5].close - t0_close) / t0_close * 100.0, 2)

        drift_20d: float | None = None
        if t0_idx + 20 < len(bars) and bars[t0_idx + 20].close > 0:
            drift_20d = round((bars[t0_idx + 20].close - t0_close) / t0_close * 100.0, 2)

        events.append(
            EarningsEvent(
                earnings_date=rel.earnings_date.isoformat(),
                session=rel.session,
                reaction_date=trading_dates[t0_idx].isoformat(),
                eps_estimate=rel.eps_estimate,
                eps_actual=rel.eps_actual,
                eps_surprise_pct=rel.eps_surprise_pct,
                gap_pct=round(gap_pct, 2),
                intraday_pct=round(intraday_pct, 2),
                day1_move_pct=round(day1_move_pct, 2),
                abs_move_pct=round(abs_move_pct, 2),
                gap_behavior=classify_gap_behavior(gap_pct, intraday_pct),
                drift_5d_pct=drift_5d,
                drift_20d_pct=drift_20d,
            )
        )

        if len(events) >= max_quarters:
            break

    return events


def compute_earnings_summary(events: Sequence[EarningsEvent]) -> EarningsSummary:
    """Aggregate event-level metrics into summary statistics."""
    if not events:
        return EarningsSummary()

    abs_moves = [e.abs_move_pct for e in events]
    avg_abs_move = round(float(np.mean(abs_moves)), 2)
    median_abs_move = round(float(np.median(abs_moves)), 2)

    eps_events = [e for e in events if e.eps_actual is not None and e.eps_estimate is not None]
    beat_rate_pct: float | None = None
    if eps_events:
        beats = sum(1 for e in eps_events if e.eps_actual > e.eps_estimate)  # type: ignore[operator]
        beat_rate_pct = round(beats / len(eps_events) * 100.0, 1)

    gap_ups = [e for e in events if e.gap_behavior.startswith("Gap-Up")]
    gap_up_fade_rate: float | None = None
    if gap_ups:
        fades = sum(1 for e in gap_ups if e.gap_behavior == "Gap-Up & Fade")
        gap_up_fade_rate = round(fades / len(gap_ups) * 100.0, 1)

    gap_downs = [e for e in events if e.gap_behavior.startswith("Gap-Down")]
    gap_down_bounce_rate: float | None = None
    if gap_downs:
        bounces = sum(1 for e in gap_downs if e.gap_behavior == "Gap-Down & Bounce")
        gap_down_bounce_rate = round(bounces / len(gap_downs) * 100.0, 1)

    drifts_5d = [e.drift_5d_pct for e in events if e.drift_5d_pct is not None]
    drifts_20d = [e.drift_20d_pct for e in events if e.drift_20d_pct is not None]

    return EarningsSummary(
        avg_realized_move_pct=avg_abs_move,
        median_realized_move_pct=median_abs_move,
        eps_beat_rate_pct=beat_rate_pct,
        gap_up_count=len(gap_ups),
        gap_up_fade_rate_pct=gap_up_fade_rate,
        gap_down_count=len(gap_downs),
        gap_down_bounce_rate_pct=gap_down_bounce_rate,
        avg_drift_5d_pct=round(float(np.mean(drifts_5d)), 2) if drifts_5d else None,
        avg_drift_20d_pct=round(float(np.mean(drifts_20d)), 2) if drifts_20d else None,
    )


def decompose_pure_earnings_move(
    *,
    is_earnings_expiry: bool,
    post_dte_days: int,
    total_expiry_implied_move_pct: float,
    pre_earnings_atm_iv: float | None,
    post_earnings_atm_iv: float | None,
) -> tuple[float | None, str]:
    """
    Isolate the single-event earnings implied move (%) from multi-week/multi-month
    options pricing so we compare apples-to-apples against 1-day realized earnings moves.

    Formula (forward-variance decomposition assuming baseline vol = pre-earnings ATM IV):
        V_event = (sigma_post^2 - sigma_pre^2) * T_post
        Pure 1-SD Event Move = sqrt(V_event) * 100%

    When DTE <= 14 and term-structure decomposition is unavailable, the near-term
    ATM straddle approximation (~0.85 * straddle%) is used directly.
    """
    if not is_earnings_expiry:
        return None, "No listed options expiration currently covers the next earnings date."

    if (
        pre_earnings_atm_iv is not None
        and post_earnings_atm_iv is not None
        and pre_earnings_atm_iv > 0
        and post_earnings_atm_iv > 0
        and post_dte_days > 0
    ):
        t_post = post_dte_days / 365.0
        if post_earnings_atm_iv > pre_earnings_atm_iv:
            event_var = (post_earnings_atm_iv**2 - pre_earnings_atm_iv**2) * t_post
            pure_move_pct = round(math.sqrt(event_var) * 100.0, 2)
            return (
                pure_move_pct,
                "Isolated via forward-variance term-structure decomposition (post- vs pre-earnings ATM IV).",
            )
        if post_dte_days > 14:
            return (
                None,
                "Flat/inverted IV term structure (pre-earnings IV >= post-earnings IV) with DTE > 14; pure event move cannot be cleanly isolated.",
            )

    if post_dte_days <= 14:
        return (
            round(total_expiry_implied_move_pct, 2),
            "Near-term earnings expiry (DTE <= 14); ATM straddle primarily prices the earnings event.",
        )

    return (
        None,
        f"Earnings expiry is {post_dte_days} DTE away without a clean pre-earnings IV baseline; total move includes multi-week drift.",
    )


def classify_options_valuation(
    pure_earnings_implied_move_pct: float | None,
    avg_realized_move_pct: float | None,
) -> Literal["Rich", "Fair", "Cheap", "N/A"]:
    """Compare pure earnings implied move against historical average realized move."""
    if (
        pure_earnings_implied_move_pct is None
        or avg_realized_move_pct is None
        or avg_realized_move_pct <= 0
    ):
        return "N/A"

    ratio = pure_earnings_implied_move_pct / avg_realized_move_pct
    if ratio >= 1.15:
        return "Rich"
    if ratio <= 0.85:
        return "Cheap"
    return "Fair"


def _norm_cdf(x: float) -> float:
    """Standard normal cumulative distribution function via math.erf (zero SciPy dependency)."""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_pdf(x: float) -> float:
    """Standard normal probability density function."""
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def bs_option_price(
    spot: float,
    strike: float,
    time_years: float,
    rate: float,
    sigma: float,
    option_type: Literal["call", "put"],
) -> float:
    """European Black-Scholes option price (call or put)."""
    if spot <= 0 or strike <= 0 or time_years <= 0 or sigma <= 0:
        return 0.0

    sqrt_t = math.sqrt(time_years)
    d1 = (math.log(spot / strike) + (rate + 0.5 * sigma * sigma) * time_years) / (sigma * sqrt_t)
    d2 = d1 - sigma * sqrt_t
    discount = math.exp(-rate * time_years)

    if option_type == "call":
        return spot * _norm_cdf(d1) - strike * discount * _norm_cdf(d2)
    return strike * discount * _norm_cdf(-d2) - spot * _norm_cdf(-d1)


def bs_vega(
    spot: float,
    strike: float,
    time_years: float,
    rate: float,
    sigma: float,
) -> float:
    """Black-Scholes Vega (dPrice / dSigma)."""
    if spot <= 0 or strike <= 0 or time_years <= 0 or sigma <= 0:
        return 0.0
    sqrt_t = math.sqrt(time_years)
    d1 = (math.log(spot / strike) + (rate + 0.5 * sigma * sigma) * time_years) / (sigma * sqrt_t)
    return spot * _norm_pdf(d1) * sqrt_t


def bs_greeks(
    spot: float,
    strike: float,
    time_years: float,
    rate: float,
    sigma: float,
    option_type: Literal["call", "put"],
) -> dict[str, float] | None:
    """
    European Black-Scholes price and first/second-order Greeks (pure-Python fallback).

    Matches ``RustEngine.bs_greeks`` output keys and rounding conventions.
    """
    if spot <= 0 or strike <= 0 or time_years <= 0 or sigma <= 0:
        return None

    sqrt_t = math.sqrt(time_years)
    d1 = (math.log(spot / strike) + (rate + 0.5 * sigma * sigma) * time_years) / (sigma * sqrt_t)
    d2 = d1 - sigma * sqrt_t
    discount = math.exp(-rate * time_years)
    pdf_d1 = _norm_pdf(d1)

    gamma = pdf_d1 / (spot * sigma * sqrt_t)
    vega = spot * pdf_d1 * sqrt_t

    if option_type == "call":
        nd1 = _norm_cdf(d1)
        nd2 = _norm_cdf(d2)
        price = spot * nd1 - strike * discount * nd2
        delta = nd1
        theta_annual = -(spot * pdf_d1 * sigma) / (2.0 * sqrt_t) - rate * strike * discount * nd2
    else:
        nmd1 = _norm_cdf(-d1)
        nmd2 = _norm_cdf(-d2)
        price = strike * discount * nmd2 - spot * nmd1
        delta = _norm_cdf(d1) - 1.0
        theta_annual = -(spot * pdf_d1 * sigma) / (2.0 * sqrt_t) + rate * strike * discount * nmd2

    return {
        "price": round(price, 4),
        "delta": round(delta, 4),
        "gamma": round(gamma, 6),
        "vega_per_1pct": round(vega / 100.0, 4),
        "theta_daily": round(theta_annual / 365.0, 4),
        "theta_annual": round(theta_annual, 4),
    }


def solve_implied_volatility(
    market_price: float,
    spot: float,
    strike: float,
    time_years: float,
    rate: float,
    option_type: Literal["call", "put"],
    *,
    tol: float = 1e-6,
    max_iter: int = 100,
    sigma_low: float = 0.01,
    sigma_high: float = 5.0,
) -> float | None:
    """
    Solve Black-Scholes Implied Volatility from a market option price using
    safeguarded Newton-Raphson with bisection fallback.

    Returns annualized volatility as a decimal (e.g. 0.42 = 42%), or None if
    the market price violates no-arbitrage bounds.
    """
    if market_price <= 0 or spot <= 0 or strike <= 0 or time_years <= 0:
        return None

    discount = math.exp(-rate * time_years)
    intrinsic = (
        max(0.0, spot - strike * discount)
        if option_type == "call"
        else max(0.0, strike * discount - spot)
    )
    if market_price <= intrinsic + 1e-8:
        return None

    low_price = bs_option_price(spot, strike, time_years, rate, sigma_low, option_type)
    high_price = bs_option_price(spot, strike, time_years, rate, sigma_high, option_type)
    if market_price < low_price or market_price > high_price:
        return None

    # Initial guess via Brenner-Subrahmanyam ATM approximation clamped to bracket
    guess = math.sqrt(2.0 * math.pi / time_years) * (market_price / spot)
    sigma = min(max(guess, sigma_low + 0.01), sigma_high - 0.01)

    lo, hi = sigma_low, sigma_high
    for _ in range(max_iter):
        price = bs_option_price(spot, strike, time_years, rate, sigma, option_type)
        diff = price - market_price
        if abs(diff) < tol:
            return round(sigma, 4)

        if diff > 0:
            hi = sigma
        else:
            lo = sigma

        vega = bs_vega(spot, strike, time_years, rate, sigma)
        if vega > 1e-8:
            candidate = sigma - diff / vega
            if lo < candidate < hi:
                sigma = candidate
                continue

        # Bisection fallback keeps convergence guaranteed
        sigma = 0.5 * (lo + hi)

    return round(0.5 * (lo + hi), 4)
