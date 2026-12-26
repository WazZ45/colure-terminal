"""Tests for standalone legal pages, SEC EDGAR Fair Access headers, consent markup, i18n parity, and brand hygiene."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.services import sec_edgar
from app.services.providers import sec_earnings_fast

BACKEND_APP_DIR = Path(__file__).resolve().parents[1] / "app"
STATIC_DIR = BACKEND_APP_DIR / "static"


# ---------------------------------------------------------------------------
# 1. Standalone Crawlable Legal Pages (/terms, /privacy, /cookies)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/terms", "/privacy", "/cookies"])
@pytest.mark.parametrize("lang", ["en", "tr"])
def test_legal_pages_return_crawlable_html_en_and_tr(
    path: str,
    lang: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CONTACT_EMAIL", raising=False)
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)

    client = TestClient(app)
    resp = client.get(f"{path}?lang={lang}")

    assert resp.status_code == 200
    assert "text/html" in resp.headers.get("content-type", "")
    assert resp.headers.get("x-content-type-options") == "nosniff"
    assert "content-security-policy" in resp.headers

    body = resp.text
    assert f'<html lang="{lang}">' in body
    assert '<meta name="robots" content="index, follow"' in body
    assert f'<link rel="canonical" href="https://colureterminal.com{path}"' in body
    assert f'href="/{path.lstrip("/")}?lang=en"' in body
    assert f'href="/{path.lstrip("/")}?lang=tr"' in body
    assert 'href="/?lang=' in body
    assert "contact@colureterminal.com" in body
    assert 'href="/static/css/fonts.css"' in body
    assert "fonts.googleapis.com" not in body
    assert "fonts.gstatic.com" not in body
    assert "<script" not in body.lower()


def test_legal_pages_default_and_invalid_lang_fallback_to_en(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CONTACT_EMAIL", raising=False)
    client = TestClient(app)

    r_default = client.get("/privacy")
    r_invalid = client.get("/privacy?lang=de")

    assert r_default.status_code == 200
    assert '<html lang="en">' in r_default.text
    assert r_invalid.status_code == 200
    assert '<html lang="en">' in r_invalid.text


def test_legal_pages_respect_contact_email_and_public_base_url_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CONTACT_EMAIL", "legal@example-colureterminal.com")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://analytics.colure.example/")
    monkeypatch.setenv("DATA_CONTROLLER_NAME", "Example Controller")

    client = TestClient(app)
    resp = client.get("/privacy?lang=en")

    assert resp.status_code == 200
    assert "legal@example-colureterminal.com" in resp.text
    assert 'href="mailto:legal@example-colureterminal.com"' in resp.text
    assert '<link rel="canonical" href="https://analytics.colure.example/privacy"' in resp.text
    assert "Example Controller" in resp.text


def test_legal_pages_escape_env_values_against_html_injection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CONTACT_EMAIL", 'evil@x.com"><script>alert(1)</script>')
    monkeypatch.setenv("PUBLIC_BASE_URL", 'https://colureterminal.com/"><img src=x>')
    monkeypatch.setenv("DATA_CONTROLLER_NAME", '<b>Evil</b><script>alert(2)</script>')

    client = TestClient(app)
    resp = client.get("/privacy")

    assert resp.status_code == 200
    assert "<script>alert(1)</script>" not in resp.text
    assert "<script>alert(2)</script>" not in resp.text
    assert "<b>Evil</b>" not in resp.text
    assert "<img src=x>" not in resp.text


def test_privacy_page_discloses_kvkk_controller_and_cross_border_transfer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DATA_CONTROLLER_NAME", raising=False)
    monkeypatch.setenv("ENABLE_ACCOUNTS", "1")
    client = TestClient(app)

    en_body = client.get("/privacy?lang=en").text
    assert "Data Controller" in en_body
    assert "Colure Platform Operator" in en_body
    assert "Muhammet Mehmet Sağlam" not in en_body
    assert "KVKK Article 10" in en_body
    assert "KVKK Article 11" in en_body
    assert "KVKK Article 9" in en_body
    assert "5 business days" in en_body
    assert "GDPR" in en_body
    assert "Cloudflare" in en_body
    assert "Render" in en_body
    assert "Neon PostgreSQL" in en_body
    assert "US West 2" in en_body
    assert "Google OAuth" in en_body
    assert "30 days" in en_body
    assert "24 hours" in en_body
    assert "fonts.googleapis.com" not in en_body
    assert "fonts.gstatic.com" not in en_body
    assert "TLS" in en_body

    tr_body = client.get("/privacy?lang=tr").text
    assert "Veri Sorumlusu" in tr_body
    assert "Colure Platform İşletmecisi" in tr_body
    assert "Muhammet Mehmet Sağlam" not in tr_body
    assert "KVKK Madde 10" in tr_body
    assert "KVKK Madde 9" in tr_body
    assert "KVKK Madde 11" in tr_body
    assert "5 iş günü" in tr_body
    assert "GDPR" in tr_body
    assert "Cloudflare" in tr_body
    assert "Render" in tr_body
    assert "Neon PostgreSQL" in tr_body
    assert "US West 2" in tr_body
    assert "Google OAuth" in tr_body
    assert "30 gün" in tr_body
    assert "24 saat" in tr_body
    assert "fonts.googleapis.com" not in tr_body
    assert "fonts.gstatic.com" not in tr_body


def test_terms_page_contains_spk_sec_disclaimer_and_valuation_ratios() -> None:
    client = TestClient(app)

    en_body = client.get("/terms?lang=en").text
    assert "SEC" in en_body
    assert "SPK" in en_body
    assert "Rich / Fair / Cheap" in en_body
    assert "not" in en_body.lower() and "investment" in en_body.lower()
    assert "Black-Scholes" in en_body
    assert "18" in en_body
    assert "Republic of Türkiye" in en_body
    assert "Muhammet Mehmet Sağlam" not in en_body

    tr_body = client.get("/terms?lang=tr").text
    assert "SPK" in tr_body
    assert "SEC" in tr_body
    assert "Pahalı / Adil / Ucuz" in tr_body
    assert "Rich / Fair / Cheap" in tr_body
    assert "yatırım" in tr_body.lower()
    assert "18" in tr_body
    assert "Türkiye Cumhuriyeti" in tr_body
    assert "Muhammet Mehmet Sağlam" not in tr_body


def test_cookies_page_contains_public_data_attribution_and_session_cookie_notice() -> None:
    client = TestClient(app)

    en_body = client.get("/cookies?lang=en").text
    assert "HttpOnly" in en_body
    assert "catalyst_session" in en_body
    assert "colure_oauth_state" in en_body
    assert "SEC EDGAR" in en_body
    assert "FRED" in en_body
    assert "self-hosted" in en_body.lower()
    assert "fonts.googleapis.com" not in en_body
    assert "Muhammet Mehmet Sağlam" not in en_body

    tr_body = client.get("/cookies?lang=tr").text
    assert "HttpOnly" in tr_body
    assert "catalyst_session" in tr_body
    assert "colure_oauth_state" in tr_body
    assert "SEC EDGAR" in tr_body
    assert "FRED" in tr_body
    assert "self-hosted" in tr_body.lower()
    assert "fonts.googleapis.com" not in tr_body
    assert "Muhammet Mehmet Sağlam" not in tr_body


# ---------------------------------------------------------------------------
# 2. SEC EDGAR Fair Access User-Agent Compliance
# ---------------------------------------------------------------------------


def test_sec_user_agent_defaults_and_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    monkeypatch.delenv("CONTACT_EMAIL", raising=False)

    default_ua = sec_edgar.get_sec_user_agent()
    assert default_ua == "Colure/1.0 (contact@colureterminal.com)"
    assert ".local" not in default_ua
    assert "CatalystTerminal" not in default_ua

    # CONTACT_EMAIL fallback
    monkeypatch.setenv("CONTACT_EMAIL", "ops@colure.io")
    assert sec_edgar.get_sec_user_agent() == "Colure/1.0 (ops@colure.io)"
    assert sec_edgar.get_sec_headers()["User-Agent"] == "Colure/1.0 (ops@colure.io)"
    assert sec_edgar.get_sec_headers()["Accept-Encoding"] == "gzip, deflate"

    # Explicit SEC_USER_AGENT takes precedence over CONTACT_EMAIL
    monkeypatch.setenv("SEC_USER_AGENT", "ColureResearch/2.0 (sec-compliance@colureterminal.com)")
    assert sec_edgar.get_sec_user_agent() == "ColureResearch/2.0 (sec-compliance@colureterminal.com)"
    assert sec_edgar.get_sec_headers()["User-Agent"] == "ColureResearch/2.0 (sec-compliance@colureterminal.com)"

    # Fast 8-K SEC provider also inherits dynamic SEC_USER_AGENT
    fast_headers = sec_earnings_fast._get_sec_headers()
    assert fast_headers["User-Agent"] == "ColureResearch/2.0 (sec-compliance@colureterminal.com)"
    assert fast_headers["Accept"] == "application/json"


def test_sec_edgar_client_sends_dynamic_user_agent_header(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SEC_USER_AGENT", "ColureClient/1.5 (edgar@colureterminal.com)")

    captured_calls: list[dict[str, Any]] = []

    class _FakeResp:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}}

    class _FakeSession:
        def get(self, url: str, **kwargs: Any) -> _FakeResp:
            captured_calls.append({"url": url, "headers": kwargs.get("headers")})
            return _FakeResp()

    monkeypatch.setattr(sec_edgar, "_get_sec_http_session", lambda: _FakeSession())

    client = sec_edgar.SecEdgarClient(timeout=2.0)
    mapping = client.fetch_ticker_cik_map()
    assert "AAPL" in mapping
    assert captured_calls[0]["headers"]["User-Agent"] == "ColureClient/1.5 (edgar@colureterminal.com)"

    facts = client.fetch_company_facts("0000320193")
    assert isinstance(facts, dict)
    assert captured_calls[1]["headers"]["User-Agent"] == "ColureClient/1.5 (edgar@colureterminal.com)"


# ---------------------------------------------------------------------------
# 3. In-App Registration Consent Markup, Direct Footer Links & Modal Parity
# ---------------------------------------------------------------------------


def test_index_html_has_registration_consent_and_direct_legal_links() -> None:
    index_html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")

    # Direct crawlable links in footer
    assert 'href="/terms" id="footer-legal-terms"' in index_html
    assert 'href="/privacy" id="footer-legal-privacy"' in index_html
    assert 'href="/cookies" id="footer-legal-cookies"' in index_html

    # Consent checkbox nested inside #auth-legal-notice
    notice_match = re.search(
        r'<div id="auth-legal-notice"[^>]*>(.*?)</div>',
        index_html,
        flags=re.DOTALL,
    )
    assert notice_match is not None, "#auth-legal-notice block missing in index.html"
    notice_html = notice_match.group(1)
    assert 'class="auth-consent-label"' in notice_html
    assert 'type="checkbox" id="auth-legal-consent"' in notice_html
    assert 'id="auth-open-terms-btn"' in notice_html
    assert 'id="auth-open-privacy-btn"' in notice_html

    # Legal modal covers KVKK Article 10 controller, cross-border transfer, and standalone page link
    assert 'data-i18n="legal.privacy_h0"' in index_html
    assert 'data-i18n="legal.privacy_p0"' in index_html
    assert 'data-i18n="legal.privacy_h4"' in index_html
    assert 'data-i18n="legal.privacy_p4"' in index_html
    assert 'data-i18n="legal.terms_h4"' in index_html
    assert 'id="legal-standalone-link"' in index_html
    assert 'contact@colureterminal.com' in index_html
    assert "fonts.googleapis.com" not in index_html
    assert "fonts.gstatic.com" not in index_html

    # No hardcoded personal identity anywhere in index.html or i18n.js
    assert "Muhammet Mehmet Sağlam" not in index_html
    i18n_js = (STATIC_DIR / "js" / "i18n.js").read_text(encoding="utf-8")
    assert "Muhammet Mehmet Sağlam" not in i18n_js

    # Neutralized SPK-sensitive phrasing in static HTML and i18n
    for risky in ("IV crush watch", "breakout / straddle watch", "High-Conviction Streaks", "yaklaşan fırsatlar"):
        assert risky not in index_html, f"Risky phrasing in index.html: {risky!r}"
        assert risky not in i18n_js, f"Risky phrasing in i18n.js: {risky!r}"


def test_legal_js_wires_capture_phase_registration_consent_validation() -> None:
    legal_js = (STATIC_DIR / "js" / "legal.js").read_text(encoding="utf-8")

    assert '$("auth-form")' in legal_js
    assert '$("auth-legal-notice")' in legal_js
    assert '$("auth-legal-consent")' in legal_js
    assert '$("auth-form-error")' in legal_js
    assert 'auth.err_legal_consent' in legal_js
    assert "stopImmediatePropagation()" in legal_js
    # Capture-phase submit listener (third arg `true`)
    assert re.search(r'addEventListener\(\s*"submit".*?\btrue\s*\)', legal_js, flags=re.DOTALL)


# ---------------------------------------------------------------------------
# 4. Bilingual EN/TR i18n Key Parity
# ---------------------------------------------------------------------------


def _extract_i18n_keys(i18n_js: str, locale: str) -> list[str]:
    marker = f"\n  {locale}: {{"
    start = i18n_js.find(marker)
    assert start != -1, f"Could not find locale block '{locale}' in i18n.js"

    if locale == "en":
        end = i18n_js.find("\n  tr: {", start)
    else:
        end = i18n_js.find("\n};", start)
    assert end != -1, f"Could not find end of locale block '{locale}' in i18n.js"

    block = i18n_js[start:end]
    return re.findall(r'^\s*"([^"]+)"\s*:', block, flags=re.MULTILINE)


def test_i18n_en_tr_exact_key_parity_and_legal_keys() -> None:
    i18n_js = (STATIC_DIR / "js" / "i18n.js").read_text(encoding="utf-8")

    en_keys = _extract_i18n_keys(i18n_js, "en")
    tr_keys = _extract_i18n_keys(i18n_js, "tr")

    assert len(en_keys) > 200
    assert len(en_keys) == len(set(en_keys)), "Duplicate keys found in MESSAGES.en"
    assert len(tr_keys) == len(set(tr_keys)), "Duplicate keys found in MESSAGES.tr"

    en_set = set(en_keys)
    tr_set = set(tr_keys)
    assert en_set - tr_set == set(), f"Keys missing in TR: {sorted(en_set - tr_set)}"
    assert tr_set - en_set == set(), f"Keys missing in EN: {sorted(tr_set - en_set)}"

    required_keys = {
        "auth.err_legal_consent",
        "auth.legal_prefix",
        "auth.legal_and",
        "auth.legal_suffix",
        "footer.source",
        "legal.terms_h1",
        "legal.terms_p1",
        "legal.terms_h4",
        "legal.terms_p4",
        "auth.err_google_consent_required",
        "legal.default_controller",
        "legal.privacy_h0",
        "legal.privacy_p0",
        "legal.privacy_h1",
        "legal.privacy_p1",
        "legal.privacy_h2",
        "legal.privacy_p2",
        "legal.privacy_h3",
        "legal.privacy_p3",
        "legal.privacy_h4",
        "legal.privacy_p4",
        "legal.privacy_guest_h1",
        "legal.privacy_guest_p1",
        "legal.privacy_guest_h2",
        "legal.privacy_guest_p2",
        "legal.privacy_guest_h3",
        "legal.privacy_guest_p3",
        "legal.cookies_h1",
        "legal.cookies_p1",
        "legal.cookies_guest_h1",
        "legal.cookies_guest_p1",
        "legal.cookies_h2",
        "legal.cookies_p2",
        "legal.cookies_h3",
        "legal.cookies_p3",
        "legal.open_page",
    }
    assert required_keys.issubset(en_set)
    assert required_keys.issubset(tr_set)


# ---------------------------------------------------------------------------
# 5. Brand Hygiene Regression Guard
# ---------------------------------------------------------------------------


def test_no_stale_catalyst_terminal_local_in_app_code() -> None:
    forbidden = ("catalyst-terminal.local", "CatalystTerminal")
    offenders: list[str] = []
    for path in BACKEND_APP_DIR.rglob("*"):
        if not path.is_file() or path.suffix not in {".py", ".js", ".html", ".css"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for needle in forbidden:
            if needle in text:
                offenders.append(f"{path.relative_to(BACKEND_APP_DIR)} contains {needle!r}")

    assert offenders == [], f"Stale brand identifiers found: {offenders}"


# ---------------------------------------------------------------------------
# 6. Font Licenses, AGPL-3.0 Source Offer, Legacy CDN Cleanup & Repo Hygiene
# ---------------------------------------------------------------------------


def test_font_ofl_license_and_third_party_attributions_present() -> None:
    repo_root = BACKEND_APP_DIR.parents[1]
    ofl_path = STATIC_DIR / "fonts" / "OFL-1.1.txt"
    tpl_path = repo_root / "THIRD_PARTY_LICENSES.md"

    assert ofl_path.is_file(), "Missing backend/app/static/fonts/OFL-1.1.txt"
    assert tpl_path.is_file(), "Missing THIRD_PARTY_LICENSES.md"

    ofl_text = ofl_path.read_text(encoding="utf-8")
    tpl_text = tpl_path.read_text(encoding="utf-8")

    for required in (
        "SIL OPEN FONT LICENSE Version 1.1",
        "IBM Plex Mono",
        "Newsreader",
        "Plus Jakarta Sans",
    ):
        assert required in ofl_text, f"{required!r} missing from OFL-1.1.txt"

    for required in ("SIL OFL 1.1", "IBM Plex Mono", "Newsreader", "Plus Jakarta Sans", "AGPL-3.0"):
        assert required in tpl_text, f"{required!r} missing from THIRD_PARTY_LICENSES.md"


@pytest.mark.parametrize("path", ["/terms", "/privacy", "/cookies"])
@pytest.mark.parametrize("lang", ["en", "tr"])
def test_agpl_source_offer_link_on_legal_pages_and_index(
    path: str,
    lang: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SOURCE_REPO_URL", raising=False)
    client = TestClient(app)
    resp = client.get(f"{path}?lang={lang}")
    assert resp.status_code == 200
    assert "https://github.com/WazZ45/colure-terminal" in resp.text

    if lang == "en" and path == "/terms":
        index_html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        assert 'id="footer-source-link"' in index_html
        assert 'href="https://github.com/WazZ45/colure-terminal"' in index_html


def test_source_repo_url_env_override_is_html_escaped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SOURCE_REPO_URL", 'https://github.com/example/repo"><script>alert(3)</script>')
    client = TestClient(app)
    resp = client.get("/terms?lang=en")
    assert resp.status_code == 200
    assert "<script>alert(3)</script>" not in resp.text
    assert "&lt;script&gt;alert(3)&lt;/script&gt;" in resp.text


def test_legacy_chromium_card_renderers_have_no_google_fonts_cdn() -> None:
    for rel in ("services/card_renderer.py", "services/macro_card_renderer.py"):
        text = (BACKEND_APP_DIR / rel).read_text(encoding="utf-8")
        assert "fonts.googleapis.com" not in text, f"{rel} still references fonts.googleapis.com"
        assert "fonts.gstatic.com" not in text, f"{rel} still references fonts.gstatic.com"


def test_github_community_files_and_cargo_metadata_present() -> None:
    repo_root = BACKEND_APP_DIR.parents[1]
    expected_files = (
        "CODE_OF_CONDUCT.md",
        ".github/dependabot.yml",
        ".github/PULL_REQUEST_TEMPLATE.md",
        ".github/ISSUE_TEMPLATE/bug_report.yml",
        ".github/ISSUE_TEMPLATE/feature_request.yml",
        ".github/ISSUE_TEMPLATE/config.yml",
    )
    for rel in expected_files:
        assert (repo_root / rel).is_file(), f"Missing repository health file: {rel}"

    cargo_toml = (repo_root / "engine" / "Cargo.toml").read_text(encoding="utf-8")
    assert 'license = "AGPL-3.0-only"' in cargo_toml
    assert "Catalyst Terminal" not in cargo_toml
    assert 'repository = "https://github.com/WazZ45/colure-terminal"' in cargo_toml


# ---------------------------------------------------------------------------
# 7. ENABLE_ACCOUNTS=0 Privacy-by-Default Mode & Security Audit Fixes
# ---------------------------------------------------------------------------


def test_enable_accounts_disabled_blocks_auth_never_sets_cookies_or_opens_user_store(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.api.v1.auth as auth_api
    import app.db.user_store as user_store_mod

    monkeypatch.setenv("ENABLE_ACCOUNTS", "0")

    def _boom(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("UserStore must not be instantiated when ENABLE_ACCOUNTS=0")

    monkeypatch.setattr(user_store_mod, "UserStore", _boom)
    monkeypatch.setattr(auth_api, "UserStore", _boom)
    monkeypatch.setattr(auth_api, "get_auth_service", _boom)

    client = TestClient(app)

    # 1. /auth/me returns 200 with accounts_enabled=False and ZERO set-cookie headers
    for cookies in (None, {"catalyst_session": "stale-token-value"}):
        r_me = client.get("/api/v1/auth/me", cookies=cookies)
        assert r_me.status_code == 200
        assert r_me.headers.get("cache-control") == "no-store"
        assert "set-cookie" not in {k.lower() for k in r_me.headers}
        assert r_me.json() == {
            "authenticated": False,
            "user": None,
            "preferences": None,
            "pinned_tickers": [],
            "google_oauth_enabled": False,
            "accounts_enabled": False,
        }

    # 2. All account routes return 403 no-store with zero set-cookie headers
    blocked_calls = [
        ("POST", "/api/v1/auth/register", {"email": "a@b.com", "password": "Password123", "terms_accepted": True}),
        ("POST", "/api/v1/auth/login", {"email": "a@b.com", "password": "Password123"}),
        ("POST", "/api/v1/auth/logout", None),
        ("POST", "/api/v1/auth/logout-all", None),
        ("POST", "/api/v1/auth/change-password", {"current_password": "old", "new_password": "Password123"}),
        ("POST", "/api/v1/auth/forgot-password", {"email": "a@b.com"}),
        ("POST", "/api/v1/auth/reset-password", {"token": "abc", "new_password": "Password123"}),
        ("POST", "/api/v1/auth/verify-email", {"token": "abc"}),
        ("POST", "/api/v1/auth/resend-verification", None),
        ("GET", "/api/v1/auth/google/start", None),
        ("GET", "/api/v1/auth/google/callback?code=x&state=y", None),
        ("PUT", "/api/v1/auth/preferences", {"theme": "dark"}),
        ("PUT", "/api/v1/auth/watchlist", {"tickers": ["NVDA"]}),
        ("GET", "/api/v1/auth/export", None),
        ("POST", "/api/v1/auth/delete-account", {"password": "Password123"}),
        ("GET", "/api/v1/watchlists", None),
        ("POST", "/api/v1/watchlists", {"name": "Tech"}),
        ("GET", "/api/v1/watchlists/wl-1/summary", None),
        ("PATCH", "/api/v1/watchlists/wl-1", {"name": "Renamed"}),
        ("DELETE", "/api/v1/watchlists/wl-1", None),
        ("POST", "/api/v1/watchlists/wl-1/items", {"ticker": "NVDA"}),
        ("PATCH", "/api/v1/watchlists/wl-1/items/NVDA", {"note": "hi"}),
        ("DELETE", "/api/v1/watchlists/wl-1/items/NVDA", None),
        ("PUT", "/api/v1/watchlists/wl-1/reorder", {"tickers": ["NVDA"]}),
    ]
    for method, url, payload in blocked_calls:
        resp = client.request(method, url, json=payload, follow_redirects=False)
        assert resp.status_code == 403, f"Expected 403 for {method} {url}, got {resp.status_code}"
        assert resp.headers.get("cache-control") == "no-store"
        assert "set-cookie" not in {k.lower() for k in resp.headers}, f"Unexpected cookie on {method} {url}"

    # 3. Guest watchlist summary MUST stay active with zero UserStore access and zero cookies
    r_guest = client.get("/api/v1/watchlists/guest/summary?tickers=NVDA,AAPL&quarters=12")
    assert r_guest.status_code == 200
    assert "set-cookie" not in {k.lower() for k in r_guest.headers}
    body = r_guest.json()
    assert body["watchlist"] is None
    assert [it["ticker"] for it in body["items"]] == ["NVDA", "AAPL"]


@pytest.mark.parametrize("lang", ["en", "tr"])
def test_legal_pages_reflect_disabled_accounts_mode(
    lang: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENABLE_ACCOUNTS", "0")
    monkeypatch.delenv("DATA_CONTROLLER_NAME", raising=False)
    client = TestClient(app)

    privacy_html = client.get(f"/privacy?lang={lang}").text
    assert "ENABLE_ACCOUNTS=0" in privacy_html
    expected_controller = "Colure Platform İşletmecisi" if lang == "tr" else "Colure Platform Operator"
    assert expected_controller in privacy_html
    assert "Muhammet Mehmet Sağlam" not in privacy_html
    assert "SENTRY_DSN" in privacy_html
    assert "send_default_pii=False" in privacy_html
    assert "Neon PostgreSQL" not in privacy_html
    assert "Google OAuth 2.0" not in privacy_html

    cookies_html = client.get(f"/cookies?lang={lang}").text
    assert "ENABLE_ACCOUNTS=0" in cookies_html
    assert "catalyst_session" in cookies_html
    assert "__cf_bm" in cookies_html
    assert "cf_clearance" in cookies_html
    assert "Muhammet Mehmet Sağlam" not in cookies_html


def test_spa_injects_runtime_legal_metadata_attributes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATA_CONTROLLER_NAME", "Acme Analytics A.Ş.")
    monkeypatch.setenv("CONTACT_EMAIL", "privacy@acme.example")
    monkeypatch.setenv("SOURCE_REPO_URL", "https://github.com/acme/colure-fork")
    client = TestClient(app)

    monkeypatch.setenv("ENABLE_ACCOUNTS", "0")
    r_guest = client.get("/")
    assert r_guest.status_code == 200
    assert 'data-accounts-enabled="0"' in r_guest.text
    assert 'data-controller-name="Acme Analytics A.Ş."' in r_guest.text
    assert 'data-contact-email="privacy@acme.example"' in r_guest.text
    assert 'data-source-repo-url="https://github.com/acme/colure-fork"' in r_guest.text
    assert 'href="https://github.com/acme/colure-fork" id="footer-source-link"' in r_guest.text

    monkeypatch.setenv("ENABLE_ACCOUNTS", "1")
    r_acct = client.get("/")
    assert r_acct.status_code == 200
    assert 'data-accounts-enabled="1"' in r_acct.text


def test_sanitized_503_for_calendar_export_macro_and_macro_cards() -> None:
    from app.api.v1.earnings import get_earnings_service
    from app.api.v1.macro import get_macro_service
    from app.services.macro_service import MacroDataUnavailableError
    from app.services.providers import ProviderError

    class _EmptyCache:
        def list_keys_by_prefix(self, _prefix: str) -> list[str]:
            return []

        def get(self, _key: str, **_kwargs: Any) -> Any:
            return None

    class _FakeEarningsSvc:
        cache = _EmptyCache()

        def get_earnings_report(self, **_kwargs: Any) -> Any:
            raise ProviderError("secret-internal-upstream-trace-123")

    class _FakeMacroSvc:
        def get_macro_report(self, **_kwargs: Any) -> Any:
            raise MacroDataUnavailableError("secret-macro-upstream-trace-456")

    app.dependency_overrides[get_earnings_service] = lambda: _FakeEarningsSvc()
    app.dependency_overrides[get_macro_service] = lambda: _FakeMacroSvc()
    try:
        client = TestClient(app)
        r_ics = client.get("/api/v1/earnings/NVDA/calendar.ics")
        assert r_ics.status_code == 503
        assert "secret-internal-upstream-trace-123" not in r_ics.text

        r_mac = client.get("/api/v1/macro/FOMC?asset=SPY")
        assert r_mac.status_code == 503
        assert "secret-macro-upstream-trace-456" not in r_mac.text

        r_card = client.get("/api/v1/macro/FOMC/card.png?asset=SPY")
        assert r_card.status_code == 503
        assert "secret-macro-upstream-trace-456" not in r_card.text
    finally:
        app.dependency_overrides.clear()


def test_mailer_refuses_plaintext_smtp_auth_and_redacts_in_json_log_mode(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging
    from app.services.mailer import Mailer, MailerError

    # 1. Plaintext SMTP auth refused when server lacks STARTTLS
    class _NoTLSServer:
        def __init__(self, _host: str, _port: int, timeout: float = 10.0) -> None:
            pass

        def __enter__(self) -> _NoTLSServer:
            return self

        def __exit__(self, *_args: Any) -> None:
            return None

        def ehlo(self) -> None:
            return None

        def has_extn(self, _name: str) -> bool:
            return False

    monkeypatch.setattr("smtplib.SMTP", _NoTLSServer)
    mailer_smtp = Mailer(
        smtp_host="smtp.example.com",
        smtp_port=587,
        smtp_user="user",
        smtp_pass="pass",
    )
    with pytest.raises(MailerError, match="STARTTLS"):
        mailer_smtp.send_password_reset_email(to_email="u@example.com", reset_token="tok_123")

    # 2. LOG_FORMAT=json triggers production token redaction even without RENDER env var
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.delenv("REQUIRE_PERSISTENT_DB", raising=False)
    monkeypatch.delenv("DISABLE_DOCS", raising=False)
    monkeypatch.delenv("MAILER_LOG_TOKENS", raising=False)
    monkeypatch.setenv("LOG_FORMAT", "json")
    mailer_log = Mailer(resend_api_key="", smtp_host="")
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.services.mailer"):
        mailer_log.send_password_reset_email(to_email="hidden@example.com", reset_token="secret_json_tok")
    assert "secret_json_tok" not in caplog.text
    assert "hidden@example.com" not in caplog.text


def test_logo_redirect_handler_blocks_disallowed_hosts_and_http() -> None:
    import urllib.error
    import urllib.request
    from app.api.v1.logos import _SafeLogoRedirectHandler

    handler = _SafeLogoRedirectHandler()
    req = urllib.request.Request("https://assets.parqet.com/logos/symbol/NVDA?format=png")

    for bad_url in (
        "http://assets.parqet.com/logos/symbol/NVDA?format=png",
        "https://169.254.169.254/latest/meta-data/",
        "https://evil.example.com/logo.png",
        "file:///etc/passwd",
    ):
        with pytest.raises(urllib.error.URLError, match="disallowed host"):
            handler.redirect_request(req, None, 302, "Found", {}, bad_url)

    allowed = handler.redirect_request(
        req, None, 302, "Found", {}, "https://cdn.parqet.com/logos/NVDA.png"
    )
    assert allowed is not None
    assert allowed.full_url == "https://cdn.parqet.com/logos/NVDA.png"
