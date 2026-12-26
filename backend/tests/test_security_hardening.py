"""Security hardening tests for Colure (zero-account edition).

Covers:
1. X-Forwarded-For spoofing defenses, CF-Connecting-IP, TRUSTED_PROXY_HOPS
2. Per-IP sliding-window rate-limit buckets for earnings, fundamentals, macro, and logo
3. Production guardrails (DISABLE_DOCS, REQUIRE_PERSISTENT_DB, config defaults)
4. Sanitized HTTP 503 error responses in earnings & fundamentals endpoints
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Iterator

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.api.v1.earnings import get_earnings_service
from app.api.v1.fundamentals import get_fundamentals_service
from app.config import settings
from app.db.cache import SQLiteCache
from app.main import app, create_app
from app.middleware.security import (
    InMemorySlidingWindowLimiter,
    RateLimitMiddleware,
    _extract_client_ip,
    reset_rate_limits,
)
from app.services.earnings_service import EarningsService
from app.services.providers import ProviderError
from app.services.sec_edgar import FundamentalsService, SecEdgarUnavailableError


@pytest.fixture(autouse=True)
def _isolate_security_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv("CATALYST_DISABLE_RATE_LIMIT", raising=False)
    monkeypatch.delenv("TRUST_CLOUDFLARE_HEADER", raising=False)
    monkeypatch.delenv("TRUSTED_PROXY_HOPS", raising=False)
    monkeypatch.delenv("DISABLE_DOCS", raising=False)
    monkeypatch.delenv("REQUIRE_PERSISTENT_DB", raising=False)
    reset_rate_limits()
    yield
    reset_rate_limits()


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
    scope_spoofed = _make_scope(
        headers=[(b"x-forwarded-for", b"1.1.1.1, 8.8.8.8, 198.51.100.42")],
        client=("10.0.0.2", 12345),
    )
    assert _extract_client_ip(scope_spoofed) == "198.51.100.42"

    scope_split = _make_scope(
        headers=[
            (b"x-forwarded-for", b"203.0.113.9"),
            (b"x-forwarded-for", b"198.51.100.77"),
        ],
    )
    assert _extract_client_ip(scope_split) == "198.51.100.77"

    scope_internal_hop = _make_scope(
        headers=[(b"x-forwarded-for", b"1.2.3.4, 198.51.100.55, 10.0.0.1")],
    )
    assert _extract_client_ip(scope_internal_hop) == "198.51.100.55"

    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "2")
    scope_two_hops = _make_scope(
        headers=[(b"x-forwarded-for", b"1.2.3.4, 198.51.100.88, 203.0.113.200")],
    )
    assert _extract_client_ip(scope_two_hops) == "198.51.100.88"

    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "0")
    scope_direct = _make_scope(
        headers=[(b"x-forwarded-for", b"198.51.100.99")],
        client=("203.0.113.5", 4444),
    )
    assert _extract_client_ip(scope_direct) == "203.0.113.5"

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

    assert _extract_client_ip(_make_scope(headers=[], client=None)) == "unknown"


def test_spoofed_leftmost_xff_cannot_bypass_rate_limit() -> None:
    limiter = InMemorySlidingWindowLimiter(window_seconds=60.0, max_entries=64)
    mini = FastAPI()
    mini.add_middleware(RateLimitMiddleware, earnings_limit=2, limiter=limiter)

    @mini.get("/api/v1/earnings/{ticker}")
    def get_earnings(ticker: str) -> dict[str, str]:
        return {"ticker": ticker}

    client = TestClient(mini)
    assert client.get("/api/v1/earnings/NVDA", headers={"X-Forwarded-For": "1.1.1.1, 198.51.100.50"}).status_code == 200
    assert client.get("/api/v1/earnings/NVDA", headers={"X-Forwarded-For": "2.2.2.2, 198.51.100.50"}).status_code == 200
    blocked = client.get("/api/v1/earnings/NVDA", headers={"X-Forwarded-For": "3.3.3.3, 198.51.100.50"})
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1


def test_rate_limit_buckets_for_earnings_fundamentals_macro_and_logo() -> None:
    limiter = InMemorySlidingWindowLimiter(window_seconds=60.0, max_entries=128)
    mini = FastAPI()
    mini.add_middleware(
        RateLimitMiddleware,
        earnings_limit=2,
        fundamentals_limit=2,
        macro_limit=2,
        logo_limit=2,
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

    client = TestClient(mini)
    hdr = {"X-Forwarded-For": "198.51.100.60"}

    assert client.get("/api/v1/earnings/NVDA", headers=hdr).status_code == 200
    assert client.get("/api/v1/earnings/AAPL", headers=hdr).status_code == 200
    assert client.get("/api/v1/earnings/MSFT", headers=hdr).status_code == 429
    for excluded in ("upcoming", "calendar", "screener", "search"):
        for _ in range(4):
            assert client.get(f"/api/v1/earnings/{excluded}", headers=hdr).status_code == 200

    assert client.get("/api/v1/fundamentals/NVDA", headers=hdr).status_code == 200
    assert client.get("/api/v1/fundamentals/AAPL", headers=hdr).status_code == 200
    assert client.get("/api/v1/fundamentals/MSFT", headers=hdr).status_code == 429

    assert client.get("/api/v1/macro/FOMC", headers=hdr).status_code == 200
    assert client.get("/api/v1/macro/CPI", headers=hdr).status_code == 200
    assert client.get("/api/v1/macro/NFP", headers=hdr).status_code == 429
    for _ in range(4):
        assert client.get("/api/v1/macro/upcoming", headers=hdr).status_code == 200

    assert client.get("/api/v1/logo/NVDA", headers=hdr).status_code == 200
    assert client.get("/api/v1/logo/AAPL", headers=hdr).status_code == 200
    assert client.get("/api/v1/logo/MSFT", headers=hdr).status_code == 429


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


def test_require_persistent_db_guardrail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REQUIRE_PERSISTENT_DB", "1")
    monkeypatch.setenv("DATABASE_URL", "")

    strict_app = create_app()
    with pytest.raises(RuntimeError, match="REQUIRE_PERSISTENT_DB"):
        with TestClient(strict_app):
            pass


def test_production_config_defaults() -> None:
    assert settings.public_base_url == "https://colureterminal.com"
    assert settings.contact_email == "contact@colureterminal.com"
    assert settings.sec_user_agent == "Colure/1.0 (contact@colureterminal.com)"
    assert settings.trusted_proxy_hops >= 0
    assert isinstance(settings.disable_docs, bool)
    assert isinstance(settings.require_persistent_db, bool)
    assert isinstance(settings.trust_cloudflare_header, bool)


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

        assert "SECRET_KEY_999" in caplog.text
        assert "CIK0001045810" in caplog.text
    finally:
        app.dependency_overrides.clear()
