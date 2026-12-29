"""Defensive security unit & integration tests for Colure.

Covers:
- SecurityHeadersMiddleware (CSP, X-Content-Type-Options, X-Frame-Options,
  Referrer-Policy, Permissions-Policy, conditional HSTS over HTTPS)
- RateLimitMiddleware & InMemorySlidingWindowLimiter (per-IP X-Forwarded-For
  sliding window, HTTP 429 + Retry-After, bounded dict eviction, env disable,
  normal endpoint pass-through)
- API input validation & XSS / traversal / NaN rejection on earnings, macro,
  and fundamentals endpoints
- Dynamic Open Graph tag XSS safety on GET /
- Static frontend CSP hygiene (no inline event handlers / inline scripts)
"""

from __future__ import annotations

from pathlib import Path
import re

from fastapi import FastAPI
from fastapi.responses import Response
from fastapi.testclient import TestClient
import pytest

from app.api.v1 import cards as cards_module
from app.api.v1.earnings import get_earnings_service
from app.api.v1.fundamentals import get_fundamentals_service
from app.db.cache import SQLiteCache
from app.main import app
from app.middleware.security import (
    DEFAULT_CSP_POLICY,
    InMemorySlidingWindowLimiter,
    RateLimitMiddleware,
    SecurityHeadersMiddleware,
    reset_rate_limits,
)
from app.models.earnings import (
    EarningsEvent,
    EarningsReportResponse,
    EarningsSummary,
)
from app.services.earnings_service import EarningsService
from app.services.sec_edgar import FundamentalsNotFoundError, FundamentalsService

_FAKE_PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


class _StubEarningsService(EarningsService):
    """Deterministic local-only stub avoiding external network calls in security tests."""

    def __init__(self, cache: SQLiteCache) -> None:
        super().__init__(cache=cache, ttl_seconds=3600)

    def _fetch_and_compute(self, ticker_symbol: str, quarters: int) -> EarningsReportResponse:
        return EarningsReportResponse(
            ticker=ticker_symbol,
            company_name="NVIDIA CORP",
            as_of="2026-12-07",
            spot_price=135.50,
            quarters_analyzed=1,
            cached=False,
            summary=EarningsSummary(
                avg_realized_move_pct=4.2,
                median_realized_move_pct=4.2,
                eps_beat_rate_pct=100.0,
                gap_up_count=1,
                gap_up_fade_rate_pct=0.0,
            ),
            options_implied=None,
            events=[
                EarningsEvent(
                    earnings_date="2026-11-18",
                    session="AMC",
                    reaction_date="2026-11-19",
                    eps_estimate=0.80,
                    eps_actual=0.88,
                    eps_surprise_pct=10.0,
                    gap_pct=3.1,
                    intraday_pct=1.1,
                    day1_move_pct=4.2,
                    abs_move_pct=4.2,
                    gap_behavior="Gap-Up & Go",
                    drift_5d_pct=2.0,
                    drift_20d_pct=None,
                )
            ],
        )


@pytest.fixture(autouse=True)
def _clean_security_state(monkeypatch: pytest.MonkeyPatch):
    """Ensure rate limit buckets and env flags are isolated across every test."""
    monkeypatch.delenv("CATALYST_DISABLE_RATE_LIMIT", raising=False)
    reset_rate_limits()
    cards_module._clear_png_cache()
    yield
    reset_rate_limits()
    cards_module._clear_png_cache()


# ---------------------------------------------------------------------------
# 1. Pure ASGI Middleware Unit Tests (Isolated Mini App)
# ---------------------------------------------------------------------------


def test_security_headers_middleware_unit_http_and_https() -> None:
    mini = FastAPI()
    mini.add_middleware(SecurityHeadersMiddleware)

    @mini.get("/ping")
    def ping() -> dict[str, str]:
        return {"ok": "true"}

    client = TestClient(mini)
    http_resp = client.get("/ping")
    assert http_resp.status_code == 200
    assert http_resp.headers["x-content-type-options"] == "nosniff"
    assert http_resp.headers["x-frame-options"] == "DENY"
    assert http_resp.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert http_resp.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"
    assert http_resp.headers["content-security-policy"] == DEFAULT_CSP_POLICY
    assert "strict-transport-security" not in http_resp.headers

    https_resp = client.get("/ping", headers={"X-Forwarded-Proto": "https"})
    assert https_resp.status_code == 200
    assert "max-age=" in https_resp.headers["strict-transport-security"]


def test_sliding_window_limiter_expiry_and_bounded_memory() -> None:
    now = [1000.0]
    limiter = InMemorySlidingWindowLimiter(
        window_seconds=60.0,
        max_entries=16,
        clock=lambda: now[0],
    )

    # 3 hits allowed, 4th rejected with Retry-After
    for expected_rem in (2, 1, 0):
        allowed, limit, rem, retry = limiter.check_and_record("198.51.100.1", [("card_png", 3)])
        assert allowed is True
        assert limit == 3
        assert rem == expected_rem
        assert retry == 0

    allowed, limit, rem, retry = limiter.check_and_record("198.51.100.1", [("card_png", 3)])
    assert allowed is False
    assert limit == 3
    assert rem == 0
    assert retry == 60

    # Advance past sliding window -> allowed again
    now[0] += 61.0
    allowed, _, rem, _ = limiter.check_and_record("198.51.100.1", [("card_png", 3)])
    assert allowed is True
    assert rem == 2

    # Flood with distinct spoofed IPs -> dict size stays strictly bounded at max_entries
    for i in range(100):
        limiter.check_and_record(f"203.0.113.{i}", [("card_png", 5)])
    assert len(limiter._hits) <= 16


def test_rate_limit_middleware_unit_buckets_xff_and_env_disable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = [500.0]
    limiter = InMemorySlidingWindowLimiter(window_seconds=60.0, max_entries=64, clock=lambda: now[0])
    mini = FastAPI()
    mini.add_middleware(RateLimitMiddleware, card_limit=2, refresh_limit=2, limiter=limiter)
    mini.add_middleware(SecurityHeadersMiddleware)

    @mini.get("/items/{sym}/card.png")
    def card(sym: str) -> Response:
        return Response(content=_FAKE_PNG_BYTES, media_type="image/png")

    @mini.get("/items/{sym}")
    def item(sym: str, refresh: bool = False) -> dict[str, object]:
        return {"sym": sym, "refresh": refresh}

    client = TestClient(mini)
    ip_a = {"X-Forwarded-For": "198.51.100.10, 10.0.0.1"}
    ip_b = {"X-Forwarded-For": "198.51.100.20, 10.0.0.1"}

    # Burst /card.png from IP A: 2 allowed, 3rd -> 429 + Retry-After + security headers
    assert client.get("/items/NVDA/card.png", headers=ip_a).status_code == 200
    assert client.get("/items/NVDA/card.png", headers=ip_a).status_code == 200
    blocked = client.get("/items/NVDA/card.png", headers=ip_a)
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1
    assert blocked.headers["x-content-type-options"] == "nosniff"
    assert "Rate limit exceeded" in blocked.json()["detail"]

    # IP B is unaffected (leftmost X-Forwarded-For isolation)
    assert client.get("/items/NVDA/card.png", headers=ip_b).status_code == 200

    # Normal non-refresh read from IP A remains unaffected
    for _ in range(5):
        assert client.get("/items/NVDA", headers=ip_a).status_code == 200

    # Burst refresh=true from IP A: 2 allowed, 3rd -> 429
    assert client.get("/items/NVDA?refresh=true", headers=ip_a).status_code == 200
    assert client.get("/items/NVDA?refresh=1", headers=ip_a).status_code == 200
    blocked_ref = client.get("/items/NVDA?refresh=true", headers=ip_a)
    assert blocked_ref.status_code == 429
    assert int(blocked_ref.headers["retry-after"]) >= 1

    # CATALYST_DISABLE_RATE_LIMIT=1 disables enforcement dynamically
    monkeypatch.setenv("CATALYST_DISABLE_RATE_LIMIT", "1")
    assert client.get("/items/NVDA/card.png", headers=ip_a).status_code == 200
    assert client.get("/items/NVDA?refresh=true", headers=ip_a).status_code == 200


# ---------------------------------------------------------------------------
# 2. Full Colure App Integration Tests
# ---------------------------------------------------------------------------


def _assert_security_headers(resp) -> None:
    assert resp.headers.get("x-content-type-options") == "nosniff"
    assert resp.headers.get("x-frame-options") == "DENY"
    assert resp.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
    assert resp.headers.get("permissions-policy") == "camera=(), microphone=(), geolocation=()"

    csp = resp.headers.get("content-security-policy", "")
    assert "default-src 'self'" in csp
    assert "script-src 'self'" in csp
    assert "style-src 'self' 'unsafe-inline'" in csp
    assert "font-src 'self' data:" in csp
    assert "https://fonts.googleapis.com" not in csp
    assert "https://fonts.gstatic.com" not in csp
    assert "data:" in csp
    assert "blob:" in csp
    assert "frame-ancestors 'none'" in csp

    # Ensure script-src permits Cloudflare Web Analytics beacon and never permits 'unsafe-inline'
    script_directive = next(
        (part.strip() for part in csp.split(";") if part.strip().startswith("script-src")),
        "",
    )
    assert "https://static.cloudflareinsights.com" in script_directive
    assert "'unsafe-inline'" not in script_directive
    assert "'unsafe-eval'" not in script_directive

    connect_directive = next(
        (part.strip() for part in csp.split(";") if part.strip().startswith("connect-src")),
        "",
    )
    assert "'self'" in connect_directive
    assert "https://cloudflareinsights.com" in connect_directive


def test_app_security_headers_on_root_health_and_static() -> None:
    client = TestClient(app)

    r_root = client.get("/")
    assert r_root.status_code == 200
    _assert_security_headers(r_root)

    r_health = client.get("/health")
    assert r_health.status_code == 200
    _assert_security_headers(r_health)

    r_static = client.get("/static/app.js")
    assert r_static.status_code == 200
    _assert_security_headers(r_static)


def test_app_cors_does_not_allow_credentials() -> None:
    client = TestClient(app)
    resp = client.get("/health", headers={"Origin": "https://example.com"})
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-credentials", "").lower() != "true"


def test_app_rate_limit_burst_card_png_and_refresh(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cache = SQLiteCache(tmp_path / "sec_cache.sqlite3")
    stub = _StubEarningsService(cache=cache)
    app.dependency_overrides[get_earnings_service] = lambda: stub
    monkeypatch.setattr(cards_module, "render_card_png_bytes", lambda _report: _FAKE_PNG_BYTES)

    try:
        client = TestClient(app)
        ip_burst = {"X-Forwarded-For": "198.51.100.77"}
        ip_other = {"X-Forwarded-For": "198.51.100.88"}

        # 1) Burst /card.png: 20 allowed, 21st -> 429 with Retry-After + security headers
        for _ in range(20):
            r = client.get("/api/v1/earnings/NVDA/card.png", headers=ip_burst)
            assert r.status_code == 200
        r21 = client.get("/api/v1/earnings/NVDA/card.png", headers=ip_burst)
        assert r21.status_code == 429
        assert int(r21.headers["retry-after"]) >= 1
        assert "detail" in r21.json()
        _assert_security_headers(r21)

        # Normal endpoints stay wide open for the same IP
        assert client.get("/health", headers=ip_burst).status_code == 200
        assert client.get("/", headers=ip_burst).status_code == 200
        assert client.get("/api/v1/earnings/NVDA", headers=ip_burst).status_code == 200
        assert client.get("/api/v1/earnings/screener", headers=ip_burst).status_code == 200

        # Another IP can still render cards
        assert client.get("/api/v1/earnings/NVDA/card.png", headers=ip_other).status_code == 200

        # 2) Burst refresh=true: 20 allowed, 21st -> 429 with Retry-After
        for _ in range(20):
            r = client.get("/api/v1/earnings/NVDA?refresh=true", headers=ip_burst)
            assert r.status_code == 200
        r_ref_21 = client.get("/api/v1/earnings/NVDA?refresh=true", headers=ip_burst)
        assert r_ref_21.status_code == 429
        assert int(r_ref_21.headers["retry-after"]) >= 1
        _assert_security_headers(r_ref_21)

        # 3) CATALYST_DISABLE_RATE_LIMIT=1 cleanly bypasses limits for testing/ops
        monkeypatch.setenv("CATALYST_DISABLE_RATE_LIMIT", "1")
        assert client.get("/api/v1/earnings/NVDA/card.png", headers=ip_burst).status_code == 200
        assert client.get("/api/v1/earnings/NVDA?refresh=true", headers=ip_burst).status_code == 200
    finally:
        app.dependency_overrides.clear()


class _StubFundamentalsService(FundamentalsService):
    """Offline fundamentals stub ensuring validation tests never hit SEC EDGAR."""

    def __init__(self, cache: SQLiteCache) -> None:
        super().__init__(cache=cache, ttl_seconds=3600)

    def _fetch_and_compute(self, ticker_symbol: str, quarters: int, *, force_refresh: bool = False):
        raise FundamentalsNotFoundError(f"Ticker '{ticker_symbol}' not found.")


@pytest.mark.parametrize(
    "bad_ticker",
    [
        "<script>alert(1)</script>",
        "NVDA;DROP",
        "BAD$$$",
        "%2E%2E",
        ".",
        "A..B",
        "TOOLONGTICKER123",
    ],
)
def test_earnings_and_fundamentals_reject_invalid_or_xss_tickers(
    bad_ticker: str,
    tmp_path: Path,
) -> None:
    cache = SQLiteCache(tmp_path / "val_cache.sqlite3")
    app.dependency_overrides[get_earnings_service] = lambda: _StubEarningsService(cache=cache)
    app.dependency_overrides[get_fundamentals_service] = lambda: _StubFundamentalsService(cache=cache)
    try:
        client = TestClient(app)

        r_earn = client.get(f"/api/v1/earnings/{bad_ticker}")
        assert r_earn.status_code in (400, 404, 422)
        if bad_ticker in ("BAD$$$", "A..B", "NVDA;DROP", "TOOLONGTICKER123"):
            assert r_earn.status_code == 400

        r_fund = client.get(f"/api/v1/fundamentals/{bad_ticker}")
        assert r_fund.status_code in (400, 404, 422)
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "url",
    [
        "/api/v1/macro/<script>alert(1)</script>",
        "/api/v1/macro/FOMC?asset=<script>alert(1)</script>",
        "/api/v1/macro/FOMC?asset=BAD$$$",
        "/api/v1/macro/FOMC?asset=..",
        "/api/v1/macro/FOMC?asset=A..B",
        "/api/v1/macro/FOMC?vix_min=nan",
        "/api/v1/macro/FOMC?vix_max=NaN",
        "/api/v1/macro/FOMC?vix_min=inf",
        "/api/v1/macro/FOMC?vix_max=-inf",
        "/api/v1/macro/FOMC?vix_min=-1",
        "/api/v1/macro/FOMC?vix_max=999",
        "/api/v1/macro/FOMC?vix_min=abc",
    ],
)
def test_macro_endpoint_rejects_xss_invalid_asset_and_nonfinite_vix(url: str) -> None:
    client = TestClient(app)
    resp = client.get(url)
    assert resp.status_code in (400, 404, 422)


def test_dynamic_og_tags_safe_for_valid_and_malicious_params() -> None:
    client = TestClient(app)

    # Valid earnings ticker OG tags
    r_nvda = client.get("/?ticker=NVDA&quarters=12")
    assert r_nvda.status_code == 200
    assert 'property="og:title"' in r_nvda.text
    assert "NVDA" in r_nvda.text
    assert "/api/v1/earnings/NVDA/card.png" in r_nvda.text

    # Valid macro OG tags
    r_macro = client.get("/?tab=macro&event=FOMC&asset=SPY")
    assert r_macro.status_code == 200
    assert 'property="og:title"' in r_macro.text
    assert "FOMC" in r_macro.text
    assert "/api/v1/macro/FOMC/card.png" in r_macro.text

    # Malicious XSS payloads must NEVER reflect unescaped into HTML or attributes
    r_xss = client.get(
        '/?ticker=%3Cscript%3Ealert(1)%3C/script%3E&tab=macro&event=%22%3E%3Csvg/onload=alert(1)%3E&asset=%3Cimg%20src=x%20onerror=alert(1)%3E'
    )
    assert r_xss.status_code == 200
    lower_body = r_xss.text.lower()
    assert "<script>alert(1)" not in lower_body
    assert "onload=alert" not in lower_body
    assert "onerror=alert" not in lower_body
    assert "<svg/onload" not in lower_body


def test_index_html_csp_compliance_no_inline_handlers_or_scripts() -> None:
    index_path = Path(__file__).resolve().parents[1] / "app" / "static" / "index.html"
    html_text = index_path.read_text(encoding="utf-8")

    # Zero inline event handler attributes (onerror=, onclick=, onload=, etc.)
    inline_handlers = re.findall(r"\son[a-z]+\s*=", html_text, flags=re.IGNORECASE)
    assert inline_handlers == [], f"Found CSP-incompatible inline event handlers: {inline_handlers}"

    # Every <script> tag must load an external src (zero inline executable scripts)
    script_tags = re.findall(r"<script\b([^>]*)>", html_text, flags=re.IGNORECASE)
    for attrs in script_tags:
        assert re.search(r'\bsrc\s*=', attrs, flags=re.IGNORECASE), (
            f"Found inline <script> tag incompatible with script-src 'self': <script{attrs}>"
        )


def test_robots_txt_svg_logo_sandbox_and_delete_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api.v1 import logos as logos_module

    client = TestClient(app)

    # 1. robots.txt disallows API & OpenAPI docs
    r_robots = client.get("/robots.txt")
    assert r_robots.status_code == 200
    assert "Disallow: /api/" in r_robots.text
    assert "Disallow: /docs" in r_robots.text
    _assert_security_headers(r_robots)

    # 2. SVG monogram fallback emits sandbox CSP header
    logos_module._clear_logo_cache()
    monkeypatch.setattr(logos_module, "_fetch_upstream_logo_png", lambda _sym: None)
    r_logo = client.get("/api/v1/logo/ZZZZ")
    assert r_logo.status_code == 200
    assert r_logo.headers["content-type"].startswith("image/svg+xml")
    assert "sandbox" in r_logo.headers.get("content-security-policy", "")

    # 3. Removed delete-account endpoint returns 404, and logo endpoint enforces rate limit
    assert client.post("/api/v1/auth/delete-account", json={"password": "x"}).status_code == 404
    reset_rate_limits()
    ip_hdr = {"X-Forwarded-For": "198.51.100.244"}
    for _ in range(300):
        r = client.get("/api/v1/logo/ZZZZ", headers=ip_hdr)
        assert r.status_code == 200
    r301 = client.get("/api/v1/logo/ZZZZ", headers=ip_hdr)
    assert r301.status_code == 429
    assert int(r301.headers["retry-after"]) >= 1
