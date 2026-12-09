"""Cross-language parity tests: Python analytics vs compiled Rust `catalyst_engine`."""

from __future__ import annotations

import math

import numpy as np
import pytest

from app.services.analytics import bs_option_price, bs_vega, solve_implied_volatility
from app.services.rust_bridge import get_rust_engine


def _require_rust():
    engine = get_rust_engine()
    if engine is None:
        pytest.skip("Rust engine not built (run `cd engine && cargo build --release`)")
    return engine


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
def test_rust_python_bs_price_vega_and_iv_parity(
    spot: float,
    strike: float,
    days: int,
    sigma: float,
    opt_type: str,
) -> None:
    engine = _require_rust()
    t = days / 365.0
    rate = 0.04

    py_px = bs_option_price(spot, strike, t, rate, sigma, opt_type)  # type: ignore[arg-type]
    rs_px = engine.bs_option_price(spot, strike, t, rate, sigma, opt_type)  # type: ignore[arg-type]
    assert math.isclose(py_px, rs_px, rel_tol=1e-10, abs_tol=1e-10)

    py_vega = bs_vega(spot, strike, t, rate, sigma)
    rs_vega = engine.bs_vega(spot, strike, t, rate, sigma)
    assert math.isclose(py_vega, rs_vega, rel_tol=1e-10, abs_tol=1e-10)

    py_iv = solve_implied_volatility(py_px, spot, strike, t, rate, opt_type)  # type: ignore[arg-type]
    rs_iv = engine.solve_implied_volatility(rs_px, spot, strike, t, rate, opt_type)  # type: ignore[arg-type]
    assert py_iv is not None and rs_iv is not None
    assert math.isclose(py_iv, rs_iv, abs_tol=1e-4)


def test_rust_batch_iv_and_event_summary() -> None:
    engine = _require_rust()
    spots = np.array([100.0, 200.0, 312.04], dtype=np.float64)
    strikes = np.array([100.0, 205.0, 312.5], dtype=np.float64)
    times = np.array([30 / 365.0, 60 / 365.0, 3 / 365.0], dtype=np.float64)
    rates = np.array([0.04, 0.04, 0.04], dtype=np.float64)
    sigmas = np.array([0.30, 0.55, 1.46], dtype=np.float64)
    is_calls = np.array([1, 0, 1], dtype=np.int32)

    prices = np.array(
        [
            bs_option_price(
                float(spots[i]),
                float(strikes[i]),
                float(times[i]),
                float(rates[i]),
                float(sigmas[i]),
                "call" if is_calls[i] else "put",
            )
            for i in range(3)
        ],
        dtype=np.float64,
    )

    out = engine.solve_iv_batch(prices, spots, strikes, times, rates, is_calls)
    for i in range(3):
        assert math.isclose(float(out[i]), float(sigmas[i]), abs_tol=1e-3)

    summary = engine.summarize_moves(
        [-2.74, -12.59, 4.8, -11.43, 9.41, -5.0, 8.64, 24.43, -10.35, 12.27, -6.99, 2.39],
        implied_move_pct=8.99,
    )
    assert summary["count"] == 12
    assert summary["up_rate_pct"] == 50.0
    assert summary["exceed_rate_pct"] == 50.0


def test_rust_greeks_via_ffi() -> None:
    engine = _require_rust()
    call_g = engine.bs_greeks(312.04, 312.5, 3 / 365.0, 0.04, 1.4631, "call")
    put_g = engine.bs_greeks(312.04, 312.5, 3 / 365.0, 0.04, 1.4631, "put")
    assert call_g is not None and put_g is not None
    assert math.isclose(call_g["delta"] - put_g["delta"], 1.0, abs_tol=1e-3)
    assert math.isclose(call_g["gamma"], put_g["gamma"], abs_tol=1e-5)
    assert math.isclose(call_g["vega_per_1pct"], put_g["vega_per_1pct"], abs_tol=1e-3)
    assert call_g["theta_daily"] < 0
    assert engine.bs_greeks(0.0, 100.0, 0.1, 0.04, 0.3, "call") is None
