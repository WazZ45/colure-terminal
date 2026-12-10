"""Deterministic unit tests for pure financial analytics & options decomposition."""

from __future__ import annotations

import math
from datetime import date, timedelta

import pytest

from app.services.analytics import (
    DailyBar,
    RawEarningsRelease,
    bs_greeks,
    bs_option_price,
    classify_gap_behavior,
    classify_options_valuation,
    compute_earnings_events,
    compute_earnings_summary,
    decompose_pure_earnings_move,
    solve_implied_volatility,
)
from app.services.rust_bridge import get_rust_engine


def _generate_trading_bars(start: date, count: int, base_price: float = 100.0) -> list[DailyBar]:
    """Generate consecutive weekday bars with flat base prices."""
    bars: list[DailyBar] = []
    cur = start
    while len(bars) < count:
        if cur.weekday() < 5:
            bars.append(DailyBar(trading_date=cur, open=base_price, close=base_price))
        cur += timedelta(days=1)
    return bars


def test_bmo_and_amc_reaction_day_mapping_and_metrics() -> None:
    bars = _generate_trading_bars(date(2025, 1, 2), count=35, base_price=100.0)
    # Bar index 5 is release day for AMC -> reaction day should be index 6
    amc_release_date = bars[5].trading_date
    bars[6] = DailyBar(trading_date=bars[6].trading_date, open=106.0, close=102.0)  # +6% gap, fade to +2%
    bars[11] = DailyBar(trading_date=bars[11].trading_date, open=104.0, close=107.1)  # +5% drift over 5 trading days
    bars[26] = DailyBar(trading_date=bars[26].trading_date, open=110.0, close=112.2)  # +10% drift over 20 trading days

    # Bar index 2 is release day for BMO -> reaction day should be index 2 itself (prev close = index 1)
    bmo_release_date = bars[2].trading_date
    bars[2] = DailyBar(trading_date=bars[2].trading_date, open=95.0, close=98.0)  # -5% gap, bounce to -2%

    releases = [
        RawEarningsRelease(amc_release_date, "AMC", 1.00, 1.10, 10.0),
        RawEarningsRelease(bmo_release_date, "BMO", 0.90, 0.85, -5.56),
    ]

    events = compute_earnings_events(bars, releases, max_quarters=12)
    assert len(events) == 2

    amc_ev, bmo_ev = events[0], events[1]
    assert amc_ev.reaction_date == bars[6].trading_date.isoformat()
    assert amc_ev.gap_pct == 6.0
    assert amc_ev.day1_move_pct == 2.0
    assert amc_ev.abs_move_pct == 2.0
    assert amc_ev.gap_behavior == "Gap-Up & Fade"
    assert amc_ev.drift_5d_pct == 5.0
    assert amc_ev.drift_20d_pct == 10.0

    assert bmo_ev.reaction_date == bmo_release_date.isoformat()
    assert bmo_ev.gap_pct == -5.0
    assert bmo_ev.day1_move_pct == -2.0
    assert bmo_ev.gap_behavior == "Gap-Down & Bounce"

    summary = compute_earnings_summary(events)
    assert summary.avg_realized_move_pct == 2.0
    assert summary.eps_beat_rate_pct == 50.0
    assert summary.gap_up_fade_rate_pct == 100.0
    assert summary.gap_down_bounce_rate_pct == 100.0


@pytest.mark.parametrize(
    ("gap", "intra", "expected"),
    [
        (2.0, 1.5, "Gap-Up & Go"),
        (2.0, -0.5, "Gap-Up & Fade"),
        (-3.0, -1.0, "Gap-Down & Go"),
        (-3.0, 0.8, "Gap-Down & Bounce"),
        (0.2, 1.0, "Flat Open"),
    ],
)
def test_classify_gap_behavior(gap: float, intra: float, expected: str) -> None:
    assert classify_gap_behavior(gap, intra) == expected


def test_term_structure_forward_variance_decomposition() -> None:
    # Example: post_iv = 0.50 (50%), pre_iv = 0.40 (40%), DTE = 36.5 days (T = 0.1 yr)
    # Event variance = (0.25 - 0.16) * 0.1 = 0.009 -> sqrt = 0.094868 -> 9.49%
    pure_move, note = decompose_pure_earnings_move(
        is_earnings_expiry=True,
        post_dte_days=36,
        total_expiry_implied_move_pct=15.0,
        pre_earnings_atm_iv=0.40,
        post_earnings_atm_iv=0.50,
    )
    expected = round(math.sqrt((0.50**2 - 0.40**2) * (36 / 365.0)) * 100.0, 2)
    assert pure_move == expected
    assert "term-structure" in note.lower()


def test_inverted_term_structure_returns_none_for_far_expiry() -> None:
    pure_move, note = decompose_pure_earnings_move(
        is_earnings_expiry=True,
        post_dte_days=60,
        total_expiry_implied_move_pct=18.0,
        pre_earnings_atm_iv=0.55,
        post_earnings_atm_iv=0.48,
    )
    assert pure_move is None
    assert "inverted" in note.lower()
    assert classify_options_valuation(pure_move, 5.5) == "N/A"


def test_near_term_expiry_uses_straddle_fallback() -> None:
    pure_move, note = decompose_pure_earnings_move(
        is_earnings_expiry=True,
        post_dte_days=5,
        total_expiry_implied_move_pct=7.4,
        pre_earnings_atm_iv=None,
        post_earnings_atm_iv=0.80,
    )
    assert pure_move == 7.4
    assert "dte <= 14" in note.lower()
    assert classify_options_valuation(pure_move, 5.0) == "Rich"
    assert classify_options_valuation(3.5, 5.0) == "Cheap"
    assert classify_options_valuation(5.2, 5.0) == "Fair"


def test_black_scholes_put_call_parity() -> None:
    spot, strike, t_yr, rate, sigma = 130.87, 130.0, 102 / 365.0, 0.04, 0.55
    call_px = bs_option_price(spot, strike, t_yr, rate, sigma, "call")
    put_px = bs_option_price(spot, strike, t_yr, rate, sigma, "put")
    rhs = spot - strike * math.exp(-rate * t_yr)
    assert math.isclose(call_px - put_px, rhs, rel_tol=1e-9, abs_tol=1e-9)


@pytest.mark.parametrize(
    ("opt_type", "true_sigma"),
    [
        ("call", 0.22),
        ("put", 0.22),
        ("call", 0.58),
        ("put", 0.58),
        ("call", 1.35),
        ("put", 1.35),
    ],
)
def test_solve_implied_volatility_round_trip(opt_type: str, true_sigma: float) -> None:
    spot, strike, t_yr, rate = 150.0, 150.0, 45 / 365.0, 0.04
    price = bs_option_price(spot, strike, t_yr, rate, true_sigma, opt_type)  # type: ignore[arg-type]
    solved = solve_implied_volatility(price, spot, strike, t_yr, rate, opt_type)  # type: ignore[arg-type]
    assert solved is not None
    assert math.isclose(solved, true_sigma, abs_tol=1e-3)


def test_solve_implied_volatility_rejects_arbitrage_violation() -> None:
    # Call trading below intrinsic value (spot=120, strike=100 -> intrinsic ~20)
    assert solve_implied_volatility(5.0, 120.0, 100.0, 0.25, 0.04, "call") is None


def test_bs_greeks_put_call_identities_and_invalid_inputs() -> None:
    spot, strike, t_yr, rate, sigma = 312.04, 312.5, 3 / 365.0, 0.04, 1.4631
    call_g = bs_greeks(spot, strike, t_yr, rate, sigma, "call")
    put_g = bs_greeks(spot, strike, t_yr, rate, sigma, "put")

    assert call_g is not None and put_g is not None
    expected_keys = {"price", "delta", "gamma", "vega_per_1pct", "theta_daily", "theta_annual"}
    assert set(call_g.keys()) == expected_keys
    assert set(put_g.keys()) == expected_keys

    # Put-Call Delta identity: Delta_call - Delta_put == 1.0
    assert math.isclose(call_g["delta"] - put_g["delta"], 1.0, abs_tol=1e-3)
    # Put-Call price parity
    rhs = spot - strike * math.exp(-rate * t_yr)
    assert math.isclose(call_g["price"] - put_g["price"], rhs, abs_tol=1e-3)
    # Identical Gamma and Vega for Call and Put at identical strike/expiry
    assert math.isclose(call_g["gamma"], put_g["gamma"], abs_tol=1e-6)
    assert math.isclose(call_g["vega_per_1pct"], put_g["vega_per_1pct"], abs_tol=1e-4)
    # ATM Call delta ~0.50 and strongly negative daily theta burn before earnings
    assert 0.45 < call_g["delta"] < 0.60
    assert call_g["theta_daily"] < 0
    assert put_g["theta_daily"] < 0
    assert math.isclose(call_g["theta_daily"], call_g["theta_annual"] / 365.0, abs_tol=1e-3)

    # Guard rails for invalid inputs
    assert bs_greeks(0.0, 100.0, 0.1, 0.04, 0.3, "call") is None
    assert bs_greeks(100.0, 0.0, 0.1, 0.04, 0.3, "put") is None
    assert bs_greeks(100.0, 100.0, 0.0, 0.04, 0.3, "call") is None
    assert bs_greeks(100.0, 100.0, 0.1, 0.04, -0.1, "put") is None


@pytest.mark.parametrize(
    ("spot", "strike", "days", "sigma", "opt_type"),
    [
        (312.04, 312.5, 3, 1.4631, "call"),
        (312.04, 312.5, 3, 1.4631, "put"),
        (130.99, 130.0, 101, 0.6037, "call"),
        (130.99, 130.0, 101, 0.6037, "put"),
        (219.65, 220.0, 45, 0.28, "call"),
        (219.65, 220.0, 45, 0.28, "put"),
    ],
)
def test_bs_greeks_matches_rust_engine_parity(
    spot: float,
    strike: float,
    days: int,
    sigma: float,
    opt_type: str,
) -> None:
    rust_engine = get_rust_engine()
    if rust_engine is None:
        pytest.skip("Rust engine not built; skipping cross-language Greeks parity check")

    t_yr = days / 365.0
    rate = 0.04
    py_g = bs_greeks(spot, strike, t_yr, rate, sigma, opt_type)  # type: ignore[arg-type]
    rs_g = rust_engine.bs_greeks(spot, strike, t_yr, rate, sigma, opt_type)  # type: ignore[arg-type]

    assert py_g is not None and rs_g is not None
    assert set(py_g.keys()) == set(rs_g.keys())
    for key in py_g:
        assert math.isclose(py_g[key], rs_g[key], abs_tol=1e-4), (
            f"Mismatch on {key}: python={py_g[key]} vs rust={rs_g[key]}"
        )


