"""Tests for dual-backend UserStore, cookie-session AuthService, and /api/v1/auth endpoints."""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

from fastapi.testclient import TestClient
import pytest

from app.api.v1.auth import get_auth_service
from app.config import settings
from app.db.user_store import DuplicateEmailError, UserStore
from app.api.v1.legal_pages import CURRENT_LEGAL_VERSION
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
        "accounts_enabled": True,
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
            "terms_accepted": True,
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
        json={"email": "TRADER@example.com", "password": "AnotherPassword99", "terms_accepted": True},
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
    missing_consent = client.post(
        "/api/v1/auth/register",
        json={"email": "noconsent@example.com", "password": "StrongPassword123"},
        headers={"X-Forwarded-For": "203.0.113.19"},
    )
    assert missing_consent.status_code == 400

    false_consent = client.post(
        "/api/v1/auth/register",
        json={
            "email": "falseconsent@example.com",
            "password": "StrongPassword123",
            "terms_accepted": False,
        },
        headers={"X-Forwarded-For": "203.0.113.18"},
    )
    assert false_consent.status_code == 400
    assert _store.get_user_by_email("noconsent@example.com") is None
    assert _store.get_user_by_email("falseconsent@example.com") is None

    bad_email = client.post(
        "/api/v1/auth/register",
        json={"email": "not-an-email", "password": "StrongPassword123", "terms_accepted": True},
        headers={"X-Forwarded-For": "203.0.113.20"},
    )
    assert bad_email.status_code == 400

    short_pwd = client.post(
        "/api/v1/auth/register",
        json={"email": "valid@example.com", "password": "short", "terms_accepted": True},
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
        "password_reset_tokens",
        "email_verification_tokens",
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
                "terms_accepted": True,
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
        assert "token_hash" not in r_exp.text
        assert isinstance(exp.get("sessions"), list) and len(exp["sessions"]) >= 1
        assert set(exp["sessions"][0].keys()) == {"created_at", "expires_at", "user_agent"}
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

    # 5a. New Google user WITHOUT terms_accepted=1 is redirected with google_consent_required
    monkeypatch.setattr(
        "app.api.v1.auth.exchange_google_code_for_userinfo",
        lambda **_kwargs: GoogleUserInfo(
            sub="google-sub-123",
            email="oauth-user@example.com",
            name="OAuth Trader",
            email_verified=True,
        ),
    )
    r_start_nc = client.get(
        "/api/v1/auth/google/start?next=/radar&lang=tr&theme=dark",
        follow_redirects=False,
    )
    state_nc = parse_qs(urlsplit(r_start_nc.headers["location"]).query)["state"][0]
    r_cb_nc = client.get(
        f"/api/v1/auth/google/callback?code=good-code&state={state_nc}",
        follow_redirects=False,
    )
    assert r_cb_nc.status_code == 302
    assert r_cb_nc.headers["location"] == "/radar?auth_error=google_consent_required"
    assert _store.get_user_by_email("oauth-user@example.com") is None

    # 5b. Valid callback WITH terms_accepted=1 creates new user & starts authenticated session
    r_start2 = client.get(
        "/api/v1/auth/google/start?next=/radar&lang=tr&theme=dark&terms_accepted=1",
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


def test_google_oauth_pkce_and_signed_state_cookie_security(
    auth_client: tuple[TestClient, UserStore],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify PKCE S256 challenge/verifier forwarding and HMAC-signed OAuth state cookie enforcement."""
    import base64
    import hashlib
    import json
    import time
    from urllib.parse import parse_qs, urlsplit

    from app.services.google_oauth import (
        GoogleUserInfo,
        resolve_oauth_state_secret,
        sign_oauth_state_payload,
        verify_oauth_state_payload,
    )

    client, _store = auth_client
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret")
    monkeypatch.delenv("OAUTH_STATE_SECRET", raising=False)
    assert resolve_oauth_state_secret("test-client-secret") == "test-client-secret"

    monkeypatch.setenv("OAUTH_STATE_SECRET", "dedicated-hmac-secret")
    assert resolve_oauth_state_secret("test-client-secret") == "dedicated-hmac-secret"

    captured_verifiers: list[str | None] = []

    def _fake_exchange(**kwargs):
        captured_verifiers.append(kwargs.get("code_verifier"))
        return GoogleUserInfo(
            sub="pkce-sub-1",
            email="pkce-user@example.com",
            name="PKCE User",
            email_verified=True,
        )

    monkeypatch.setattr("app.api.v1.auth.exchange_google_code_for_userinfo", _fake_exchange)

    r_start = client.get("/api/v1/auth/google/start?next=/radar&terms_accepted=1", follow_redirects=False)
    assert r_start.status_code == 302
    query = parse_qs(urlsplit(r_start.headers["location"]).query)
    state = query["state"][0]
    challenge = query["code_challenge"][0]
    assert query["code_challenge_method"] == ["S256"]
    assert challenge

    raw_cookie = r_start.cookies.get("colure_oauth_state")
    assert raw_cookie and "." in raw_cookie

    # 1. Tampered cookie body is rejected
    body_b64, sig = raw_cookie.split(".", 1)
    tampered_body = base64.urlsafe_b64encode(
        json.dumps({"state": state, "next": "/evil", "iat": str(int(time.time()))}).encode("utf-8")
    ).decode("ascii").rstrip("=")
    client.cookies.set("colure_oauth_state", f"{tampered_body}.{sig}", path="/api/v1/auth/google")
    r_tampered = client.get(
        f"/api/v1/auth/google/callback?code=abc&state={state}",
        follow_redirects=False,
    )
    assert r_tampered.status_code == 302
    assert "auth_error=google_state" in r_tampered.headers["location"]
    assert not captured_verifiers

    # 2. Unsigned legacy JSON cookie is rejected
    unsigned = base64.urlsafe_b64encode(json.dumps({"state": state, "next": "/"}).encode("utf-8")).decode("ascii").rstrip("=")
    client.cookies.set("colure_oauth_state", unsigned, path="/api/v1/auth/google")
    r_unsigned = client.get(
        f"/api/v1/auth/google/callback?code=abc&state={state}",
        follow_redirects=False,
    )
    assert r_unsigned.status_code == 302
    assert "auth_error=google_state" in r_unsigned.headers["location"]
    assert not captured_verifiers

    # 3. Expired signed cookie is rejected
    real_time = time.time
    monkeypatch.setattr("app.services.google_oauth.time.time", lambda: real_time() - 700)
    expired_cookie = sign_oauth_state_payload({"state": state, "next": "/radar"}, "dedicated-hmac-secret")
    monkeypatch.setattr("app.services.google_oauth.time.time", real_time)
    assert verify_oauth_state_payload(expired_cookie, "dedicated-hmac-secret", max_age_seconds=600) == {}
    client.cookies.set("colure_oauth_state", expired_cookie, path="/api/v1/auth/google")
    r_expired = client.get(
        f"/api/v1/auth/google/callback?code=abc&state={state}",
        follow_redirects=False,
    )
    assert r_expired.status_code == 302
    assert "auth_error=google_state" in r_expired.headers["location"]
    assert not captured_verifiers

    # 4. Valid signed cookie forwards matching PKCE code_verifier
    client.cookies.set("colure_oauth_state", f"{body_b64}.{sig}", path="/api/v1/auth/google")
    r_ok = client.get(
        f"/api/v1/auth/google/callback?code=good-code&state={state}",
        follow_redirects=False,
    )
    assert r_ok.status_code == 302
    assert r_ok.headers["location"] == "/radar?auth_provider=google"
    assert len(captured_verifiers) == 1
    verifier = captured_verifiers[0]
    assert verifier
    expected_challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .decode("ascii")
        .rstrip("=")
    )
    assert expected_challenge == challenge


def test_oauth_passwordless_user_delete_and_set_password_flow(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify OAuth passwordless metadata, email-confirmed deletion, and initial password setup."""
    from urllib.parse import parse_qs, urlsplit

    from app.services.google_oauth import GoogleUserInfo

    monkeypatch.setenv("CATALYST_DISABLE_RATE_LIMIT", "1")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-secret")
    store = UserStore(sqlite_path=tmp_path / "oauth_pwless.sqlite3")
    service = AuthService(store=store)
    app.dependency_overrides[get_auth_service] = lambda: service

    try:
        client = TestClient(app)

        def _sign_in_google(email: str, name: str) -> None:
            monkeypatch.setattr(
                "app.api.v1.auth.exchange_google_code_for_userinfo",
                lambda **_kwargs: GoogleUserInfo(
                    sub=f"sub-{email}",
                    email=email,
                    name=name,
                    email_verified=True,
                ),
            )
            r_start = client.get("/api/v1/auth/google/start?next=/&terms_accepted=1", follow_redirects=False)
            state = parse_qs(urlsplit(r_start.headers["location"]).query)["state"][0]
            r_cb = client.get(
                f"/api/v1/auth/google/callback?code=c&state={state}",
                follow_redirects=False,
            )
            assert r_cb.status_code == 302
            assert "auth_provider=google" in r_cb.headers["location"]

        # Flow A: passwordless deletion via confirm_email
        _sign_in_google("delete-oauth@example.com", "OAuth Delete")
        me = client.get("/api/v1/auth/me").json()
        assert me["user"]["auth_provider"] == "google"
        assert me["user"]["has_password"] is False
        assert me["user"]["email_verified"] is True

        export_data = client.get("/api/v1/auth/export").json()
        assert export_data["profile"]["auth_provider"] == "google"
        assert export_data["profile"]["has_password"] is False
        assert export_data["profile"]["email_verified"] is True
        assert export_data["profile"]["email_verified_at"]
        assert export_data["profile"]["terms_accepted_at"]
        assert export_data["profile"]["legal_version"] == CURRENT_LEGAL_VERSION
        assert "password_hash" not in str(export_data)
        assert "token_hash" not in str(export_data)
        assert isinstance(export_data.get("sessions"), list) and len(export_data["sessions"]) >= 1
        assert set(export_data["sessions"][0].keys()) == {"created_at", "expires_at", "user_agent"}

        # Wrong or empty confirm_email rejected with 400
        assert client.post("/api/v1/auth/delete-account", json={"confirm_email": ""}).status_code == 400
        assert client.post("/api/v1/auth/delete-account", json={"confirm_email": "wrong@example.com"}).status_code == 400
        assert client.get("/api/v1/auth/me").json()["authenticated"] is True

        # Matching email (case-insensitive) deletes passwordless account
        r_del = client.post(
            "/api/v1/auth/delete-account",
            json={"confirm_email": "DELETE-OAUTH@example.com"},
        )
        assert r_del.status_code == 200
        assert r_del.json()["authenticated"] is False
        assert client.get("/api/v1/auth/me").json()["authenticated"] is False

        # Flow B: OAuth user sets password via /change-password with empty current_password
        _sign_in_google("setpw-oauth@example.com", "OAuth SetPw")
        assert client.get("/api/v1/auth/me").json()["user"]["has_password"] is False
        r_set = client.post(
            "/api/v1/auth/change-password",
            json={"current_password": "", "new_password": "BrandNewPassword123!"},
        )
        assert r_set.status_code == 200
        assert client.get("/api/v1/auth/me").json()["user"]["has_password"] is True

        # Password login now works
        client.post("/api/v1/auth/logout")
        assert client.post(
            "/api/v1/auth/login",
            json={"email": "setpw-oauth@example.com", "password": "BrandNewPassword123!"},
        ).status_code == 200

        # Once has_password is True, confirm_email alone cannot delete; password is required
        assert client.post(
            "/api/v1/auth/delete-account",
            json={"confirm_email": "setpw-oauth@example.com"},
        ).status_code == 401
        assert client.post(
            "/api/v1/auth/delete-account",
            json={"password": "BrandNewPassword123!"},
        ).status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_email_verification_lifecycle_and_non_blocking_registration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify non-blocking registration verification mail, verify/replay/expiry/resend, and Google auto-verify."""
    import sqlite3
    from datetime import datetime, timedelta, timezone
    from urllib.parse import parse_qs, urlsplit

    from app.services.auth_service import hash_session_token
    from app.services.google_oauth import GoogleUserInfo
    from app.services.mailer import Mailer, MailerError

    class _VerifyCapturingMailer(Mailer):
        def __init__(self) -> None:
            super().__init__(public_base_url="https://colureterminal.com")
            self.sent: list[dict[str, str | int]] = []
            self.fail_next = False

        def send_verification_email(self, *, to_email: str, verify_token: str, ttl_hours: int = 24):
            if self.fail_next:
                self.fail_next = False
                raise MailerError("Simulated mail outage")
            self.sent.append(
                {
                    "to_email": to_email,
                    "verify_token": verify_token,
                    "verify_url": self.build_email_verification_url(verify_token),
                    "ttl_hours": ttl_hours,
                }
            )
            return "log"

    monkeypatch.setenv("CATALYST_DISABLE_RATE_LIMIT", "1")
    store = UserStore(sqlite_path=tmp_path / "verify.sqlite3")
    mailer = _VerifyCapturingMailer()
    service = AuthService(store=store, mailer=mailer)
    app.dependency_overrides[get_auth_service] = lambda: service

    try:
        client = TestClient(app)

        # Unauthenticated resend is rejected
        assert client.post("/api/v1/auth/resend-verification").status_code == 401

        # Registration succeeds even when verification mailer fails
        mailer.fail_next = True
        r_reg = client.post(
            "/api/v1/auth/register",
            json={"email": "verifyme@example.com", "password": "StrongPassword123!", "terms_accepted": True},
        )
        assert r_reg.status_code == 201
        user = r_reg.json()["user"]
        assert user["auth_provider"] == "password"
        assert user["has_password"] is True
        assert user["email_verified"] is False
        created_row = store.get_user_by_id(user["id"])
        assert created_row["terms_accepted_at"] is not None
        assert created_row["legal_version"] == CURRENT_LEGAL_VERSION

        # Resend issues a fresh token (hashed in DB, never plaintext)
        r_resend = client.post("/api/v1/auth/resend-verification")
        assert r_resend.status_code == 200
        assert len(mailer.sent) == 1
        token_1 = str(mailer.sent[-1]["verify_token"])
        assert str(mailer.sent[-1]["verify_url"]).startswith("https://colureterminal.com/?verify_email=")

        tok_hash_1 = hash_session_token(token_1)
        assert store.get_email_verification_token(tok_hash_1) is not None
        with sqlite3.connect(str(store.sqlite_path)) as conn:
            dump = " ".join(str(r) for r in conn.execute("SELECT * FROM email_verification_tokens").fetchall())
            assert token_1 not in dump

        # Resending again invalidates previous unused token
        assert client.post("/api/v1/auth/resend-verification").status_code == 200
        assert len(mailer.sent) == 2
        token_2 = str(mailer.sent[-1]["verify_token"])
        assert store.get_email_verification_token(tok_hash_1) is None

        # Invalid token rejected
        assert client.post("/api/v1/auth/verify-email", json={"token": "not-valid"}).status_code == 400

        # Valid token verifies email
        r_ver = client.post("/api/v1/auth/verify-email", json={"token": token_2})
        assert r_ver.status_code == 200
        assert client.get("/api/v1/auth/me").json()["user"]["email_verified"] is True
        assert store.get_user_by_id(user["id"])["email_verified_at"] is not None

        # Reusing verified token rejected
        assert client.post("/api/v1/auth/verify-email", json={"token": token_2}).status_code == 400

        # Resend for already-verified user is a safe no-op
        r_noop = client.post("/api/v1/auth/resend-verification")
        assert r_noop.status_code == 200
        assert "already verified" in r_noop.json()["message"].lower()
        assert len(mailer.sent) == 2

        # Expired token rejected
        client.post("/api/v1/auth/logout")
        assert client.post(
            "/api/v1/auth/register",
            json={"email": "expireme@example.com", "password": "StrongPassword123!", "terms_accepted": True},
        ).status_code == 201
        exp_token = str(mailer.sent[-1]["verify_token"])
        exp_hash = hash_session_token(exp_token)
        past_iso = (datetime.now(timezone.utc) - timedelta(hours=1)).replace(microsecond=0).isoformat()
        with sqlite3.connect(str(store.sqlite_path)) as conn:
            conn.execute(
                "UPDATE email_verification_tokens SET expires_at = ? WHERE token_hash = ?",
                (past_iso, exp_hash),
            )
            conn.commit()
        assert client.post("/api/v1/auth/verify-email", json={"token": exp_token}).status_code == 400

        # Existing unverified password account gets verified when logging in via Google
        monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
        monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-secret")
        monkeypatch.setattr(
            "app.api.v1.auth.exchange_google_code_for_userinfo",
            lambda **_kwargs: GoogleUserInfo(
                sub="google-link-verify",
                email="expireme@example.com",
                name="Expire Me",
                email_verified=True,
            ),
        )
        r_start = client.get("/api/v1/auth/google/start?next=/", follow_redirects=False)
        state = parse_qs(urlsplit(r_start.headers["location"]).query)["state"][0]
        r_cb = client.get(
            f"/api/v1/auth/google/callback?code=g&state={state}",
            follow_redirects=False,
        )
        assert r_cb.status_code == 302
        me_linked = client.get("/api/v1/auth/me").json()["user"]
        assert me_linked["email_verified"] is True
        assert store.get_user_by_id(me_linked["id"])["email_verified_at"] is not None

        # Regression guard: syncUrlState("replace") must not strip ?verify_email= before initAuth()
        url_js = (Path(__file__).resolve().parents[1] / "app" / "static" / "js" / "url.js").read_text(
            encoding="utf-8"
        )
        assert 'curParams.has("verify_email")' in url_js
    finally:
        app.dependency_overrides.clear()


def test_user_store_online_sqlite_legacy_schema_migration(tmp_path: Path) -> None:
    """Verify UserStore.init_schema() migrates pre-existing SQLite users table idempotently."""
    import sqlite3

    db_path = tmp_path / "legacy_users.sqlite3"
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            """
            CREATE TABLE users (
                id TEXT PRIMARY KEY,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                display_name TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_login_at TEXT
            )
            """
        )
        conn.execute(
            """
            INSERT INTO users (id, email, password_hash, display_name, created_at, updated_at, last_login_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "legacy-1",
                "legacy@example.com",
                hash_password("LegacyPass123!"),
                "Legacy User",
                "2026-01-01T00:00:00+00:00",
                "2026-01-01T00:00:00+00:00",
                "2026-01-01T00:00:00+00:00",
            ),
        )
        conn.commit()

    store = UserStore(sqlite_path=db_path)
    # Re-running init_schema() must be completely idempotent
    store.init_schema()

    migrated = store.get_user_by_id("legacy-1")
    assert migrated is not None
    assert migrated["auth_provider"] == "password"
    assert bool(migrated["has_password"]) is True
    assert bool(migrated["email_verified"]) is False
    assert migrated["email_verified_at"] is None
    assert migrated["terms_accepted_at"] is None
    assert migrated["legal_version"] is None

    with sqlite3.connect(str(db_path)) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    assert "email_verification_tokens" in tables
    assert store.ping()["ok"] is True
