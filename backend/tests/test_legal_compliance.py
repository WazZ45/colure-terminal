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
    client = TestClient(app)

    en_body = client.get("/privacy?lang=en").text
    assert "Data Controller" in en_body
    assert "Muhammet Mehmet Sağlam" in en_body
    assert "KVKK Article 10" in en_body
    assert "KVKK Article 11" in en_body
    assert "KVKK Article 9" in en_body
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
    assert "Muhammet Mehmet Sağlam" in tr_body
    assert "KVKK Madde 10" in tr_body
    assert "KVKK Madde 9" in tr_body
    assert "KVKK Madde 11" in tr_body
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

    # Controller name appears ONLY inside #legal-panel-privacy in index.html
    privacy_match = re.search(
        r'<div id="legal-panel-privacy"[^>]*>(.*?)</div>\s*<div id="legal-panel-cookies"',
        index_html,
        flags=re.DOTALL,
    )
    assert privacy_match is not None
    assert "Muhammet Mehmet Sağlam" in privacy_match.group(1)
    index_without_privacy = index_html.replace(privacy_match.group(1), "")
    assert "Muhammet Mehmet Sağlam" not in index_without_privacy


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
        "legal.terms_h1",
        "legal.terms_p1",
        "legal.terms_h4",
        "legal.terms_p4",
        "auth.err_google_consent_required",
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
        "legal.cookies_h1",
        "legal.cookies_p1",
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
