"""
Yahoo Finance market data provider with exponential backoff retries.

Wraps ``yfinance`` behind the ``MarketDataProvider`` protocol so transient
network errors, timeouts, rate limits, and crumb failures are retried cleanly
with structured logging.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
import logging
import math
import socket
import threading
import time
from typing import Any, Callable, Literal, TypeVar
from zoneinfo import ZoneInfo

import requests
import urllib3.util.connection as urllib3_cn

try:
    from curl_cffi import CurlOpt
    from curl_cffi import requests as cffi_requests
except Exception:  # pragma: no cover - optional fallback if curl_cffi unavailable
    CurlOpt = None  # type: ignore[assignment]
    cffi_requests = None  # type: ignore[assignment]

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


def _df_to_contracts(df: Any) -> tuple[OptionContract, ...]:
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


_YAHOO_V8_CHART_HOSTS: tuple[str, ...] = (
    "https://query1.finance.yahoo.com",
    "https://query2.finance.yahoo.com",
)
_YAHOO_V8_HEADERS: dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
    "Accept-Encoding": "gzip, deflate",
}
_NY_TZ = ZoneInfo("America/New_York")
_ORIG_REQUESTS_GET = requests.get

# Force IPv4 resolution in urllib3/requests to avoid 17-21s Windows IPv6 SYN timeouts
urllib3_cn.allowed_gai_family = lambda: socket.AF_INET

_V8_SESSION: requests.Session | None = None
_V8_SESSION_LOCK = threading.Lock()
_CFFI_SESSION: Any = None
_CFFI_SESSION_LOCK = threading.Lock()
_BG_SCRAPE_LOCK = threading.Lock()


def get_yahoo_v8_session() -> requests.Session:
    """Return a shared Keep-Alive requests.Session configured for IPv4 Yahoo v8 chart calls."""
    global _V8_SESSION
    if _V8_SESSION is None:
        with _V8_SESSION_LOCK:
            if _V8_SESSION is None:
                sess = requests.Session()
                sess.headers.update(_YAHOO_V8_HEADERS)
                _V8_SESSION = sess
    return _V8_SESSION


def get_yfinance_ipv4_session() -> Any:
    """Return a shared IPv4-enforced Keep-Alive curl_cffi session for yfinance fallback/scrape calls."""
    global _CFFI_SESSION
    if cffi_requests is None or CurlOpt is None:
        return None
    if _CFFI_SESSION is None:
        with _CFFI_SESSION_LOCK:
            if _CFFI_SESSION is None:
                _CFFI_SESSION = cffi_requests.Session(
                    impersonate="chrome",
                    curl_options={CurlOpt.IPRESOLVE: 1},
                )
    return _CFFI_SESSION


def fetch_yahoo_v8_daily_bars(
    ticker: str,
    start_date: str,
    *,
    timeout: float = 8.0,
) -> list[DailyBar]:
    """
    Fetch daily split/dividend-adjusted OHLC bars directly from Yahoo's public
    v8 chart endpoint (no cookie/crumb handshake required — immune to yfinance's
    transient crumb timeouts and false 'possibly delisted' empty frames).
    """
    start_dt = datetime.fromisoformat(start_date).replace(tzinfo=timezone.utc)
    period1 = int(start_dt.timestamp())
    period2 = int(time.time()) + 86400

    last_exc: Exception | None = None
    sess = get_yahoo_v8_session()
    use_session_get = requests.get is _ORIG_REQUESTS_GET
    for host in _YAHOO_V8_CHART_HOSTS:
        url = f"{host}/v8/finance/chart/{ticker}"
        try:
            getter = sess.get if use_session_get else requests.get
            resp = getter(
                url,
                params={
                    "period1": period1,
                    "period2": period2,
                    "interval": "1d",
                    "events": "div,splits",
                },
                headers=_YAHOO_V8_HEADERS,
                timeout=timeout,
            )
            if resp.status_code == 404:
                return []
            if resp.status_code == 429 or resp.status_code >= 500:
                last_exc = requests.HTTPError(f"HTTP {resp.status_code} from {host}")
                continue
            resp.raise_for_status()
            payload = resp.json()
        except (requests.RequestException, ValueError) as exc:
            last_exc = exc
            continue

        chart = payload.get("chart") or {}
        if chart.get("error"):
            err_code = str(chart["error"].get("code") or "")
            if "not found" in err_code.lower():
                return []
            last_exc = RuntimeError(str(chart["error"]))
            continue

        results = chart.get("result") or []
        if not results:
            return []

        r0 = results[0]
        timestamps = r0.get("timestamp") or []
        indicators = r0.get("indicators") or {}
        quote_list = indicators.get("quote") or []
        if not timestamps or not quote_list:
            return []

        quote = quote_list[0]
        opens = quote.get("open") or []
        highs = quote.get("high") or []
        lows = quote.get("low") or []
        closes = quote.get("close") or []
        adj_list = indicators.get("adjclose") or []
        adjcloses = adj_list[0].get("adjclose") if adj_list and isinstance(adj_list[0], dict) else None

        by_date: dict[date, DailyBar] = {}
        for i, ts in enumerate(timestamps):
            if i >= len(opens) or i >= len(closes):
                break
            raw_open = _safe_float(opens[i])
            raw_close = _safe_float(closes[i])
            if raw_open is None or raw_close is None or raw_open <= 0 or raw_close <= 0:
                continue

            raw_high = _safe_float(highs[i]) if i < len(highs) else None
            raw_low = _safe_float(lows[i]) if i < len(lows) else None

            adj_open = raw_open
            adj_close = raw_close
            adj_high = raw_high if (raw_high is not None and raw_high > 0) else None
            adj_low = raw_low if (raw_low is not None and raw_low > 0) else None
            if adjcloses is not None and i < len(adjcloses):
                raw_adj = _safe_float(adjcloses[i])
                if raw_adj is not None and raw_adj > 0:
                    factor = raw_adj / raw_close
                    adj_open = raw_open * factor
                    adj_close = raw_adj
                    if adj_high is not None:
                        adj_high = adj_high * factor
                    if adj_low is not None:
                        adj_low = adj_low * factor

            bar_date = datetime.fromtimestamp(int(ts), tz=_NY_TZ).date()
            by_date[bar_date] = DailyBar(
                trading_date=bar_date,
                open=float(adj_open),
                close=float(adj_close),
                high=float(adj_high) if adj_high is not None else None,
                low=float(adj_low) if adj_low is not None else None,
            )

        return [by_date[d] for d in sorted(by_date)]

    if last_exc is not None:
        raise ProviderError(f"Yahoo v8 chart fetch failed for '{ticker}': {last_exc}") from last_exc
    return []


class YFinanceProvider:
    """``MarketDataProvider`` backed by Yahoo Finance (direct v8 chart + ``yfinance``)."""

    def __init__(
        self,
        max_attempts: int = 3,
        base_delay: float = 0.5,
        backoff_factor: float = 2.0,
        sleep_fn: Callable[[float], None] = time.sleep,
        ticker_factory: Callable[[str], Any] | None = None,
        cache: Any = None,
    ) -> None:
        self.max_attempts = max(1, max_attempts)
        self.base_delay = max(0.0, base_delay)
        self.backoff_factor = max(1.0, backoff_factor)
        self._sleep = sleep_fn
        self._cache = cache
        self._custom_factory = ticker_factory is not None
        self.supports_background_eps_enrichment = not self._custom_factory
        self.supports_fast_upcoming_lookup = not self._custom_factory
        if ticker_factory is not None:
            self._ticker_factory: Callable[[str], Any] = ticker_factory
        else:
            def _default_ticker(sym: str) -> Any:
                import yfinance as yf

                sess = get_yfinance_ipv4_session()
                return yf.Ticker(sym, session=sess) if sess is not None else yf.Ticker(sym)

            self._ticker_factory = _default_ticker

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
        # Primary path: crumb-free Yahoo v8 chart endpoint.
        # If it succeeds with [] (HTTP 404 / Not Found), return immediately without
        # triggering yfinance fallback (prevents 30-50s crumb lockups on bad tickers).
        if not self._custom_factory:
            try:
                return fetch_yahoo_v8_daily_bars(ticker, start_date=start_date)
            except ProviderError as exc:
                logger.warning("Direct Yahoo v8 chart failed for %s (%s); falling back to yfinance", ticker, exc)

        def _fetch() -> Any:
            yf_ticker = self._ticker_factory(ticker)
            return yf_ticker.history(start=start_date, auto_adjust=True)

        hist = self._call_with_retry("get_daily_bars", ticker, _fetch)
        if hist is None or hist.empty:
            return []

        import pandas as pd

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

    def get_scraped_earnings_dates(
        self,
        ticker: str,
        limit: int = 24,
        *,
        background: bool = False,
    ) -> list[RawEarningsRelease]:
        """Fetch historical earnings releases via yfinance's full HTML calendar table scrape."""

        def _fetch_df() -> Any:
            yf_ticker = self._ticker_factory(ticker)
            return yf_ticker.get_earnings_dates(limit=limit)

        if background and not self._custom_factory:
            with _BG_SCRAPE_LOCK:
                ed_df = self._call_with_retry("get_earnings_dates", ticker, _fetch_df)
        else:
            ed_df = self._call_with_retry("get_earnings_dates", ticker, _fetch_df)

        if ed_df is None or ed_df.empty:
            return []

        import pandas as pd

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

    def get_upcoming_release(self, ticker: str) -> RawEarningsRelease | None:
        """Fetch only the next scheduled earnings release via quoteSummary JSON with Nasdaq fallback."""
        if self._custom_factory:
            return None
        from app.services.providers.nasdaq_direct import fetch_nasdaq_upcoming_release
        from app.services.providers.yahoo_direct import fetch_yahoo_quote_summary_earnings

        try:
            upcoming, _ = fetch_yahoo_quote_summary_earnings(ticker)
            if upcoming is not None:
                return upcoming
        except ProviderError as exc:
            logger.debug("Yahoo quoteSummary upcoming failed for %s (%s); trying Nasdaq fallback", ticker, exc)

        return fetch_nasdaq_upcoming_release(ticker)

    def get_earnings_dates(self, ticker: str, limit: int = 24) -> list[RawEarningsRelease]:
        if not self._custom_factory:
            from app.services.providers.sec_earnings_fast import fetch_fast_earnings_releases

            fast_releases = fetch_fast_earnings_releases(ticker, limit=limit, cache=self._cache)
            if fast_releases:
                return fast_releases

        return self.get_scraped_earnings_dates(ticker, limit=limit, background=False)

    def get_options_expirations(self, ticker: str) -> list[str]:
        if not self._custom_factory:
            from app.services.providers.nasdaq_direct import fetch_nasdaq_options_expirations
            from app.services.providers.yahoo_direct import fetch_yahoo_v7_options_expirations

            try:
                exps = fetch_yahoo_v7_options_expirations(ticker)
                if exps:
                    return exps
            except ProviderError as exc:
                logger.info(
                    "Yahoo options expirations unavailable for %s (%s); falling back to Nasdaq API",
                    ticker,
                    exc,
                )

            return fetch_nasdaq_options_expirations(ticker)

        def _fetch() -> list[str]:
            yf_ticker = self._ticker_factory(ticker)
            return list(yf_ticker.options or [])

        return self._call_with_retry("get_options_expirations", ticker, _fetch)

    def get_option_chain(self, ticker: str, expiry: str) -> OptionChainData | None:
        if not self._custom_factory:
            from app.services.providers.nasdaq_direct import fetch_nasdaq_option_chain
            from app.services.providers.yahoo_direct import fetch_yahoo_v7_option_chain

            try:
                chain = fetch_yahoo_v7_option_chain(ticker, expiry)
                if chain is not None:
                    return chain
            except ProviderError as exc:
                logger.info(
                    "Yahoo option chain unavailable for %s %s (%s); falling back to Nasdaq API",
                    ticker,
                    expiry,
                    exc,
                )

            return fetch_nasdaq_option_chain(ticker, expiry)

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
