"""Comprehensive tests for SEO clean URLs, JSON-LD, XML sitemap, robots.txt, viral sharing, and .ics export."""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from fastapi.testclient import TestClient
import pytest

from app.api.v1.calendar_export import build_earnings_ics, escape_ics_text, fold_ics_line
from app.api.v1.earnings import get_earnings_service
from app.db.cache import SQLiteCache
from app.main import app
from app.models.earnings import (
    EarningsEvent,
    EarningsReportResponse,
    EarningsSummary,
    OptionsImpliedMove,
)
from app.services.earnings_service import EarningsService, TickerNotFoundError
from app.services.seo import build_sitemap_xml


def _extract_json_ld(html_text: str) -> dict:
    match = re.search(
        r'<script\s+type="application/ld\+json">(.*?)</script>',
        html_text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    assert match is not None, "Expected <script type='application/ld+json'> block in HTML response"
    return json.loads(match.group(1))


def _sample_report(
    ticker: str = "NVDA",
    *,
    next_earnings_date: str | None = "2027-02-24",
    include_options: bool = True,
) -> EarningsReportResponse:
    options = (
        OptionsImpliedMove(
            spot_price=140.25,
            next_earnings_date=next_earnings_date,
            selected_expiry="2027-02-26",
            dte_days=14,
            is_earnings_expiry=True,
            atm_strike=140.0,
            call_mid=6.20,
            put_mid=5.90,
            straddle_price=12.10,
            straddle_pct=8.63,
            total_expiry_implied_move_pct=7.34,
            pre_earnings_expiry=None,
            pre_earnings_atm_iv=None,
            post_earnings_atm_iv=0.64,
            iv_source="black_scholes_solver",
            pure_earnings_implied_move_pct=6.85,
            valuation_vs_history="Rich",
            note="Near-term expiry; ATM straddle implies single-event earnings move.",
        )
        if include_options
        else None
    )
    return EarningsReportResponse(
        ticker=ticker,
        company_name="NVIDIA Corporation",
        as_of="2026-12-20",
        spot_price=140.25,
        quarters_analyzed=1,
        cached=False,
        summary=EarningsSummary(
            avg_realized_move_pct=5.40,
            median_realized_move_pct=5.40,
            eps_beat_rate_pct=100.0,
            gap_up_count=1,
            gap_up_fade_rate_pct=0.0,
        ),
        options_implied=options,
        events=[
            EarningsEvent(
                earnings_date="2026-11-18",
                session="AMC",
                reaction_date="2026-11-19",
                eps_estimate=0.82,
                eps_actual=0.90,
                eps_surprise_pct=9.8,
                gap_pct=4.1,
                intraday_pct=1.3,
                day1_move_pct=5.4,
                abs_move_pct=5.4,
                gap_behavior="Gap-Up & Go",
                drift_5d_pct=2.2,
                drift_20d_pct=5.1,
            )
        ],
    )


class _StubEarningsService(EarningsService):
    def __init__(self, cache: SQLiteCache) -> None:
        super().__init__(cache=cache, ttl_seconds=3600, stale_while_revalidate=False)

    def _fetch_and_compute(self, ticker_symbol: str, quarters: int) -> EarningsReportResponse:
        if ticker_symbol == "MISSING":
            raise TickerNotFoundError(f"No data for '{ticker_symbol}'")
        if ticker_symbol == "NODATE":
            return _sample_report(ticker_symbol, next_earnings_date=None, include_options=False)
        return _sample_report(ticker_symbol)


# ---------------------------------------------------------------------------
# 1. Clean SPA Routes, Canonical Links, Meta Descriptions & JSON-LD
# ---------------------------------------------------------------------------


def test_clean_spa_routes_emit_tailored_seo_metadata_and_json_ld(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://colureterminal.com/")
    client = TestClient(app)

    # /earnings/{ticker}
    r_earn = client.get("/earnings/nvda")
    assert r_earn.status_code == 200
    assert "no-cache" in r_earn.headers.get("cache-control", "")
    assert "<title>NVDA Earnings Memory &amp; Options Implied Move — Colure</title>" in r_earn.text
    assert '<link rel="canonical" href="https://colureterminal.com/earnings/NVDA" />' in r_earn.text
    assert '<meta property="og:url" content="https://colureterminal.com/earnings/NVDA" />' in r_earn.text
    assert '<meta name="description" content="Historical NVDA earnings reactions' in r_earn.text
    assert 'content="https://colureterminal.com/api/v1/earnings/NVDA/card.png?quarters=12"' in r_earn.text
    ld_earn = _extract_json_ld(r_earn.text)
    assert ld_earn["@context"] == "https://schema.org"
    assert ld_earn["@type"] == "Dataset"
    assert ld_earn["url"] == "https://colureterminal.com/earnings/NVDA"
    assert "NVDA" in ld_earn["name"]

    # /macro/{event_type} (default SPY asset -> clean canonical without asset query)
    r_macro_default = client.get("/macro/fomc")
    assert r_macro_default.status_code == 200
    assert "<title>FOMC × SPY Macro Study — Colure</title>" in r_macro_default.text
    assert '<link rel="canonical" href="https://colureterminal.com/macro/FOMC" />' in r_macro_default.text
    assert '<meta property="og:url" content="https://colureterminal.com/macro/FOMC" />' in r_macro_default.text
    assert 'content="https://colureterminal.com/api/v1/macro/FOMC/card.png?asset=SPY"' in r_macro_default.text
    ld_macro = _extract_json_ld(r_macro_default.text)
    assert ld_macro["@type"] == "Dataset"
    assert ld_macro["url"] == "https://colureterminal.com/macro/FOMC"

    # /macro/{event_type}?asset=QQQ (custom asset included in canonical)
    r_macro_qqq = client.get("/macro/cpi?asset=qqq")
    assert r_macro_qqq.status_code == 200
    assert "<title>CPI × QQQ Macro Study — Colure</title>" in r_macro_qqq.text
    assert '<link rel="canonical" href="https://colureterminal.com/macro/CPI?asset=QQQ" />' in r_macro_qqq.text
    assert 'content="https://colureterminal.com/api/v1/macro/CPI/card.png?asset=QQQ"' in r_macro_qqq.text

    # /screener, /calendar, /watchlist
    for path, title_frag, ld_type in (
        ("/screener", "Screener — Colure", "Dataset"),
        ("/calendar", "Calendar — Colure", "Dataset"),
        ("/watchlist", "Watchlist Workspace — Colure", "WebApplication"),
    ):
        resp = client.get(path)
        assert resp.status_code == 200
        assert title_frag in resp.text
        assert f'<link rel="canonical" href="https://colureterminal.com{path}" />' in resp.text
        assert f'<meta property="og:url" content="https://colureterminal.com{path}" />' in resp.text
        assert '<meta name="description" content="' in resp.text
        ld = _extract_json_ld(resp.text)
        assert ld["@type"] == ld_type
        assert ld["url"] == f"https://colureterminal.com{path}"


def test_legacy_query_routes_backward_compatible_with_clean_canonical_urls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    client = TestClient(app)

    # Legacy root without params
    r_root = client.get("/", headers={"X-Forwarded-Proto": "https"})
    assert r_root.status_code == 200
    assert '<link rel="canonical" href="https://testserver/" />' in r_root.text
    ld_root = _extract_json_ld(r_root.text)
    assert ld_root["@type"] == "WebApplication"

    # Legacy /?tab=earnings&ticker=NVDA -> canonical /earnings/NVDA
    r_earn = client.get("/?tab=earnings&ticker=NVDA&quarters=8", headers={"X-Forwarded-Proto": "https"})
    assert r_earn.status_code == 200
    assert '<link rel="canonical" href="https://testserver/earnings/NVDA" />' in r_earn.text
    assert "NVDA Earnings Memory" in r_earn.text
    assert "/api/v1/earnings/NVDA/card.png?quarters=8" in r_earn.text

    # Legacy /?tab=macro&event=NFP&asset=TLT -> canonical /macro/NFP?asset=TLT
    r_macro = client.get("/?tab=macro&event=NFP&asset=TLT")
    assert r_macro.status_code == 200
    assert '<link rel="canonical" href="http://testserver/macro/NFP?asset=TLT" />' in r_macro.text
    assert "NFP × TLT Macro Study" in r_macro.text

    # Legacy /?tab=screener, /?tab=calendar, /?tab=watchlist
    for tab_name in ("screener", "calendar", "watchlist"):
        r_tab = client.get(f"/?tab={tab_name}")
        assert r_tab.status_code == 200
        assert f'<link rel="canonical" href="http://testserver/{tab_name}" />' in r_tab.text


def test_clean_routes_reject_or_neutralize_xss_payloads(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://colureterminal.com")
    client = TestClient(app)

    for bad_path in (
        "/earnings/BAD$$$",
        "/earnings/A..B",
        "/macro/INVALID",
        "/macro/FOMC?asset=%3Csvg/onload=alert(1)%3E",
    ):
        resp = client.get(bad_path)
        assert resp.status_code == 200
        lower = resp.text.lower()
        assert "onload=alert" not in lower
        assert "<script>alert" not in lower
        assert '<link rel="canonical" href="https://colureterminal.com/" />' in resp.text

    # Encoded path traversal is rejected outright or neutralized
    r_trav = client.get("/earnings/..%2Fetc")
    assert r_trav.status_code in (200, 404)
    if r_trav.status_code == 200:
        assert '<link rel="canonical" href="https://colureterminal.com/" />' in r_trav.text


# ---------------------------------------------------------------------------
# 2. Dynamic /sitemap.xml & /robots.txt
# ---------------------------------------------------------------------------


def test_sitemap_xml_lists_core_legal_macro_and_tracked_earnings_urls(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://colureterminal.com")
    cache = SQLiteCache(tmp_path / "sitemap_cache.sqlite3")
    cache.set(
        "earnings:upcoming:60",
        {"items": [{"ticker": "PLTR", "earnings_date": "2027-02-02"}, {"ticker": "ZZZEXTRA", "earnings_date": "2027-02-05"}]},
        ttl_seconds=3600,
    )
    cache.set("earnings:RKLB:q12", {"ticker": "RKLB"}, ttl_seconds=3600)
    stub = _StubEarningsService(cache=cache)

    monkeypatch.setattr("app.main.get_earnings_service", lambda: stub)
    client = TestClient(app)

    resp = client.get("/sitemap.xml")
    assert resp.status_code == 200
    assert "application/xml" in resp.headers.get("content-type", "")

    root = ET.fromstring(resp.text)
    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locs = [el.text for el in root.findall("sm:url/sm:loc", ns) if el.text]

    assert len(locs) <= 500
    assert len(locs) == len(set(locs)), "Sitemap URLs must be deduplicated"

    for required in (
        "https://colureterminal.com/",
        "https://colureterminal.com/screener",
        "https://colureterminal.com/calendar",
        "https://colureterminal.com/watchlist",
        "https://colureterminal.com/privacy",
        "https://colureterminal.com/terms",
        "https://colureterminal.com/cookies",
        "https://colureterminal.com/macro/FOMC",
        "https://colureterminal.com/macro/CPI",
        "https://colureterminal.com/macro/NFP",
        "https://colureterminal.com/macro/PCE",
        "https://colureterminal.com/earnings/NVDA",
        "https://colureterminal.com/earnings/AAPL",
        "https://colureterminal.com/earnings/ZZZEXTRA",
        "https://colureterminal.com/earnings/RKLB",
    ):
        assert required in locs


def test_sitemap_xml_enforces_max_url_cap(tmp_path: Path) -> None:
    cache = SQLiteCache(tmp_path / "sitemap_cap.sqlite3")
    for idx in range(600):
        cache.set(f"earnings:T{idx:04d}:q12", {"ticker": f"T{idx:04d}"}, ttl_seconds=3600)

    xml_str = build_sitemap_xml("https://colureterminal.com", cache=cache, max_urls=500, lastmod_date=date(2026, 12, 22))
    root = ET.fromstring(xml_str)
    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    urls = root.findall("sm:url", ns)
    assert len(urls) == 500


def test_robots_txt_includes_dynamic_sitemap_directive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://colureterminal.com")
    client = TestClient(app)

    r_env = client.get("/robots.txt")
    assert r_env.status_code == 200
    assert "Disallow: /api/" in r_env.text
    assert "Sitemap: https://colureterminal.com/sitemap.xml" in r_env.text

    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    r_req = client.get("/robots.txt", headers={"X-Forwarded-Proto": "https"})
    assert r_req.status_code == 200
    assert "Sitemap: https://testserver/sitemap.xml" in r_req.text


# ---------------------------------------------------------------------------
# 3. RFC 5545 (.ics) Calendar Export Unit & API Tests
# ---------------------------------------------------------------------------


def test_ics_builder_bmo_amc_tbd_escaping_and_line_folding() -> None:
    fixed_stamp = datetime(2026, 12, 22, 12, 0, 0, tzinfo=timezone.utc)

    # BMO in Winter (EST = UTC-5) -> 08:00 ET = 13:00Z
    ics_bmo = build_earnings_ics(
        ticker="JPM",
        earnings_date=date(2027, 1, 15),
        session="BMO",
        base_url="https://colureterminal.com",
        company_name="JPMorgan Chase, Inc.",
        implied_move_pct=4.25,
        valuation_vs_history="Fair",
        avg_realized_move_pct=3.90,
        eps_estimate=4.12,
        dtstamp=fixed_stamp,
    )
    assert "\r\n" in ics_bmo
    assert "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n" in ics_bmo
    assert "DTSTART:20270115T130000Z\r\n" in ics_bmo
    assert "DTEND:20270115T133000Z\r\n" in ics_bmo
    assert "UID:colure-earnings-JPM-20270115@colureterminal.com\r\n" in ics_bmo
    assert "URL:https://colureterminal.com/earnings/JPM\r\n" in ics_bmo
    unfolded_bmo = ics_bmo.replace("\r\n ", "")
    assert "JPMorgan Chase\\, Inc." in unfolded_bmo
    assert "Options Implied Move: ±4.25% (Fair vs ±3.90% historical avg)" in unfolded_bmo
    assert "https://colureterminal.com/earnings/JPM" in unfolded_bmo
    for raw_line in ics_bmo.split("\r\n"):
        assert len(raw_line.encode("utf-8")) <= 75

    # AMC in Summer (EDT = UTC-4) -> 16:05 ET = 20:05Z
    ics_amc = build_earnings_ics(
        ticker="NVDA",
        earnings_date=date(2027, 5, 20),
        session="AMC",
        base_url="https://colureterminal.com",
        dtstamp=fixed_stamp,
    )
    assert "DTSTART:20270520T200500Z\r\n" in ics_amc
    assert "DTEND:20270520T203500Z\r\n" in ics_amc

    # TBD -> All-day VALUE=DATE
    ics_tbd = build_earnings_ics(
        ticker="AAPL",
        earnings_date=date(2027, 4, 29),
        session="TBD",
        base_url="https://colureterminal.com",
        dtstamp=fixed_stamp,
    )
    assert "DTSTART;VALUE=DATE:20270429\r\n" in ics_tbd
    assert "DTEND;VALUE=DATE:20270430\r\n" in ics_tbd

    # Helper checks
    assert escape_ics_text("A;B,C\\D\nE") == "A\\;B\\,C\\\\D\\nE"
    folded = fold_ics_line("DESCRIPTION:" + ("X" * 160))
    for seg in folded.split("\r\n"):
        assert len(seg.encode("utf-8")) <= 75


def test_earnings_calendar_ics_endpoint_cached_live_and_errors(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://colureterminal.com")
    cache = SQLiteCache(tmp_path / "ics_cache.sqlite3")
    cache.set(
        "earnings:upcoming:60",
        {
            "items": [
                {
                    "ticker": "NVDA",
                    "earnings_date": "2027-02-24",
                    "session": "AMC",
                    "eps_estimate": 0.94,
                }
            ]
        },
        ttl_seconds=3600,
    )
    cache.set("earnings:NVDA:q12", _sample_report("NVDA").model_dump(mode="json"), ttl_seconds=3600)

    stub = _StubEarningsService(cache=cache)
    app.dependency_overrides[get_earnings_service] = lambda: stub
    try:
        client = TestClient(app)

        # Cached upcoming AMC + implied move note
        r_ok = client.get("/api/v1/earnings/nvda/calendar.ics")
        assert r_ok.status_code == 200
        assert r_ok.headers["content-type"].startswith("text/calendar")
        assert 'filename="NVDA_earnings_2027-02-24.ics"' in r_ok.headers.get("content-disposition", "")
        unfolded = r_ok.text.replace("\r\n ", "")
        assert "BEGIN:VCALENDAR" in unfolded
        assert "BEGIN:VEVENT" in unfolded
        assert "DTSTART:20270224T210500Z" in unfolded
        assert "Options Implied Move: ±6.85%" in unfolded
        assert "https://colureterminal.com/earnings/NVDA" in unfolded
        assert "END:VCALENDAR" in unfolded

        # Explicit session override BMO
        r_bmo = client.get("/api/v1/earnings/NVDA/calendar.ics?session=BMO")
        assert r_bmo.status_code == 200
        assert "DTSTART:20270224T130000Z" in r_bmo.text

        # Uncached ticker falls back to EarningsService report next_earnings_date (TBD all-day)
        r_live = client.get("/api/v1/earnings/AVGO/calendar.ics")
        assert r_live.status_code == 200
        assert "DTSTART;VALUE=DATE:20270224" in r_live.text

        # 404 when ticker has no upcoming earnings date known
        r_nodate = client.get("/api/v1/earnings/NODATE/calendar.ics")
        assert r_nodate.status_code == 404

        # 404 when ticker not found
        r_missing = client.get("/api/v1/earnings/MISSING/calendar.ics")
        assert r_missing.status_code == 404

        # 400 invalid ticker or invalid session
        assert client.get("/api/v1/earnings/BAD$$$/calendar.ics").status_code == 400
        assert client.get("/api/v1/earnings/NVDA/calendar.ics?session=INVALID").status_code == 400
    finally:
        app.dependency_overrides.pop(get_earnings_service, None)


# ---------------------------------------------------------------------------
# 4. Frontend Clean URL, Viral Sharing & Client-Side .ics Wiring Checks
# ---------------------------------------------------------------------------


def test_frontend_clean_urls_viral_sharing_and_ics_wiring() -> None:
    static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    url_js = (static_dir / "js" / "url.js").read_text(encoding="utf-8")
    cards_js = (static_dir / "js" / "cards.js").read_text(encoding="utf-8")
    ics_js = (static_dir / "js" / "ics.js").read_text(encoding="utf-8")
    cal_js = (static_dir / "js" / "calendar.js").read_text(encoding="utf-8")
    wl_js = (static_dir / "js" / "watchlist_workspace.js").read_text(encoding="utf-8")
    earn_js = (static_dir / "js" / "earnings.js").read_text(encoding="utf-8")

    # Clean URL path parsing & emission in url.js
    assert "parsePathnameRoute" in url_js
    assert "/earnings/${encodeURIComponent(" in url_js
    assert "/macro/${encodeURIComponent(" in url_js
    assert 'path = "/screener"' in url_js
    assert 'path = "/calendar"' in url_js
    assert 'path = "/watchlist"' in url_js
    assert "export function getCanonicalShareUrl(" in url_js

    # Viral sharing modal + Earnings/Macro header triggers
    for elem_id in (
        "earnings-share-btn",
        "macro-share-btn",
        "modal-copy-url-btn",
        "modal-copy-png-btn",
        "modal-share-x-btn",
        "export-watchlist-ics-btn",
    ):
        assert f'id="{elem_id}"' in index_html

    assert "https://x.com/intent/tweet?" in cards_js
    assert "ClipboardItem" in cards_js
    assert "navigator.clipboard.write" in cards_js
    assert "export async function copyShareUrl(" in cards_js
    assert "export function openShareOnX(" in cards_js
    assert "export async function copyCardPngToClipboard(" in cards_js

    # Client-side .ics generator & UI wiring across Earnings, Calendar, and Watchlist
    assert "BEGIN:VCALENDAR" in ics_js
    assert "export function exportEarningsHeroIcs(" in ics_js
    assert "export function exportCalendarEventIcs(" in ics_js
    assert "export function exportWatchlistIcs(" in ics_js
    assert "exportCalendarEventIcs" in cal_js
    assert "exportWatchlistIcs" in wl_js
    assert "syncEarningsIcsButton" in earn_js


# ---------------------------------------------------------------------------
# 5. Audit Hardening: Home OG Image, Branded 404, Version & Cache-Control
# ---------------------------------------------------------------------------


def test_home_route_uses_radar_og_image_and_health_reports_current_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://colureterminal.com")
    client = TestClient(app)

    r_home = client.get("/")
    assert r_home.status_code == 200
    assert '<meta property="og:image" content="https://colureterminal.com/api/v1/radar/card.png" />' in r_home.text
    assert '<meta name="twitter:image" content="https://colureterminal.com/api/v1/radar/card.png" />' in r_home.text

    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["version"] == "3.2.1"


def test_branded_bilingual_404_html_and_json_api_404() -> None:
    client = TestClient(app)

    # Browser HTML request -> branded EN 404 page
    r_en = client.get("/does-not-exist", headers={"Accept": "text/html,application/xhtml+xml"})
    assert r_en.status_code == 404
    assert "text/html" in r_en.headers.get("content-type", "")
    assert r_en.headers.get("cache-control") == "no-store"
    assert "Page not found" in r_en.text
    assert 'href="/radar"' in r_en.text

    # Turkish query param -> branded TR 404 page
    r_tr = client.get("/does-not-exist?lang=tr", headers={"Accept": "text/html"})
    assert r_tr.status_code == 404
    assert "Sayfa bulunamadı" in r_tr.text
    assert "Radar'a dön" in r_tr.text

    # API route & non-HTML request -> JSON 404
    r_api = client.get("/api/v1/does-not-exist", headers={"Accept": "text/html"})
    assert r_api.status_code == 404
    assert "application/json" in r_api.headers.get("content-type", "")

    r_json = client.get("/does-not-exist", headers={"Accept": "application/json"})
    assert r_json.status_code == 404
    assert "application/json" in r_json.headers.get("content-type", "")


def test_public_endpoints_emit_edge_cache_control_and_respect_refresh(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from app.api.v1.fundamentals import get_fundamentals_service
    from app.api.v1.macro import get_macro_service
    from app.models.fundamentals import FundamentalsResponse, FundamentalsSummary
    from app.models.macro import (
        MacroReportResponse,
        MacroSummary,
        MacroUpcomingItem,
        MacroUpcomingResponse,
    )
    from app.services.warmup import reset_warmup_state

    reset_warmup_state()
    monkeypatch.setattr(
        "app.api.v1.earnings.search_cached_tickers",
        lambda q, _cache, limit=8: [("NVDA", "NVIDIA Corporation")] if q.strip().upper() == "NVDA" else [],
    )
    cache = SQLiteCache(tmp_path / "cc_cache.sqlite3")
    stub_earn = _StubEarningsService(cache=cache)

    class _StubFundamentals:
        def get_fundamentals(self, raw_ticker: str, quarters: int = 8, force_refresh: bool = False) -> FundamentalsResponse:
            return FundamentalsResponse(
                ticker=raw_ticker.upper(),
                cik="0001045810",
                company_name="NVIDIA Corporation",
                as_of="2026-12-07",
                summary=FundamentalsSummary(quarters_available=0),
                quarters=[],
            )

    class _StubMacro:
        def get_upcoming_macro(self, days: int = 60, force_refresh: bool = False) -> MacroUpcomingResponse:
            return MacroUpcomingResponse(
                as_of="2026-12-07",
                window_days=days,
                items=[
                    MacroUpcomingItem(
                        event_type="FOMC",
                        event_name="FOMC Rate Decision",
                        event_date="2027-01-27",
                        release_time_et="14:00",
                        days_until=51,
                    )
                ],
            )

        def get_macro_report(
            self,
            event_type: str,
            asset: str = "SPY",
            vix_min: float | None = None,
            vix_max: float | None = None,
            force_refresh: bool = False,
        ) -> MacroReportResponse:
            return MacroReportResponse(
                event_type="FOMC",
                event_name="FOMC Rate Decision",
                asset=asset.upper(),
                as_of="2026-12-07",
                summary=MacroSummary(events_analyzed=0),
                events=[],
            )

    app.dependency_overrides[get_earnings_service] = lambda: stub_earn
    app.dependency_overrides[get_fundamentals_service] = lambda: _StubFundamentals()
    app.dependency_overrides[get_macro_service] = lambda: _StubMacro()
    try:
        client = TestClient(app)

        r_search = client.get("/api/v1/earnings/search?q=NVDA")
        assert r_search.status_code == 200
        assert "s-maxage=300" in r_search.headers.get("cache-control", "")

        r_search_empty = client.get("/api/v1/earnings/search?q=ZZZZNOPE")
        assert r_search_empty.status_code == 200
        assert r_search_empty.headers.get("cache-control") == "no-store"

        r_earn = client.get("/api/v1/earnings/NVDA?quarters=12")
        assert r_earn.status_code == 200
        assert "s-maxage=300" in r_earn.headers.get("cache-control", "")

        r_earn_ref = client.get("/api/v1/earnings/NVDA?quarters=12&refresh=true")
        assert r_earn_ref.status_code == 200
        assert r_earn_ref.headers.get("cache-control") == "no-store"

        r_fund = client.get("/api/v1/fundamentals/NVDA")
        assert r_fund.status_code == 200
        assert "s-maxage=900" in r_fund.headers.get("cache-control", "")

        r_fund_ref = client.get("/api/v1/fundamentals/NVDA?refresh=true")
        assert r_fund_ref.status_code == 200
        assert r_fund_ref.headers.get("cache-control") == "no-store"

        r_mup = client.get("/api/v1/macro/upcoming")
        assert r_mup.status_code == 200
        assert "s-maxage=300" in r_mup.headers.get("cache-control", "")

        r_mup_ref = client.get("/api/v1/macro/upcoming?refresh=true")
        assert r_mup_ref.status_code == 200
        assert r_mup_ref.headers.get("cache-control") == "no-store"

        r_mrep = client.get("/api/v1/macro/FOMC?asset=SPY")
        assert r_mrep.status_code == 200
        assert "s-maxage=300" in r_mrep.headers.get("cache-control", "")

        r_mrep_ref = client.get("/api/v1/macro/FOMC?asset=SPY&refresh=true")
        assert r_mrep_ref.status_code == 200
        assert r_mrep_ref.headers.get("cache-control") == "no-store"
    finally:
        app.dependency_overrides.pop(get_earnings_service, None)
        app.dependency_overrides.pop(get_fundamentals_service, None)
        app.dependency_overrides.pop(get_macro_service, None)


def test_auth_error_responses_preserve_no_store_cache_control() -> None:
    client = TestClient(app)
    for method, path, body in (
        ("PUT", "/api/v1/auth/preferences", {"theme": "dark"}),
        ("PUT", "/api/v1/auth/watchlist", {"tickers": ["NVDA"]}),
        ("POST", "/api/v1/auth/delete-account", {"password": "wrong"}),
    ):
        resp = client.request(method, path, json=body)
        assert resp.status_code == 401
        assert resp.headers.get("cache-control") == "no-store"
