"""FastAPI endpoint & SQLite cache behavior tests (no external network calls)."""

from __future__ import annotations

from datetime import date, timedelta
import math
from pathlib import Path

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
from app.services.earnings_service import EarningsService, TickerNotFoundError
from app.services.providers import OptionChainData, OptionContract
from app.services.rust_bridge import get_rust_engine


class StubEarningsService(EarningsService):
    """Subclass overriding network fetch so API + SQLite cache run deterministically."""

    def __init__(self, cache: SQLiteCache) -> None:
        super().__init__(cache=cache, ttl_seconds=3600)
        self.fetch_calls = 0
        self.upcoming_calls = 0

    def _fetch_upcoming_calendar(self, days: int, watchlist: tuple[str, ...]) -> UpcomingEarningsResponse:
        self.upcoming_calls += 1
        return UpcomingEarningsResponse(
            as_of="2026-12-08",
            window_days=days,
            watchlist_size=len(watchlist),
            cached=False,
            items=[
                UpcomingEarningsItem(
                    ticker="ORCL",
                    earnings_date="2026-12-10",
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
            "next_earnings_date": "2026-12-20",
            "selected_expiry": "2026-12-24",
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
