"""Tests for zero-account standalone legal pages, SEC EDGAR Fair Access headers, i18n parity, and repo hygiene."""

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
    assert "set-cookie" not in {k.lower() for k in resp.headers}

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


@pytest.mark.parametrize("lang", ["en", "tr"])
def test_privacy_and_cookies_pages_reflect_zero_account_architecture(
    lang: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DATA_CONTROLLER_NAME", raising=False)
    client = TestClient(app)

    privacy_html = client.get(f"/privacy?lang={lang}").text
    expected_controller = "Colure Platform İşletmecisi" if lang == "tr" else "Colure Platform Operator"
    assert expected_controller in privacy_html
    assert "Muhammet Mehmet Sağlam" not in privacy_html
    assert "KVKK" in privacy_html
    assert "GDPR" in privacy_html
    assert "Cloudflare" in privacy_html
    assert "Render" in privacy_html
    assert "SENTRY_DSN" in privacy_html
    assert "send_default_pii=False" in privacy_html
    assert "ENABLE_ACCOUNTS" not in privacy_html
    assert "Neon PostgreSQL" not in privacy_html
    assert "Google OAuth" not in privacy_html
    assert "catalyst_session" not in privacy_html
    assert "fonts.googleapis.com" not in privacy_html
    assert "fonts.gstatic.com" not in privacy_html

    cookies_html = client.get(f"/cookies?lang={lang}").text
    assert "__cf_bm" in cookies_html
    assert "cf_clearance" in cookies_html
    assert "SEC EDGAR" in cookies_html
    assert "FRED" in cookies_html
    assert "self-hosted" in cookies_html.lower()
    assert "catalyst_session" not in cookies_html
    assert "colure_oauth_state" not in cookies_html
    assert "ENABLE_ACCOUNTS" not in cookies_html
    assert "Muhammet Mehmet Sağlam" not in cookies_html


def test_terms_page_contains_spk_sec_disclaimer_and_valuation_ratios() -> None:
    client = TestClient(app)

    en_body = client.get("/terms?lang=en").text
    assert "SEC" in en_body
    assert "SPK" in en_body
    assert "Above Avg / In Line / Below Avg" in en_body
    assert "Rich / Fair / Cheap" not in en_body
    assert "Pahalı" not in en_body
    assert "Ucuz" not in en_body
    assert "not" in en_body.lower() and "investment" in en_body.lower()
    assert "Black-Scholes" in en_body
    assert "18" in en_body
    assert "Republic of Türkiye" in en_body
    assert "Muhammet Mehmet Sağlam" not in en_body

    tr_body = client.get("/terms?lang=tr").text
    assert "SPK" in tr_body
    assert "SEC" in tr_body
    assert "Ort. Üstü / Ortalama / Ort. Altı" in tr_body
    assert "Above Avg / In Line / Below Avg" in tr_body
    assert "Pahalı" not in tr_body
    assert "Ucuz" not in tr_body
    assert "Rich / Fair / Cheap" not in tr_body
    assert "yatırım" in tr_body.lower()
    assert "18" in tr_body
    assert "Türkiye Cumhuriyeti" in tr_body
    assert "Muhammet Mehmet Sağlam" not in tr_body


def test_no_evaluative_or_advisory_pricing_labels_in_user_facing_files() -> None:
    forbidden = (
        "Pahalı",
        "PAHALI",
        "Ucuz",
        "UCUZ",
        "Overpriced",
        "Underpriced",
        "Options Priced Rich",
        "Options Priced Cheap",
        "Options priced Rich",
        "Options priced Cheap",
        "Opsiyonlar Pahalı",
        "Opsiyonlar Ucuz",
        "Rich vs. history",
        "Cheap vs. history",
        "Rich / Cheap",
        "top edge",
        "behavioral signals",
        "Tarihsel sinyaller",
    )
    targets = (
        STATIC_DIR / "index.html",
        STATIC_DIR / "js" / "i18n.js",
        BACKEND_APP_DIR / "services" / "pillow_card_renderer.py",
        BACKEND_APP_DIR / "services" / "card_renderer.py",
        BACKEND_APP_DIR / "services" / "seo.py",
        BACKEND_APP_DIR / "api" / "v1" / "legal_pages.py",
    )
    offenders: list[str] = []
    for path in targets:
        text = path.read_text(encoding="utf-8")
        for needle in forbidden:
            if needle in text:
                offenders.append(f"{path.relative_to(BACKEND_APP_DIR)} contains {needle!r}")
    assert offenders == [], f"Evaluative/advisory wording found: {offenders}"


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

    monkeypatch.setenv("CONTACT_EMAIL", "ops@colure.io")
    assert sec_edgar.get_sec_user_agent() == "Colure/1.0 (ops@colure.io)"
    assert sec_edgar.get_sec_headers()["User-Agent"] == "Colure/1.0 (ops@colure.io)"
    assert sec_edgar.get_sec_headers()["Accept-Encoding"] == "gzip, deflate"

    monkeypatch.setenv("SEC_USER_AGENT", "ColureResearch/2.0 (sec-compliance@colureterminal.com)")
    assert sec_edgar.get_sec_user_agent() == "ColureResearch/2.0 (sec-compliance@colureterminal.com)"
    assert sec_edgar.get_sec_headers()["User-Agent"] == "ColureResearch/2.0 (sec-compliance@colureterminal.com)"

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
# 3. Zero-Account Frontend Markup, Footer Links & Runtime Legal Metadata
# ---------------------------------------------------------------------------


def test_index_html_is_zero_account_and_has_direct_legal_links() -> None:
    index_html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    styles_css = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")

    # Direct crawlable links in footer
    assert 'href="/terms" id="footer-legal-terms"' in index_html
    assert 'href="/privacy" id="footer-legal-privacy"' in index_html
    assert 'href="/cookies" id="footer-legal-cookies"' in index_html
    assert 'id="legal-standalone-link"' in index_html
    assert "contact@colureterminal.com" in index_html
    assert "fonts.googleapis.com" not in index_html
    assert "fonts.gstatic.com" not in index_html

    # Zero auth/account UI or CSS imports remain
    assert "auth.css" not in styles_css
    for removed in ("auth-slot", "auth-modal", "delete-account-modal", "password-reset-modal", "change-password-modal", "auth.js"):
        assert removed not in index_html, f"Found removed auth remnant in index.html: {removed}"

    # No hardcoded personal identity anywhere in index.html or i18n.js
    assert "Muhammet Mehmet Sağlam" not in index_html
    i18n_js = (STATIC_DIR / "js" / "i18n.js").read_text(encoding="utf-8")
    assert "Muhammet Mehmet Sağlam" not in i18n_js

    # Neutralized SPK-sensitive phrasing in static HTML and i18n
    for risky in ("IV crush watch", "breakout / straddle watch", "High-Conviction Streaks", "yaklaşan fırsatlar"):
        assert risky not in index_html, f"Risky phrasing in index.html: {risky!r}"
        assert risky not in i18n_js, f"Risky phrasing in i18n.js: {risky!r}"


def test_spa_injects_runtime_legal_metadata_and_sets_no_cookies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATA_CONTROLLER_NAME", "Acme Analytics A.Ş.")
    monkeypatch.setenv("CONTACT_EMAIL", "privacy@acme.example")
    monkeypatch.setenv("SOURCE_REPO_URL", "https://github.com/acme/colure-fork")
    client = TestClient(app)

    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "set-cookie" not in {k.lower() for k in r_home.headers}
    assert 'data-controller-name="Acme Analytics A.Ş."' in r_home.text
    assert 'data-contact-email="privacy@acme.example"' in r_home.text
    assert 'data-source-repo-url="https://github.com/acme/colure-fork"' in r_home.text
    assert 'href="https://github.com/acme/colure-fork" id="footer-source-link"' in r_home.text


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
    assert not any(k.startswith("auth.") for k in en_set), "Leftover auth.* keys found"

    required_keys = {
        "footer.source",
        "legal.default_controller",
        "legal.terms_h1",
        "legal.terms_p1",
        "legal.terms_h4",
        "legal.terms_p4",
        "legal.privacy_h0",
        "legal.privacy_p0",
        "legal.privacy_h1",
        "legal.privacy_p1",
        "legal.privacy_h2",
        "legal.privacy_p2",
        "legal.privacy_h3",
        "legal.privacy_p3",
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
# 5. Brand & Removed-Module Hygiene Regression Guard
# ---------------------------------------------------------------------------


def test_no_stale_brand_or_auth_module_references_in_app_code() -> None:
    forbidden = (
        "catalyst-terminal.local",
        "CatalystTerminal",
        "app.db.user_store",
        "app.services.auth_service",
        "app.services.google_oauth",
        "app.services.mailer",
        "app.api.v1.auth",
    )
    offenders: list[str] = []
    for path in BACKEND_APP_DIR.rglob("*"):
        if not path.is_file() or path.suffix not in {".py", ".js", ".html", ".css"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for needle in forbidden:
            if needle in text:
                offenders.append(f"{path.relative_to(BACKEND_APP_DIR)} contains {needle!r}")

    assert offenders == [], f"Stale references found: {offenders}"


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
        ".github/workflows/codeql.yml",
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
