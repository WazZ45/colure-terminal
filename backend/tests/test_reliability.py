"""
Deterministic reliability tests (zero live network):
- YFinanceProvider retry / exponential backoff and DataFrame parsing
- Custom MarketDataProvider injection into EarningsService
- SQLiteCache.get_with_meta & stale-cache fallback on upstream failure
- Polite rate-limited batch_etl execution with mock service
"""

from __future__ import annotations

import importlib.util
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest

from app.db.cache import SQLiteCache
from app.models.earnings import (
    EarningsEvent,
    EarningsReportResponse,
    EarningsSummary,
    UpcomingEarningsItem,
    UpcomingEarningsResponse,
)
from app.services.analytics import DailyBar, RawEarningsRelease, bs_option_price
from app.services.earnings_service import EarningsService, TickerNotFoundError
from app.services.providers import (
    MarketDataProvider,
    OptionChainData,
    OptionContract,
    ProviderError,
    YFinanceProvider,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_batch_etl_module() -> Any:
    script_path = REPO_ROOT / "scripts" / "batch_etl.py"
    spec = importlib.util.spec_from_file_location("catalyst_batch_etl", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _expire_cache_entry(cache: SQLiteCache, key: str) -> None:
    """Deterministically mark a SQLiteCache row as expired without sleeping."""
    with sqlite3.connect(str(cache.db_path)) as conn:
        conn.execute(
            "UPDATE api_cache SET expires_at = 1.0 WHERE cache_key = ?",
            (key,),
        )
        conn.commit()


def _make_sample_bars(end_date: date, count: int = 80, base_price: float = 100.0) -> list[DailyBar]:
    """Generate consecutive weekday bars ending on or before ``end_date``."""
    dates: list[date] = []
    cur = end_date
    while len(dates) < count:
        if cur.weekday() < 5:
            dates.append(cur)
        cur -= timedelta(days=1)
    dates.reverse()
    return [DailyBar(trading_date=d, open=base_price, close=base_price) for d in dates]


# ---------------------------------------------------------------------------
# 1. YFinanceProvider retry, backoff & parsing tests
# ---------------------------------------------------------------------------


def test_yfinance_provider_retries_transient_errors_with_exponential_backoff() -> None:
    sleeps: list[float] = []
    attempts = {"count": 0}

    class FlakyTicker:
        def history(self, start: str, auto_adjust: bool = True) -> pd.DataFrame:
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise ConnectionError("Connection reset by peer")
            if attempts["count"] == 2:
                raise RuntimeError("HTTP 429 Too Many Requests / Invalid Crumb")
            return pd.DataFrame(
                {"Open": [100.0, 102.0], "Close": [101.5, 103.5]},
                index=pd.to_datetime(["2026-11-02", "2026-11-03"]),
            )

    provider = YFinanceProvider(
        max_attempts=3,
        base_delay=0.5,
        backoff_factor=2.0,
        sleep_fn=sleeps.append,
        ticker_factory=lambda _sym: FlakyTicker(),
    )

    bars = provider.get_daily_bars("NVDA", start_date="2026-01-01")
    assert attempts["count"] == 3
    assert sleeps == [0.5, 1.0]
    assert len(bars) == 2
    assert bars[0] == DailyBar(trading_date=date(2026, 11, 2), open=100.0, close=101.5)
    assert bars[1] == DailyBar(trading_date=date(2026, 11, 3), open=102.0, close=103.5)


def test_yfinance_provider_raises_provider_error_after_exhausting_retries() -> None:
    sleeps: list[float] = []
    attempts = {"count": 0}

    class AlwaysTimeoutTicker:
        def get_earnings_dates(self, limit: int = 24) -> pd.DataFrame:
            attempts["count"] += 1
            raise TimeoutError("Read timed out")

    provider = YFinanceProvider(
        max_attempts=3,
        base_delay=0.25,
        backoff_factor=2.0,
        sleep_fn=sleeps.append,
        ticker_factory=lambda _sym: AlwaysTimeoutTicker(),
    )

    with pytest.raises(ProviderError, match="after 3 attempts"):
        provider.get_earnings_dates("AAPL", limit=12)

    assert attempts["count"] == 3
    assert sleeps == [0.25, 0.5]


def test_yfinance_provider_does_not_retry_non_transient_errors() -> None:
    sleeps: list[float] = []
    attempts = {"count": 0}

    class BrokenSchemaTicker:
        @property
        def options(self) -> tuple[str, ...]:
            attempts["count"] += 1
            raise ValueError("Unsupported symbol format")

    provider = YFinanceProvider(
        max_attempts=3,
        base_delay=1.0,
        backoff_factor=2.0,
        sleep_fn=sleeps.append,
        ticker_factory=lambda _sym: BrokenSchemaTicker(),
    )

    with pytest.raises(ProviderError, match="Unsupported symbol format"):
        provider.get_options_expirations("BAD")

    assert attempts["count"] == 1
    assert sleeps == []


def test_yfinance_provider_parses_earnings_dates_and_option_chain() -> None:
    class FakeYFTicker:
        options = ("2026-12-18", "2027-01-15")

        def get_earnings_dates(self, limit: int = 24) -> pd.DataFrame:
            idx = pd.DatetimeIndex(
                [
                    pd.Timestamp("2026-11-18 16:05:00", tz="America/New_York"),
                    pd.Timestamp("2026-08-20 07:30:00", tz="America/New_York"),
                ]
            )
            return pd.DataFrame(
                {
                    "EPS Estimate": [1.20, 1.00],
                    "Reported EPS": [1.32, float("nan")],
                    "Surprise(%)": [10.0, None],
                },
                index=idx,
            )

        def option_chain(self, expiry: str) -> Any:
            calls = pd.DataFrame(
                {
                    "strike": [100.0],
                    "bid": [4.8],
                    "ask": [5.2],
                    "lastPrice": [5.0],
                    "impliedVolatility": [0.45],
                }
            )
            puts = pd.DataFrame(
                {
                    "strike": [100.0],
                    "bid": [4.4],
                    "ask": [4.8],
                    "lastPrice": [4.6],
                    "impliedVolatility": [0.46],
                }
            )
            return SimpleNamespace(calls=calls, puts=puts)

    provider = YFinanceProvider(ticker_factory=lambda _sym: FakeYFTicker())
    assert isinstance(provider, MarketDataProvider)

    releases = provider.get_earnings_dates("NVDA", limit=12)
    assert len(releases) == 2
    assert releases[0] == RawEarningsRelease(
        earnings_date=date(2026, 11, 18),
        session="AMC",
        eps_estimate=1.2,
        eps_actual=1.32,
        eps_surprise_pct=10.0,
    )
    assert releases[1].session == "BMO"
    assert releases[1].eps_actual is None

    assert provider.get_options_expirations("NVDA") == ["2026-12-18", "2027-01-15"]
    chain = provider.get_option_chain("NVDA", "2026-12-18")
    assert chain is not None
    assert chain.expiry == "2026-12-18"
    assert chain.calls[0] == OptionContract(
        strike=100.0, bid=4.8, ask=5.2, last_price=5.0, implied_volatility=0.45
    )


# ---------------------------------------------------------------------------
# 2. Custom MarketDataProvider injection tests
# ---------------------------------------------------------------------------


class InMemoryMarketProvider:
    """Clean custom MarketDataProvider implementation for deterministic tests."""

    def __init__(self, *, fail_mode: str | None = None, fail_options: bool = False) -> None:
        self.fail_mode = fail_mode
        self.fail_options = fail_options
        self.calls: list[str] = []
        self.spot_override: float = 100.0

    def get_daily_bars(self, ticker: str, start_date: str) -> list[DailyBar]:
        self.calls.append(f"bars:{ticker}")
        if self.fail_mode == "provider_error":
            raise ProviderError("Upstream 503 Service Unavailable")
        if self.fail_mode == "empty":
            return []

        today = date.today()
        bars = _make_sample_bars(today, count=60, base_price=self.spot_override)
        # Create a clear +5% gap / +3% day-1 reaction on bar 25
        bars[25] = DailyBar(
            trading_date=bars[25].trading_date,
            open=self.spot_override * 1.05,
            close=self.spot_override * 1.03,
        )
        return bars

    def get_earnings_dates(self, ticker: str, limit: int = 24) -> list[RawEarningsRelease]:
        self.calls.append(f"earnings:{ticker}")
        if self.fail_mode == "provider_error":
            raise ProviderError("Upstream rate limited")
        if self.fail_mode == "empty":
            return []

        today = date.today()
        bars = _make_sample_bars(today, count=60, base_price=self.spot_override)
        past_release_date = bars[24].trading_date  # AMC -> reacts on bar[25]
        upcoming_date = today + timedelta(days=20)
        return [
            RawEarningsRelease(
                earnings_date=upcoming_date,
                session="AMC",
                eps_estimate=2.15,
                eps_actual=None,
                eps_surprise_pct=None,
            ),
            RawEarningsRelease(
                earnings_date=past_release_date,
                session="AMC",
                eps_estimate=1.80,
                eps_actual=1.98,
                eps_surprise_pct=10.0,
            ),
        ]

    def get_options_expirations(self, ticker: str) -> list[str]:
        self.calls.append(f"expirations:{ticker}")
        if self.fail_options:
            raise ProviderError("Options endpoint down")
        today = date.today()
        pre_exp = (today + timedelta(days=12)).isoformat()
        post_exp = (today + timedelta(days=30)).isoformat()
        return [pre_exp, post_exp]

    def get_option_chain(self, ticker: str, expiry: str) -> OptionChainData | None:
        self.calls.append(f"chain:{ticker}:{expiry}")
        if self.fail_options:
            raise ProviderError("Option chain timeout")

        today = date.today()
        pre_exp = (today + timedelta(days=12)).isoformat()
        sigma = 0.35 if expiry == pre_exp else 0.55
        dte = 12 if expiry == pre_exp else 30
        t_yr = dte / 365.0
        spot = self.spot_override
        strike = self.spot_override
        call_px = bs_option_price(spot, strike, t_yr, 0.04, sigma, "call")
        put_px = bs_option_price(spot, strike, t_yr, 0.04, sigma, "put")

        return OptionChainData(
            expiry=expiry,
            calls=(OptionContract(strike=strike, bid=call_px - 0.1, ask=call_px + 0.1, last_price=call_px),),
            puts=(OptionContract(strike=strike, bid=put_px - 0.1, ask=put_px + 0.1, last_price=put_px),),
        )


def test_custom_provider_injection_computes_full_report_and_options(tmp_path: Path) -> None:
    cache = SQLiteCache(tmp_path / "custom_provider.sqlite3")
    provider = InMemoryMarketProvider()
    assert isinstance(provider, MarketDataProvider)

    service = EarningsService(cache=cache, ttl_seconds=3600, provider=provider)
    report = service.get_earnings_report("nvda", quarters=12)

    assert report.ticker == "NVDA"
    assert report.cached is False
    assert report.quarters_analyzed == 1
    assert report.events[0].gap_pct == 5.0
    assert report.events[0].day1_move_pct == 3.0
    assert report.events[0].gap_behavior == "Gap-Up & Fade"
    assert report.options_implied is not None
    assert report.options_implied.is_earnings_expiry is True
    assert report.options_implied.iv_source == "black_scholes_solver"
    assert report.options_implied.pure_earnings_implied_move_pct is not None
    assert report.options_implied.pure_earnings_implied_move_pct > 0

    # Upcoming calendar uses the same injected provider
    upcoming = service.get_upcoming_earnings(days=45, watchlist=("NVDA", "AMD"))
    assert upcoming.cached is False
    assert len(upcoming.items) == 2
    assert {item.ticker for item in upcoming.items} == {"NVDA", "AMD"}


def test_options_provider_failure_degrades_gracefully(tmp_path: Path) -> None:
    cache = SQLiteCache(tmp_path / "options_degrade.sqlite3")
    provider = InMemoryMarketProvider(fail_options=True)
    service = EarningsService(cache=cache, ttl_seconds=3600, provider=provider)

    report = service.get_earnings_report("MSFT", quarters=12)
    assert report.ticker == "MSFT"
    assert report.quarters_analyzed == 1
    assert report.options_implied is None


# ---------------------------------------------------------------------------
# 3. SQLiteCache.get_with_meta & stale-cache fallback tests
# ---------------------------------------------------------------------------


def test_sqlite_cache_get_with_meta_preserves_expired_entries(tmp_path: Path) -> None:
    cache = SQLiteCache(tmp_path / "stale_meta.sqlite3")

    assert cache.get_with_meta("missing") == (None, False)
    assert cache.get("missing") is None

    cache.set("k1", {"value": 42}, ttl_seconds=300)
    assert cache.get_with_meta("k1") == ({"value": 42}, False)
    assert cache.get("k1") == {"value": 42}

    _expire_cache_entry(cache, "k1")

    # Standard get() hides expired entries, but does NOT delete them
    assert cache.get("k1") is None
    assert cache.get("k1", allow_stale=True) == {"value": 42}
    assert cache.get_with_meta("k1") == ({"value": 42}, True)

    deleted = cache.purge_expired()
    assert deleted == 1
    assert cache.get_with_meta("k1") == (None, False)


def test_earnings_service_serves_stale_cache_on_upstream_failure_and_recovers(tmp_path: Path) -> None:
    cache = SQLiteCache(tmp_path / "stale_fallback.sqlite3")
    provider = InMemoryMarketProvider()
    service = EarningsService(cache=cache, ttl_seconds=3600, provider=provider)

    # 1. Cold fetch warms cache
    fresh = service.get_earnings_report("NVDA", quarters=12)
    assert fresh.cached is False
    assert fresh.spot_price == 100.0

    # 2. Expire entry and simulate upstream outage (ProviderError -> would be 500)
    _expire_cache_entry(cache, "earnings:NVDA:q12")
    provider.fail_mode = "provider_error"

    stale_after_500 = service.get_earnings_report("NVDA", quarters=12)
    assert stale_after_500.cached is True
    assert stale_after_500.ticker == "NVDA"
    assert stale_after_500.spot_price == 100.0

    # 3. Simulate upstream returning empty payload (TickerNotFoundError -> would be 404)
    provider.fail_mode = "empty"
    stale_after_404 = service.get_earnings_report("NVDA", quarters=12)
    assert stale_after_404.cached is True
    assert stale_after_404.spot_price == 100.0

    # 4. Upstream recovers with updated price -> refreshes cache
    provider.fail_mode = None
    provider.spot_override = 125.0
    recovered = service.get_earnings_report("NVDA", quarters=12)
    assert recovered.cached is False
    assert recovered.spot_price == 125.0

    # 5. Cold cache miss with failing upstream still raises cleanly
    provider.fail_mode = "provider_error"
    with pytest.raises(ProviderError):
        service.get_earnings_report("UNCACHED", quarters=12)

    provider.fail_mode = "empty"
    with pytest.raises(TickerNotFoundError):
        service.get_earnings_report("UNKNOWN", quarters=12)


def test_upcoming_earnings_serves_stale_cache_when_all_upstream_fetches_fail(tmp_path: Path) -> None:
    cache = SQLiteCache(tmp_path / "stale_upcoming.sqlite3")
    provider = InMemoryMarketProvider()
    service = EarningsService(cache=cache, ttl_seconds=3600, provider=provider)

    watchlist = ("NVDA", "AAPL")
    fresh = service.get_upcoming_earnings(days=60, watchlist=watchlist)
    assert fresh.cached is False
    assert len(fresh.items) == 2

    _expire_cache_entry(cache, "upcoming:d60:w2")
    provider.fail_mode = "provider_error"

    stale = service.get_upcoming_earnings(days=60, watchlist=watchlist)
    assert stale.cached is True
    assert len(stale.items) == 2


def test_stale_while_revalidate_returns_immediately_and_refreshes_in_background(
    tmp_path: Path,
) -> None:
    import time

    cache = SQLiteCache(tmp_path / "swr.sqlite3")
    provider = InMemoryMarketProvider()
    service = EarningsService(
        cache=cache,
        ttl_seconds=3600,
        provider=provider,
        stale_while_revalidate=True,
    )

    first = service.get_earnings_report("NVDA", quarters=12)
    assert first.spot_price == 100.0

    # Expire cache and update upstream price -> SWR should return old price immediately
    # while refreshing cache asynchronously in background
    _expire_cache_entry(cache, "earnings:NVDA:q12")
    provider.spot_override = 142.0

    stale_fast = service.get_earnings_report("NVDA", quarters=12)
    assert stale_fast.cached is True
    assert stale_fast.spot_price == 100.0

    # Wait briefly for background daemon thread to finish updating SQLite cache
    deadline = time.time() + 2.0
    updated_spot = 100.0
    while time.time() < deadline:
        payload, is_stale = cache.get_with_meta("earnings:NVDA:q12")
        if payload is not None and not is_stale and payload.get("spot_price") == 142.0:
            updated_spot = payload["spot_price"]
            break
        time.sleep(0.02)

    assert updated_spot == 142.0


def test_fetch_yahoo_v8_daily_bars_parses_adjusted_ohlc(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.services.providers.yfinance_provider as yf_mod

    class FakeResp:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {
                "chart": {
                    "result": [
                        {
                            "timestamp": [1733754600, 1733841000],
                            "indicators": {
                                "quote": [{"open": [200.0, 210.0], "close": [205.0, 220.0]}],
                                "adjclose": [{"adjclose": [102.5, 110.0]}],
                            },
                        }
                    ],
                    "error": None,
                }
            }

    monkeypatch.setattr(yf_mod.requests, "get", lambda *a, **kw: FakeResp())
    bars = yf_mod.fetch_yahoo_v8_daily_bars("AMD", start_date="2024-01-01")
    assert len(bars) == 2
    assert bars[0].open == pytest.approx(100.0)
    assert bars[0].close == pytest.approx(102.5)
    assert bars[1].open == pytest.approx(105.0)
    assert bars[1].close == pytest.approx(110.0)


def test_invalid_ticker_fails_fast_without_calling_earnings_or_options(tmp_path: Path) -> None:
    cache = SQLiteCache(tmp_path / "failfast.sqlite3")
    calls: list[str] = []

    class TrackingEmptyProvider:
        def get_daily_bars(self, ticker: str, start_date: str) -> list[DailyBar]:
            calls.append("bars")
            return []

        def get_earnings_dates(self, ticker: str, limit: int = 24) -> list[RawEarningsRelease]:
            calls.append("earnings")
            return []

        def get_options_expirations(self, ticker: str) -> list[str]:
            calls.append("expirations")
            return []

        def get_option_chain(self, ticker: str, expiry: str) -> OptionChainData | None:
            calls.append("chain")
            return None

    service = EarningsService(cache=cache, ttl_seconds=3600, provider=TrackingEmptyProvider())
    with pytest.raises(TickerNotFoundError):
        service.get_earnings_report("NOPE999", quarters=12)

    # Must stop immediately after empty daily bars without touching earnings/options
    assert calls == ["bars"]


# ---------------------------------------------------------------------------
# 4. batch_etl.py execution & CLI parsing tests
# ---------------------------------------------------------------------------


def _dummy_report(ticker: str, cached: bool = False) -> EarningsReportResponse:
    return EarningsReportResponse(
        ticker=ticker,
        as_of="2026-12-07",
        spot_price=150.0,
        quarters_analyzed=1,
        cached=cached,
        summary=EarningsSummary(avg_realized_move_pct=4.0),
        options_implied=None,
        events=[
            EarningsEvent(
                earnings_date="2026-11-18",
                session="AMC",
                reaction_date="2026-11-19",
                gap_pct=2.0,
                intraday_pct=2.0,
                day1_move_pct=4.0,
                abs_move_pct=4.0,
                gap_behavior="Gap-Up & Go",
            )
        ],
    )


def test_batch_etl_rate_limiting_retries_and_summary() -> None:
    batch_etl = _load_batch_etl_module()
    sleeps: list[float] = []
    attempts_by_ticker: dict[str, int] = {}
    upcoming_called: list[tuple[int, tuple[str, ...]]] = []

    class MockService:
        def get_earnings_report(
            self,
            raw_ticker: str,
            quarters: int = 12,
            force_refresh: bool = False,
        ) -> EarningsReportResponse:
            attempts_by_ticker[raw_ticker] = attempts_by_ticker.get(raw_ticker, 0) + 1
            if raw_ticker == "NVDA":
                return _dummy_report("NVDA", cached=False)
            if raw_ticker == "AAPL":
                if attempts_by_ticker[raw_ticker] == 1:
                    raise ProviderError("Temporary 429")
                return _dummy_report("AAPL", cached=False)
            if raw_ticker == "MSFT":
                return _dummy_report("MSFT", cached=True)
            if raw_ticker == "MISSING":
                raise TickerNotFoundError("Not found")
            raise ProviderError("Permanent upstream outage")

        def get_upcoming_earnings(
            self,
            days: int = 60,
            force_refresh: bool = False,
            watchlist: tuple[str, ...] = (),
        ) -> UpcomingEarningsResponse:
            upcoming_called.append((days, watchlist))
            return UpcomingEarningsResponse(
                as_of="2026-12-07",
                window_days=days,
                watchlist_size=len(watchlist),
                cached=False,
                items=[
                    UpcomingEarningsItem(
                        ticker="NVDA",
                        earnings_date="2026-12-20",
                        session="AMC",
                        days_until=13,
                    )
                ],
            )

    summary = batch_etl.run_batch_etl(
        tickers=["nvda", "AAPL", "NVDA", "MSFT", "MISSING", "FAILING"],
        service=MockService(),  # type: ignore[arg-type]
        quarters=12,
        delay_seconds=1.5,
        force_refresh=True,
        max_retries=2,
        retry_base_delay=0.5,
        include_upcoming=True,
        upcoming_days=45,
        sleep_fn=sleeps.append,
    )

    # Deduplicated to 5 tickers
    assert summary.total == 5
    assert summary.succeeded == 2  # NVDA, AAPL
    assert summary.cached == 1  # MSFT
    assert summary.failed == 2  # MISSING (non-retryable), FAILING (exhausted retries)
    assert summary.upcoming_warmed is True
    assert upcoming_called == [(45, ("NVDA", "AAPL", "MSFT", "MISSING", "FAILING"))]

    # Verify retry behavior
    assert attempts_by_ticker == {
        "NVDA": 1,
        "AAPL": 2,
        "MSFT": 1,
        "MISSING": 1,  # non-retryable TickerNotFoundError
        "FAILING": 3,  # 1 initial + 2 retries
    }

    # Verify exact sleep sequence:
    # NVDA -> 1.5s delay
    # AAPL fail 1 -> 0.5s retry -> AAPL ok -> 1.5s delay
    # MSFT -> 1.5s delay
    # MISSING -> 1.5s delay
    # FAILING fail 1 -> 0.5s retry -> fail 2 -> 1.0s retry -> fail 3 (last ticker: no trailing delay)
    assert sleeps == [1.5, 0.5, 1.5, 1.5, 1.5, 0.5, 1.0]


def test_batch_etl_cli_argument_and_watchlist_resolution(tmp_path: Path) -> None:
    batch_etl = _load_batch_etl_module()
    parser = batch_etl.build_parser()

    args = parser.parse_args(["--tickers", "nvda,aapl", "msft", "--delay", "2.0", "--quarters", "8"])
    assert args.delay == 2.0
    assert args.quarters == 8
    assert batch_etl.resolve_tickers(args.tickers, args.watchlist) == ["NVDA", "AAPL", "MSFT"]

    wl_file = tmp_path / "watchlist.txt"
    wl_file.write_text("# Core AI\nnvda\namd, avgo # semis\n\n", encoding="utf-8")
    args_file = parser.parse_args(["--watchlist", str(wl_file)])
    assert batch_etl.resolve_tickers(args_file.tickers, args_file.watchlist) == ["NVDA", "AMD", "AVGO"]

    args_default = parser.parse_args(["--watchlist"])
    resolved_default = batch_etl.resolve_tickers(args_default.tickers, args_default.watchlist)
    assert "NVDA" in resolved_default and len(resolved_default) >= 10
