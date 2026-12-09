"""
Native Rust quantitative engine bridge via Python ``ctypes`` (zero external deps).

Automatically loads ``engine/target/release/catalyst_engine.{dll,so,dylib}`` if
compiled, and gracefully falls back to ``None`` (allowing pure-Python analytics
to run seamlessly in environments where Rust is not installed).
"""

from __future__ import annotations

import ctypes
import logging
import math
import os
import sys
from pathlib import Path
from typing import Literal, Sequence

import numpy as np

logger = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parents[3]


class _GreeksC(ctypes.Structure):
    _fields_ = [
        ("price", ctypes.c_double),
        ("delta", ctypes.c_double),
        ("gamma", ctypes.c_double),
        ("vega", ctypes.c_double),
        ("theta_annual", ctypes.c_double),
    ]


class _EventStudySummaryC(ctypes.Structure):
    _fields_ = [
        ("count", ctypes.c_size_t),
        ("avg_move_pct", ctypes.c_double),
        ("median_move_pct", ctypes.c_double),
        ("avg_abs_move_pct", ctypes.c_double),
        ("median_abs_move_pct", ctypes.c_double),
        ("up_rate_pct", ctypes.c_double),
        ("exceed_rate_pct", ctypes.c_double),
    ]


def _default_lib_candidates() -> list[Path]:
    env_override = os.getenv("CATALYST_RUST_LIB")
    candidates: list[Path] = []
    if env_override:
        candidates.append(Path(env_override))

    if sys.platform == "win32":
        lib_name = "catalyst_engine.dll"
    elif sys.platform == "darwin":
        lib_name = "libcatalyst_engine.dylib"
    else:
        lib_name = "libcatalyst_engine.so"

    candidates.extend(
        [
            ROOT_DIR / "engine" / "target" / "release" / lib_name,
            ROOT_DIR / "engine" / "target" / "debug" / lib_name,
        ]
    )
    return candidates


class RustEngine:
    """Thin typed wrapper around the compiled ``catalyst_engine`` C-ABI shared library."""

    def __init__(self, lib_path: Path) -> None:
        self.lib_path = lib_path
        # Ensure Windows can locate MinGW runtime DLLs if dynamically linked
        if sys.platform == "win32":
            for mingw_dir in (Path(r"C:\msys64\ucrt64\bin"), Path(r"C:\msys64\mingw64\bin")):
                if mingw_dir.exists():
                    try:
                        os.add_dll_directory(str(mingw_dir))
                    except OSError:
                        pass

        lib = ctypes.CDLL(str(lib_path))

        lib.catalyst_bs_price.argtypes = [
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_int,
        ]
        lib.catalyst_bs_price.restype = ctypes.c_double

        lib.catalyst_bs_vega.argtypes = [
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
        ]
        lib.catalyst_bs_vega.restype = ctypes.c_double

        lib.catalyst_bs_greeks.argtypes = [
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_int,
        ]
        lib.catalyst_bs_greeks.restype = _GreeksC

        lib.catalyst_solve_iv.argtypes = [
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_int,
        ]
        lib.catalyst_solve_iv.restype = ctypes.c_double

        lib.catalyst_solve_iv_batch.argtypes = [
            ctypes.POINTER(ctypes.c_double),
            ctypes.POINTER(ctypes.c_double),
            ctypes.POINTER(ctypes.c_double),
            ctypes.POINTER(ctypes.c_double),
            ctypes.POINTER(ctypes.c_double),
            ctypes.POINTER(ctypes.c_int32),
            ctypes.POINTER(ctypes.c_double),
            ctypes.c_size_t,
        ]
        lib.catalyst_solve_iv_batch.restype = ctypes.c_size_t

        lib.catalyst_decompose_pure_move.argtypes = [
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
        ]
        lib.catalyst_decompose_pure_move.restype = ctypes.c_double

        lib.catalyst_summarize_moves.argtypes = [
            ctypes.POINTER(ctypes.c_double),
            ctypes.c_size_t,
            ctypes.c_double,
        ]
        lib.catalyst_summarize_moves.restype = _EventStudySummaryC

        self._lib = lib

    def bs_option_price(
        self,
        spot: float,
        strike: float,
        time_years: float,
        rate: float,
        sigma: float,
        option_type: Literal["call", "put"],
    ) -> float:
        return float(
            self._lib.catalyst_bs_price(
                spot, strike, time_years, rate, sigma, 1 if option_type == "call" else 0
            )
        )

    def bs_vega(
        self,
        spot: float,
        strike: float,
        time_years: float,
        rate: float,
        sigma: float,
    ) -> float:
        return float(self._lib.catalyst_bs_vega(spot, strike, time_years, rate, sigma))

    def bs_greeks(
        self,
        spot: float,
        strike: float,
        time_years: float,
        rate: float,
        sigma: float,
        option_type: Literal["call", "put"],
    ) -> dict[str, float] | None:
        g = self._lib.catalyst_bs_greeks(
            spot, strike, time_years, rate, sigma, 1 if option_type == "call" else 0
        )
        if math.isnan(g.price):
            return None
        return {
            "price": round(float(g.price), 4),
            "delta": round(float(g.delta), 4),
            "gamma": round(float(g.gamma), 6),
            "vega_per_1pct": round(float(g.vega) / 100.0, 4),
            "theta_daily": round(float(g.theta_annual) / 365.0, 4),
            "theta_annual": round(float(g.theta_annual), 4),
        }

    def solve_implied_volatility(
        self,
        market_price: float,
        spot: float,
        strike: float,
        time_years: float,
        rate: float,
        option_type: Literal["call", "put"],
    ) -> float | None:
        val = float(
            self._lib.catalyst_solve_iv(
                market_price,
                spot,
                strike,
                time_years,
                rate,
                1 if option_type == "call" else 0,
            )
        )
        return None if math.isnan(val) else val

    def solve_iv_batch(
        self,
        market_prices: np.ndarray,
        spots: np.ndarray,
        strikes: np.ndarray,
        times: np.ndarray,
        rates: np.ndarray,
        is_calls: np.ndarray,
    ) -> np.ndarray:
        """Solve implied volatilities across contiguous NumPy arrays in a single native call."""
        p_arr = np.ascontiguousarray(market_prices, dtype=np.float64)
        s_arr = np.ascontiguousarray(spots, dtype=np.float64)
        k_arr = np.ascontiguousarray(strikes, dtype=np.float64)
        t_arr = np.ascontiguousarray(times, dtype=np.float64)
        r_arr = np.ascontiguousarray(rates, dtype=np.float64)
        c_arr = np.ascontiguousarray(is_calls, dtype=np.int32)
        n = len(p_arr)
        out = np.empty(n, dtype=np.float64)

        self._lib.catalyst_solve_iv_batch(
            p_arr.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
            s_arr.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
            k_arr.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
            t_arr.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
            r_arr.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
            c_arr.ctypes.data_as(ctypes.POINTER(ctypes.c_int32)),
            out.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
            n,
        )
        return out

    def summarize_moves(
        self,
        day1_moves: Sequence[float],
        implied_move_pct: float | None = None,
    ) -> dict[str, float | int | None]:
        arr = np.ascontiguousarray(list(day1_moves), dtype=np.float64)
        imp = float(implied_move_pct) if implied_move_pct is not None else float("nan")
        res = self._lib.catalyst_summarize_moves(
            arr.ctypes.data_as(ctypes.POINTER(ctypes.c_double)) if len(arr) else None,
            len(arr),
            imp,
        )

        def _clean(v: float) -> float | None:
            return None if math.isnan(v) else float(v)

        return {
            "count": int(res.count),
            "avg_move_pct": _clean(res.avg_move_pct),
            "median_move_pct": _clean(res.median_move_pct),
            "avg_abs_move_pct": _clean(res.avg_abs_move_pct),
            "median_abs_move_pct": _clean(res.median_abs_move_pct),
            "up_rate_pct": _clean(res.up_rate_pct),
            "exceed_rate_pct": _clean(res.exceed_rate_pct),
        }


_ENGINE_SINGLETON: RustEngine | None = None
_ENGINE_INITIALIZED = False


def get_rust_engine() -> RustEngine | None:
    """Lazily load and cache the compiled Rust engine if present on disk."""
    global _ENGINE_SINGLETON, _ENGINE_INITIALIZED
    if _ENGINE_INITIALIZED:
        return _ENGINE_SINGLETON

    _ENGINE_INITIALIZED = True
    for candidate in _default_lib_candidates():
        if candidate.exists():
            try:
                _ENGINE_SINGLETON = RustEngine(candidate)
                logger.info("Loaded native Rust quant engine from %s", candidate)
                return _ENGINE_SINGLETON
            except OSError as exc:
                logger.warning("Failed to load Rust library at %s: %s", candidate, exc)

    logger.info("Native Rust engine not compiled; using pure Python analytics fallback.")
    return None
