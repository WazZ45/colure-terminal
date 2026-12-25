"""Unit & API tests for multi-watchlist CRUD and cache-only enriched earnings summaries."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Iterator

from fastapi.testclient import TestClient
import pytest

from app.api.v1.auth import get_auth_service
from app.api.v1.earnings import get_earnings_service
from app.db.cache import SQLiteCache
from app.db.user_store import UserStore
from app.main import app
from app.middleware.security import reset_rate_limits
from app.services.auth_service import AuthService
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
def wl_env(tmp_path: Path) -> Iterator[tuple[TestClient, UserStore, SQLiteCache, dict[str, str]]]:
    reset_rate_limits()
    store = UserStore(sqlite_path=tmp_path / "users.sqlite3")
    auth_service = AuthService(store=store, session_ttl_days=30)
    cache = SQLiteCache(db_path=tmp_path / "cache.sqlite3")
    dates = _seed_cache(cache)
    earnings_service = EarningsService(
        provider=_FailIfCalledProvider(),  # type: ignore[arg-type]
        cache=cache,
        ttl_seconds=3600,
        stale_while_revalidate=False,
    )
    app.dependency_overrides[get_auth_service] = lambda: auth_service
    app.dependency_overrides[get_earnings_service] = lambda: earnings_service
    try:
        client = TestClient(app)
        yield client, store, cache, dates
    finally:
        app.dependency_overrides.pop(get_auth_service, None)
        app.dependency_overrides.pop(get_earnings_service, None)
        reset_rate_limits()


def _register_client(
    email: str,
    ip: str,
    *,
    guest_tickers: list[str] | None = None,
) -> TestClient:
    c = TestClient(app)
    resp = c.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "display_name": email.split("@")[0],
            "guest_tickers": guest_tickers or [],
            "terms_accepted": True,
        },
        headers={"X-Forwarded-For": ip},
    )
    assert resp.status_code == 201, resp.text
    return c


def test_guest_access_control_and_guest_summary(
    wl_env: tuple[TestClient, UserStore, SQLiteCache, dict[str, str]],
) -> None:
    client, _store, _cache, dates = wl_env

    # Authenticated watchlist endpoints reject guests with 401 + Cache-Control: no-store
    r_list = client.get("/api/v1/watchlists")
    assert r_list.status_code == 401
    assert r_list.headers.get("cache-control") == "no-store"

    assert client.post("/api/v1/watchlists", json={"name": "AI Plays"}).status_code == 401
    assert client.patch("/api/v1/watchlists/fake-id", json={"name": "Renamed"}).status_code == 401
    assert client.delete("/api/v1/watchlists/fake-id").status_code == 401
    assert client.post("/api/v1/watchlists/fake-id/items", json={"ticker": "NVDA"}).status_code == 401
    assert client.patch("/api/v1/watchlists/fake-id/items/NVDA", json={"note": "x"}).status_code == 401
    assert client.delete("/api/v1/watchlists/fake-id/items/NVDA").status_code == 401
    assert client.put("/api/v1/watchlists/fake-id/reorder", json={"tickers": ["NVDA"]}).status_code == 401
    assert client.get("/api/v1/watchlists/fake-id/summary").status_code == 401

    # Guest summary endpoint requires NO auth and is matched before /{watchlist_id}/summary
    r_guest = client.get(
        "/api/v1/watchlists/guest/summary?tickers=nvda,bad..sym,AVGO,NVDA,PLTR,ACME&quarters=12"
    )
    assert r_guest.status_code == 200
    assert r_guest.headers.get("cache-control") == "no-store"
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
    assert avgo["implied_move_pct"] == 5.0  # fallback to total_expiry_implied_move_pct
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
    assert acme["sector"] == "Energy & Ind"  # Nasdaq "Industrials" mapped via get_ticker_sector
    assert acme["spot_price"] == 42.0


def test_guest_summary_caps_at_50_tickers(
    wl_env: tuple[TestClient, UserStore, SQLiteCache, dict[str, str]],
) -> None:
    client, _store, _cache, _dates = wl_env
    raw = ",".join(f"T{i:02d}" for i in range(65))
    resp = client.get(f"/api/v1/watchlists/guest/summary?tickers={raw}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["stats"]["total_tickers"] == 50
    assert len(body["items"]) == 50


def test_watchlist_crud_limits_and_default_protection(
    wl_env: tuple[TestClient, UserStore, SQLiteCache, dict[str, str]],
) -> None:
    _client, store, _cache, _dates = wl_env
    user_client = _register_client("alice@example.com", "203.0.113.50", guest_tickers=["NVDA", "AVGO"])

    # List returns default watchlist with tickers
    r_list = user_client.get("/api/v1/watchlists")
    assert r_list.status_code == 200
    assert r_list.headers.get("cache-control") == "no-store"
    wls = r_list.json()["watchlists"]
    assert len(wls) == 1
    default_wl = wls[0]
    assert default_wl["is_default"] is True
    assert default_wl["name"] == "My Watchlist"
    assert default_wl["item_count"] == 2
    assert default_wl["tickers"] == ["NVDA", "AVGO"]

    # Validation errors on create
    assert user_client.post("/api/v1/watchlists", json={"name": "   "}).status_code == 400
    assert user_client.post("/api/v1/watchlists", json={"name": "A" * 49}).status_code == 400

    # Create custom watchlist (trimmed name, 201)
    r_create = user_client.post("/api/v1/watchlists", json={"name": "  AI Earnings  "})
    assert r_create.status_code == 201
    custom = r_create.json()["watchlist"]
    assert custom["name"] == "AI Earnings"
    assert custom["is_default"] is False
    assert custom["tickers"] == []
    assert custom["item_count"] == 0

    # Rename custom watchlist
    r_rename = user_client.patch(
        f"/api/v1/watchlists/{custom['id']}",
        json={"name": "  Semis & AI  "},
    )
    assert r_rename.status_code == 200
    assert r_rename.json()["watchlist"]["name"] == "Semis & AI"

    # Cannot delete default watchlist -> 400
    r_del_def = user_client.delete(f"/api/v1/watchlists/{default_wl['id']}")
    assert r_del_def.status_code == 400
    assert r_del_def.json()["detail"] == "Default watchlist cannot be deleted."

    # Enforce max 10 watchlists per user (currently 2: default + custom -> add 8 more)
    created_ids = [custom["id"]]
    for idx in range(8):
        r = user_client.post("/api/v1/watchlists", json={"name": f"List {idx + 3}"})
        assert r.status_code == 201
        created_ids.append(r.json()["watchlist"]["id"])

    # 11th watchlist fails with 400
    r_over = user_client.post("/api/v1/watchlists", json={"name": "Too Many"})
    assert r_over.status_code == 400

    # Delete a custom watchlist (with an item to confirm cascade)
    add_r = user_client.post(
        f"/api/v1/watchlists/{custom['id']}/items",
        json={"ticker": "NVDA", "note": "Watch closely"},
    )
    assert add_r.status_code == 201

    r_del = user_client.delete(f"/api/v1/watchlists/{custom['id']}")
    assert r_del.status_code == 200
    assert r_del.json() == {"deleted": True, "id": custom["id"]}

    # Deleting again -> 404
    assert user_client.delete(f"/api/v1/watchlists/{custom['id']}").status_code == 404

    # Auto-ensure default watchlist if all watchlists are somehow missing
    me_user_id = user_client.get("/api/v1/auth/me").json()["user"]["id"]
    with store._connect() as conn:
        store._exec(conn, "DELETE FROM watchlists WHERE user_id = ?", (me_user_id,))
    r_recreated = user_client.get("/api/v1/watchlists")
    assert r_recreated.status_code == 200
    recreated = r_recreated.json()["watchlists"]
    assert len(recreated) == 1
    assert recreated[0]["is_default"] is True


def test_watchlist_items_notes_reorder_limits_and_summary(
    wl_env: tuple[TestClient, UserStore, SQLiteCache, dict[str, str]],
) -> None:
    _client, _store, _cache, dates = wl_env
    user_client = _register_client("bob@example.com", "203.0.113.60")
    wl_id = user_client.post("/api/v1/watchlists", json={"name": "Earnings Focus"}).json()["watchlist"]["id"]

    # Add valid items
    r1 = user_client.post(
        f"/api/v1/watchlists/{wl_id}/items",
        json={"ticker": " nvda ", "note": "  Core AI leader  "},
    )
    assert r1.status_code == 201
    assert r1.json()["item"]["ticker"] == "NVDA"
    assert r1.json()["item"]["note"] == "Core AI leader"
    assert r1.json()["item"]["position"] == 0
    assert r1.json()["tickers"] == ["NVDA"]

    r2 = user_client.post(
        f"/api/v1/watchlists/{wl_id}/items",
        json={"ticker": "avgo", "note": "Semis check"},
    )
    assert r2.status_code == 201
    assert r2.json()["tickers"] == ["NVDA", "AVGO"]

    r3 = user_client.post(
        f"/api/v1/watchlists/{wl_id}/items",
        json={"ticker": "PLTR"},
    )
    assert r3.status_code == 201
    assert r3.json()["tickers"] == ["NVDA", "AVGO", "PLTR"]

    # Re-adding existing ticker without note preserves position & existing note
    r_dup_keep = user_client.post(
        f"/api/v1/watchlists/{wl_id}/items",
        json={"ticker": "NVDA"},
    )
    assert r_dup_keep.status_code == 201
    assert r_dup_keep.json()["item"]["position"] == 0
    assert r_dup_keep.json()["item"]["note"] == "Core AI leader"
    assert r_dup_keep.json()["tickers"] == ["NVDA", "AVGO", "PLTR"]

    # Re-adding existing ticker with explicit note updates note & preserves position
    r_dup_upd = user_client.post(
        f"/api/v1/watchlists/{wl_id}/items",
        json={"ticker": "NVDA", "note": "Updated thesis"},
    )
    assert r_dup_upd.status_code == 201
    assert r_dup_upd.json()["item"]["position"] == 0
    assert r_dup_upd.json()["item"]["note"] == "Updated thesis"

    # Validation errors on ticker & note
    assert user_client.post(f"/api/v1/watchlists/{wl_id}/items", json={"ticker": "BAD..SYM"}).status_code == 400
    assert user_client.post(f"/api/v1/watchlists/{wl_id}/items", json={"ticker": "TOO_LONG_SYM"}).status_code == 400
    assert user_client.post(f"/api/v1/watchlists/{wl_id}/items", json={"ticker": "AAPL", "note": "x" * 241}).status_code == 400

    # PATCH item note and position
    r_patch = user_client.patch(
        f"/api/v1/watchlists/{wl_id}/items/pltr",
        json={"note": "Software momentum", "position": 0},
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["item"]["ticker"] == "PLTR"
    assert r_patch.json()["item"]["note"] == "Software momentum"
    assert r_patch.json()["item"]["position"] == 0

    # PATCH validation & 404
    assert user_client.patch(f"/api/v1/watchlists/{wl_id}/items/PLTR", json={"note": "x" * 241}).status_code == 400
    assert user_client.patch(f"/api/v1/watchlists/{wl_id}/items/PLTR", json={"position": -1}).status_code == 400
    assert user_client.patch(f"/api/v1/watchlists/{wl_id}/items/MSFT", json={"note": "missing"}).status_code == 404

    # PUT reorder: specified order first, unlisted existing kept at end
    r_reord = user_client.put(
        f"/api/v1/watchlists/{wl_id}/reorder",
        json={"tickers": ["AVGO", "UNKNOWN", "NVDA"]},
    )
    assert r_reord.status_code == 200
    assert r_reord.json() == {"tickers": ["AVGO", "NVDA", "PLTR"]}

    # Enriched authenticated summary reflects order, notes, metadata, and cached metrics
    r_sum = user_client.get(f"/api/v1/watchlists/{wl_id}/summary?quarters=12")
    assert r_sum.status_code == 200
    assert r_sum.headers.get("cache-control") == "no-store"
    s = r_sum.json()
    assert s["quarters"] == 12
    assert s["watchlist"]["id"] == wl_id
    assert s["watchlist"]["name"] == "Earnings Focus"
    assert s["watchlist"]["is_default"] is False
    assert s["watchlist"]["item_count"] == 3
    assert [it["ticker"] for it in s["items"]] == ["AVGO", "NVDA", "PLTR"]
    assert s["items"][1]["note"] == "Updated thesis"
    assert s["items"][1]["next_earnings_date"] == dates["d5"]
    assert s["items"][1]["next_earnings_session"] == "AMC"
    assert s["items"][1]["added_at"] != ""
    assert s["stats"]["total_tickers"] == 3
    assert s["stats"]["upcoming_7d"] == 1
    assert s["stats"]["upcoming_30d"] == 2

    # DELETE item compacts list
    r_del_item = user_client.delete(f"/api/v1/watchlists/{wl_id}/items/avgo")
    assert r_del_item.status_code == 200
    assert r_del_item.json() == {"deleted": True, "ticker": "AVGO", "tickers": ["NVDA", "PLTR"]}
    assert user_client.delete(f"/api/v1/watchlists/{wl_id}/items/AVGO").status_code == 404

    # Enforce max 50 items per watchlist (2 already in list -> add 48 more)
    from app.middleware.security import reset_rate_limits

    reset_rate_limits()
    for i in range(48):
        r = user_client.post(f"/api/v1/watchlists/{wl_id}/items", json={"ticker": f"SYM{i:02d}"})
        assert r.status_code == 201
    r_full = user_client.post(f"/api/v1/watchlists/{wl_id}/items", json={"ticker": "OVER50"})
    assert r_full.status_code == 400


def test_cross_user_isolation_and_csrf_protection(
    wl_env: tuple[TestClient, UserStore, SQLiteCache, dict[str, str]],
) -> None:
    _client, _store, _cache, _dates = wl_env
    user_a = _register_client("usera@example.com", "203.0.113.70")
    user_b = _register_client("userb@example.com", "203.0.113.71")

    wl_a = user_a.post("/api/v1/watchlists", json={"name": "User A Secret"}).json()["watchlist"]["id"]
    user_a.post(f"/api/v1/watchlists/{wl_a}/items", json={"ticker": "NVDA", "note": "Private"})

    # User B cannot access or mutate User A's watchlist (404 everywhere)
    assert user_b.patch(f"/api/v1/watchlists/{wl_a}", json={"name": "Hijack"}).status_code == 404
    assert user_b.delete(f"/api/v1/watchlists/{wl_a}").status_code == 404
    assert user_b.post(f"/api/v1/watchlists/{wl_a}/items", json={"ticker": "AAPL"}).status_code == 404
    assert user_b.patch(f"/api/v1/watchlists/{wl_a}/items/NVDA", json={"note": "x"}).status_code == 404
    assert user_b.delete(f"/api/v1/watchlists/{wl_a}/items/NVDA").status_code == 404
    assert user_b.put(f"/api/v1/watchlists/{wl_a}/reorder", json={"tickers": ["NVDA"]}).status_code == 404
    assert user_b.get(f"/api/v1/watchlists/{wl_a}/summary").status_code == 404

    # Cross-origin mutating requests rejected with 403
    evil_headers = {"Origin": "https://evil.example", "Host": "testserver"}
    assert user_a.post("/api/v1/watchlists", json={"name": "X"}, headers=evil_headers).status_code == 403
    assert user_a.patch(f"/api/v1/watchlists/{wl_a}", json={"name": "X"}, headers=evil_headers).status_code == 403
    assert user_a.delete(f"/api/v1/watchlists/{wl_a}", headers=evil_headers).status_code == 403
    assert (
        user_a.post(f"/api/v1/watchlists/{wl_a}/items", json={"ticker": "AAPL"}, headers=evil_headers).status_code
        == 403
    )
    assert (
        user_a.patch(f"/api/v1/watchlists/{wl_a}/items/NVDA", json={"note": "X"}, headers=evil_headers).status_code
        == 403
    )
    assert user_a.delete(f"/api/v1/watchlists/{wl_a}/items/NVDA", headers=evil_headers).status_code == 403
    assert (
        user_a.put(f"/api/v1/watchlists/{wl_a}/reorder", json={"tickers": ["NVDA"]}, headers=evil_headers).status_code
        == 403
    )
