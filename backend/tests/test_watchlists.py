"""Unit & API tests for zero-account guest watchlist enriched earnings summaries."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Iterator

from fastapi.testclient import TestClient
import pytest

from app.api.v1.earnings import get_earnings_service
from app.db.cache import SQLiteCache
from app.main import app
from app.middleware.security import reset_rate_limits
from app.services.earnings_service import (
    DEFAULT_WATCHLIST,
    MARKET_DIRECTORY_CACHE_KEY,
    EarningsService,
    us_market_today,
)


class _FailIfCalledProvider:
    """Stub provider that fails immediately if any live upstream fetch is attempted."""

    supports_fast_upcoming_lookup = False

    def get_daily_bars(self, *_args, **_kwargs):
        raise AssertionError("Watchlist summary must never call provider.get_daily_bars")

    def get_earnings_dates(self, *_args, **_kwargs):
        raise AssertionError("Watchlist summary must never call provider.get_earnings_dates")

    def get_options_expirations(self, *_args, **_kwargs):
        raise AssertionError("Watchlist summary must never call provider.get_options_expirations")

    def get_option_chain(self, *_args, **_kwargs):
        raise AssertionError("Watchlist summary must never call provider.get_option_chain")


def _seed_cache(cache: SQLiteCache) -> dict[str, str]:
    today = us_market_today()
    d5 = (today + timedelta(days=5)).isoformat()
    d20 = (today + timedelta(days=20)).isoformat()
    d65 = (today + timedelta(days=65)).isoformat()

    cache.set(
        MARKET_DIRECTORY_CACHE_KEY,
        {
            "NVDA": {
                "name": "NVIDIA Corporation",
                "px": 141.22,
                "chg": 11.75,
                "mc": 3450000.0,
                "vol": 85000000,
                "sec": "Technology",
            },
            "AVGO": {
                "name": "Broadcom Inc.",
                "px": 182.5,
                "chg": -1.4,
                "mc": 850000.0,
                "vol": 21000000,
                "sec": "Technology",
            },
            "PLTR": {
                "name": "Palantir Technologies Inc.",
                "px": 74.1,
                "chg": 3.25,
                "mc": 165000.0,
                "vol": 42000000,
                "sec": "Technology",
            },
            "ACME": {
                "name": "Acme Industrial Corp",
                "px": 42.0,
                "chg": 0.5,
                "mc": 1200.0,
                "vol": 300000,
                "sec": "Industrials",
            },
        },
        ttl_seconds=3600,
    )

    cache.set(
        "earnings:NVDA:q12",
        {
            "ticker": "NVDA",
            "company_name": "NVIDIA Corporation",
            "as_of": today.isoformat(),
            "spot_price": 141.22,
            "quarters_analyzed": 12,
            "cached": True,
            "summary": {
                "avg_realized_move_pct": 7.1,
                "median_realized_move_pct": 6.4,
                "eps_beat_rate_pct": 91.7,
                "avg_drift_5d_pct": 2.3,
                "gap_up_count": 8,
                "gap_up_fade_rate_pct": 25.0,
            },
            "options_implied": {
                "spot_price": 141.22,
                "next_earnings_date": d5,
                "selected_expiry": d5,
                "dte_days": 5,
                "is_earnings_expiry": True,
                "atm_strike": 141.0,
                "call_mid": 6.0,
                "put_mid": 5.8,
                "straddle_price": 11.8,
                "straddle_pct": 8.36,
                "total_expiry_implied_move_pct": 8.1,
                "pure_earnings_implied_move_pct": 7.8,
                "valuation_vs_history": "Fair",
                "note": "ok",
            },
            "events": [],
        },
        ttl_seconds=3600,
    )

    cache.set(
        "earnings:AVGO:q12",
        {
            "ticker": "AVGO",
            "company_name": "Broadcom Inc.",
            "as_of": today.isoformat(),
            "spot_price": 182.5,
            "quarters_analyzed": 12,
            "cached": True,
            "summary": {
                "avg_realized_move_pct": 4.5,
                "median_realized_move_pct": 4.1,
                "eps_beat_rate_pct": 65.3,
                "avg_drift_5d_pct": -0.8,
                "gap_up_count": 5,
                "gap_up_fade_rate_pct": 40.0,
            },
            "options_implied": {
                "spot_price": 182.5,
                "next_earnings_date": d20,
                "selected_expiry": d20,
                "dte_days": 20,
                "is_earnings_expiry": True,
                "atm_strike": 182.5,
                "call_mid": 5.0,
                "put_mid": 4.8,
                "straddle_price": 9.8,
                "straddle_pct": 5.37,
                "total_expiry_implied_move_pct": 5.0,
                "pure_earnings_implied_move_pct": None,
                "valuation_vs_history": "Fair",
                "note": "fallback total expiry",
            },
            "events": [],
        },
        ttl_seconds=3600,
    )

    cache.set(
        f"upcoming:d60:w{len(DEFAULT_WATCHLIST)}",
        {
            "as_of": today.isoformat(),
            "window_days": 60,
            "watchlist_size": len(DEFAULT_WATCHLIST),
            "cached": True,
            "items": [
                {
                    "ticker": "NVDA",
                    "earnings_date": d5,
                    "session": "AMC",
                    "days_until": 5,
                    "eps_estimate": 0.92,
                },
                {
                    "ticker": "PLTR",
                    "earnings_date": d65,
                    "session": "BMO",
                    "days_until": 65,
                    "eps_estimate": 0.14,
                },
            ],
        },
        ttl_seconds=3600,
    )

    return {"d5": d5, "d20": d20, "d65": d65}


@pytest.fixture
def wl_env(tmp_path: Path) -> Iterator[tuple[TestClient, SQLiteCache, dict[str, str]]]:
    reset_rate_limits()
    cache = SQLiteCache(db_path=tmp_path / "cache.sqlite3")
    dates = _seed_cache(cache)
    earnings_service = EarningsService(
        provider=_FailIfCalledProvider(),  # type: ignore[arg-type]
        cache=cache,
        ttl_seconds=3600,
        stale_while_revalidate=False,
    )
    app.dependency_overrides[get_earnings_service] = lambda: earnings_service
    try:
        client = TestClient(app)
        yield client, cache, dates
    finally:
        app.dependency_overrides.pop(get_earnings_service, None)
        reset_rate_limits()


def test_guest_summary_and_removed_auth_routes(
    wl_env: tuple[TestClient, SQLiteCache, dict[str, str]],
) -> None:
    client, _cache, dates = wl_env

    # Removed auth & authenticated watchlist CRUD endpoints return 404 with zero cookies
    for method, url in (
        ("GET", "/api/v1/auth/me"),
        ("POST", "/api/v1/auth/register"),
        ("POST", "/api/v1/auth/login"),
        ("POST", "/api/v1/auth/delete-account"),
        ("GET", "/api/v1/auth/google/start"),
        ("GET", "/api/v1/watchlists"),
        ("POST", "/api/v1/watchlists"),
        ("GET", "/api/v1/watchlists/fake-id/summary"),
        ("PATCH", "/api/v1/watchlists/fake-id"),
        ("DELETE", "/api/v1/watchlists/fake-id"),
    ):
        resp = client.request(method, url, follow_redirects=False)
        assert resp.status_code == 404, f"Expected 404 for {method} {url}, got {resp.status_code}"
        assert "set-cookie" not in {k.lower() for k in resp.headers}

    # Guest summary endpoint requires NO auth and sets zero cookies
    r_guest = client.get(
        "/api/v1/watchlists/guest/summary?tickers=nvda,bad..sym,AVGO,NVDA,PLTR,ACME&quarters=12"
    )
    assert r_guest.status_code == 200
    assert r_guest.headers.get("cache-control") == "no-store"
    assert "set-cookie" not in {k.lower() for k in r_guest.headers}
    body = r_guest.json()
    assert body["quarters"] == 12
    assert body["watchlist"] is None
    assert body["stats"]["total_tickers"] == 4
    assert body["stats"]["upcoming_7d"] == 1
    assert body["stats"]["upcoming_30d"] == 2
    assert body["stats"]["avg_implied_move_pct"] == 6.4
    assert body["stats"]["avg_realized_move_pct"] == 5.8
    assert body["stats"]["avg_beat_rate_pct"] == 78.5

    items = body["items"]
    assert [it["ticker"] for it in items] == ["NVDA", "AVGO", "PLTR", "ACME"]

    nvda = items[0]
    assert nvda["company_name"] == "NVIDIA Corporation"
    assert nvda["sector"] == "Tech & AI"
    assert nvda["note"] == ""
    assert nvda["position"] == 0
    assert nvda["added_at"] == ""
    assert nvda["spot_price"] == 141.22
    assert nvda["change_pct"] == 11.75
    assert nvda["market_cap_musd"] == 3450000.0
    assert nvda["next_earnings_date"] == dates["d5"]
    assert nvda["next_earnings_session"] == "AMC"
    assert nvda["days_until_earnings"] == 5
    assert nvda["implied_move_pct"] == 7.8
    assert nvda["avg_realized_move_pct"] == 7.1
    assert nvda["median_realized_move_pct"] == 6.4
    assert nvda["implied_vs_realized_ratio"] == 1.1
    assert nvda["beat_rate_pct"] == 91.7
    assert nvda["avg_drift_5d_pct"] == 2.3
    assert nvda["has_cached_study"] is True

    avgo = items[1]
    assert avgo["sector"] == "Semis"
    assert avgo["implied_move_pct"] == 5.0
    assert avgo["next_earnings_date"] == dates["d20"]
    assert avgo["days_until_earnings"] == 20
    assert avgo["has_cached_study"] is True

    pltr = items[2]
    assert pltr["has_cached_study"] is False
    assert pltr["spot_price"] == 74.1
    assert pltr["next_earnings_date"] == dates["d65"]
    assert pltr["next_earnings_session"] == "BMO"
    assert pltr["days_until_earnings"] == 65

    acme = items[3]
    assert acme["has_cached_study"] is False
    assert acme["sector"] == "Energy & Ind"
    assert acme["spot_price"] == 42.0


def test_guest_summary_caps_at_50_tickers(
    wl_env: tuple[TestClient, SQLiteCache, dict[str, str]],
) -> None:
    client, _cache, _dates = wl_env
    raw = ",".join(f"T{i:02d}" for i in range(65))
    resp = client.get(f"/api/v1/watchlists/guest/summary?tickers={raw}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["stats"]["total_tickers"] == 50
    assert len(body["items"]) == 50
