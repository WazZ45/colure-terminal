"""FastAPI endpoint & SQLite cache behavior tests (no external network calls)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import math
from pathlib import Path
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.api.v1.earnings import get_earnings_service
from app.db.cache import SQLiteCache
from app.main import app
from app.models.earnings import (
    EarningsEvent,
    EarningsReportResponse,
    EarningsSummary,
    UpcomingEarningsItem,
    UpcomingEarningsResponse,
)
from app.services.analytics import DailyBar, RawEarningsRelease, bs_option_price
from app.services.earnings_service import (
    DEFAULT_WATCHLIST,
    WATCHLIST_SECTORS,
    EarningsService,
    TickerNotFoundError,
    get_ticker_sector,
)
from app.services.providers import OptionChainData, OptionContract
from app.services.rust_bridge import get_rust_engine


class StubEarningsService(EarningsService):
    """Subclass overriding network fetch so API + SQLite cache run deterministically."""

    def __init__(self, cache: SQLiteCache) -> None:
        super().__init__(cache=cache, ttl_seconds=3600)
        self.fetch_calls = 0
        self.upcoming_calls = 0

    def _fetch_upcoming_calendar(self, days: int, watchlist: tuple[str, ...]) -> UpcomingEarningsResponse:
        from app.services.earnings_service import us_market_today

        self.upcoming_calls += 1
        today_et = us_market_today()
        return UpcomingEarningsResponse(
            as_of=today_et.isoformat(),
            window_days=days,
            watchlist_size=len(watchlist),
            cached=False,
            items=[
                UpcomingEarningsItem(
                    ticker="ORCL",
                    earnings_date=(today_et + timedelta(days=2)).isoformat(),
                    session="AMC",
                    days_until=2,
                    eps_estimate=1.48,
                )
            ],
        )

    def _fetch_and_compute(self, ticker_symbol: str, quarters: int) -> EarningsReportResponse:
        self.fetch_calls += 1
        if ticker_symbol == "MISSING":
            raise TickerNotFoundError("Ticker not found")

        return EarningsReportResponse(
            ticker=ticker_symbol,
            as_of="2026-12-07",
            spot_price=130.87,
            quarters_analyzed=1,
            cached=False,
            summary=EarningsSummary(
                avg_realized_move_pct=2.9,
                median_realized_move_pct=2.9,
                eps_beat_rate_pct=100.0,
                gap_up_count=1,
                gap_up_fade_rate_pct=100.0,
            ),
            options_implied=None,
            events=[
                EarningsEvent(
                    earnings_date="2026-11-17",
                    session="AMC",
                    reaction_date="2026-11-18",
                    eps_estimate=0.74,
                    eps_actual=0.80,
                    eps_surprise_pct=8.3,
                    gap_pct=2.4,
                    intraday_pct=-5.2,
                    day1_move_pct=-2.9,
                    abs_move_pct=2.9,
                    gap_behavior="Gap-Up & Fade",
                    drift_5d_pct=-1.1,
                    drift_20d_pct=None,
                )
            ],
        )


def test_health_endpoint() -> None:
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    assert resp.headers.get("cache-control") == "no-store"


def test_health_head_and_no_store() -> None:
    client = TestClient(app)
    resp = client.head("/health")
    assert resp.status_code == 200
    assert resp.content == b""
    assert resp.headers.get("cache-control") == "no-store"


def test_earnings_endpoint_cache_and_errors(tmp_path: Path) -> None:
    cache = SQLiteCache(tmp_path / "test_cache.sqlite3")
    stub = StubEarningsService(cache=cache)
    app.dependency_overrides[get_earnings_service] = lambda: stub

    try:
        client = TestClient(app)

        # 1st call -> cache miss
        r1 = client.get("/api/v1/earnings/nvda?quarters=12")
        assert r1.status_code == 200
        data1 = r1.json()
        assert data1["ticker"] == "NVDA"
        assert data1["cached"] is False
        assert stub.fetch_calls == 1

        # 2nd call -> cache hit
        r2 = client.get("/api/v1/earnings/NVDA?quarters=12")
        assert r2.status_code == 200
        data2 = r2.json()
        assert data2["cached"] is True
        assert stub.fetch_calls == 1

        # refresh=true -> forces fresh fetch
        r3 = client.get("/api/v1/earnings/NVDA?quarters=12&refresh=true")
        assert r3.status_code == 200
        assert r3.json()["cached"] is False
        assert stub.fetch_calls == 2

        # Unknown ticker -> 404
        r404 = client.get("/api/v1/earnings/MISSING")
        assert r404.status_code == 404

        # Invalid ticker characters -> 400
        r400 = client.get("/api/v1/earnings/BAD$$$")
        assert r400.status_code == 400

        # Upcoming calendar endpoint -> miss then hit
        u1 = client.get("/api/v1/earnings/upcoming?days=30")
        assert u1.status_code == 200
        assert u1.json()["cached"] is False
        assert u1.json()["items"][0]["ticker"] == "ORCL"
        assert stub.upcoming_calls == 1

        u2 = client.get("/api/v1/earnings/upcoming?days=30")
        assert u2.status_code == 200
        assert u2.json()["cached"] is True
        assert stub.upcoming_calls == 1
    finally:
        app.dependency_overrides.clear()


class _DeterministicOptionsProvider:
    """In-memory provider exercising full `_build_options_implied` & `atm_greeks` serialization."""

    def __init__(self, *, unavailable_iv: bool = False) -> None:
        self.unavailable_iv = unavailable_iv
        self.spot = 200.0

    def get_daily_bars(self, ticker: str, start_date: str) -> list[DailyBar]:
        today = date.today()
        dates: list[date] = []
        cur = today
        while len(dates) < 40:
            if cur.weekday() < 5:
                dates.append(cur)
            cur -= timedelta(days=1)
        dates.reverse()
        bars = [DailyBar(trading_date=d, open=self.spot, close=self.spot) for d in dates]
        bars[20] = DailyBar(trading_date=bars[20].trading_date, open=206.0, close=204.0)
        return bars

    def get_earnings_dates(self, ticker: str, limit: int = 24) -> list[RawEarningsRelease]:
        bars = self.get_daily_bars(ticker, "")
        today = date.today()
        return [
            RawEarningsRelease(
                earnings_date=today + timedelta(days=15),
                session="AMC",
                eps_estimate=2.10,
                eps_actual=None,
                eps_surprise_pct=None,
            ),
            RawEarningsRelease(
                earnings_date=bars[19].trading_date,
                session="AMC",
                eps_estimate=1.90,
                eps_actual=2.05,
                eps_surprise_pct=7.89,
            ),
        ]

    def get_options_expirations(self, ticker: str) -> list[str]:
        today = date.today()
        return [
            (today + timedelta(days=10)).isoformat(),
            (today + timedelta(days=25)).isoformat(),
        ]

    def get_option_chain(self, ticker: str, expiry: str) -> OptionChainData | None:
        today = date.today()
        pre_exp = (today + timedelta(days=10)).isoformat()
        if self.unavailable_iv:
            # Prices far below sigma_low (0.01) + missing feed IV -> post_iv is None -> atm_greeks is None
            return OptionChainData(
                expiry=expiry,
                calls=(OptionContract(strike=200.0, bid=0.0001, ask=0.0001, last_price=0.0001, implied_volatility=None),),
                puts=(OptionContract(strike=200.0, bid=0.0001, ask=0.0001, last_price=0.0001, implied_volatility=None),),
            )

        sigma = 0.35 if expiry == pre_exp else 0.60
        dte = 10 if expiry == pre_exp else 25
        t_yr = dte / 365.0
        call_px = bs_option_price(self.spot, self.spot, t_yr, 0.04, sigma, "call")
        put_px = bs_option_price(self.spot, self.spot, t_yr, 0.04, sigma, "put")
        return OptionChainData(
            expiry=expiry,
            calls=(OptionContract(strike=self.spot, bid=call_px - 0.05, ask=call_px + 0.05, last_price=call_px),),
            puts=(OptionContract(strike=self.spot, bid=put_px - 0.05, ask=put_px + 0.05, last_price=put_px),),
        )


def test_earnings_api_serializes_atm_greeks_and_python_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cache = SQLiteCache(tmp_path / "greeks_api.sqlite3")
    service = EarningsService(
        cache=cache,
        ttl_seconds=3600,
        provider=_DeterministicOptionsProvider(),
    )
    app.dependency_overrides[get_earnings_service] = lambda: service

    try:
        client = TestClient(app)

        # 1. Default engine (rust if compiled, else python)
        resp = client.get("/api/v1/earnings/AVGO?quarters=12")
        assert resp.status_code == 200
        payload = resp.json()
        oi = payload["options_implied"]
        assert oi is not None
        greeks = oi["atm_greeks"]
        assert greeks is not None

        expected_engine = "rust" if get_rust_engine() is not None else "python"
        assert greeks["engine"] == expected_engine
        assert set(greeks["call"].keys()) == {"price", "delta", "gamma", "vega_per_1pct", "theta_daily"}
        assert set(greeks["put"].keys()) == {"price", "delta", "gamma", "vega_per_1pct", "theta_daily"}
        assert math.isclose(greeks["call"]["delta"] - greeks["put"]["delta"], 1.0, abs_tol=1e-3)
        assert greeks["straddle_theta_daily"] == round(
            greeks["call"]["theta_daily"] + greeks["put"]["theta_daily"], 4
        )
        assert greeks["straddle_vega_per_1pct"] == round(
            greeks["call"]["vega_per_1pct"] + greeks["put"]["vega_per_1pct"], 4
        )
        assert greeks["straddle_theta_daily"] < 0
        assert greeks["straddle_vega_per_1pct"] > 0

        # 2. Force pure-Python fallback -> engine == "python" with identical values
        monkeypatch.setattr("app.services.earnings_service.get_rust_engine", lambda: None)
        resp_py = client.get("/api/v1/earnings/AVGO?quarters=12&refresh=true")
        assert resp_py.status_code == 200
        greeks_py = resp_py.json()["options_implied"]["atm_greeks"]
        assert greeks_py is not None
        assert greeks_py["engine"] == "python"
        assert math.isclose(greeks_py["straddle_theta_daily"], greeks["straddle_theta_daily"], abs_tol=1e-3)
        assert math.isclose(greeks_py["straddle_vega_per_1pct"], greeks["straddle_vega_per_1pct"], abs_tol=1e-3)
    finally:
        app.dependency_overrides.clear()


def test_earnings_api_atm_greeks_none_when_iv_unavailable_and_legacy_cache_compat(
    tmp_path: Path,
) -> None:
    cache = SQLiteCache(tmp_path / "greeks_compat.sqlite3")
    service = EarningsService(
        cache=cache,
        ttl_seconds=3600,
        provider=_DeterministicOptionsProvider(unavailable_iv=True),
    )

    # Seed a legacy cached payload whose options_implied lacks the new `atm_greeks` key
    legacy_payload = {
        "ticker": "LEGACY",
        "as_of": "2026-12-07",
        "spot_price": 150.0,
        "quarters_analyzed": 1,
        "cached": False,
        "summary": {
            "avg_realized_move_pct": 4.0,
            "median_realized_move_pct": 4.0,
            "eps_beat_rate_pct": 100.0,
            "gap_up_count": 1,
            "gap_up_fade_rate_pct": 0.0,
            "gap_down_count": 0,
            "gap_down_bounce_rate_pct": None,
            "avg_drift_5d_pct": None,
            "avg_drift_20d_pct": None,
        },
        "options_implied": {
            "spot_price": 150.0,
            "next_earnings_date": (date.today() + timedelta(days=13)).isoformat(),
            "selected_expiry": (date.today() + timedelta(days=17)).isoformat(),
            "dte_days": 17,
            "is_earnings_expiry": True,
            "atm_strike": 150.0,
            "call_mid": 6.5,
            "put_mid": 6.2,
            "straddle_price": 12.7,
            "straddle_pct": 8.47,
            "total_expiry_implied_move_pct": 7.2,
            "pre_earnings_expiry": None,
            "pre_earnings_atm_iv": None,
            "post_earnings_atm_iv": 0.52,
            "iv_source": "black_scholes_solver",
            "pure_earnings_implied_move_pct": None,
            "valuation_vs_history": "N/A",
            "note": "Legacy cached entry",
        },
        "events": [],
    }
    cache.set("earnings:LEGACY:q12", legacy_payload, ttl_seconds=3600)

    # Also seed a legacy cached payload where post_earnings_atm_iv is None
    legacy_no_iv = {
        **legacy_payload,
        "ticker": "LEGACYNOIV",
        "options_implied": {
            **legacy_payload["options_implied"],
            "post_earnings_atm_iv": None,
            "iv_source": "unavailable",
        },
    }
    cache.set("earnings:LEGACYNOIV:q12", legacy_no_iv, ttl_seconds=3600)

    app.dependency_overrides[get_earnings_service] = lambda: service
    try:
        client = TestClient(app)

        # Legacy SQLite payload with valid IV validates cleanly AND hydrates atm_greeks locally
        r_legacy = client.get("/api/v1/earnings/LEGACY?quarters=12")
        assert r_legacy.status_code == 200
        legacy_data = r_legacy.json()
        assert legacy_data["cached"] is True
        legacy_greeks = legacy_data["options_implied"]["atm_greeks"]
        assert legacy_greeks is not None
        expected_engine = "rust" if get_rust_engine() is not None else "python"
        assert legacy_greeks["engine"] == expected_engine
        assert math.isclose(
            legacy_greeks["call"]["delta"] - legacy_greeks["put"]["delta"], 1.0, abs_tol=1e-3
        )
        assert legacy_greeks["straddle_theta_daily"] < 0

        # Legacy SQLite payload with post_earnings_atm_iv=None stays atm_greeks=None
        r_legacy_no_iv = client.get("/api/v1/earnings/LEGACYNOIV?quarters=12")
        assert r_legacy_no_iv.status_code == 200
        assert r_legacy_no_iv.json()["cached"] is True
        assert r_legacy_no_iv.json()["options_implied"]["atm_greeks"] is None

        # Stale-cache fallback (refresh=true when upstream raises) also hydrates atm_greeks
        class _FailingProvider(_DeterministicOptionsProvider):
            def get_daily_bars(self, ticker: str, start_date: str) -> list[DailyBar]:
                return []  # triggers TickerNotFoundError -> stale cache fallback

        service.provider = _FailingProvider()
        r_stale = client.get("/api/v1/earnings/LEGACY?quarters=12&refresh=true")
        assert r_stale.status_code == 200
        stale_data = r_stale.json()
        assert stale_data["cached"] is True
        assert stale_data["options_implied"]["atm_greeks"] is not None
        assert stale_data["options_implied"]["atm_greeks"]["engine"] == expected_engine

        # Live unavailable IV -> atm_greeks remains None
        service.provider = _DeterministicOptionsProvider(unavailable_iv=True)
        r_no_iv = client.get("/api/v1/earnings/NOIV?quarters=12")
        assert r_no_iv.status_code == 200
        no_iv_oi = r_no_iv.json()["options_implied"]
        assert no_iv_oi is not None
        assert no_iv_oi["post_earnings_atm_iv"] is None
        assert no_iv_oi["atm_greeks"] is None
    finally:
        app.dependency_overrides.clear()


class _ExplodingProvider:
    """Raises immediately if any external/provider method is invoked."""

    def get_daily_bars(self, ticker: str, start_date: str) -> list[DailyBar]:
        raise AssertionError(f"Unexpected network call: get_daily_bars({ticker})")

    def get_earnings_dates(self, ticker: str, limit: int = 24) -> list[RawEarningsRelease]:
        raise AssertionError(f"Unexpected network call: get_earnings_dates({ticker})")

    def get_options_expirations(self, ticker: str) -> list[str]:
        raise AssertionError(f"Unexpected network call: get_options_expirations({ticker})")

    def get_option_chain(self, ticker: str, expiry: str) -> OptionChainData | None:
        raise AssertionError(f"Unexpected network call: get_option_chain({ticker}, {expiry})")


def _make_screener_event(
    *,
    earnings_date: str,
    day1_move_pct: float,
    gap_behavior: str,
    gap_pct: float = 2.0,
    intraday_pct: float = 1.0,
) -> dict[str, object]:
    return {
        "earnings_date": earnings_date,
        "session": "AMC",
        "reaction_date": earnings_date,
        "eps_estimate": 1.0,
        "eps_actual": 1.1,
        "eps_surprise_pct": 10.0,
        "gap_pct": gap_pct,
        "intraday_pct": intraday_pct,
        "day1_move_pct": day1_move_pct,
        "abs_move_pct": abs(day1_move_pct),
        "gap_behavior": gap_behavior,
        "drift_5d_pct": 1.5,
        "drift_20d_pct": 2.0,
    }


def test_earnings_screener_empty_cache_zero_network(tmp_path: Path) -> None:
    cache = SQLiteCache(tmp_path / "screener_empty.sqlite3")
    service = EarningsService(cache=cache, ttl_seconds=3600, provider=_ExplodingProvider())
    app.dependency_overrides[get_earnings_service] = lambda: service

    try:
        client = TestClient(app)
        resp = client.get("/api/v1/earnings/screener?quarters=12")
        assert resp.status_code == 200
        data = resp.json()
        assert data["as_of"] == datetime.now(timezone.utc).date().isoformat()
        assert data["quarters"] == 12
        assert data["watchlist_size"] == len(DEFAULT_WATCHLIST)
        assert data["cached_count"] == 0
        assert data["items"] == []

        # Out-of-bounds quarters validation
        bad = client.get("/api/v1/earnings/screener?quarters=25")
        assert bad.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_earnings_screener_computed_metrics_sorting_hydration_and_stale(tmp_path: Path) -> None:
    from app.services.earnings_service import us_market_today

    today = us_market_today()
    cache = SQLiteCache(tmp_path / "screener_populated.sqlite3")
    service = EarningsService(cache=cache, ttl_seconds=3600, provider=_ExplodingProvider())

    # 1. ORCL: upcoming in 3 days, pure implied, Momentum (3/4 = 75%), legacy cache without atm_greeks
    orcl_payload = {
        "ticker": "ORCL",
        "as_of": today.isoformat(),
        "spot_price": 180.0,
        "quarters_analyzed": 4,
        "cached": False,
        "summary": {
            "avg_realized_move_pct": 5.5,
            "median_realized_move_pct": 5.0,
            "eps_beat_rate_pct": 75.0,
            "gap_up_count": 3,
            "gap_up_fade_rate_pct": 33.3,
            "gap_down_count": 1,
            "gap_down_bounce_rate_pct": 0.0,
            "avg_drift_5d_pct": 2.25,
            "avg_drift_20d_pct": 4.1,
        },
        "options_implied": {
            "spot_price": 180.0,
            "next_earnings_date": (today + timedelta(days=3)).isoformat(),
            "selected_expiry": (today + timedelta(days=7)).isoformat(),
            "dte_days": 7,
            "is_earnings_expiry": True,
            "atm_strike": 180.0,
            "call_mid": 6.4,
            "put_mid": 6.3,
            "straddle_price": 12.7,
            "straddle_pct": 7.06,
            "total_expiry_implied_move_pct": 6.0,
            "pre_earnings_expiry": None,
            "pre_earnings_atm_iv": None,
            "post_earnings_atm_iv": 0.65,
            "iv_source": "black_scholes_solver",
            "pure_earnings_implied_move_pct": 6.0,
            "valuation_vs_history": "Rich",
            "note": "Legacy payload without atm_greeks",
        },
        "events": [
            _make_screener_event(earnings_date="2026-09-09", day1_move_pct=8.0, gap_behavior="Gap-Up & Go"),
            _make_screener_event(earnings_date="2026-06-10", day1_move_pct=7.0, gap_behavior="Gap-Up & Go"),
            _make_screener_event(earnings_date="2026-03-11", day1_move_pct=3.0, gap_behavior="Gap-Up & Fade"),
            _make_screener_event(earnings_date="2025-12-10", day1_move_pct=-4.0, gap_behavior="Gap-Down & Go"),
        ],
    }
    cache.set("earnings:ORCL:q12", orcl_payload, ttl_seconds=3600)

    # 2. NVDA: upcoming in 12 days, fallback to total_expiry_implied_move_pct, Mean-Rev (1/3 = 33.3%), STALE row
    nvda_payload = {
        "ticker": "NVDA",
        "as_of": (today - timedelta(days=1)).isoformat(),
        "spot_price": 140.0,
        "quarters_analyzed": 4,
        "cached": False,
        "summary": {
            "avg_realized_move_pct": 7.1,
            "median_realized_move_pct": 6.8,
            "eps_beat_rate_pct": 100.0,
            "gap_up_count": 2,
            "gap_up_fade_rate_pct": 50.0,
            "gap_down_count": 1,
            "gap_down_bounce_rate_pct": 100.0,
            "avg_drift_5d_pct": -1.4,
            "avg_drift_20d_pct": 0.5,
        },
        "options_implied": {
            "spot_price": 140.0,
            "next_earnings_date": (today + timedelta(days=12)).isoformat(),
            "selected_expiry": (today + timedelta(days=18)).isoformat(),
            "dte_days": 18,
            "is_earnings_expiry": True,
            "atm_strike": 140.0,
            "call_mid": 7.0,
            "put_mid": 7.0,
            "straddle_price": 14.0,
            "straddle_pct": 10.0,
            "total_expiry_implied_move_pct": 8.5,
            "pre_earnings_expiry": None,
            "pre_earnings_atm_iv": None,
            "post_earnings_atm_iv": 0.58,
            "iv_source": "black_scholes_solver",
            "pure_earnings_implied_move_pct": None,
            "valuation_vs_history": "Fair",
            "note": None,
            "atm_greeks": {
                "call": {"price": 7.0, "delta": 0.52, "gamma": 0.02, "vega_per_1pct": 0.12, "theta_daily": -0.231},
                "put": {"price": 6.8, "delta": -0.48, "gamma": 0.02, "vega_per_1pct": 0.12, "theta_daily": -0.2211},
                "straddle_theta_daily": -0.4521,
                "straddle_vega_per_1pct": 0.24,
                "engine": "rust",
            },
        },
        "events": [
            _make_screener_event(earnings_date="2026-11-18", day1_move_pct=10.2, gap_behavior="Gap-Up & Go"),
            _make_screener_event(earnings_date="2026-08-20", day1_move_pct=-6.0, gap_behavior="Gap-Up & Fade"),
            _make_screener_event(earnings_date="2026-05-20", day1_move_pct=-2.5, gap_behavior="Gap-Down & Bounce"),
            _make_screener_event(earnings_date="2026-02-20", day1_move_pct=-0.3, gap_behavior="Flat Open"),
        ],
    }
    cache.set("earnings:NVDA:q12", nvda_payload, ttl_seconds=3600)
    with sqlite3.connect(str(cache.db_path)) as conn:
        conn.execute("UPDATE api_cache SET expires_at = 1.0 WHERE cache_key = ?", ("earnings:NVDA:q12",))
        conn.commit()

    # 3. AMD: also upcoming in 12 days (sorts before NVDA alphabetically), Balanced (1/2 = 50.0%)
    amd_payload = {
        "ticker": "AMD",
        "as_of": today.isoformat(),
        "spot_price": 155.0,
        "quarters_analyzed": 2,
        "cached": False,
        "summary": {
            "avg_realized_move_pct": 6.5,
            "median_realized_move_pct": 6.5,
            "eps_beat_rate_pct": 50.0,
            "gap_up_count": 1,
            "gap_up_fade_rate_pct": 0.0,
            "gap_down_count": 1,
            "gap_down_bounce_rate_pct": 100.0,
            "avg_drift_5d_pct": 0.8,
            "avg_drift_20d_pct": None,
        },
        "options_implied": {
            "spot_price": 155.0,
            "next_earnings_date": (today + timedelta(days=12)).isoformat(),
            "selected_expiry": (today + timedelta(days=15)).isoformat(),
            "dte_days": 15,
            "is_earnings_expiry": True,
            "atm_strike": 155.0,
            "call_mid": 5.5,
            "put_mid": 5.5,
            "straddle_price": 11.0,
            "straddle_pct": 7.1,
            "total_expiry_implied_move_pct": 6.03,
            "pre_earnings_expiry": None,
            "pre_earnings_atm_iv": None,
            "post_earnings_atm_iv": 0.50,
            "iv_source": "black_scholes_solver",
            "pure_earnings_implied_move_pct": 5.2,
            "valuation_vs_history": "Cheap",
            "note": None,
        },
        "events": [
            _make_screener_event(earnings_date="2026-10-28", day1_move_pct=7.5, gap_behavior="Gap-Up & Go"),
            _make_screener_event(earnings_date="2026-07-29", day1_move_pct=-5.5, gap_behavior="Gap-Down & Bounce"),
        ],
    }
    cache.set("earnings:AMD:q12", amd_payload, ttl_seconds=3600)

    # 4. META: past next_earnings_date (-4 days), only Flat Open -> intraday_style="N/A", no IV -> theta=None
    meta_payload = {
        "ticker": "META",
        "as_of": today.isoformat(),
        "spot_price": 590.0,
        "quarters_analyzed": 1,
        "cached": False,
        "summary": {
            "avg_realized_move_pct": 1.2,
            "median_realized_move_pct": 1.2,
            "eps_beat_rate_pct": 100.0,
            "gap_up_count": 0,
            "gap_up_fade_rate_pct": None,
            "gap_down_count": 0,
            "gap_down_bounce_rate_pct": None,
            "avg_drift_5d_pct": None,
            "avg_drift_20d_pct": None,
        },
        "options_implied": {
            "spot_price": 590.0,
            "next_earnings_date": (today - timedelta(days=4)).isoformat(),
            "selected_expiry": (today + timedelta(days=10)).isoformat(),
            "dte_days": 10,
            "is_earnings_expiry": False,
            "atm_strike": 590.0,
            "call_mid": 12.0,
            "put_mid": 11.5,
            "straddle_price": 23.5,
            "straddle_pct": 3.98,
            "total_expiry_implied_move_pct": 3.38,
            "pre_earnings_expiry": None,
            "pre_earnings_atm_iv": None,
            "post_earnings_atm_iv": None,
            "iv_source": "unavailable",
            "pure_earnings_implied_move_pct": None,
            "valuation_vs_history": "N/A",
            "note": None,
        },
        "events": [
            _make_screener_event(earnings_date="2026-10-29", day1_move_pct=1.2, gap_behavior="Flat Open"),
        ],
    }
    cache.set("earnings:META:q12", meta_payload, ttl_seconds=3600)

    # 5. AAPL: options_implied=None (days_until_earnings=None) -> sorts before META in None/past bucket
    aapl_payload = {
        "ticker": "AAPL",
        "as_of": today.isoformat(),
        "spot_price": 230.0,
        "quarters_analyzed": 0,
        "cached": False,
        "summary": {
            "avg_realized_move_pct": None,
            "median_realized_move_pct": None,
            "eps_beat_rate_pct": None,
            "gap_up_count": 0,
            "gap_up_fade_rate_pct": None,
            "gap_down_count": 0,
            "gap_down_bounce_rate_pct": None,
            "avg_drift_5d_pct": None,
            "avg_drift_20d_pct": None,
        },
        "options_implied": None,
        "events": [],
    }
    cache.set("earnings:AAPL:q12", aapl_payload, ttl_seconds=3600)

    app.dependency_overrides[get_earnings_service] = lambda: service
    try:
        client = TestClient(app)

        resp = client.get("/api/v1/earnings/screener?quarters=12")
        assert resp.status_code == 200
        data = resp.json()
        assert data["quarters"] == 12
        assert data["watchlist_size"] == len(DEFAULT_WATCHLIST)
        assert data["cached_count"] == 5

        items = data["items"]
        # Upcoming >= 0 ascending first (ORCL 3d, then AMD/NVDA 12d alphabetically), then None/past alphabetically (AAPL, META)
        assert [row["ticker"] for row in items] == ["ORCL", "AMD", "NVDA", "AAPL", "META"]

        by_sym = {row["ticker"]: row for row in items}

        # ORCL checks (pure implied, Momentum, hydrated theta, fresh)
        orcl = by_sym["ORCL"]
        assert orcl["days_until_earnings"] == 3
        assert orcl["implied_move_pct"] == 6.0
        assert orcl["is_pure_implied"] is True
        assert orcl["valuation_vs_history"] == "Rich"
        assert orcl["up_rate_pct"] == 75.0
        assert orcl["exceed_rate_pct"] == 50.0  # 8.0 and 7.0 > 6.0 (2/4)
        assert orcl["follow_through_pct"] == 75.0  # 3/4 non-Flat ended in & Go
        assert orcl["intraday_style"] == "Momentum"
        assert orcl["gap_up_fade_rate_pct"] == 33.3
        assert orcl["avg_drift_5d_pct"] == 2.25
        assert orcl["straddle_theta_daily"] is not None and orcl["straddle_theta_daily"] < 0
        assert orcl["stale"] is False

        # AMD checks (Balanced, Cheap, hydrated theta)
        amd = by_sym["AMD"]
        assert amd["days_until_earnings"] == 12
        assert amd["implied_move_pct"] == 5.2
        assert amd["is_pure_implied"] is True
        assert amd["valuation_vs_history"] == "Cheap"
        assert amd["up_rate_pct"] == 50.0
        assert amd["exceed_rate_pct"] == 100.0  # 7.5 and 5.5 > 5.2
        assert amd["follow_through_pct"] == 50.0
        assert amd["intraday_style"] == "Balanced"
        assert amd["straddle_theta_daily"] is not None and amd["straddle_theta_daily"] < 0
        assert amd["stale"] is False

        # NVDA checks (fallback to total implied, Mean-Rev, explicit theta, STALE=True)
        nvda = by_sym["NVDA"]
        assert nvda["days_until_earnings"] == 12
        assert nvda["implied_move_pct"] == 8.5
        assert nvda["is_pure_implied"] is False
        assert nvda["valuation_vs_history"] == "Fair"
        assert nvda["up_rate_pct"] == 25.0
        assert nvda["exceed_rate_pct"] == 25.0  # only 10.2 > 8.5
        assert nvda["follow_through_pct"] == 33.3  # 1/3 non-Flat ended in & Go
        assert nvda["intraday_style"] == "Mean-Rev"
        assert nvda["straddle_theta_daily"] == pytest.approx(-0.4521)
        assert nvda["stale"] is True

        # AAPL checks (no options, no events)
        aapl = by_sym["AAPL"]
        assert aapl["next_earnings_date"] is None
        assert aapl["days_until_earnings"] is None
        assert aapl["implied_move_pct"] is None
        assert aapl["is_pure_implied"] is False
        assert aapl["valuation_vs_history"] == "N/A"
        assert aapl["up_rate_pct"] is None
        assert aapl["exceed_rate_pct"] is None
        assert aapl["follow_through_pct"] is None
        assert aapl["intraday_style"] == "N/A"
        assert aapl["straddle_theta_daily"] is None
        assert aapl["stale"] is False

        # META checks (past earnings date, Flat Open only -> N/A style, no IV -> theta None)
        meta = by_sym["META"]
        assert meta["days_until_earnings"] == -4
        assert meta["implied_move_pct"] == 3.38
        assert meta["is_pure_implied"] is False
        assert meta["up_rate_pct"] == 100.0
        assert meta["exceed_rate_pct"] == 0.0
        assert meta["follow_through_pct"] is None
        assert meta["intraday_style"] == "N/A"
        assert meta["straddle_theta_daily"] is None
        assert meta["stale"] is False

        # Different quarters bucket returns empty
        resp_q8 = client.get("/api/v1/earnings/screener?quarters=8")
        assert resp_q8.status_code == 200
        assert resp_q8.json()["quarters"] == 8
        assert resp_q8.json()["cached_count"] == 0
        assert resp_q8.json()["items"] == []
    finally:
        app.dependency_overrides.clear()


def test_dashboard_dynamic_open_graph_and_twitter_meta_tags() -> None:
    client = TestClient(app)

    # 1. Valid ticker deep-link
    r_ticker = client.get("/?ticker=nvda&quarters=8")
    assert r_ticker.status_code == 200
    assert "text/html" in r_ticker.headers["content-type"]
    html_nvda = r_ticker.text
    assert '<meta property="og:type" content="website" />' in html_nvda
    assert '<meta property="og:title" content="NVDA Earnings Memory — Colure" />' in html_nvda
    assert (
        '<meta property="og:image" content="http://testserver/api/v1/earnings/NVDA/card.png?quarters=8" />'
        in html_nvda
    )
    assert '<meta name="twitter:card" content="summary_large_image" />' in html_nvda

    # 2. Macro tab deep-link (including custom ticker asset + HTTPS proxy header)
    r_macro = client.get(
        "/?tab=macro&event=cpi&asset=nvda",
        headers={"X-Forwarded-Proto": "https"},
    )
    assert r_macro.status_code == 200
    html_macro = r_macro.text
    assert '<meta property="og:title" content="CPI × NVDA Macro Study — Colure" />' in html_macro
    assert (
        '<meta property="og:image" content="https://testserver/api/v1/macro/CPI/card.png?asset=NVDA" />'
        in html_macro
    )

    # 3. Malicious / XSS query params must fall back to safe default OG tags without reflection
    r_xss = client.get('/?ticker=<script>alert(1)</script>&quarters="><img src=x>')
    assert r_xss.status_code == 200
    html_xss = r_xss.text
    assert "<script>alert(1)</script>" not in html_xss
    assert "<img src=x>" not in html_xss
    assert (
        '<meta property="og:title" content="Colure — Institutional Earnings &amp; Macro Analytics" />'
        in html_xss
    )

    # 4. ?lang=tr appends lang=tr to og:image across Earnings, Macro, and Radar routes
    r_earn_tr = client.get("/earnings/NVDA?quarters=8&lang=tr")
    assert r_earn_tr.status_code == 200
    assert (
        '<meta property="og:image" content="http://testserver/api/v1/earnings/NVDA/card.png?quarters=8&amp;lang=tr" />'
        in r_earn_tr.text
        or '<meta property="og:image" content="http://testserver/api/v1/earnings/NVDA/card.png?quarters=8&lang=tr" />'
        in r_earn_tr.text
    )

    r_macro_tr = client.get("/macro/NFP?asset=SPY&lang=tr")
    assert r_macro_tr.status_code == 200
    assert (
        '<meta property="og:image" content="http://testserver/api/v1/macro/NFP/card.png?asset=SPY&amp;lang=tr" />'
        in r_macro_tr.text
        or '<meta property="og:image" content="http://testserver/api/v1/macro/NFP/card.png?asset=SPY&lang=tr" />'
        in r_macro_tr.text
    )

    r_radar_tr = client.get("/radar?lang=tr")
    assert r_radar_tr.status_code == 200
    assert (
        '<meta property="og:image" content="http://testserver/api/v1/radar/card.png?lang=tr" />'
        in r_radar_tr.text
    )

    r_macro_xss = client.get("/?tab=macro&event=FOMC&asset=<script>alert(2)</script>")
    assert r_macro_xss.status_code == 200
    assert "<script>alert(2)</script>" not in r_macro_xss.text
    assert (
        '<meta property="og:title" content="Colure — Institutional Earnings &amp; Macro Analytics" />'
        in r_macro_xss.text
    )


def test_prewarm_cold_cache_warms_missing_skips_cached_and_handles_errors(tmp_path: Path) -> None:
    cache = SQLiteCache(tmp_path / "prewarm.sqlite3")
    stub = StubEarningsService(cache=cache)
    sleeps: list[float] = []

    # Pre-seed NVDA so prewarm skips it
    stub.get_earnings_report("NVDA", quarters=12)
    assert stub.fetch_calls == 1

    summary = stub.prewarm_cold_cache(
        tickers=("NVDA", "AVGO", "MISSING", "MSFT"),
        quarters=12,
        upcoming_days=60,
        inter_ticker_delay=0.8,
        sleep_fn=sleeps.append,
    )

    assert summary == {"upcoming_warmed": 1, "warmed": 2, "skipped": 1, "failed": 1}
    assert stub.upcoming_calls == 1
    assert stub.fetch_calls == 4  # initial NVDA + AVGO + MISSING + MSFT
    assert sleeps == [0.8, 0.8]  # polite delay between the 3 pending tickers only

    # Second run skips everything with zero sleeps or upstream fetches
    sleeps.clear()
    summary2 = stub.prewarm_cold_cache(
        tickers=("NVDA", "AVGO", "MSFT"),
        quarters=12,
        upcoming_days=60,
        inter_ticker_delay=0.8,
        sleep_fn=sleeps.append,
    )
    assert summary2 == {"upcoming_warmed": 0, "warmed": 0, "skipped": 3, "failed": 0}
    assert stub.upcoming_calls == 1
    assert sleeps == []


def test_earnings_rejects_dot_segment_traversal_tickers(tmp_path: Path) -> None:
    cache = SQLiteCache(tmp_path / "dot_traversal.sqlite3")
    stub = StubEarningsService(cache=cache)
    app.dependency_overrides[get_earnings_service] = lambda: stub
    try:
        client = TestClient(app)
        for bad in ("%2E%2E", "A..B", ".NVDA"):
            resp = client.get(f"/api/v1/earnings/{bad}")
            assert resp.status_code in (400, 404, 422)
    finally:
        app.dependency_overrides.clear()


def test_default_watchlist_100_tickers_and_canonical_sector_mapping() -> None:
    allowed_sectors = {
        "Tech & AI",
        "Semis",
        "Software",
        "Financials",
        "Healthcare",
        "Consumer",
        "Energy & Ind",
        "Fintech & Growth",
    }

    assert len(DEFAULT_WATCHLIST) == 100
    assert len(set(DEFAULT_WATCHLIST)) == 100
    assert set(WATCHLIST_SECTORS.keys()) == set(DEFAULT_WATCHLIST)

    for sym in DEFAULT_WATCHLIST:
        assert sym == sym.strip().upper()
        sector = WATCHLIST_SECTORS[sym]
        assert sector in allowed_sectors
        assert get_ticker_sector(sym) == sector

    # Verify all 8 sectors are populated
    assert set(WATCHLIST_SECTORS.values()) == allowed_sectors

    # Verify spot mappings and "Other" fallback
    assert get_ticker_sector("nvda") == "Tech & AI"
    assert get_ticker_sector(" JPM ") == "Financials"
    assert get_ticker_sector("AVGO") == "Semis"
    assert get_ticker_sector("CRWD") == "Software"
    assert get_ticker_sector("LLY") == "Healthcare"
    assert get_ticker_sector("COST") == "Consumer"
    assert get_ticker_sector("XOM") == "Energy & Ind"
    assert get_ticker_sector("COIN") == "Fintech & Growth"
    assert get_ticker_sector("RKLB") == "Other"
    assert get_ticker_sector("UNKNOWN99") == "Other"


def test_earnings_screener_includes_sector_for_watchlist_and_extra_tickers(tmp_path: Path) -> None:
    from app.services.earnings_service import us_market_today

    today = us_market_today()
    cache = SQLiteCache(tmp_path / "screener_sectors.sqlite3")
    service = EarningsService(cache=cache, ttl_seconds=3600, provider=_ExplodingProvider())

    def _minimal_report(sym: str) -> dict[str, object]:
        return {
            "ticker": sym,
            "as_of": today.isoformat(),
            "spot_price": 100.0,
            "quarters_analyzed": 1,
            "cached": False,
            "summary": {
                "avg_realized_move_pct": 4.2,
                "median_realized_move_pct": 4.2,
                "eps_beat_rate_pct": 100.0,
                "gap_up_count": 1,
                "gap_up_fade_rate_pct": 0.0,
                "gap_down_count": 0,
                "gap_down_bounce_rate_pct": None,
                "avg_drift_5d_pct": 1.0,
                "avg_drift_20d_pct": 2.0,
            },
            "options_implied": None,
            "events": [
                _make_screener_event(earnings_date="2026-11-18", day1_move_pct=4.2, gap_behavior="Gap-Up & Go")
            ],
        }

    for sym in ("NVDA", "JPM", "RKLB"):
        cache.set(f"earnings:{sym}:q12", _minimal_report(sym), ttl_seconds=3600)

    app.dependency_overrides[get_earnings_service] = lambda: service
    try:
        client = TestClient(app)
        resp = client.get("/api/v1/earnings/screener?quarters=12")
        assert resp.status_code == 200
        data = resp.json()
        assert data["watchlist_size"] == 100
        assert data["cached_count"] == 3

        by_sym = {row["ticker"]: row for row in data["items"]}
        assert by_sym["NVDA"]["sector"] == "Tech & AI"
        assert by_sym["JPM"]["sector"] == "Financials"
        assert by_sym["RKLB"]["sector"] == "Other"
    finally:
        app.dependency_overrides.clear()


def test_prewarm_cold_cache_concurrent_workers_and_error_isolation(tmp_path: Path) -> None:
    import threading

    cache = SQLiteCache(tmp_path / "prewarm_concurrent.sqlite3")
    stub = StubEarningsService(cache=cache)
    call_lock = threading.Lock()
    warmed_symbols: list[str] = []
    orig_fetch = stub._fetch_and_compute

    def _thread_safe_fetch(ticker_symbol: str, quarters: int) -> EarningsReportResponse:
        with call_lock:
            warmed_symbols.append(ticker_symbol)
            return orig_fetch(ticker_symbol, quarters)

    stub._fetch_and_compute = _thread_safe_fetch  # type: ignore[method-assign]

    # Pre-seed NVDA so concurrent prewarm skips it
    stub.get_earnings_report("NVDA", quarters=12)
    warmed_symbols.clear()

    summary = stub.prewarm_cold_cache(
        tickers=("NVDA", "JPM", "XOM", "MISSING", "LLY", "COST"),
        quarters=12,
        upcoming_days=60,
        inter_ticker_delay=0.0,
        max_workers=3,
    )

    assert summary == {"upcoming_warmed": 1, "warmed": 4, "skipped": 1, "failed": 1}
    assert set(warmed_symbols) == {"JPM", "XOM", "MISSING", "LLY", "COST"}
    for sym in ("NVDA", "JPM", "XOM", "LLY", "COST"):
        assert cache.get(f"earnings:{sym}:q12") is not None
