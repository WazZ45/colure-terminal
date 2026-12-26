"""Deterministic tests for Earnings Memory PNG Card API, card renderer, and static dashboard."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.api.v1.cards as cards_api
import app.services.card_renderer as card_renderer
from app.api.v1.cards import router as cards_router
from app.api.v1.earnings import get_earnings_service
from app.db.cache import SQLiteCache
from app.models.earnings import (
    EarningsEvent,
    EarningsReportResponse,
    EarningsSummary,
    OptionsImpliedMove,
)
from app.services.card_renderer import (
    BrowserNotFoundError,
    CardRenderError,
    render_card_html,
    render_card_png_bytes,
)
from app.services.earnings_service import EarningsService, TickerNotFoundError

FAKE_PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRfake-catalyst-card"


def _sample_report(
    ticker: str = "AVGO",
    *,
    include_options: bool = True,
    include_events: bool = True,
) -> EarningsReportResponse:
    events = (
        [
            EarningsEvent(
                earnings_date="2026-09-03",
                session="AMC",
                reaction_date="2026-09-04",
                eps_estimate=1.21,
                eps_actual=1.28,
                eps_surprise_pct=5.8,
                gap_pct=6.2,
                intraday_pct=2.1,
                day1_move_pct=8.4,
                abs_move_pct=8.4,
                gap_behavior="Gap-Up & Go",
                drift_5d_pct=3.1,
                drift_20d_pct=7.4,
            ),
            EarningsEvent(
                earnings_date="2026-06-04",
                session="AMC",
                reaction_date="2026-06-05",
                eps_estimate=1.10,
                eps_actual=1.14,
                eps_surprise_pct=3.6,
                gap_pct=-3.5,
                intraday_pct=1.4,
                day1_move_pct=-2.2,
                abs_move_pct=2.2,
                gap_behavior="Gap-Down & Bounce",
                drift_5d_pct=-0.8,
                drift_20d_pct=2.5,
            ),
        ]
        if include_events
        else []
    )

    options_implied = (
        OptionsImpliedMove(
            spot_price=182.45,
            next_earnings_date="2026-12-10",
            selected_expiry="2026-12-18",
            dte_days=9,
            is_earnings_expiry=True,
            atm_strike=182.5,
            call_mid=7.40,
            put_mid=7.10,
            straddle_price=14.50,
            straddle_pct=7.95,
            total_expiry_implied_move_pct=6.76,
            pre_earnings_expiry=None,
            pre_earnings_atm_iv=None,
            post_earnings_atm_iv=0.612,
            iv_source="black_scholes_solver",
            pure_earnings_implied_move_pct=6.45,
            valuation_vs_history="Rich",
            note="Near-term expiry; ATM straddle implies single-event earnings move.",
        )
        if include_options
        else None
    )

    summary = (
        EarningsSummary(
            avg_realized_move_pct=5.3,
            median_realized_move_pct=5.3,
            eps_beat_rate_pct=100.0,
            gap_up_count=1,
            gap_up_fade_rate_pct=0.0,
            gap_down_count=1,
            gap_down_bounce_rate_pct=100.0,
            avg_drift_5d_pct=1.15,
            avg_drift_20d_pct=4.95,
        )
        if include_events
        else EarningsSummary()
    )

    return EarningsReportResponse(
        ticker=ticker,
        as_of="2026-12-08",
        spot_price=182.45,
        quarters_analyzed=len(events),
        cached=False,
        summary=summary,
        options_implied=options_implied,
        events=events,
    )


class StubEarningsService(EarningsService):
    """Deterministic stub with zero external network calls."""

    def __init__(self, cache: SQLiteCache) -> None:
        super().__init__(cache=cache, ttl_seconds=3600)
        self.calls: list[tuple[str, int, bool]] = []

    def get_earnings_report(
        self,
        raw_ticker: str,
        quarters: int = 12,
        force_refresh: bool = False,
    ) -> EarningsReportResponse:
        self.calls.append((raw_ticker, quarters, force_refresh))
        return super().get_earnings_report(
            raw_ticker=raw_ticker,
            quarters=quarters,
            force_refresh=force_refresh,
        )

    def _fetch_and_compute(self, ticker_symbol: str, quarters: int) -> EarningsReportResponse:
        if ticker_symbol == "MISSING":
            raise TickerNotFoundError(f"No data for '{ticker_symbol}'")
        return _sample_report(ticker=ticker_symbol)


def _build_test_app(stub: StubEarningsService) -> FastAPI:
    test_app = FastAPI()
    test_app.include_router(cards_router, prefix="/api/v1")
    test_app.dependency_overrides[get_earnings_service] = lambda: stub
    return test_app


# --- HTML Renderer Unit Tests ---


def test_render_card_html_full_report() -> None:
    report = _sample_report("AVGO").model_dump()
    html_out = render_card_html(report)

    assert "<!DOCTYPE html>" in html_out
    assert "AVGO" in html_out
    assert "$182.45" in html_out
    assert "±6.45%" in html_out
    assert "Above Avg" in html_out
    assert "<svg" in html_out
    assert "2026-09-03" in html_out
    assert "2026-06-04" in html_out
    assert "colure." in html_out


def test_render_card_html_handles_missing_options_and_none_summary() -> None:
    report = _sample_report("NVDA", include_options=False, include_events=True).model_dump()
    report["summary"]["eps_beat_rate_pct"] = None
    report["summary"]["gap_down_bounce_rate_pct"] = None
    report["summary"]["avg_drift_20d_pct"] = None

    html_out = render_card_html(report)
    assert "NVDA" in html_out
    assert "Options chain unavailable" in html_out
    assert "N/A" in html_out
    assert "<svg" in html_out


def test_render_card_html_handles_empty_events_and_pydantic_model() -> None:
    report_model = _sample_report("EMPTY", include_options=False, include_events=False)
    html_out = render_card_html(report_model)  # type: ignore[arg-type]

    assert "EMPTY" in html_out
    assert "No historical earnings events available" in html_out
    assert "No recent quarters available" in html_out


def test_render_card_html_escapes_untrusted_text() -> None:
    report = _sample_report("AVGO").model_dump()
    report["ticker"] = "<script>alert(1)</script>"
    html_out = render_card_html(report)

    assert "<script>alert(1)</script>" not in html_out
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_out


def test_render_card_html_v2_editorial_hook_and_rust_greeks() -> None:
    report = _sample_report("AVGO").model_dump()
    report["options_implied"]["atm_greeks"] = {
        "call": {
            "price": 7.40,
            "delta": 0.52,
            "gamma": 0.0142,
            "vega_per_1pct": 0.11,
            "theta_daily": -1.25,
        },
        "put": {
            "price": 7.10,
            "delta": -0.48,
            "gamma": 0.0142,
            "vega_per_1pct": 0.11,
            "theta_daily": -1.20,
        },
        "straddle_theta_daily": -2.45,
        "straddle_vega_per_1pct": 0.22,
        "engine": "rust",
    }
    html_out = render_card_html(report)
    assert "Implied move above history at ±6.5% vs ±5.3% historical avg" in html_out
    assert ">Above Avg<" in html_out
    assert ">Rich<" not in html_out
    assert "STRADDLE DAILY THETA BURN" in html_out
    assert "-$2.45/day" in html_out
    assert ">RUST<" in html_out


# --- PNG Renderer Unit Tests (Mocked Headless Browser) ---


def test_render_card_png_bytes_success(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake_browser = tmp_path / "msedge.exe"
    fake_browser.write_text("", encoding="utf-8")
    captured_cmd: list[str] = []

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        captured_cmd.extend(cmd)
        screenshot_arg = next(a for a in cmd if a.startswith("--screenshot="))
        out_path = Path(screenshot_arg.split("=", 1)[1])
        out_path.write_bytes(FAKE_PNG_BYTES)
        return subprocess.CompletedProcess(cmd, returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(card_renderer, "_find_browser", lambda: fake_browser)
    monkeypatch.setattr(card_renderer.subprocess, "run", fake_run)

    result = render_card_png_bytes(_sample_report("AVGO").model_dump())
    assert result == FAKE_PNG_BYTES
    assert "--headless=new" in captured_cmd
    assert "--window-size=1200,675" in captured_cmd


def test_render_card_png_bytes_raises_when_browser_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CATALYST_BROWSER_PATH", raising=False)
    monkeypatch.setattr(card_renderer, "EDGE_CANDIDATES", ())
    monkeypatch.setattr(card_renderer.shutil, "which", lambda _name: None)

    with pytest.raises(BrowserNotFoundError):
        render_card_png_bytes(_sample_report("AVGO").model_dump())


def test_render_card_png_bytes_raises_on_browser_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_browser = tmp_path / "msedge.exe"
    fake_browser.write_text("", encoding="utf-8")

    def fake_fail(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(cmd, returncode=1, stdout=b"", stderr=b"crash")

    monkeypatch.setattr(card_renderer, "_find_browser", lambda: fake_browser)
    monkeypatch.setattr(card_renderer.subprocess, "run", fake_fail)

    with pytest.raises(CardRenderError, match="exited with code 1"):
        render_card_png_bytes(_sample_report("AVGO").model_dump())


def test_render_card_png_bytes_raises_on_timeout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_browser = tmp_path / "msedge.exe"
    fake_browser.write_text("", encoding="utf-8")

    def fake_timeout(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=5)

    monkeypatch.setattr(card_renderer, "_find_browser", lambda: fake_browser)
    monkeypatch.setattr(card_renderer.subprocess, "run", fake_timeout)

    with pytest.raises(CardRenderError, match="timed out"):
        render_card_png_bytes(_sample_report("AVGO").model_dump(), timeout_seconds=5)


# --- FastAPI Card Endpoint Tests ---


def test_card_png_endpoint_inline_and_download(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cache = SQLiteCache(tmp_path / "cards_cache.sqlite3")
    stub = StubEarningsService(cache=cache)
    test_app = _build_test_app(stub)

    rendered_tickers: list[str] = []

    def fake_renderer(report: dict[str, Any]) -> bytes:
        rendered_tickers.append(str(report["ticker"]))
        return FAKE_PNG_BYTES

    monkeypatch.setattr(cards_api, "render_card_png_bytes", fake_renderer)
    client = TestClient(test_app)

    # Default inline rendering
    r_inline = client.get("/api/v1/earnings/avgo/card.png")
    assert r_inline.status_code == 200
    assert r_inline.headers["content-type"] == "image/png"
    assert r_inline.headers["content-disposition"] == 'inline; filename="AVGO_earnings_card.png"'
    assert r_inline.content == FAKE_PNG_BYTES
    assert rendered_tickers == ["AVGO"]

    # Download mode + custom quarters & refresh
    r_dl = client.get("/api/v1/earnings/AVGO/card.png?download=true&quarters=8&refresh=true")
    assert r_dl.status_code == 200
    assert r_dl.headers["content-type"] == "image/png"
    assert r_dl.headers["content-disposition"] == 'attachment; filename="AVGO_earnings_card.png"'
    assert r_dl.headers["cache-control"] == "no-cache"
    assert r_dl.content == FAKE_PNG_BYTES
    assert stub.calls[-1] == ("AVGO", 8, True)


def test_card_png_endpoint_error_codes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cache = SQLiteCache(tmp_path / "cards_err_cache.sqlite3")
    stub = StubEarningsService(cache=cache)
    test_app = _build_test_app(stub)
    client = TestClient(test_app)

    # 404 unknown ticker
    r404 = client.get("/api/v1/earnings/MISSING/card.png")
    assert r404.status_code == 404

    # 400 invalid ticker characters
    r400 = client.get("/api/v1/earnings/BAD$$$/card.png")
    assert r400.status_code == 400

    # 503 browser unavailable
    def raise_no_browser(_report: dict[str, Any]) -> bytes:
        raise BrowserNotFoundError("Headless Edge not installed")

    monkeypatch.setattr(cards_api, "render_card_png_bytes", raise_no_browser)
    r503 = client.get("/api/v1/earnings/NVDA/card.png")
    assert r503.status_code == 503
    assert "Headless Edge not installed" in r503.json()["detail"]


# --- Static Web Dashboard Asset Sanity Checks ---


def _read_static_css(static_dir: Path) -> str:
    parts = [(static_dir / "styles.css").read_text(encoding="utf-8")]
    css_dir = static_dir / "css"
    if css_dir.is_dir():
        parts.extend(p.read_text(encoding="utf-8") for p in sorted(css_dir.glob("*.css")))
    return "\n".join(parts)


def _read_static_js(static_dir: Path) -> str:
    parts = [(static_dir / "app.js").read_text(encoding="utf-8")]
    js_dir = static_dir / "js"
    if js_dir.is_dir():
        parts.extend(p.read_text(encoding="utf-8") for p in sorted(js_dir.glob("*.js")))
    return "\n".join(parts)


def test_static_dashboard_assets_present_and_wired() -> None:
    static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    styles_css = _read_static_css(static_dir)
    app_js = _read_static_js(static_dir)

    assert "COLURE" in index_html
    assert "Download PNG Card" in index_html
    assert "Export PNG" in index_html
    assert "Macro Catalysts" in index_html
    assert "ATM Options" in index_html
    assert "market-clock-et" in index_html
    assert "market-session-label" in index_html
    assert "/api/v1/earnings/upcoming" in app_js
    assert "/api/v1/earnings/" in app_js
    assert "/card.png?download=true" in app_js
    assert "/api/v1/macro/" in app_js
    assert "atm_greeks" in app_js
    assert "straddle_theta_daily" in app_js
    assert "rust_engine" in app_js
    assert "Greeks unavailable for this expiry" in app_js
    assert "AbortController" in app_js
    assert "--bg-base" in styles_css
    assert "#0B101B" in styles_css
    assert "#111827" in styles_css
    assert "#1A2334" in styles_css
    assert "#233046" in styles_css
    assert "radial-gradient" not in styles_css


def test_static_dashboard_v3_sec_fundamentals_and_macro_card() -> None:
    static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    styles_css = _read_static_css(static_dir)
    app_js = _read_static_js(static_dir)

    # Quarterly Financials DOM elements (clean user-facing labels, no dev/XBRL/RUST jargon)
    assert 'id="fundamentals-panel"' in index_html
    assert "QUARTERLY FINANCIALS" in index_html
    assert 'id="fundamentals-meta"' in index_html
    assert 'id="fundamentals-trend-tag"' in index_html
    assert ">XBRL<" not in index_html
    assert ">RUST<" not in index_html
    assert 'id="greeks-engine-badge"' not in index_html
    assert 'id="fundamentals-loading"' in index_html
    assert 'id="fundamentals-unavailable"' in index_html
    assert 'id="fundamentals-content"' in index_html
    assert 'id="fund-rev-val"' in index_html
    assert 'id="fund-yoy-val"' in index_html
    assert 'id="fund-net-margin-val"' in index_html
    assert 'id="fund-gross-margin-val"' in index_html
    assert 'id="fundamentals-chart-container"' in index_html
    assert 'id="fundamentals-tbody"' in index_html
    for col in ("PERIOD", "FORM", "REVENUE", "REV YOY", "NET INC", "NET MARG", "GROSS MARG"):
        assert f">{col}<" in index_html

    # SEC EDGAR parallel fetch, AbortController cancellation, and schema fields
    assert "/api/v1/fundamentals/" in app_js
    assert "?quarters=8" in app_js
    assert "fundamentalsAbortController" in app_js
    assert "loadFundamentals(" in app_js
    assert "latest_revenue_musd" in app_js
    assert "latest_revenue_yoy_pct" in app_js
    assert "latest_net_margin_pct" in app_js
    assert "latest_gross_margin_pct" in app_js
    assert "revenue_trend" in app_js
    assert "operating_margin_pct" in app_js

    # Macro Catalysts PNG Card export & tab-aware topbar sync
    assert "buildMacroCardUrl" in app_js
    assert "syncTopbarCardActions" in app_js
    assert "/card.png?" in app_js
    assert "Macro Catalyst Card" in app_js
    assert "vix_min" in app_js
    assert "vix_max" in app_js
    assert "macro_card.png" in app_js

    # SEC EDGAR styles adhere to institutional charcoal theme
    assert ".fundamentals-summary" in styles_css
    assert ".fundamentals-split" in styles_css
    assert ".xbrl-badge" in styles_css
    assert "radial-gradient" not in styles_css


def test_static_dashboard_v2_2_screener_and_deep_linking() -> None:
    static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    styles_css = _read_static_css(static_dir)
    app_js = _read_static_js(static_dir)

    # 3rd Mode Tab: Screener
    assert 'id="tab-screener"' in index_html
    assert 'data-tab="screener"' in index_html
    assert '<section id="workspace-screener" class="workspace' in index_html

    # Screener Controls Bar (Filter pills, inline ticker filter, meta badge, refresh, empty state)
    assert 'id="screener-filter-pills"' in index_html
    for filt, label in (
        ("all", "All"),
        ("rich", "Above Avg"),
        ("fair", "In Line"),
        ("cheap", "Below Avg"),
        ("momentum", "Momentum"),
        ("mean-rev", "Mean-Rev"),
    ):
        assert f'data-filter="{filt}"' in index_html
        assert f">{label}<" in index_html

    assert 'id="screener-search-input"' in index_html
    assert 'id="screener-meta-badge"' in index_html
    assert 'id="screener-refresh-btn"' in index_html
    assert 'id="screener-empty"' in index_html
    assert "batch_etl.py" not in index_html
    assert 'id="screener-table"' in index_html
    assert 'id="screener-tbody"' in index_html

    # Sortable Finviz/Koyfin Screener Columns
    for col in (
        "TICKER",
        "SPOT",
        "NEXT EARN",
        "IMPLIED",
        "REALIZED",
        "VS AVG",
        "BEAT %",
        "UP %",
        "FOLLOW-THRU",
        "5D DRIFT",
        "THETA BURN",
    ):
        assert f">{col}<" in index_html

    # Topbar decluttered: Copy Link, Go, and Preview Card removed; Export PNG moved into Earnings & Macro workspaces
    assert 'id="copy-link-btn"' not in index_html
    assert "Copy Link" not in index_html
    assert 'id="analyze-btn"' not in index_html
    assert 'id="preview-card-btn"' not in index_html
    assert 'id="download-card-btn"' in index_html
    assert 'id="macro-download-card-btn"' in index_html

    # Screener JS API contract, sorting, filtering, row navigation, and AbortController
    assert "/api/v1/earnings/screener?quarters=" in app_js
    assert "screenerAbortController" in app_js
    assert "loadScreener(" in app_js
    assert "renderScreenerTable(" in app_js
    assert "navigateToTickerFromScreener(" in app_js
    for field in (
        "watchlist_size",
        "cached_count",
        "days_until_earnings",
        "implied_move_pct",
        "is_pure_implied",
        "avg_realized_move_pct",
        "median_realized_move_pct",
        "valuation_vs_history",
        "eps_beat_rate_pct",
        "up_rate_pct",
        "follow_through_pct",
        "intraday_style",
        "avg_drift_5d_pct",
        "straddle_theta_daily",
        "stale",
    ):
        assert field in app_js
    assert "▲" in app_js
    assert "▼" in app_js

    # URL Deep-Linking & Clipboard JS handling
    assert "parseUrlState(" in app_js
    assert "syncUrlState(" in app_js
    assert "applyUrlState(" in app_js
    assert "history.pushState" in app_js
    assert "history.replaceState" in app_js
    assert 'addEventListener("popstate"' in app_js
    assert "copyTextToClipboard(" in app_js
    assert "navigator.clipboard" in app_js

    # Screener CSS adheres to institutional charcoal theme
    assert ".workspace-screener" in styles_css
    assert ".screener-toolbar" in styles_css
    assert ".screener-table" in styles_css
    assert ".screener-row" in styles_css
    assert "#copy-link-btn" not in styles_css
    assert "radial-gradient" not in styles_css


def test_static_dashboard_v4_skeletons_tooltips_responsive_toasts_and_no_jargon() -> None:
    static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    styles_css = _read_static_css(static_dir)
    app_js = _read_static_js(static_dir)

    # 1. Structured dark skeleton loading states across Earnings, Macro, Fundamentals, Screener
    assert 'id="earnings-loading" class="skeleton-stack' in index_html
    assert 'id="macro-loading" class="skeleton-stack' in index_html
    assert 'id="fundamentals-loading" class="fundamentals-skeleton' in index_html
    assert 'id="screener-loading" class="panel table-panel skeleton-screener' in index_html
    assert "#151E30" in styles_css
    assert "#1F2B42" in styles_css
    assert ".skeleton-chart-stage" in styles_css
    assert ".skeleton-bars" in styles_css
    assert ".skeleton-rev-bars" in styles_css

    # 2. Interactive SVG chart hover & focus tooltips (Earnings & Macro)
    assert 'id="chart-tooltip"' in index_html
    assert 'id="macro-chart-tooltip"' in index_html
    assert "bindChartBarInteractions(" in app_js
    assert "classifyVixRegime(" in app_js
    assert 'tabindex="0"' in app_js
    assert ".bar-hit.is-active" in styles_css
    assert ".bar-slot-hit" in styles_css
    assert "background-color: #111827;" in styles_css
    assert "border: 1px solid #32435F;" in styles_css

    # 3. Responsive tablet (<=1024px) & mobile (<=768px) layout + sticky first column + collapsible rails
    assert "@media (max-width: 1024px)" in styles_css
    assert "@media (max-width: 768px)" in styles_css
    assert "grid-template-columns: minmax(0, 1fr);" in styles_css
    assert "position: sticky;" in styles_css
    assert ".rail-icon-btn.rail-collapse-btn" in styles_css
    assert 'id="earnings-upcoming-toggle"' in index_html
    assert 'id="macro-upcoming-toggle"' in index_html

    # 4. Keyboard shortcuts (1/2/3/slash/Esc), toast container, and one-click Retry buttons
    assert 'e.key === "1"' in app_js
    assert 'e.key === "2"' in app_js
    assert 'e.key === "3"' in app_js
    assert 'e.key === "/"' in app_js
    assert 'e.key === "Escape"' in app_js
    assert 'id="toast-container"' in index_html
    assert "function showToast(" in app_js
    assert "Card PNG downloaded" in app_js
    assert "Watchlist link copied — open on any device to sync" in app_js
    assert ".toast-container" in styles_css
    for retry_id in (
        "earnings-retry-btn",
        "fundamentals-retry-btn",
        "macro-retry-btn",
        "screener-error-retry-btn",
        "modal-retry-btn",
    ):
        assert f'id="{retry_id}"' in index_html

    # 5. Strict zero-jargon & clean market status cluster checks
    cluster_start = index_html.index('id="market-status-cluster"')
    cluster_tag = index_html[cluster_start : index_html.index(">", cluster_start)]
    assert "title=" not in cluster_tag

    for forbidden in (
        "XBRL",
        "CIK",
        "v0.1.0",
        "SEC EDGAR",
        "batch_etl",
        "FastAPI",
        "SQLite",
        "Pillow",
        "localStorage",
        ">RUST<",
        ">PY<",
    ):
        assert forbidden not in index_html
    assert "radial-gradient" not in styles_css


def test_static_dashboard_v5_simulator_watchlist_csv_macro_custom_and_csp() -> None:
    import re

    static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    styles_css = _read_static_css(static_dir)
    app_js = _read_static_js(static_dir)

    # 1. Interactive Post-Earnings IV Crush & Straddle P&L Simulator
    assert 'id="iv-simulator"' in index_html
    assert 'id="sim-spot-slider"' in index_html
    assert 'min="-15"' in index_html
    assert 'max="15"' in index_html
    assert 'step="0.5"' in index_html
    assert 'id="sim-iv-slider"' in index_html
    assert 'min="-60"' in index_html
    assert 'max="0"' in index_html
    assert 'step="5"' in index_html
    for sim_id in (
        "sim-spot-badge",
        "sim-iv-badge",
        "sim-call-price",
        "sim-call-pnl",
        "sim-call-ret",
        "sim-put-price",
        "sim-put-pnl",
        "sim-put-ret",
        "sim-straddle-price",
        "sim-straddle-pnl",
        "sim-straddle-ret",
        "sim-breakeven-val",
        "sim-reset-btn",
    ):
        assert f'id="{sim_id}"' in index_html
    assert "function normCdf(" in app_js
    assert "function bsOptionPrices(" in app_js
    assert "function initScenarioSimulator(" in app_js
    assert "function updateScenarioSimulator(" in app_js
    assert "SIM_RISK_FREE_RATE = 0.045" in app_js
    assert ".iv-simulator" in styles_css
    assert ".sim-range" in styles_css

    # 2. Personal Watchlist (localStorage Pin/Unpin)
    assert 'id="watch-toggle-btn"' in index_html
    assert 'id="watch-toggle-icon"' in index_html
    assert 'id="pinned-watch-count"' in index_html
    assert 'PINNED_STORAGE_KEY = "catalyst_pinned_tickers"' in app_js
    assert "function loadPinnedTickers(" in app_js
    assert "function renderQuickWatch(" in app_js
    assert "function toggleWatchTicker(" in app_js
    assert "function unpinWatchTicker(" in app_js
    assert ".watch-toggle-btn.is-pinned" in styles_css
    assert ".watch-unpin" in styles_css

    # 3. One-Click CSV Export (Earnings, Macro, Screener) + Formula Neutralization
    for csv_id in (
        "export-earnings-csv-btn",
        "export-macro-csv-btn",
        "export-screener-csv-btn",
    ):
        assert f'id="{csv_id}"' in index_html
    assert "Export CSV" in index_html
    assert "function escapeCsvCell(" in app_js
    assert "function downloadCsv(" in app_js
    assert "URL.createObjectURL(" in app_js
    assert "function exportEarningsCsv(" in app_js
    assert "function exportMacroCsv(" in app_js
    assert "function exportScreenerCsv(" in app_js
    assert "/^[=@\\t\\r]/" in app_js

    # 4. Macro Custom Ticker Input + URL Sync + Graceful 404/422 Handling
    assert 'id="macro-custom-asset-form"' in index_html
    assert 'id="macro-custom-asset-input"' in index_html
    assert 'id="macro-custom-asset-apply"' in index_html
    assert 'id="macro-custom-asset-pill"' in index_html
    assert 'placeholder="Custom ticker..."' in index_html
    assert "MACRO_CUSTOM_TICKER_RE = /^[A-Z][A-Z0-9.\\-]{0,9}$/" in app_js
    assert "function isValidCustomMacroAsset(" in app_js
    assert "function isValidTickerSymbol(" in app_js
    assert 'status === 404' in app_js
    assert 'status === 422' in app_js
    assert ".macro-custom-asset-form" in styles_css

    # 5. Strict CSP Compatibility (zero inline on* handlers, zero inline <script> bodies) & Zero Jargon
    assert 'rel="icon"' in index_html
    assert 'href="data:image/svg+xml,' in index_html
    assert re.search(r"\bon[a-z]+\s*=", index_html, flags=re.IGNORECASE) is None
    from html.parser import HTMLParser

    class _ScriptCollector(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.scripts: list[tuple[dict[str, str | None], list[str]]] = []
            self._in_script = False

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            if tag.lower() == "script":
                self._in_script = True
                self.scripts.append((dict(attrs), []))

        def handle_data(self, data: str) -> None:
            if self._in_script and self.scripts:
                self.scripts[-1][1].append(data)

        def handle_endtag(self, tag: str) -> None:
            if tag.lower() == "script":
                self._in_script = False

    collector = _ScriptCollector()
    collector.feed(index_html)
    assert len(collector.scripts) == 1
    script_attrs, script_body_parts = collector.scripts[0]
    assert script_attrs.get("type") == "module"
    assert script_attrs.get("src") == "/static/app.js"
    assert "".join(script_body_parts).strip() == ""
    assert "radial-gradient" not in styles_css


def test_boardui_kobra_sparklines_crosshair_and_progressive_depth() -> None:
    """Verify BoardUI sparkline/gauge KPI cards, Kobra progressive drawer, and chart crosshair."""
    static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    styles_css = _read_static_css(static_dir)
    app_js = _read_static_js(static_dir)

    # BoardUI micro-chart slots across Earnings, Fundamentals, and Macro KPI cards
    for spark_id in (
        "spark-implied",
        "spark-realized",
        "spark-exceed",
        "spark-iv",
        "spark-fund-rev",
        "spark-fund-yoy",
        "spark-fund-nm",
        "spark-fund-gm",
        "spark-macro-split",
        "spark-macro-abs",
        "spark-macro-up",
        "spark-macro-drift",
    ):
        assert f'id="{spark_id}"' in index_html

    # Progressive disclosure Kobra Pro Quant strip
    assert 'id="pro-metrics-shell"' in index_html
    assert 'id="pro-metrics-toggle"' in index_html
    assert 'id="pro-strip-preview"' in index_html
    assert 'id="pro-metrics-grid"' in index_html
    assert "PRO_METRICS_STORAGE_KEY" in app_js
    assert "function renderSparklineSvg(" in app_js
    assert "function renderGaugeBar(" in app_js
    assert "function initProMetricsToggle(" in app_js

    # Kobra crosshair on SVG charts + BoardUI elevation classes
    assert "chart-crosshair" in app_js
    assert ".chart-crosshair" in styles_css
    assert ".kpi-board-grid" in styles_css
    assert ".pro-metrics-shell" in styles_css
    assert "radial-gradient" not in styles_css


def test_static_dashboard_v6_export_png_facets_add_ticker_and_portable_watchlist() -> None:
    """Verify Copy Link removal, Export PNG fetch+Blob UX, multi-facet Screener, and ?watch= sync."""
    static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    styles_css = _read_static_css(static_dir)
    app_js = _read_static_js(static_dir)

    # 1. Copy Link removed cleanly from top command bar
    assert 'id="copy-link-btn"' not in index_html
    assert "copyCurrentLink" not in app_js
    assert "copy-link-btn" not in app_js

    # 2. Reliable Export PNG (fetch + Blob download, Exporting... state, image/png check)
    assert 'id="download-card-btn"' in index_html
    assert 'id="modal-download-link"' in index_html
    assert "async function handleCardPngDownload(" in app_js
    assert "Exporting..." in app_js
    assert 'contentType.includes("image/png")' in app_js
    assert "Card PNG downloaded" in app_js
    assert ".btn.is-exporting" in styles_css

    # 3. Finviz / BoardUI Multi-Facet Screener Filters + Sector Tag + CSV (Add Ticker removed in favor of 5,000+ US universe)
    for elem_id in (
        "screener-sector-filter",
        "screener-window-filter",
        "screener-implied-filter",
        "screener-beat-filter",
        "screener-reset-filters-btn",
    ):
        assert f'id="{elem_id}"' in index_html

    for removed_id in ("screener-add-form", "screener-add-input", "screener-add-btn"):
        assert f'id="{removed_id}"' not in index_html

    for sector in (
        "Tech &amp; AI",
        "Semis",
        "Software",
        "Financials",
        "Healthcare",
        "Consumer",
        "Energy &amp; Ind",
        "Fintech &amp; Growth",
        "Other",
    ):
        assert sector in index_html

    for facet_opt in ("Next 7D", "Next 14D", "Next 30D", "Next 60D", "Any Window", "Any Implied", "Any Beat"):
        assert facet_opt in index_html

    assert "VALID_SCREENER_SECTORS" in app_js
    assert "function resetScreenerFilters(" in app_js
    assert "handleScreenerAddTicker" not in app_js
    assert "screener-sector-tag" in app_js
    assert '"Sector"' in app_js
    assert ".screener-facets-row" in styles_css
    assert ".screener-sector-tag" in styles_css
    assert ".screener-add-form" not in styles_css

    # 4. Portable Browser Watchlist (?watch=NVDA,MU,PLTR)
    assert 'id="watch-storage-hint"' in index_html
    assert 'id="share-watchlist-btn"' in index_html
    assert "Saved locally in this browser — share link to sync across devices" in index_html
    assert "localStorage" not in index_html
    assert "function parseWatchParam(" in app_js
    assert "function syncWatchlistFromUrl(" in app_js
    assert "async function shareWatchlistLink(" in app_js
    assert "/?watch=" in app_js
    assert "Watchlist link copied — open on any device to sync" in app_js
    assert "to Quick Watch" in app_js
    assert ".rail-share-btn" in styles_css
    assert ".rail-info-hint" in styles_css
    assert "radial-gradient" not in styles_css


def test_modular_frontend_assets_graph_and_http_serving() -> None:
    """Verify modular CSS @imports, acyclic ES module graph, and HTTP 200 MIME types."""
    import re
    from app.main import app as main_app

    static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
    styles_entry = (static_dir / "styles.css").read_text(encoding="utf-8")
    css_imports = re.findall(r'@import\s+url\("([^"]+)"\);', styles_entry)
    assert len(css_imports) >= 8, "styles.css should import modular CSS layers"

    js_files = [static_dir / "app.js", *sorted((static_dir / "js").glob("*.js"))]
    assert len(js_files) >= 12, "app.js should be modularized under static/js/"

    # Verify every ES import resolves to an exported symbol and graph is acyclic
    exports_by_file: dict[Path, set[str]] = {}
    for p in js_files:
        txt = p.read_text(encoding="utf-8")
        exports_by_file[p.resolve()] = set(
            re.findall(r"^export\s+(?:async\s+)?(?:function|const|let|var)\s+([\w$]+)", txt, re.M)
        )

    deps_graph: dict[Path, set[Path]] = {p.resolve(): set() for p in js_files}
    for p in js_files:
        txt = p.read_text(encoding="utf-8")
        for m in re.finditer(r'^import\s*\{([^}]+)\}\s*from\s*"([^"]+)";', txt, re.M):
            target = (p.parent / m.group(2)).resolve()
            assert target in exports_by_file, f"Missing JS module target: {m.group(2)}"
            deps_graph[p.resolve()].add(target)
            for sym in (s.strip() for s in m.group(1).split(",") if s.strip()):
                assert sym in exports_by_file[target], f"{p.name} imports missing symbol `{sym}` from {m.group(2)}"

    # Topological cycle check (Kahn's algorithm)
    in_deg = {node: 0 for node in deps_graph}
    rev: dict[Path, set[Path]] = {node: set() for node in deps_graph}
    for node, deps in deps_graph.items():
        for dep in deps:
            rev[dep].add(node)
            in_deg[node] += 1
    queue = [n for n, d in in_deg.items() if d == 0]
    visited = 0
    while queue:
        cur = queue.pop()
        visited += 1
        for nxt in rev[cur]:
            in_deg[nxt] -= 1
            if in_deg[nxt] == 0:
                queue.append(nxt)
    assert visited == len(deps_graph), "Circular ES module dependency detected"

    # Verify HTTP serving + strict MIME types for ES modules and modular CSS
    client = TestClient(main_app)
    for rel_css in css_imports:
        rel_clean = rel_css.lstrip("./")
        assert (static_dir / rel_clean).is_file(), f"Missing CSS module: {rel_clean}"
        resp = client.get(f"/static/{rel_clean}")
        assert resp.status_code == 200
        assert "text/css" in resp.headers.get("content-type", "")
        assert "no-cache" in resp.headers.get("cache-control", "")

    for js_path in js_files:
        rel_js = js_path.relative_to(static_dir).as_posix()
        resp = client.get(f"/static/{rel_js}")
        assert resp.status_code == 200
        assert "no-cache" in resp.headers.get("cache-control", "")
        assert "javascript" in resp.headers.get("content-type", "")


def test_bilingual_en_tr_i18n_parity_and_ui_wiring() -> None:
    """Verify EN/TR switcher markup, CSS, 100% EN/TR dictionary parity, and all HTML/JS keys."""
    import re

    static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    styles_css = _read_static_css(static_dir)
    i18n_js = (static_dir / "js" / "i18n.js").read_text(encoding="utf-8")
    all_js = _read_static_js(static_dir)

    # 1. Switcher controls & styles
    assert 'id="lang-toggle"' in index_html
    assert 'id="lang-btn-en"' in index_html
    assert 'id="lang-btn-tr"' in index_html
    assert 'data-lang="en"' in index_html
    assert 'data-lang="tr"' in index_html
    assert ".lang-toggle" in styles_css
    assert ".lang-btn.active" in styles_css
    assert "LANG_STORAGE_KEY" in all_js
    assert "switchLanguage(" in all_js

    # 2. Extract EN and TR dictionary blocks from js/i18n.js and assert exact key parity
    en_match = re.search(r"\ben:\s*\{(.*?)\n  \},\s*\n\s*\btr:\s*\{(.*?)\n  \},", i18n_js, re.DOTALL)
    assert en_match is not None, "Could not locate en/tr blocks in js/i18n.js"
    en_keys = set(re.findall(r'^\s*"([^"]+)":\s*"', en_match.group(1), re.M))
    tr_keys = set(re.findall(r'^\s*"([^"]+)":\s*"', en_match.group(2), re.M))
    assert len(en_keys) >= 150
    assert en_keys == tr_keys, (
        f"EN/TR key mismatch: missing in TR={sorted(en_keys - tr_keys)}, "
        f"extra in TR={sorted(tr_keys - en_keys)}"
    )

    # 3. Every data-i18n* attribute in index.html must resolve to a valid dictionary key
    html_keys = set(re.findall(r'data-i18n(?:-(?:lead|html|placeholder|title|aria))?="([^"]+)"', index_html))
    assert len(html_keys) >= 60
    missing_html = html_keys - en_keys
    assert not missing_html, f"index.html references missing i18n keys: {sorted(missing_html)}"

    # 4. Every static t("...") call across JS modules must resolve to a valid dictionary key
    js_keys = set(re.findall(r'\bt\("([a-z0-9_.]+)"', all_js))
    assert len(js_keys) >= 80
    missing_js = js_keys - en_keys
    assert not missing_js, f"JS modules reference missing i18n keys: {sorted(missing_js)}"


def test_pro_screener_multi_category_filters_views_and_enrichment(tmp_path: Path) -> None:
    """Verify Pro Screener Market Cap + Fundamentals enrichment, 12 facets, active chips, and 4 views."""
    from app.services.earnings_service import MARKET_DIRECTORY_CACHE_KEY
    from app.services.providers.nasdaq_direct import parse_nasdaq_market_directory_payload

    # 1. Nasdaq directory parser produces clean $M Market Cap, Volume, and Industry
    parsed_dir = parse_nasdaq_market_directory_payload(
        {
            "data": {
                "rows": [
                    {
                        "symbol": "NVDA",
                        "marketCap": "2,965,200,000,000.00",
                        "volume": "213,387,708",
                        "sector": "Technology",
                        "industry": "Semiconductors",
                    },
                    {"symbol": "BAD$$$", "marketCap": "100"},
                ]
            }
        }
    )
    assert "NVDA" in parsed_dir
    assert "BAD$$$" not in parsed_dir
    assert parsed_dir["NVDA"]["mc"] == 2965200.0
    assert parsed_dir["NVDA"]["vol"] == 213387708
    assert parsed_dir["NVDA"]["ind"] == "Semiconductors"

    # 2. Screener service enriches rows from local SQLite market directory + SEC fundamentals cache
    cache = SQLiteCache(tmp_path / "pro_screener.sqlite3")
    report = _sample_report("AVGO")
    cache.set("earnings:AVGO:q12", report.model_dump(mode="json"), ttl_seconds=3600)
    cache.set(
        MARKET_DIRECTORY_CACHE_KEY,
        {"AVGO": {"mc": 845000.0, "vol": 28400000, "ind": "Semiconductors", "sec": "Technology"}},
        ttl_seconds=3600,
    )
    cache.set(
        "sec:fundamentals:AVGO:q8",
        {
            "ticker": "AVGO",
            "summary": {
                "latest_revenue_musd": 14050.0,
                "latest_revenue_yoy_pct": 51.2,
                "latest_net_margin_pct": 28.4,
                "latest_gross_margin_pct": 64.1,
                "revenue_trend": "Expanding",
            },
            "quarters": [{"period_end": "2026-08-01", "operating_margin_pct": 33.7}],
        },
        ttl_seconds=3600,
    )

    svc = StubEarningsService(cache=cache)
    screener = svc.get_screener(quarters=12, watchlist=("AVGO",))
    assert screener.cached_count == 1
    row = screener.items[0]
    assert row.market_cap_musd == 845000.0
    assert row.volume == 28400000
    assert row.industry == "Semiconductors"
    assert row.latest_revenue_musd == 14050.0
    assert row.revenue_yoy_pct == 51.2
    assert row.net_margin_pct == 28.4
    assert row.gross_margin_pct == 64.1
    assert row.operating_margin_pct == 33.7
    assert row.revenue_trend == "Expanding"
    assert row.atm_iv_pct == 61.2
    assert row.avg_drift_20d_pct == 4.95

    # 3. Frontend Pro Screener controls, 12 facets, active chips, and 4 views
    static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    styles_css = _read_static_css(static_dir)
    for elem_id in (
        "screener-filters-toggle",
        "screener-active-count",
        "screener-filter-panel",
        "screener-cat-tabs",
        "screener-mcap-filter",
        "screener-price-filter",
        "screener-yoy-filter",
        "screener-net-margin-filter",
        "screener-gross-margin-filter",
        "screener-trend-filter",
        "screener-iv-filter",
        "screener-drift-filter",
        "screener-active-chips",
        "screener-view-tabs",
    ):
        assert f'id="{elem_id}"' in index_html
    assert ".screener-view-tabs" in styles_css
    assert ".screener-chip" in styles_css
    assert "radial-gradient" not in styles_css


def test_full_us_market_5000_screener_bulk_frames_and_pagination(tmp_path: Path) -> None:
    """Verify SEC XBRL bulk frames aggregation, universe='all' P/E & P/S derivation, filtering & pagination."""
    from app.services.earnings_service import MARKET_DIRECTORY_CACHE_KEY
    from app.services.sec_bulk_frames import (
        SEC_BULK_FUNDAMENTALS_CACHE_KEY,
        build_bulk_fundamentals_from_frames,
    )

    # 1. Pure SEC XBRL bulk frame aggregator computes YoY %, margins, TTM rev/NI, cash
    bulk = build_bulk_fundamentals_from_frames(
        cik_to_tickers={"0000320193": ["AAPL"], "0001045810": ["NVDA"]},
        rev_by_period={
            "CY2026Q3": {"0000320193": 100_000_000_000.0, "0001045810": 40_000_000_000.0},
            "CY2026Q2": {"0000320193": 95_000_000_000.0, "0001045810": 35_000_000_000.0},
            "CY2026Q1": {"0000320193": 90_000_000_000.0, "0001045810": 30_000_000_000.0},
            "CY2025Q4": {"0000320193": 115_000_000_000.0, "0001045810": 25_000_000_000.0},
            "CY2025Q3": {"0000320193": 90_000_000_000.0, "0001045810": 20_000_000_000.0},
        },
        ni_by_period={
            "CY2026Q3": {"0000320193": 25_000_000_000.0, "0001045810": 22_000_000_000.0},
            "CY2026Q2": {"0000320193": 25_000_000_000.0, "0001045810": 18_000_000_000.0},
            "CY2026Q1": {"0000320193": 25_000_000_000.0, "0001045810": 15_000_000_000.0},
            "CY2025Q4": {"0000320193": 25_000_000_000.0, "0001045810": 15_000_000_000.0},
        },
        gp_by_period={"CY2026Q3": {"0000320193": 46_000_000_000.0, "0001045810": 30_000_000_000.0}},
        op_by_period={"CY2026Q3": {"0000320193": 32_000_000_000.0, "0001045810": 25_000_000_000.0}},
        cash_by_cik={"0000320193": 60_000_000_000.0, "0001045810": 45_000_000_000.0},
        annual_rev_by_cik={},
        annual_ni_by_cik={},
        quarter_periods=["CY2026Q3", "CY2026Q2", "CY2026Q1", "CY2025Q4", "CY2025Q3", "CY2025Q2"],
    )
    assert bulk["NVDA"]["yoy"] == 100.0
    assert bulk["NVDA"]["gm"] == 75.0
    assert bulk["NVDA"]["om"] == 62.5
    assert bulk["NVDA"]["ttm_ni"] == 70000.0
    assert bulk["NVDA"]["cash"] == 45000.0
    assert bulk["AAPL"]["ttm_rev"] == 400000.0
    assert bulk["AAPL"]["nm"] == 25.0

    # 2. Full universe='all' merges directory equities without earnings reports, computes P/E & P/S, filters & paginates
    cache = SQLiteCache(tmp_path / "full_univ.sqlite3")
    cache.set(
        MARKET_DIRECTORY_CACHE_KEY,
        {
            "AAPL": {"name": "Apple Inc.", "px": 300.0, "chg": -1.5, "mc": 4_000_000.0, "vol": 45_000_000, "sec": "Technology", "ind": "Hardware", "ctry": "United States"},
            "NVDA": {"name": "NVIDIA Corp", "px": 140.0, "chg": 3.4, "mc": 2_800_000.0, "vol": 210_000_000, "sec": "Technology", "ind": "Semiconductors", "ctry": "United States"},
            "TINY": {"name": "Tiny Co", "px": 12.0, "chg": -4.2, "mc": 500.0, "vol": 200_000, "sec": "Health Care", "ind": "Biotech", "ctry": "Canada"},
        },
        ttl_seconds=3600,
    )
    cache.set(SEC_BULK_FUNDAMENTALS_CACHE_KEY, bulk, ttl_seconds=3600)

    svc = StubEarningsService(cache=cache)
    page1 = svc.get_screener(quarters=12, universe="all", page=1, page_size=2)
    assert page1.total_universe == 3
    assert page1.filtered_count == 3
    assert page1.total_pages == 2
    assert [r.ticker for r in page1.items] == ["AAPL", "NVDA"]
    assert page1.items[0].pe_ratio == 40.0  # 4,000,000 / 100,000
    assert page1.items[0].ps_ratio == 10.0  # 4,000,000 / 400,000
    assert page1.items[1].pe_ratio == 40.0  # 2,800,000 / 70,000
    assert page1.items[1].revenue_yoy_pct == 100.0

    # Server-side multi-filter: High Growth preset + Up >= 3%
    hi_growth = svc.get_screener(quarters=12, universe="all", preset="high_growth", chg="up3", page=1, page_size=50)
    assert hi_growth.filtered_count == 1
    assert hi_growth.items[0].ticker == "NVDA"

    # Country filter: Canada -> TINY
    ca_only = svc.get_screener(quarters=12, universe="all", country="Canada", page=1, page_size=50)
    assert ca_only.filtered_count == 1
    assert ca_only.items[0].ticker == "TINY"


def test_static_dashboard_v2_9_a11y_sorting_i18n_and_ux_fixes() -> None:
    """Verify v2.9 single <main>, sortable historical tables, locale-safe ints, country/error i18n, and popover."""
    import re

    static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    styles_css = _read_static_css(static_dir)
    app_js = _read_static_js(static_dir)

    # 1. Single <main> landmark wrapping the 3 workspaces (no duplicate <main> elements)
    assert len(re.findall(r"<main\b", index_html)) == 1
    assert 'id="workspace-earnings"' in index_html
    assert 'id="workspace-macro"' in index_html
    assert 'id="workspace-screener"' in index_html

    # 2. Sortable historical tables (Earnings, Fundamentals, Macro)
    for tbl_id in ("earnings-events-table", "fundamentals-table", "macro-table"):
        assert f'id="{tbl_id}"' in index_html
    assert "function bindEarningsTableSort(" in app_js
    assert "function bindFundamentalsTableSort(" in app_js
    assert "function bindMacroTableSort(" in app_js

    # 3. Locale-safe integer formatting, country translation, and TR API error translator
    assert "function fmtInt(" in app_js
    assert "function tCountry(" in app_js
    assert "function tApiError(" in app_js
    assert 'data-i18n="screener.country.china"' in index_html
    assert 'data-i18n="screener.country.uk"' in index_html

    # 4. Watchlist UX: interactive info popover button, Watching label, and Watchlist count badge
    assert '<button' in index_html and 'id="watch-storage-hint"' in index_html
    assert 'id="watch-storage-popover"' in index_html
    assert 'id="watch-toggle-label"' in index_html
    assert 'id="screener-univ-wl-count"' in index_html
    assert ".rail-info-popover" in styles_css

    # 5. Clean Screener CSV filenames & stale PNG href reset
    assert "catalyst_screener_us_equities.csv" in app_js
    assert "catalyst_screener_watchlist.csv" in app_js
    assert 'dlBtn.setAttribute("href", "#")' in app_js
    assert "radial-gradient" not in styles_css


def test_static_dashboard_v3_0_daylight_ribbon_probability_cone_and_palette() -> None:
    """Verify v3.0 Neo-Broker Daylight/Obsidian dual theme, top leader ribbon, probability cone, 3-tile simulator, and Cmd+K palette."""
    static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    styles_css = _read_static_css(static_dir)
    app_js = _read_static_js(static_dir)

    # 1. Dual Theme Switcher (Neo-Broker Daylight + Obsidian Craft Dark)
    assert 'id="theme-toggle-btn"' in index_html
    assert 'data-theme="light"' in styles_css
    assert "THEME_STORAGE_KEY" in app_js
    assert "function applyTheme(" in app_js
    assert "function getChartPalette(" in app_js
    assert "function switchTheme(" in app_js

    # 2. Sparkline Watchlist Cards (no duplicate top ribbon)
    assert 'id="market-pulse-ribbon"' not in index_html
    assert "function hydrateLeaderQuotes(" in app_js
    assert "function renderMiniTrendSparkSvg(" in app_js
    assert ".watch-card" in styles_css

    # 3. Hero Countdown Ring, Verdict Pill, Expected Post-Earnings Range Cone, Bell Curve & Segmented Gauge
    for elem_id in ("hero-countdown-ring", "hero-verdict-pill", "implied-range-strip", "implied-range-body"):
        assert f'id="{elem_id}"' in index_html
    assert "function renderExpectedRangeConeSvg(" in app_js
    assert "function renderCountdownRingSvg(" in app_js
    assert "function renderBellCurveMicroSvg(" in app_js
    assert "function renderSegmentedGauge(" in app_js

    # 4. Tactile 3-Tile IV Crush Simulator + Visual Breakeven Track & Spotlight Cmd+K Palette
    for elem_id in ("sim-tile-call", "sim-tile-put", "sim-tile-straddle", "sim-be-track", "sim-be-marker", "cmd-palette", "cmd-palette-input"):
        assert f'id="{elem_id}"' in index_html
    assert "function initCommandPalette(" in app_js
    assert "function openCommandPalette(" in app_js

    # 5. Visual Catalyst Calendar Workspace (Weekly/Monthly grid + company logos)
    for elem_id in ("tab-calendar", "workspace-calendar", "calendar-grid", "calendar-day-detail", "hero-logo-img"):
        assert f'id="{elem_id}"' in index_html
    assert 'class="seg-btn active" data-cal-mode="week"' in index_html
    assert 'class="seg-btn active" data-cal-cap="2000"' in index_html
    assert 'calendarMode: "week"' in app_js
    assert "calendarMinCap: 2000" in app_js
    assert "watchDiff" not in app_js
    assert "function loadCalendar(" in app_js
    assert "function renderCalendar(" in app_js
    assert "function logoUrl(" in app_js
    assert ".cal-days-grid" in styles_css
    assert ".ticker-logo-md" in styles_css
    assert "radial-gradient" not in styles_css


def test_company_logo_proxy_validation_and_svg_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify /api/v1/logo/{ticker} rejects bad symbols and serves cached PNG or deterministic SVG monogram."""
    import app.api.v1.logos as logos_api
    from app.main import app as main_app

    logos_api._clear_logo_cache()
    monkeypatch.setattr(logos_api, "_fetch_upstream_logo_png", lambda _sym: None)

    client = TestClient(main_app)
    r_bad = client.get("/api/v1/logo/BAD$$$")
    assert r_bad.status_code == 400

    r_svg = client.get("/api/v1/logo/NVDA")
    assert r_svg.status_code == 200
    assert r_svg.headers["content-type"].startswith("image/svg+xml")
    assert b"NVDA" in r_svg.content
    assert "max-age=300" in r_svg.headers.get("cache-control", "")
    assert "sandbox" in r_svg.headers.get("content-security-policy", "")

    logos_api._clear_logo_cache()
    monkeypatch.setattr(logos_api, "_fetch_upstream_logo_png", lambda _sym: FAKE_PNG_BYTES)
    r_png = client.get("/api/v1/logo/AAPL")
    assert r_png.status_code == 200
    assert r_png.headers["content-type"] == "image/png"
    assert r_png.content == FAKE_PNG_BYTES
    assert "max-age=604800" in r_png.headers.get("cache-control", "")


def test_logo_visibility_normalization_and_frontend_fallback() -> None:
    """Verify white-on-transparent logos get a dark slate backdrop and frontend fallback is wired."""
    import io
    from PIL import Image, ImageDraw
    import app.api.v1.logos as logos_api

    def _to_png(im: Image.Image) -> bytes:
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return buf.getvalue()

    # 1. White-on-transparent logo (e.g., Boeing BA FMP asset) -> normalized_dark
    white_im = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    ImageDraw.Draw(white_im).rectangle([12, 12, 52, 52], fill=(255, 255, 255, 255))
    status_w, norm_bytes = logos_api._classify_and_normalize_png(_to_png(white_im))
    assert status_w == "normalized_dark"
    with Image.open(io.BytesIO(norm_bytes)) as norm_im:
        comp = Image.alpha_composite(
            Image.new("RGBA", norm_im.size, (255, 255, 255, 255)),
            norm_im.convert("RGBA"),
        ).convert("RGB")
        px = comp.tobytes()
        dark_pixels = sum(
            1
            for i in range(0, len(px), 3)
            if (0.299 * px[i] + 0.587 * px[i + 1] + 0.114 * px[i + 2]) < 100
        )
        assert dark_pixels > 0

    # 2. Normal colored logo -> visible unchanged
    color_im = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    ImageDraw.Draw(color_im).rectangle([12, 12, 52, 52], fill=(220, 38, 38, 255))
    color_png = _to_png(color_im)
    status_c, out_c = logos_api._classify_and_normalize_png(color_png)
    assert status_c == "visible"
    assert out_c == color_png

    # 3. Empty transparent logo -> empty
    empty_im = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    status_e, _ = logos_api._classify_and_normalize_png(_to_png(empty_im))
    assert status_e == "empty"

    # 4. Frontend cache-busting and error fallback wiring
    static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
    utils_js = (static_dir / "js" / "utils.js").read_text(encoding="utf-8")
    app_js = (static_dir / "app.js").read_text(encoding="utf-8")
    assert "?v=2" in utils_js
    assert "export function initLogoFallbackHandler(" in utils_js
    assert "initLogoFallbackHandler();" in app_js


def test_market_wide_earnings_calendar_parser_and_endpoint(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Verify Nasdaq daily calendar parsing, market-cap sorting, caching, and /api/v1/earnings/calendar."""
    from datetime import date

    from app.api.v1 import earnings as earnings_api
    from app.db.cache import SQLiteCache
    from app.main import app as main_app
    from app.services.earnings_service import EarningsService
    from app.services.providers import nasdaq_direct

    raw_payload = {
        "data": {
            "rows": [
                {
                    "symbol": "SMALL",
                    "name": "Small Co Common Stock",
                    "time": "time-not-supplied",
                    "marketCap": "$500,000,000",
                    "epsForecast": "$0.45",
                },
                {
                    "symbol": "MU",
                    "name": "Micron Technology, Inc.",
                    "time": "time-after-hours",
                    "marketCap": "$837,837,780,000",
                    "epsForecast": "$38.22",
                    "eps": "$39.10",
                },
                {
                    "symbol": "ACN",
                    "name": "Accenture plc",
                    "time": "time-pre-market",
                    "marketCap": "$156,948,398,000",
                    "epsForecast": "$3.90",
                },
            ]
        }
    }
    parsed = nasdaq_direct.parse_nasdaq_daily_calendar_payload(raw_payload, report_date=date(2026, 12, 17))
    assert [r["ticker"] for r in parsed] == ["MU", "ACN", "SMALL"]
    assert parsed[0]["session"] == "AMC"
    assert parsed[0]["eps_estimate"] == 38.22
    assert parsed[0]["eps_actual"] == 39.10
    assert parsed[1]["session"] == "BMO"
    assert parsed[2]["session"] == "TBD"
    assert parsed[2]["company_name"] == "Small Co"

    svc = EarningsService(cache=SQLiteCache(db_path=tmp_path / "cal.db"), stale_while_revalidate=False)
    monkeypatch.setattr(
        nasdaq_direct,
        "fetch_nasdaq_daily_earnings_calendar",
        lambda d, **kw: parsed if d == date(2026, 12, 17) else [],
    )
    main_app.dependency_overrides[earnings_api.get_earnings_service] = lambda: svc
    try:
        client = TestClient(main_app)
        r_bad = client.get("/api/v1/earnings/calendar?start=2026-12-01&end=2027-03-01")
        assert r_bad.status_code == 400

        r_ok = client.get("/api/v1/earnings/calendar?start=2026-12-16&end=2026-12-18")
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert body["total_count"] == 3
        assert [it["ticker"] for it in body["items"]] == ["MU", "ACN", "SMALL"]
        assert body["cached"] is False

        # Second call hits per-day SQLite cache
        r_cached = client.get("/api/v1/earnings/calendar?start=2026-12-16&end=2026-12-18")
        assert r_cached.status_code == 200
        assert r_cached.json()["cached"] is True
    finally:
        main_app.dependency_overrides.pop(earnings_api.get_earnings_service, None)


def test_hero_context_strip_sqlite_json_extract_and_52w_range(tmp_path: Path) -> None:
    """Verify Earnings-first hero context strip hydration, json_extract, 52W range, and UI wiring."""
    from datetime import date, timedelta

    from app.db.cache import SQLiteCache
    from app.services.analytics import DailyBar, compute_price_context
    from app.services.earnings_service import MARKET_DIRECTORY_CACHE_KEY, _hydrate_cached_report
    from app.services.sec_bulk_frames import SEC_BULK_FUNDAMENTALS_CACHE_KEY

    cache = SQLiteCache(tmp_path / "ctx_test.sqlite3")
    cache.set(
        MARKET_DIRECTORY_CACHE_KEY,
        {
            "NVDA": {
                "name": "NVIDIA Corporation",
                "mc": 3400000.0,
                "vol": 42800000,
                "chg": 1.85,
                "sec": "Technology",
                "ind": "Semiconductors",
                "ctry": "United States",
                "ipo": 1999,
            },
            "BRK.B": {"name": "Berkshire Hathaway", "mc": 980000.0, "ctry": "United States"},
        },
        ttl_seconds=3600,
    )
    cache.set(
        SEC_BULK_FUNDAMENTALS_CACHE_KEY,
        {
            "NVDA": {
                "ttm_rev": 130000.0,
                "ttm_ni": 72000.0,
                "yoy": 62.4,
                "nm": 55.4,
                "gm": 75.0,
                "om": 62.1,
                "cash": 38500.0,
            }
        },
        ttl_seconds=3600,
    )

    assert cache.get_json_field(MARKET_DIRECTORY_CACHE_KEY, "BRK.B")["mc"] == 980000.0
    assert cache.get_json_field(MARKET_DIRECTORY_CACHE_KEY, "NOPE") is None

    # 52W high/low + 1Y return computation from daily bars
    start = date(2025, 12, 1)
    bars = [
        DailyBar(trading_date=start + timedelta(days=i), open=100.0, close=100.0 + i * 0.1, high=102.0 + i * 0.1, low=98.0)
        for i in range(380)
    ]
    bars[200] = DailyBar(trading_date=start + timedelta(days=200), open=140.0, close=145.0, high=150.0, low=139.0)
    bars[250] = DailyBar(trading_date=start + timedelta(days=250), open=92.0, close=90.0, high=95.0, low=88.0)
    pctx = compute_price_context(bars)
    assert pctx["week52_high"] == 150.0
    assert pctx["week52_low"] == 88.0
    assert pctx["pct_from_52w_high"] is not None and pctx["pct_from_52w_high"] < 0
    assert pctx["return_1y_pct"] is not None and pctx["return_1y_pct"] > 0

    # Hydrate a minimal legacy cached earnings report -> enriches context with P/E, P/S, margins, profile
    legacy_payload = _sample_report("NVDA").model_dump()
    legacy_payload["context"] = pctx
    hydrated = _hydrate_cached_report(legacy_payload, cache)
    assert hydrated.context is not None
    assert hydrated.context.market_cap_musd == 3400000.0
    assert hydrated.context.pe_ratio == round(3400000.0 / 72000.0, 2)
    assert hydrated.context.ps_ratio == round(3400000.0 / 130000.0, 2)
    assert hydrated.context.revenue_yoy_pct == 62.4
    assert hydrated.context.net_margin_pct == 55.4
    assert hydrated.context.gross_margin_pct == 75.0
    assert hydrated.context.cash_musd == 38500.0
    assert hydrated.context.ipo_year == 1999
    assert hydrated.context.week52_high == 150.0
    assert hydrated.context.week52_low == 88.0

    # Frontend DOM & module wiring
    static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    styles_css = _read_static_css(static_dir)
    app_js = _read_static_js(static_dir)
    for elem_id in ("hero-meta-tags", "hero-context-strip", "hero-ctx-metrics", "hero-52w-wrap"):
        assert f'id="{elem_id}"' in index_html
    assert "function renderHeroContextStrip(" in app_js
    assert "fmtVolumeCompact" in app_js
    assert ".hero-context-strip" in styles_css
    assert ".hero-52w-track" in styles_css













