"""
Yahoo Finance market data provider with exponential backoff retries.

Wraps ``yfinance`` behind the ``MarketDataProvider`` protocol so transient
network errors, timeouts, rate limits, and crumb failures are retried cleanly
with structured logging.
"""

from __future__ import annotations

import json
import logging
import math
import time
from typing import Any, Callable, Literal, TypeVar

import pandas as pd
import requests
import yfinance as yf

from app.services.analytics import DailyBar, RawEarningsRelease
from app.services.providers.base import (
    OptionChainData,
    OptionContract,
    ProviderError,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")

_TRANSIENT_MESSAGE_MARKERS: tuple[str, ...] = (
    "crumb",
    "429",
    "too many requests",
    "rate limit",
    "ratelimit",
    "timed out",
    "timeout",
    "temporarily unavailable",
    "connection",
    "reset by peer",
    "remote disconnected",
    "bad gateway",
    "service unavailable",
    "gateway timeout",
    "502",
    "503",
    "504",
    "ssl",
    "expecting value",
    "unauthorized",
)


def _safe_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
        return None if (math.isnan(f) or math.isinf(f)) else round(f, 4)
    except (TypeError, ValueError):
        return None


def _is_transient_error(exc: Exception) -> bool:
    """Return True when ``exc`` looks like a retryable upstream/network failure."""
    if isinstance(
        exc,
        (
            ConnectionError,
            TimeoutError,
            requests.exceptions.RequestException,
            json.JSONDecodeError,
        ),
    ):
        return True

    exc_type_name = type(exc).__name__.lower()
    if any(token in exc_type_name for token in ("ratelimit", "timeout", "connection")):
        return True

    message = str(exc).lower()
    return any(marker in message for marker in _TRANSIENT_MESSAGE_MARKERS)


def _df_to_contracts(df: pd.DataFrame) -> tuple[OptionContract, ...]:
    contracts: list[OptionContract] = []
    for _, row in df.iterrows():
        strike = _safe_float(row.get("strike"))
        if strike is None:
            continue
        contracts.append(
            OptionContract(
                strike=float(strike),
                bid=_safe_float(row.get("bid")),
                ask=_safe_float(row.get("ask")),
                last_price=_safe_float(row.get("lastPrice")),
                implied_volatility=_safe_float(row.get("impliedVolatility")),
            )
        )
    return tuple(contracts)


class YFinanceProvider:
    """``MarketDataProvider`` backed by Yahoo Finance (``yfinance``)."""

    def __init__(
        self,
        max_attempts: int = 3,
        base_delay: float = 0.5,
        backoff_factor: float = 2.0,
        sleep_fn: Callable[[float], None] = time.sleep,
        ticker_factory: Callable[[str], Any] | None = None,
    ) -> None:
        self.max_attempts = max(1, max_attempts)
        self.base_delay = max(0.0, base_delay)
        self.backoff_factor = max(1.0, backoff_factor)
        self._sleep = sleep_fn
        self._ticker_factory: Callable[[str], Any] = ticker_factory or yf.Ticker

    def _call_with_retry(self, operation: str, ticker: str, fn: Callable[[], T]) -> T:
        last_exc: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                return fn()
            except Exception as exc:
                last_exc = exc
                if not _is_transient_error(exc):
                    logger.warning(
                        "yfinance %s failed with non-transient error for %s: %s",
                        operation,
                        ticker,
                        exc,
                    )
                    raise ProviderError(
                        f"yfinance {operation} failed for '{ticker}': {exc}"
                    ) from exc

                if attempt >= self.max_attempts:
                    logger.error(
                        "yfinance %s exhausted %d attempts for %s: %s",
                        operation,
                        self.max_attempts,
                        ticker,
                        exc,
                    )
                    break

                delay = self.base_delay * (self.backoff_factor ** (attempt - 1))
                logger.warning(
                    "yfinance %s transient error for %s (attempt %d/%d): %s; retrying in %.2fs",
                    operation,
                    ticker,
                    attempt,
                    self.max_attempts,
                    exc,
                    delay,
                )
                if delay > 0:
                    self._sleep(delay)

        raise ProviderError(
            f"yfinance {operation} failed for '{ticker}' after {self.max_attempts} attempts: {last_exc}"
        ) from last_exc

    def get_daily_bars(self, ticker: str, start_date: str) -> list[DailyBar]:
        def _fetch() -> pd.DataFrame | None:
            yf_ticker = self._ticker_factory(ticker)
            return yf_ticker.history(start=start_date, auto_adjust=True)

        hist = self._call_with_retry("get_daily_bars", ticker, _fetch)
        if hist is None or hist.empty:
            return []

        hist = hist.copy()
        hist.index = pd.to_datetime(hist.index).tz_localize(None).normalize()

        bars: list[DailyBar] = []
        for ts, row in hist.iterrows():
            open_px = _safe_float(row.get("Open"))
            close_px = _safe_float(row.get("Close"))
            if open_px is None or close_px is None:
                continue
            bars.append(
                DailyBar(
                    trading_date=ts.date(),
                    open=float(row["Open"]),
                    close=float(row["Close"]),
                )
            )
        return bars

    def get_earnings_dates(self, ticker: str, limit: int = 24) -> list[RawEarningsRelease]:
        def _fetch() -> pd.DataFrame | None:
            yf_ticker = self._ticker_factory(ticker)
            return yf_ticker.get_earnings_dates(limit=limit)

        ed_df = self._call_with_retry("get_earnings_dates", ticker, _fetch)
        if ed_df is None or ed_df.empty:
            return []

        releases: list[RawEarningsRelease] = []
        for ts, row in ed_df.iterrows():
            ts_pd = pd.Timestamp(ts)
            ts_ny = ts_pd.tz_convert("America/New_York") if ts_pd.tzinfo is not None else ts_pd
            ev_date = ts_ny.date()
            session: Literal["BMO", "AMC"] = "BMO" if ts_ny.hour < 12 else "AMC"

            releases.append(
                RawEarningsRelease(
                    earnings_date=ev_date,
                    session=session,
                    eps_estimate=_safe_float(row.get("EPS Estimate")),
                    eps_actual=_safe_float(row.get("Reported EPS")),
                    eps_surprise_pct=_safe_float(row.get("Surprise(%)")),
                )
            )
        return releases

    def get_options_expirations(self, ticker: str) -> list[str]:
        def _fetch() -> list[str]:
            yf_ticker = self._ticker_factory(ticker)
            return list(yf_ticker.options or [])

        return self._call_with_retry("get_options_expirations", ticker, _fetch)

    def get_option_chain(self, ticker: str, expiry: str) -> OptionChainData | None:
        def _fetch() -> Any:
            yf_ticker = self._ticker_factory(ticker)
            return yf_ticker.option_chain(expiry)

        chain = self._call_with_retry(f"get_option_chain({expiry})", ticker, _fetch)
        if chain is None:
            return None

        calls_df = getattr(chain, "calls", None)
        puts_df = getattr(chain, "puts", None)
        if calls_df is None or puts_df is None or calls_df.empty or puts_df.empty:
            return None

        return OptionChainData(
            expiry=expiry,
            calls=_df_to_contracts(calls_df),
            puts=_df_to_contracts(puts_df),
        )
