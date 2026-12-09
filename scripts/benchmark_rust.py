"""
Benchmark: Pure Python vs Compiled Rust (`catalyst_engine.dll`) Black-Scholes IV Solver.

Usage:
    python scripts/benchmark_rust.py --count 50000
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT_DIR / "backend"))

from app.services.analytics import bs_option_price, solve_implied_volatility  # noqa: E402
from app.services.rust_bridge import get_rust_engine  # noqa: E402


def run_benchmark(count: int) -> None:
    engine = get_rust_engine()
    if engine is None:
        raise RuntimeError(
            "Rust engine library not found. Build it first with: cd engine && cargo build --release"
        )

    rng = np.random.default_rng(42)
    spots = rng.uniform(50.0, 500.0, size=count)
    moneyness = rng.uniform(0.85, 1.15, size=count)
    strikes = np.round(spots * moneyness, 2)
    times = rng.uniform(3.0 / 365.0, 180.0 / 365.0, size=count)
    rates = np.full(count, 0.04, dtype=np.float64)
    true_sigmas = rng.uniform(0.15, 1.40, size=count)
    is_calls = rng.integers(0, 2, size=count, dtype=np.int32)

    # Generate synthetic market prices from known sigmas
    prices = np.array(
        [
            bs_option_price(
                float(spots[i]),
                float(strikes[i]),
                float(times[i]),
                float(rates[i]),
                float(true_sigmas[i]),
                "call" if is_calls[i] else "put",
            )
            for i in range(count)
        ],
        dtype=np.float64,
    )

    # 1. Pure Python timing
    t0 = time.perf_counter()
    py_ivs = np.array(
        [
            solve_implied_volatility(
                float(prices[i]),
                float(spots[i]),
                float(strikes[i]),
                float(times[i]),
                float(rates[i]),
                "call" if is_calls[i] else "put",
            )
            or np.nan
            for i in range(count)
        ],
        dtype=np.float64,
    )
    py_ms = (time.perf_counter() - t0) * 1000.0

    # 2. Rust batch C-FFI timing (warm-up + measured run)
    _ = engine.solve_iv_batch(prices[:100], spots[:100], strikes[:100], times[:100], rates[:100], is_calls[:100])
    t1 = time.perf_counter()
    rs_ivs = engine.solve_iv_batch(prices, spots, strikes, times, rates, is_calls)
    rs_ms = (time.perf_counter() - t1) * 1000.0

    valid = ~np.isnan(py_ivs) & ~np.isnan(rs_ivs)
    max_diff = float(np.max(np.abs(py_ivs[valid] - rs_ivs[valid]))) if np.any(valid) else 0.0
    speedup = py_ms / rs_ms if rs_ms > 0 else float("inf")

    print("=" * 72)
    print(f" CATALYST ENGINE BENCHMARK — {count:,} Option Contracts (IV Newton-Raphson)")
    print("=" * 72)
    print(f" Library         : {engine.lib_path}")
    print(f" Pure Python     : {py_ms:8.2f} ms  ({count / (py_ms / 1000.0):,.0f} solves/sec)")
    print(f" Rust (cdylib)   : {rs_ms:8.2f} ms  ({count / (rs_ms / 1000.0):,.0f} solves/sec)")
    print(f" Speedup         : {speedup:8.1f}x faster")
    print(f" Max |Py - Rust| : {max_diff:.2e}  (valid solved: {int(np.sum(valid)):,}/{count:,})")
    print("=" * 72)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=50_000, help="Number of option contracts to solve")
    args = parser.parse_args()
    run_benchmark(args.count)
