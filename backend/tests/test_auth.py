"""Tests for dual-backend UserStore, cookie-session AuthService, and /api/v1/auth endpoints."""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

from fastapi.testclient import TestClient
import pytest

from app.api.v1.auth import get_auth_service
from app.config import settings
from app.db.user_store import DuplicateEmailError, UserStore
from app.main import app
from app.middleware.security import reset_rate_limits
from app.services.auth_service import AuthService, hash_password, verify_password


@pytest.fixture
def auth_client(tmp_path: Path) -> Iterator[tuple[TestClient, UserStore]]:
    reset_rate_limits()
    store = UserStore(sqlite_path=tmp_path / "test_users.sqlite3")
    service = AuthService(store=store, session_ttl_days=30)
    app.dependency_overrides[get_auth_service] = lambda: service
    try:
        client = TestClient(app)
        yield client, store
    finally:
        app.dependency_overrides.pop(get_auth_service, None)
        reset_rate_limits()


def test_password_hash_and_verify() -> None:
    hashed = hash_password("StrongPass123!")
    assert hashed.startswith("scrypt$16384$8$1$")
    assert verify_password("StrongPass123!", hashed) is True
    assert verify_password("WrongPass123!", hashed) is False
    assert verify_password("StrongPass123!", "malformed-hash") is False
    assert verify_password("StrongPass123!", "") is False


def test_user_store_sqlite_schema_and_postgres_sql_adaptation(tmp_path: Path) -> None:
    store = UserStore(sqlite_path=tmp_path / "store.sqlite3")
    assert store.backend_name == "sqlite"
    assert store._adapt_sql("SELECT * FROM users WHERE email = ?") == "SELECT * FROM users WHERE email = ?"

    # Verify _adapt_sql without opening a network connection to Postgres
    pg_store = object.__new__(UserStore)
    pg_store._is_postgres = True
    assert pg_store.backend_name == "postgres"
    assert (
        pg_store._adapt_sql("SELECT * FROM users WHERE email = ? AND id = ?")
        == "SELECT * FROM users WHERE email = %s AND id = %s"
    )

    now = "2026-12-19T12:00:00+00:00"
    created = store.create_user(
        user_id="u1",
        email="alice@example.com",
        password_hash=hash_password("Password123"),
        display_name="Alice",
        now_iso=now,
        lang="tr",
        theme="dark",
    )
    assert created["email"] == "alice@example.com"

    with pytest.raises(DuplicateEmailError):
        store.create_user(
            user_id="u2",
            email="alice@example.com",
            password_hash=hash_password("Password456"),
            display_name="Alice2",
            now_iso=now,
        )

    watchlists = store.list_watchlists("u1")
    assert len(watchlists) == 1
    assert watchlists[0]["name"] == "My Watchlist"
    assert watchlists[0]["is_default"] is True
    assert watchlists[0]["item_count"] == 0

    tickers = store.replace_default_watchlist_tickers("u1", ["NVDA", "AAPL", "MSFT"], now)
    assert tickers == ["NVDA", "AAPL", "MSFT"]
    assert store.list_watchlists("u1")[0]["item_count"] == 3

    merged = store.merge_default_watchlist_tickers("u1", ["AAPL", "AMD", "META"], now)
    assert merged == ["NVDA", "AAPL", "MSFT", "AMD", "META"]

    prefs = store.upsert_preferences("u1", theme="light", default_quarters=16, now_iso=now)
    assert prefs == {"theme": "light", "lang": "tr", "default_quarters": 16}


def test_me_as_guest_returns_200_unauthenticated(auth_client: tuple[TestClient, UserStore]) -> None:
    client, _store = auth_client
    resp = client.get("/api/v1/auth/me")
    assert resp.status_code == 200
    assert resp.headers.get("cache-control") == "no-store"
    assert resp.json() == {
        "authenticated": False,
        "user": None,
        "preferences": None,
        "pinned_tickers": [],
        "google_oauth_enabled": False,
    }


def test_register_login_sync_and_logout_flow(auth_client: tuple[TestClient, UserStore]) -> None:
    client, store = auth_client

    # Register with guest tickers, TR language, dark theme
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "Trader@Example.com",
            "password": "StrongPassword99",
            "display_name": "Kemal",
            "guest_tickers": ["nvda", "bad ticker!", "AVGO", "NVDA", "BRK.B"],
            "lang": "tr",
            "theme": "dark",
        },
        headers={"X-Forwarded-For": "203.0.113.10"},
    )
    assert reg.status_code == 201
    assert reg.headers.get("cache-control") == "no-store"
    set_cookie = reg.headers.get("set-cookie", "")
    assert f"{settings.session_cookie_name}=" in set_cookie
    assert "httponly" in set_cookie.lower()
    assert "samesite=lax" in set_cookie.lower()

    data = reg.json()
    assert data["authenticated"] is True
    assert data["user"]["email"] == "trader@example.com"
    assert data["user"]["display_name"] == "Kemal"
    assert data["preferences"] == {"theme": "dark", "lang": "tr", "default_quarters": 12}
    assert data["pinned_tickers"] == ["NVDA", "AVGO", "BRK.B"]

    # Duplicate email (case-insensitive) -> 409
    dup = client.post(
        "/api/v1/auth/register",
        json={"email": "TRADER@example.com", "password": "AnotherPassword99"},
        headers={"X-Forwarded-For": "203.0.113.11"},
    )
    assert dup.status_code == 409

    # GET /me returns active session
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["authenticated"] is True
    assert me.json()["user"]["email"] == "trader@example.com"

    # Update preferences & watchlist while signed in
    pref_resp = client.put(
        "/api/v1/auth/preferences",
        json={"theme": "light", "default_quarters": 16},
    )
    assert pref_resp.status_code == 200
    assert pref_resp.json() == {"theme": "light", "lang": "tr", "default_quarters": 16}

    wl_resp = client.put(
        "/api/v1/auth/watchlist",
        json={"tickers": ["MSFT", "META", "MSFT", "bad..sym"]},
    )
    assert wl_resp.status_code == 200
    assert wl_resp.json() == {"pinned_tickers": ["MSFT", "META"]}

    # Logout clears cookie and deletes session from DB
    old_cookie_val = client.cookies.get(settings.session_cookie_name)
    assert old_cookie_val
    logout = client.post("/api/v1/auth/logout")
    assert logout.status_code == 200
    assert logout.json()["authenticated"] is False

    # Mutating endpoints require auth after logout
    assert client.put("/api/v1/auth/preferences", json={"theme": "dark"}).status_code == 401
    assert client.put("/api/v1/auth/watchlist", json={"tickers": ["AAPL"]}).status_code == 401

    # Reusing the revoked raw token fails
    stale_client = TestClient(app)
    stale_client.cookies.set(settings.session_cookie_name, old_cookie_val)
    stale_me = stale_client.get("/api/v1/auth/me")
    assert stale_me.status_code == 200
    assert stale_me.json()["authenticated"] is False

    # Wrong password -> generic 401
    bad_login = client.post(
        "/api/v1/auth/login",
        json={"email": "trader@example.com", "password": "wrong-password"},
        headers={"X-Forwarded-For": "203.0.113.12"},
    )
    assert bad_login.status_code == 401
    assert bad_login.json()["detail"] == "Invalid email or password."

    # Valid login merges guest tickers into existing watchlist
    good_login = client.post(
        "/api/v1/auth/login",
        json={
            "email": "trader@example.com",
            "password": "StrongPassword99",
            "guest_tickers": ["META", "TSLA"],
        },
        headers={"X-Forwarded-For": "203.0.113.13"},
    )
    assert good_login.status_code == 200
    logged = good_login.json()
    assert logged["authenticated"] is True
    assert logged["preferences"] == {"theme": "light", "lang": "tr", "default_quarters": 16}
    assert logged["pinned_tickers"] == ["MSFT", "META", "TSLA"]
    assert store.get_default_watchlist_tickers(logged["user"]["id"]) == ["MSFT", "META", "TSLA"]


def test_register_validation_errors(auth_client: tuple[TestClient, UserStore]) -> None:
    client, _store = auth_client
    bad_email = client.post(
        "/api/v1/auth/register",
        json={"email": "not-an-email", "password": "StrongPassword123"},
        headers={"X-Forwarded-For": "203.0.113.20"},
    )
    assert bad_email.status_code == 400

    short_pwd = client.post(
        "/api/v1/auth/register",
        json={"email": "valid@example.com", "password": "short"},
        headers={"X-Forwarded-For": "203.0.113.21"},
    )
    assert short_pwd.status_code == 400


def test_cross_origin_auth_request_rejected(auth_client: tuple[TestClient, UserStore]) -> None:
    client, _store = auth_client
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": "a@example.com", "password": "Password123"},
        headers={"Origin": "https://evil.example", "Host": "testserver"},
    )
    assert resp.status_code == 403


def test_auth_login_rate_limit_burst(auth_client: tuple[TestClient, UserStore]) -> None:
    client, _store = auth_client
    ip_header = {"X-Forwarded-For": "198.51.100.222"}
    for _ in range(15):
        resp = client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.com", "password": "Password123"},
            headers=ip_header,
        )
        assert resp.status_code == 401

    blocked = client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "password": "Password123"},
        headers=ip_header,
    )
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1


def test_load_dotenv_and_neon_url_normalization(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.config import _load_dotenv
    from app.db.user_store import _normalize_postgres_url

    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            [
                "# comment line",
                "",
                'CATALYST_TEST_QUOTED="hello world"',
                "CATALYST_TEST_SINGLE='single-val'",
                "CATALYST_TEST_EXISTING=from_file",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.delenv("CATALYST_TEST_QUOTED", raising=False)
    monkeypatch.delenv("CATALYST_TEST_SINGLE", raising=False)
    monkeypatch.setenv("CATALYST_TEST_EXISTING", "from_os")

    _load_dotenv(env_file)

    import os

    assert os.environ["CATALYST_TEST_QUOTED"] == "hello world"
    assert os.environ["CATALYST_TEST_SINGLE"] == "single-val"
    assert os.environ["CATALYST_TEST_EXISTING"] == "from_os"

    # Neon host gets postgresql:// and sslmode=require
    assert (
        _normalize_postgres_url("postgres://u:p@ep-cool.us-east-2.aws.neon.tech/neondb")
        == "postgresql://u:p@ep-cool.us-east-2.aws.neon.tech/neondb?sslmode=require"
    )
    # Existing sslmode & channel_binding preserved
    full_url = "postgresql://u:p@ep-cool.aws.neon.tech/neondb?sslmode=require&channel_binding=require"
    assert _normalize_postgres_url(full_url) == full_url
    # Localhost left untouched
    assert (
        _normalize_postgres_url("postgresql://u:p@localhost:5432/catalyst")
        == "postgresql://u:p@localhost:5432/catalyst"
    )


def test_user_store_ping_sqlite(tmp_path: Path) -> None:
    store = UserStore(sqlite_path=tmp_path / "ping.sqlite3")
    res = store.ping()
    assert res["backend"] == "sqlite"
    assert res["ok"] is True
    assert set(res["tables"]) == {
        "users",
        "sessions",
        "user_preferences",
        "watchlists",
        "watchlist_items",
    }


def test_account_export_delete_and_hardened_csrf(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.api.v1 import auth as auth_module
    from app.services.auth_service import AuthService

    monkeypatch.setenv("CATALYST_DISABLE_RATE_LIMIT", "1")
    store = UserStore(sqlite_path=tmp_path / "compliance.sqlite3")
    service = AuthService(store=store)
    app.dependency_overrides[auth_module.get_auth_service] = lambda: service

    try:
        client = TestClient(app)

        # Guest cannot export or delete
        assert client.get("/api/v1/auth/export").status_code == 401
        assert client.post("/api/v1/auth/delete-account", json={"password": "Password123"}).status_code == 401

        # Hardened CSRF: Sec-Fetch-Site: cross-site and mismatched Referer rejected
        r_sfs = client.post(
            "/api/v1/auth/register",
            json={"email": "csrf@example.com", "password": "Password123"},
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        assert r_sfs.status_code == 403

        r_ref = client.post(
            "/api/v1/auth/register",
            json={"email": "csrf@example.com", "password": "Password123"},
            headers={"Referer": "https://evil.example/attack"},
        )
        assert r_ref.status_code == 403

        # Register & verify export (must exclude password_hash)
        r_reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "kvkk@example.com",
                "password": "StrongPassword123",
                "display_name": "Deniz",
                "guest_tickers": ["NVDA", "AAPL"],
                "lang": "tr",
                "theme": "dark",
            },
        )
        assert r_reg.status_code == 201

        r_exp = client.get("/api/v1/auth/export")
        assert r_exp.status_code == 200
        assert r_exp.headers.get("cache-control") == "no-store"
        assert "attachment;" in (r_exp.headers.get("content-disposition") or "").lower()
        exp = r_exp.json()
        assert exp["service"] == "Colure"
        assert exp["profile"]["email"] == "kvkk@example.com"
        assert exp["preferences"]["lang"] == "tr"
        assert exp["preferences"]["theme"] == "dark"
        assert "password_hash" not in r_exp.text
        wl_tickers = [it["ticker"] for it in exp["watchlists"][0]["items"]]
        assert wl_tickers == ["NVDA", "AAPL"]

        # Wrong password cannot delete account
        r_bad_del = client.post("/api/v1/auth/delete-account", json={"password": "WrongPassword!"})
        assert r_bad_del.status_code == 401
        assert client.get("/api/v1/auth/me").json()["authenticated"] is True

        # Valid password permanently deletes account & clears session
        r_del = client.post("/api/v1/auth/delete-account", json={"password": "StrongPassword123"})
        assert r_del.status_code == 200
        assert r_del.json()["authenticated"] is False
        assert client.get("/api/v1/auth/me").json()["authenticated"] is False

        # Cannot log in with deleted credentials
        r_login = client.post(
            "/api/v1/auth/login",
            json={"email": "kvkk@example.com", "password": "StrongPassword123"},
        )
        assert r_login.status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_google_oauth_flow_account_creation_linking_and_security(
    auth_client: tuple[TestClient, UserStore],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify Google OAuth 2.0 flag, state CSRF check, open-redirect guard, signup & email linking."""
    from urllib.parse import parse_qs, urlsplit

    from app.services.google_oauth import GoogleUserInfo

    client, _store = auth_client

    # 1. Disabled by default when env vars are unset
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)
    assert client.get("/api/v1/auth/me").json()["google_oauth_enabled"] is False

    r_unconf = client.get("/api/v1/auth/google/start?next=/radar", follow_redirects=False)
    assert r_unconf.status_code == 302
    assert "auth_error=google_unconfigured" in r_unconf.headers["location"]

    # 2. Enabled when env vars are set
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-secret")
    assert client.get("/api/v1/auth/me").json()["google_oauth_enabled"] is True

    # Open-redirect payload in `next` is sanitized to "/"
    r_start = client.get(
        "/api/v1/auth/google/start?next=https://evil.example/phish&lang=tr&theme=dark",
        follow_redirects=False,
    )
    assert r_start.status_code == 302
    loc = r_start.headers["location"]
    assert loc.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert "colure_oauth_state" in r_start.cookies

    # 3. Invalid state is rejected
    r_bad_state = client.get(
        "/api/v1/auth/google/callback?code=abc&state=wrong-state",
        follow_redirects=False,
    )
    assert r_bad_state.status_code == 302
    assert "auth_error=google_state" in r_bad_state.headers["location"]

    # 4. Cancelled consent redirects safely
    r_cancel = client.get(
        "/api/v1/auth/google/callback?error=access_denied",
        follow_redirects=False,
    )
    assert r_cancel.status_code == 302
    assert "auth_error=google_cancelled" in r_cancel.headers["location"]

    # 5. Valid callback creates new user & starts authenticated session
    monkeypatch.setattr(
        "app.api.v1.auth.exchange_google_code_for_userinfo",
        lambda **_kwargs: GoogleUserInfo(
            sub="google-sub-123",
            email="oauth-user@example.com",
            name="OAuth Trader",
            email_verified=True,
        ),
    )
    r_start2 = client.get(
        "/api/v1/auth/google/start?next=/radar&lang=tr&theme=dark",
        follow_redirects=False,
    )
    state2 = parse_qs(urlsplit(r_start2.headers["location"]).query)["state"][0]
    r_cb = client.get(
        f"/api/v1/auth/google/callback?code=good-code&state={state2}",
        follow_redirects=False,
    )
    assert r_cb.status_code == 302
    assert r_cb.headers["location"] == "/radar?auth_provider=google"
    assert "catalyst_session" in r_cb.cookies

    me = client.get("/api/v1/auth/me").json()
    assert me["authenticated"] is True
    assert me["user"]["email"] == "oauth-user@example.com"
    assert me["user"]["display_name"] == "OAuth Trader"
    assert me["preferences"]["lang"] == "tr"
    assert me["preferences"]["theme"] == "dark"

    # 6. Second callback with same verified email links to existing user without error
    client.post("/api/v1/auth/logout")
    r_start3 = client.get("/api/v1/auth/google/start?next=/screener", follow_redirects=False)
    state3 = parse_qs(urlsplit(r_start3.headers["location"]).query)["state"][0]
    r_cb2 = client.get(
        f"/api/v1/auth/google/callback?code=good-code-2&state={state3}",
        follow_redirects=False,
    )
    assert r_cb2.status_code == 302
    assert r_cb2.headers["location"] == "/screener?auth_provider=google"
    me2 = client.get("/api/v1/auth/me").json()
    assert me2["authenticated"] is True
    assert me2["user"]["id"] == me["user"]["id"]

    # Static UI & EN/TR i18n parity check
    static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    i18n_js = (static_dir / "js" / "i18n.js").read_text(encoding="utf-8")
    assert 'id="auth-google-section"' in index_html
    assert 'id="auth-google-btn"' in index_html
    for key in (
        '"auth.continue_google":',
        '"auth.or_divider":',
        '"auth.toast_google_signed_in":',
        '"auth.err_google_cancelled":',
        '"auth.err_google_state":',
        '"auth.err_google_unconfigured":',
        '"auth.err_google_failed":',
    ):
        assert i18n_js.count(key) >= 2, f"Expected EN & TR entries for {key}"
