"""Comprehensive security & auth hardening tests for Colure.

Covers:
1. X-Forwarded-For spoofing defenses, CF-Connecting-IP, TRUSTED_PROXY_HOPS
2. Per-IP sliding-window rate-limit buckets for earnings, fundamentals, macro, logo, and auth lifecycle
3. Account-level brute-force lockout (5 failures -> 429 + Retry-After, TTL expiry, reset)
4. Change password (validation, session rotation, revoking other devices)
5. Logout-all (revoking all sessions across devices)
6. Forgot-password / Reset-password lifecycle, SHA-256 single-use expiring tokens, Mailer transports
7. Production guardrails (DISABLE_DOCS, REQUIRE_PERSISTENT_DB, config defaults)
8. Sanitized HTTP 503 error responses in earnings & fundamentals endpoints
9. Frontend auth security UI markup & EN/TR i18n parity
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import re
import sqlite3
from typing import Any, Iterator

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.api.v1.auth import get_auth_service
from app.api.v1.earnings import get_earnings_service
from app.api.v1.fundamentals import get_fundamentals_service
from app.config import settings
from app.db.cache import SQLiteCache
from app.db.user_store import UserStore
from app.main import app, create_app
from app.middleware.security import (
    InMemorySlidingWindowLimiter,
    RateLimitMiddleware,
    _extract_client_ip,
    reset_rate_limits,
)
from app.services.auth_service import (
    AccountLockoutTracker,
    AuthService,
    hash_session_token,
    reset_login_lockouts,
)
from app.services.earnings_service import EarningsService
from app.services.mailer import Mailer
from app.services.providers import ProviderError
from app.services.sec_edgar import FundamentalsService, SecEdgarUnavailableError


@pytest.fixture(autouse=True)
def _isolate_security_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv("CATALYST_DISABLE_RATE_LIMIT", raising=False)
    monkeypatch.delenv("TRUST_CLOUDFLARE_HEADER", raising=False)
    monkeypatch.delenv("TRUSTED_PROXY_HOPS", raising=False)
    monkeypatch.delenv("DISABLE_DOCS", raising=False)
    monkeypatch.delenv("REQUIRE_PERSISTENT_DB", raising=False)
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    reset_rate_limits()
    reset_login_lockouts()
    yield
    reset_rate_limits()
    reset_login_lockouts()


# ---------------------------------------------------------------------------
# 1. X-Forwarded-For Spoofing & Client IP Extraction
# ---------------------------------------------------------------------------


def _make_scope(
    headers: list[tuple[bytes, bytes]] | None = None,
    client: tuple[str, int] | None = ("127.0.0.1", 54321),
) -> dict[str, Any]:
    return {
        "type": "http",
        "method": "GET",
        "path": "/health",
        "query_string": b"",
        "headers": headers or [],
        "client": client,
    }


def test_extract_client_ip_blocks_xff_spoofing_and_supports_hops_and_cloudflare(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Default TRUSTED_PROXY_HOPS=1: rightmost public entry wins over spoofed leftmost IPs
    scope_spoofed = _make_scope(
        headers=[(b"x-forwarded-for", b"1.1.1.1, 8.8.8.8, 198.51.100.42")],
        client=("10.0.0.2", 12345),
    )
    assert _extract_client_ip(scope_spoofed) == "198.51.100.42"

    # Multiple X-Forwarded-For headers (header-splitting spoof attempt)
    scope_split = _make_scope(
        headers=[
            (b"x-forwarded-for", b"203.0.113.9"),
            (b"x-forwarded-for", b"198.51.100.77"),
        ],
    )
    assert _extract_client_ip(scope_split) == "198.51.100.77"

    # Trailing internal RFC1918 proxy hop skipped when hops=1, while spoofed leftmost still ignored
    scope_internal_hop = _make_scope(
        headers=[(b"x-forwarded-for", b"1.2.3.4, 198.51.100.55, 10.0.0.1")],
    )
    assert _extract_client_ip(scope_internal_hop) == "198.51.100.55"

    # TRUSTED_PROXY_HOPS=2 selects 2nd entry from the right
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "2")
    scope_two_hops = _make_scope(
        headers=[(b"x-forwarded-for", b"1.2.3.4, 198.51.100.88, 203.0.113.200")],
    )
    assert _extract_client_ip(scope_two_hops) == "198.51.100.88"

    # TRUSTED_PROXY_HOPS=0 ignores XFF completely and falls back to ASGI client peer
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "0")
    scope_direct = _make_scope(
        headers=[(b"x-forwarded-for", b"198.51.100.99")],
        client=("203.0.113.5", 4444),
    )
    assert _extract_client_ip(scope_direct) == "203.0.113.5"

    # CF-Connecting-IP ignored unless TRUST_CLOUDFLARE_HEADER=1
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "1")
    scope_cf = _make_scope(
        headers=[
            (b"cf-connecting-ip", b"198.51.100.200"),
            (b"x-forwarded-for", b"198.51.100.11"),
        ],
    )
    assert _extract_client_ip(scope_cf) == "198.51.100.11"

    monkeypatch.setenv("TRUST_CLOUDFLARE_HEADER", "1")
    assert _extract_client_ip(scope_cf) == "198.51.100.200"

    # Missing headers and missing client fall back cleanly
    assert _extract_client_ip(_make_scope(headers=[], client=None)) == "unknown"


def test_spoofed_leftmost_xff_cannot_bypass_rate_limit() -> None:
    limiter = InMemorySlidingWindowLimiter(window_seconds=60.0, max_entries=64)
    mini = FastAPI()
    mini.add_middleware(RateLimitMiddleware, earnings_limit=2, limiter=limiter)

    @mini.get("/api/v1/earnings/{ticker}")
    def get_earnings(ticker: str) -> dict[str, str]:
        return {"ticker": ticker}

    client = TestClient(mini)
    # Attacker rotates leftmost spoofed IP on every request, but proxy appends real IP 198.51.100.50
    assert client.get("/api/v1/earnings/NVDA", headers={"X-Forwarded-For": "1.1.1.1, 198.51.100.50"}).status_code == 200
    assert client.get("/api/v1/earnings/NVDA", headers={"X-Forwarded-For": "2.2.2.2, 198.51.100.50"}).status_code == 200
    blocked = client.get("/api/v1/earnings/NVDA", headers={"X-Forwarded-For": "3.3.3.3, 198.51.100.50"})
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1


# ---------------------------------------------------------------------------
# 2. New Upstream-Triggering Rate-Limit Buckets
# ---------------------------------------------------------------------------


def test_rate_limit_buckets_for_earnings_fundamentals_macro_and_logo() -> None:
    limiter = InMemorySlidingWindowLimiter(window_seconds=60.0, max_entries=128)
    mini = FastAPI()
    mini.add_middleware(
        RateLimitMiddleware,
        earnings_limit=2,
        fundamentals_limit=2,
        macro_limit=2,
        logo_limit=2,
        auth_limit=2,
        limiter=limiter,
    )

    @mini.get("/api/v1/earnings/upcoming")
    def earn_upcoming() -> dict[str, str]:
        return {"ok": "upcoming"}

    @mini.get("/api/v1/earnings/calendar")
    def earn_calendar() -> dict[str, str]:
        return {"ok": "calendar"}

    @mini.get("/api/v1/earnings/screener")
    def earn_screener() -> dict[str, str]:
        return {"ok": "screener"}

    @mini.get("/api/v1/earnings/search")
    def earn_search() -> dict[str, str]:
        return {"ok": "search"}

    @mini.get("/api/v1/earnings/{ticker}")
    def earn_ticker(ticker: str) -> dict[str, str]:
        return {"ticker": ticker}

    @mini.get("/api/v1/fundamentals/{ticker}")
    def fund_ticker(ticker: str) -> dict[str, str]:
        return {"ticker": ticker}

    @mini.get("/api/v1/macro/upcoming")
    def macro_upcoming() -> dict[str, str]:
        return {"ok": "macro_upcoming"}

    @mini.get("/api/v1/macro/{event_type}")
    def macro_event(event_type: str) -> dict[str, str]:
        return {"event": event_type}

    @mini.get("/api/v1/logo/{ticker}")
    def logo_ticker(ticker: str) -> dict[str, str]:
        return {"logo": ticker}

    @mini.post("/api/v1/auth/forgot-password")
    def forgot_pw() -> dict[str, bool]:
        return {"ok": True}

    client = TestClient(mini)
    hdr = {"X-Forwarded-For": "198.51.100.60"}

    # Earnings /{ticker} rate-limited at 2, while excluded endpoints remain unlimited
    assert client.get("/api/v1/earnings/NVDA", headers=hdr).status_code == 200
    assert client.get("/api/v1/earnings/AAPL", headers=hdr).status_code == 200
    assert client.get("/api/v1/earnings/MSFT", headers=hdr).status_code == 429
    for excluded in ("upcoming", "calendar", "screener", "search"):
        for _ in range(4):
            assert client.get(f"/api/v1/earnings/{excluded}", headers=hdr).status_code == 200

    # Fundamentals /{ticker} rate-limited at 2
    assert client.get("/api/v1/fundamentals/NVDA", headers=hdr).status_code == 200
    assert client.get("/api/v1/fundamentals/AAPL", headers=hdr).status_code == 200
    assert client.get("/api/v1/fundamentals/MSFT", headers=hdr).status_code == 429

    # Macro /{event_type} rate-limited at 2, /upcoming excluded
    assert client.get("/api/v1/macro/FOMC", headers=hdr).status_code == 200
    assert client.get("/api/v1/macro/CPI", headers=hdr).status_code == 200
    assert client.get("/api/v1/macro/NFP", headers=hdr).status_code == 429
    for _ in range(4):
        assert client.get("/api/v1/macro/upcoming", headers=hdr).status_code == 200

    # Logo /{ticker} rate-limited at 2
    assert client.get("/api/v1/logo/NVDA", headers=hdr).status_code == 200
    assert client.get("/api/v1/logo/AAPL", headers=hdr).status_code == 200
    assert client.get("/api/v1/logo/MSFT", headers=hdr).status_code == 429

    # Forgot-password protected by auth bucket
    assert client.post("/api/v1/auth/forgot-password", headers=hdr).status_code == 200
    assert client.post("/api/v1/auth/forgot-password", headers=hdr).status_code == 200
    assert client.post("/api/v1/auth/forgot-password", headers=hdr).status_code == 429


# ---------------------------------------------------------------------------
# 3. Account Lockout, Change Password, Logout-All, Forgot/Reset Password
# ---------------------------------------------------------------------------


class _CapturingMailer(Mailer):
    def __init__(self) -> None:
        super().__init__(public_base_url="https://colureterminal.com")
        self.sent: list[dict[str, Any]] = []

    def send_password_reset_email(
        self,
        *,
        to_email: str,
        reset_token: str,
        ttl_minutes: int = 30,
    ):
        self.sent.append(
            {
                "to_email": to_email,
                "reset_token": reset_token,
                "reset_url": self.build_password_reset_url(reset_token),
                "ttl_minutes": ttl_minutes,
            }
        )
        return "log"


def _setup_auth_env(
    tmp_path: Path,
    *,
    clock: Any = None,
    lockout_seconds: float = 300.0,
) -> tuple[UserStore, AuthService, _CapturingMailer]:
    store = UserStore(sqlite_path=tmp_path / "hardening_users.sqlite3")
    mailer = _CapturingMailer()
    tracker = AccountLockoutTracker(
        max_failures=5,
        lockout_seconds=lockout_seconds,
        clock=clock or (lambda: 1000.0),
    )
    service = AuthService(
        store=store,
        session_ttl_days=30,
        mailer=mailer,
        lockout_tracker=tracker,
    )
    return store, service, mailer


def test_account_level_brute_force_lockout_ttl_and_reset(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CATALYST_DISABLE_RATE_LIMIT", "1")
    now = [1000.0]
    _store, service, _mailer = _setup_auth_env(tmp_path, clock=lambda: now[0], lockout_seconds=300.0)
    app.dependency_overrides[get_auth_service] = lambda: service

    try:
        client = TestClient(app)
        reg = client.post(
            "/api/v1/auth/register",
            json={"email": "victim@example.com", "password": "ValidPassword123!", "terms_accepted": True},
        )
        assert reg.status_code == 201

        # 4 failed attempts followed by 1 successful login resets counter
        for i in range(4):
            r = client.post(
                "/api/v1/auth/login",
                json={"email": "VICTIM@example.com", "password": f"WrongPass{i}"},
                headers={"X-Forwarded-For": f"198.51.100.{10 + i}"},
            )
            assert r.status_code == 401

        r_ok = client.post(
            "/api/v1/auth/login",
            json={"email": "victim@example.com", "password": "ValidPassword123!"},
            headers={"X-Forwarded-For": "198.51.100.19"},
        )
        assert r_ok.status_code == 200

        # 5 consecutive failures from different IPs trigger account-level lockout
        for i in range(5):
            r = client.post(
                "/api/v1/auth/login",
                json={"email": "victim@example.com", "password": f"BadAttempt{i}"},
                headers={"X-Forwarded-For": f"198.51.100.{30 + i}"},
            )
            assert r.status_code == 401

        # 6th attempt (even with CORRECT password & fresh IP) -> 429 + Retry-After
        locked = client.post(
            "/api/v1/auth/login",
            json={"email": "victim@example.com", "password": "ValidPassword123!"},
            headers={"X-Forwarded-For": "198.51.100.99"},
        )
        assert locked.status_code == 429
        assert int(locked.headers["retry-after"]) == 300
        assert "locked" in locked.json()["detail"].lower()

        # Advance clock past lockout TTL -> login succeeds again
        now[0] += 301.0
        recovered = client.post(
            "/api/v1/auth/login",
            json={"email": "victim@example.com", "password": "ValidPassword123!"},
            headers={"X-Forwarded-For": "198.51.100.100"},
        )
        assert recovered.status_code == 200

        # Trigger lockout again and verify reset_login_lockouts() clears it immediately
        for _ in range(5):
            assert client.post(
                "/api/v1/auth/login",
                json={"email": "victim@example.com", "password": "WrongAgain!"},
            ).status_code == 401
        assert client.post(
            "/api/v1/auth/login",
            json={"email": "victim@example.com", "password": "ValidPassword123!"},
        ).status_code == 429
        reset_login_lockouts()
        assert client.post(
            "/api/v1/auth/login",
            json={"email": "victim@example.com", "password": "ValidPassword123!"},
        ).status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_change_password_and_logout_all_sessions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CATALYST_DISABLE_RATE_LIMIT", "1")
    _store, service, _mailer = _setup_auth_env(tmp_path)
    app.dependency_overrides[get_auth_service] = lambda: service

    try:
        device_a = TestClient(app)
        device_b = TestClient(app)

        # Unauthenticated requests rejected
        assert device_a.post(
            "/api/v1/auth/change-password",
            json={"current_password": "OldPassword1!", "new_password": "NewPassword1!"},
        ).status_code == 401
        assert device_a.post("/api/v1/auth/logout-all").status_code == 401

        # Register on device A and login on device B
        assert device_a.post(
            "/api/v1/auth/register",
            json={"email": "multi@example.com", "password": "InitialPass123!", "terms_accepted": True},
        ).status_code == 201
        assert device_b.post(
            "/api/v1/auth/login",
            json={"email": "multi@example.com", "password": "InitialPass123!"},
        ).status_code == 200

        assert device_a.get("/api/v1/auth/me").json()["authenticated"] is True
        assert device_b.get("/api/v1/auth/me").json()["authenticated"] is True

        # Cross-origin CSRF rejected
        assert device_a.post(
            "/api/v1/auth/change-password",
            json={"current_password": "InitialPass123!", "new_password": "UpdatedPass456!"},
            headers={"Origin": "https://evil.example", "Host": "testserver"},
        ).status_code == 403

        # Wrong current password -> 401
        assert device_a.post(
            "/api/v1/auth/change-password",
            json={"current_password": "WrongPassword!", "new_password": "UpdatedPass456!"},
        ).status_code == 401

        # Too-short or identical new password -> 400
        assert device_a.post(
            "/api/v1/auth/change-password",
            json={"current_password": "InitialPass123!", "new_password": "short"},
        ).status_code == 400
        assert device_a.post(
            "/api/v1/auth/change-password",
            json={"current_password": "InitialPass123!", "new_password": "InitialPass123!"},
        ).status_code == 400

        old_cookie_a = device_a.cookies.get(settings.session_cookie_name)
        assert old_cookie_a

        # Valid change password: rotates cookie for device A and revokes device B
        chg = device_a.post(
            "/api/v1/auth/change-password",
            json={"current_password": "InitialPass123!", "new_password": "UpdatedPass456!"},
        )
        assert chg.status_code == 200
        assert chg.headers.get("cache-control") == "no-store"
        assert chg.json()["ok"] is True

        new_cookie_a = device_a.cookies.get(settings.session_cookie_name)
        assert new_cookie_a and new_cookie_a != old_cookie_a
        assert device_a.get("/api/v1/auth/me").json()["authenticated"] is True
        assert device_b.get("/api/v1/auth/me").json()["authenticated"] is False

        # Old password rejected; new password works on device B
        assert device_b.post(
            "/api/v1/auth/login",
            json={"email": "multi@example.com", "password": "InitialPass123!"},
        ).status_code == 401
        assert device_b.post(
            "/api/v1/auth/login",
            json={"email": "multi@example.com", "password": "UpdatedPass456!"},
        ).status_code == 200
        assert device_b.get("/api/v1/auth/me").json()["authenticated"] is True

        # logout-all from device A revokes BOTH device A and device B
        out_all = device_a.post("/api/v1/auth/logout-all")
        assert out_all.status_code == 200
        assert out_all.json()["authenticated"] is False
        assert device_a.get("/api/v1/auth/me").json()["authenticated"] is False
        assert device_b.get("/api/v1/auth/me").json()["authenticated"] is False
    finally:
        app.dependency_overrides.clear()


def test_forgot_and_reset_password_flow_single_use_and_expiry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CATALYST_DISABLE_RATE_LIMIT", "1")
    store, service, mailer = _setup_auth_env(tmp_path)
    app.dependency_overrides[get_auth_service] = lambda: service

    try:
        client = TestClient(app)
        other_device = TestClient(app)

        assert client.post(
            "/api/v1/auth/register",
            json={"email": "resetme@example.com", "password": "OriginalPass123!", "terms_accepted": True},
        ).status_code == 201
        assert other_device.post(
            "/api/v1/auth/login",
            json={"email": "resetme@example.com", "password": "OriginalPass123!"},
        ).status_code == 200

        # Non-existent email returns identical generic 200 (no enumeration!)
        r_unknown = client.post(
            "/api/v1/auth/forgot-password",
            json={"email": "doesnotexist@example.com"},
        )
        assert r_unknown.status_code == 200
        assert len(mailer.sent) == 0

        # Existing email returns exact same generic 200 without leaking token in response
        r_known = client.post(
            "/api/v1/auth/forgot-password",
            json={"email": "RESETME@example.com"},
        )
        assert r_known.status_code == 200
        assert r_known.json() == r_unknown.json()
        assert len(mailer.sent) == 1
        raw_token = mailer.sent[0]["reset_token"]
        assert raw_token not in r_known.text
        assert mailer.sent[0]["reset_url"].startswith("https://colureterminal.com/?reset_token=")

        # Verify DB stores SHA-256 hash only (never plaintext token)
        token_hash = hash_session_token(raw_token)
        row = store.get_password_reset_token(token_hash)
        assert row is not None
        assert row["token_hash"] == token_hash
        assert row["used_at"] is None
        with sqlite3.connect(str(store.sqlite_path)) as conn:
            dump = " ".join(str(r) for r in conn.execute("SELECT * FROM password_reset_tokens").fetchall())
            assert raw_token not in dump

        # Invalid token & short password rejected
        assert client.post(
            "/api/v1/auth/reset-password",
            json={"token": "nonexistent-token", "new_password": "BrandNewPass789!"},
        ).status_code == 400
        assert client.post(
            "/api/v1/auth/reset-password",
            json={"token": raw_token, "new_password": "short"},
        ).status_code == 400

        # Valid reset succeeds, revokes all existing sessions, and updates password
        r_reset = client.post(
            "/api/v1/auth/reset-password",
            json={"token": raw_token, "new_password": "BrandNewPass789!"},
        )
        assert r_reset.status_code == 200
        assert r_reset.json()["ok"] is True
        assert client.get("/api/v1/auth/me").json()["authenticated"] is False
        assert other_device.get("/api/v1/auth/me").json()["authenticated"] is False

        # Token is single-use: replaying it fails with 400
        r_replay = client.post(
            "/api/v1/auth/reset-password",
            json={"token": raw_token, "new_password": "AnotherPass999!"},
        )
        assert r_replay.status_code == 400

        # Old password fails, new password works
        assert client.post(
            "/api/v1/auth/login",
            json={"email": "resetme@example.com", "password": "OriginalPass123!"},
        ).status_code == 401
        assert client.post(
            "/api/v1/auth/login",
            json={"email": "resetme@example.com", "password": "BrandNewPass789!"},
        ).status_code == 200

        # Expired token fails cleanly
        assert client.post(
            "/api/v1/auth/forgot-password",
            json={"email": "resetme@example.com"},
        ).status_code == 200
        exp_token = mailer.sent[-1]["reset_token"]
        exp_hash = hash_session_token(exp_token)
        past_iso = (datetime.now(timezone.utc) - timedelta(minutes=5)).replace(microsecond=0).isoformat()
        with sqlite3.connect(str(store.sqlite_path)) as conn:
            conn.execute(
                "UPDATE password_reset_tokens SET expires_at = ? WHERE token_hash = ?",
                (past_iso, exp_hash),
            )
            conn.commit()
        assert client.post(
            "/api/v1/auth/reset-password",
            json={"token": exp_token, "new_password": "ShouldNotWork123!"},
        ).status_code == 400
    finally:
        app.dependency_overrides.clear()


def test_mailer_log_resend_and_smtp_transports(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # 1. Log fallback when neither Resend nor SMTP configured
    mailer = Mailer()
    with caplog.at_level(logging.INFO, logger="app.services.mailer"):
        transport = mailer.send_password_reset_email(
            to_email="dev@example.com",
            reset_token="tok_log_123",
        )
    assert transport == "log"
    assert "https://colureterminal.com/?reset_token=tok_log_123" in caplog.text

    # 2. Resend API transport
    captured_req: dict[str, Any] = {}

    class _FakeResp:
        status = 200

        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *_args: Any) -> None:
            return None

        def read(self) -> bytes:
            return b'{"id":"email_123"}'

    def _fake_urlopen(req: Any, timeout: float = 10.0) -> _FakeResp:
        captured_req["url"] = req.full_url
        captured_req["auth"] = req.get_header("Authorization")
        captured_req["body"] = json.loads(req.data.decode("utf-8"))
        return _FakeResp()

    monkeypatch.setenv("RESEND_API_KEY", "re_test_secret")
    monkeypatch.setenv("MAIL_FROM", "noreply@colureterminal.com")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://app.colureterminal.com")
    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)

    transport_resend = mailer.send_password_reset_email(
        to_email="user@example.com",
        reset_token="tok_resend_456",
    )
    assert transport_resend == "resend"
    assert captured_req["url"] == "https://api.resend.com/emails"
    assert captured_req["auth"] == "Bearer re_test_secret"
    assert captured_req["body"]["from"] == "noreply@colureterminal.com"
    assert captured_req["body"]["to"] == ["user@example.com"]
    assert "https://app.colureterminal.com/?reset_token=tok_resend_456" in captured_req["body"]["text"]

    # 3. SMTP transport
    monkeypatch.delenv("RESEND_API_KEY")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USER", "smtp_user")
    monkeypatch.setenv("SMTP_PASS", "smtp_pass")

    smtp_events: list[str] = []

    class _FakeSMTP:
        def __init__(self, host: str, port: int, timeout: float = 10.0) -> None:
            smtp_events.append(f"connect:{host}:{port}")

        def __enter__(self) -> _FakeSMTP:
            return self

        def __exit__(self, *_args: Any) -> None:
            return None

        def ehlo(self) -> None:
            smtp_events.append("ehlo")

        def has_extn(self, name: str) -> bool:
            return name.lower() == "starttls"

        def starttls(self, context: Any = None) -> None:
            smtp_events.append("starttls")

        def login(self, user: str, pwd: str) -> None:
            smtp_events.append(f"login:{user}")

        def send_message(self, msg: Any) -> None:
            smtp_events.append(f"send:{msg['To']}")

    monkeypatch.setattr("smtplib.SMTP", _FakeSMTP)
    transport_smtp = mailer.send_password_reset_email(
        to_email="smtp@example.com",
        reset_token="tok_smtp_789",
    )
    assert transport_smtp == "smtp"
    assert "connect:smtp.example.com:587" in smtp_events
    assert "starttls" in smtp_events
    assert "login:smtp_user" in smtp_events
    assert "send:smtp@example.com" in smtp_events


def test_mailer_redacts_tokens_and_emails_in_production(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.delenv("MAILER_LOG_TOKENS", raising=False)
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("REQUIRE_PERSISTENT_DB", "1")

    mailer = Mailer()
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.services.mailer"):
        t_reset = mailer.send_password_reset_email(
            to_email="private-user@example.com",
            reset_token="secret_reset_tok_999",
        )
        t_verify = mailer.send_verification_email(
            to_email="private-user@example.com",
            verify_token="secret_verify_tok_888",
        )
    assert t_reset == "log"
    assert t_verify == "log"
    assert "secret_reset_tok_999" not in caplog.text
    assert "secret_verify_tok_888" not in caplog.text
    assert "private-user@example.com" not in caplog.text
    assert "not logged" in caplog.text


# ---------------------------------------------------------------------------
# 4. Production Guardrails: DISABLE_DOCS & REQUIRE_PERSISTENT_DB & Config
# ---------------------------------------------------------------------------


def test_disable_docs_guardrail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DISABLE_DOCS", "1")
    prod_app = create_app()
    client = TestClient(prod_app)
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404
    assert client.get("/health").status_code == 200

    monkeypatch.setenv("DISABLE_DOCS", "0")
    dev_app = create_app()
    dev_client = TestClient(dev_app)
    assert dev_client.get("/docs").status_code == 200
    assert dev_client.get("/openapi.json").status_code == 200


def test_require_persistent_db_guardrail(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REQUIRE_PERSISTENT_DB", "1")
    monkeypatch.setenv("DATABASE_URL", "")

    with pytest.raises(RuntimeError, match="REQUIRE_PERSISTENT_DB"):
        UserStore(database_url="", sqlite_path=tmp_path / "should_not_open.sqlite3")

    with pytest.raises(RuntimeError, match="REQUIRE_PERSISTENT_DB"):
        UserStore(database_url="sqlite:///local.db", sqlite_path=tmp_path / "should_not_open2.sqlite3")

    # FastAPI lifespan startup also fails fast
    strict_app = create_app()
    with pytest.raises(RuntimeError, match="REQUIRE_PERSISTENT_DB"):
        with TestClient(strict_app):
            pass

    # Explicit opt-out or env=0 works normally with SQLite
    monkeypatch.setenv("REQUIRE_PERSISTENT_DB", "0")
    store = UserStore(database_url="", sqlite_path=tmp_path / "ok.sqlite3")
    assert store.backend_name == "sqlite"


def test_production_config_defaults() -> None:
    assert settings.public_base_url == "https://colureterminal.com"
    assert settings.contact_email == "contact@colureterminal.com"
    assert settings.sec_user_agent == "Colure/1.0 (contact@colureterminal.com)"
    assert settings.trusted_proxy_hops >= 0
    assert isinstance(settings.disable_docs, bool)
    assert isinstance(settings.require_persistent_db, bool)
    assert isinstance(settings.trust_cloudflare_header, bool)


# ---------------------------------------------------------------------------
# 5. Sanitized HTTP 503 Error Responses
# ---------------------------------------------------------------------------


class _FailingEarningsService(EarningsService):
    def __init__(self, cache: SQLiteCache) -> None:
        super().__init__(cache=cache, ttl_seconds=3600)

    def _fetch_and_compute(self, ticker_symbol: str, quarters: int):
        raise ProviderError("https://internal-secret-proxy.local/v8/chart?token=SECRET_KEY_999 failed at /srv/app/provider.py:42")


class _FailingFundamentalsService(FundamentalsService):
    def __init__(self, cache: SQLiteCache) -> None:
        super().__init__(cache=cache, ttl_seconds=3600)

    def _fetch_and_compute(self, ticker_symbol: str, quarters: int, *, force_refresh: bool = False):
        raise SecEdgarUnavailableError("https://data.sec.gov/internal/CIK0001045810.json timeout Traceback /opt/colure/sec.py")


def test_sanitized_503_responses_hide_internal_details_and_log_server_side(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("CATALYST_DISABLE_RATE_LIMIT", "1")
    cache = SQLiteCache(tmp_path / "err503.sqlite3")
    app.dependency_overrides[get_earnings_service] = lambda: _FailingEarningsService(cache=cache)
    app.dependency_overrides[get_fundamentals_service] = lambda: _FailingFundamentalsService(cache=cache)

    try:
        client = TestClient(app)

        with caplog.at_level(logging.WARNING):
            r_earn = client.get("/api/v1/earnings/NVDA")
            r_fund = client.get("/api/v1/fundamentals/NVDA")

        assert r_earn.status_code == 503
        earn_detail = r_earn.json()["detail"]
        assert "temporarily unavailable" in earn_detail.lower()
        assert "SECRET_KEY_999" not in earn_detail
        assert "internal-secret-proxy" not in earn_detail
        assert "/srv/app" not in earn_detail

        assert r_fund.status_code == 503
        fund_detail = r_fund.json()["detail"]
        assert "temporarily unavailable" in fund_detail.lower()
        assert "CIK0001045810" not in fund_detail
        assert "/opt/colure" not in fund_detail
        assert "Traceback" not in fund_detail

        # Detailed exceptions were still logged server-side for operators
        assert "SECRET_KEY_999" in caplog.text
        assert "CIK0001045810" in caplog.text
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 6. Frontend Auth Lifecycle UI & EN/TR i18n Parity
# ---------------------------------------------------------------------------


def test_frontend_auth_lifecycle_markup_and_i18n_parity() -> None:
    static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    i18n_js = (static_dir / "js" / "i18n.js").read_text(encoding="utf-8")
    auth_js = (static_dir / "js" / "auth.js").read_text(encoding="utf-8")

    # Key DOM hooks present in index.html
    for elem_id in (
        "auth-forgot-open-btn",
        "password-reset-modal",
        "forgot-password-form",
        "reset-password-form",
        "auth-change-pwd-open-btn",
        "change-password-modal",
        "change-password-form",
        "auth-logout-all-btn",
    ):
        assert f'id="{elem_id}"' in index_html

    # Auto-open support for ?reset_token= in auth.js
    assert "reset_token" in auth_js
    assert "/api/v1/auth/forgot-password" in auth_js
    assert "/api/v1/auth/reset-password" in auth_js
    assert "/api/v1/auth/change-password" in auth_js
    assert "/api/v1/auth/logout-all" in auth_js

    # Verify EN & TR parity for all new auth lifecycle i18n keys
    en_block, tr_block = i18n_js.split("\n  tr: {", 1)
    for key in (
        "auth.forgot_password",
        "auth.forgot_title",
        "auth.forgot_sent",
        "auth.reset_title",
        "auth.change_password",
        "auth.change_pwd_title",
        "auth.sign_out_all",
        "auth.toast_password_reset",
        "auth.toast_password_changed",
        "auth.toast_signed_out_all",
    ):
        assert f'"{key}":' in en_block, f"Missing EN key: {key}"
        assert f'"{key}":' in tr_block, f"Missing TR key: {key}"

    # Verify zero inline JS handlers introduced
    assert re.findall(r"\son[a-z]+\s*=", index_html, flags=re.IGNORECASE) == []
