"""Deterministic zero-network tests for Macro Catalysts PNG Card renderer and FastAPI endpoint."""

from __future__ import annotations

import re
import subprocess
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.api.v1.macro_cards as macro_cards_api
import app.services.macro_card_renderer as macro_card_renderer
from app.api.v1.macro import get_macro_service
from app.api.v1.macro_cards import _clear_macro_png_cache, router as macro_cards_router
from app.db.cache import SQLiteCache
from app.models.macro import (
    MacroAsset,
    MacroEventReaction,
    MacroEventType,
    MacroReportResponse,
    MacroSummary,
)
from app.services.analytics import DailyBar
from app.services.card_renderer import BrowserNotFoundError, CardRenderError
from app.services.macro_card_renderer import (
    build_macro_editorial_hook,
    render_macro_card_html,
    render_macro_card_png_bytes,
)
from app.services.macro_service import MacroDataUnavailableError, MacroService

FAKE_PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRfake-macro-card"


def _sample_macro_report(
    event_type: MacroEventType = "FOMC",
    asset: MacroAsset = "SPY",
    *,
    num_events: int = 8,
    vix_min: float | None = None,
    vix_max: float | None = None,
    include_fred: bool = True,
) -> MacroReportResponse:
    event_names = {
        "FOMC": "Federal Reserve Rate Decision (FOMC)",
        "CPI": "US Consumer Price Index (CPI)",
        "NFP": "US Non-Farm Payrolls (NFP)",
    }
    fred_pairs = {"FOMC": "DFF", "CPI": "CPIAUCSL", "NFP": "DGS10"}

    base = date(2026, 10, 28)
    moves_pattern = [1.45, -0.82, 0.64, -1.95, 2.15, -0.45, 0.92, -1.18, 0.35, -0.74]
    vix_pattern = [15.4, 18.2, 14.1, 23.6, 26.8, 16.5, 13.9, 21.4, 17.0, 19.3]

    events: list[MacroEventReaction] = []
    for idx in range(num_events):
        ev_date = base - timedelta(days=idx * 42)
        move = moves_pattern[idx % len(moves_pattern)]
        if idx == 4 and num_events >= 16:
            move = 3.40  # distinct peak move for thinning verification
        events.append(
            MacroEventReaction(
                event_date=ev_date.isoformat(),
                reaction_date=ev_date.isoformat(),
                day1_move_pct=move,
                drift_5d_pct=round(move * 0.4, 2),
                vix_prior_close=vix_pattern[idx % len(vix_pattern)],
                fred_value=4.33 if event_type == "FOMC" else 314.5,
            )
        )

    if events:
        moves = [e.day1_move_pct for e in events]
        abs_moves = [abs(m) for m in moves]
        up_rate = round(sum(1 for m in moves if m > 0) / len(moves) * 100.0, 1)
        sorted_moves = sorted(moves)
        mid = len(sorted_moves) // 2
        median_move = (
            sorted_moves[mid]
            if len(sorted_moves) % 2 == 1
            else round((sorted_moves[mid - 1] + sorted_moves[mid]) / 2.0, 2)
        )
        summary = MacroSummary(
            events_analyzed=len(events),
            avg_move_pct=round(sum(moves) / len(moves), 2),
            median_move_pct=median_move,
            avg_abs_move_pct=round(sum(abs_moves) / len(abs_moves), 2),
            up_rate_pct=up_rate,
            avg_drift_5d_pct=round(
                sum(e.drift_5d_pct for e in events if e.drift_5d_pct is not None) / len(events), 2
            ),
        )
    else:
        summary = MacroSummary(events_analyzed=0)

    latest_fred: dict[str, float | None] = (
        {"CPIAUCSL": 315.42, "DFF": 4.33, "DGS10": 4.21}
        if include_fred
        else {"CPIAUCSL": None, "DFF": None, "DGS10": None}
    )

    return MacroReportResponse(
        event_type=event_type,
        event_name=event_names[event_type],
        asset=asset,
        as_of="2026-12-08",
        vix_min=vix_min,
        vix_max=vix_max,
        fred_series=fred_pairs[event_type],
        latest_fred_values=latest_fred,
        cached=False,
        summary=summary,
        events=events,
    )


def _generate_trading_bars(start: date, count: int, base_price: float = 100.0) -> list[DailyBar]:
    bars: list[DailyBar] = []
    cur = start
    while len(bars) < count:
        if cur.weekday() < 5:
            bars.append(DailyBar(trading_date=cur, open=base_price, close=base_price))
        cur += timedelta(days=1)
    return bars


class StubMacroService(MacroService):
    """Deterministic stub overriding network fetches so router + SQLiteCache run offline."""

    def __init__(self, cache: SQLiteCache, *, fail_upstream: bool = False) -> None:
        super().__init__(cache=cache, ttl_seconds=3600)
        self.fail_upstream = fail_upstream
        self.report_calls: list[tuple[str, str, float | None, float | None, bool]] = []

    def get_macro_report(
        self,
        event_type: str,
        asset: str = "SPY",
        vix_min: float | None = None,
        vix_max: float | None = None,
        force_refresh: bool = False,
    ) -> MacroReportResponse:
        self.report_calls.append((event_type, asset, vix_min, vix_max, force_refresh))
        return super().get_macro_report(
            event_type=event_type,
            asset=asset,
            vix_min=vix_min,
            vix_max=vix_max,
            force_refresh=force_refresh,
        )

    def _fetch_daily_bars(self, symbol: str, start_date: str) -> list[DailyBar]:
        if self.fail_upstream:
            raise MacroDataUnavailableError(f"Upstream unavailable for {symbol}")

        bars = _generate_trading_bars(
            date(2024, 1, 2),
            count=70,
            base_price=100.0 if symbol != "^VIX" else 17.5,
        )
        by_date = {b.trading_date: i for i, b in enumerate(bars)}
        if symbol == "^VIX":
            for d, lvl in ((date(2024, 1, 30), 13.5), (date(2024, 3, 19), 22.0)):
                if d in by_date:
                    bars[by_date[d]] = DailyBar(trading_date=d, open=lvl, close=lvl)
        else:
            for d, px in ((date(2024, 1, 31), 98.5), (date(2024, 3, 20), 101.2)):
                if d in by_date:
                    bars[by_date[d]] = DailyBar(trading_date=d, open=100.0, close=px)
        return bars

    def _fetch_fred_series(self, series_id: str, *, force_refresh: bool = False) -> dict[date, float]:
        samples = {
            "DFF": {date(2024, 3, 20): 5.33},
            "CPIAUCSL": {date(2024, 3, 1): 312.23},
            "DGS10": {date(2024, 3, 20): 4.27},
        }
        return samples.get(series_id, {})


def _build_test_app(stub: StubMacroService) -> FastAPI:
    test_app = FastAPI()
    test_app.include_router(macro_cards_router, prefix="/api/v1")
    test_app.dependency_overrides[get_macro_service] = lambda: stub
    return test_app


# ---------------------------------------------------------------------------
# 1. Editorial Hook Unit Tests
# ---------------------------------------------------------------------------


def test_build_macro_editorial_hook_unfiltered_and_vix_regimes() -> None:
    # Balanced unfiltered report -> "SPY averaged ±0.97% across 40 FOMC days (48% green)"
    unfiltered = {
        "event_type": "FOMC",
        "asset": "SPY",
        "vix_min": None,
        "vix_max": None,
        "summary": {
            "events_analyzed": 40,
            "avg_abs_move_pct": 0.97,
            "avg_move_pct": -0.05,
            "up_rate_pct": 48.0,
        },
        "events": [],
    }
    assert build_macro_editorial_hook(unfiltered) == "SPY averaged ±0.97% across 40 FOMC days (48% green)"

    # VIX max filter -> "When T-1 VIX ≤ 20, SPY rose 64% of CPI days (+0.6% avg)"
    vix_low = {
        "event_type": "CPI",
        "asset": "SPY",
        "vix_min": None,
        "vix_max": 20.0,
        "summary": {
            "events_analyzed": 28,
            "avg_abs_move_pct": 0.85,
            "avg_move_pct": 0.62,
            "up_rate_pct": 64.0,
        },
        "events": [],
    }
    assert build_macro_editorial_hook(vix_low) == "When T-1 VIX ≤ 20, SPY rose 64% of CPI days (+0.6% avg)"

    # VIX range filter with bearish skew
    vix_band = {
        "event_type": "NFP",
        "asset": "TLT",
        "vix_min": 18.0,
        "vix_max": 28.5,
        "summary": {
            "events_analyzed": 12,
            "avg_abs_move_pct": 1.15,
            "avg_move_pct": -0.42,
            "up_rate_pct": 33.3,
        },
        "events": [],
    }
    assert build_macro_editorial_hook(vix_band) == "When T-1 VIX 18–28.5, TLT fell 67% of NFP days (-0.4% avg)"

    # Empty unfiltered & VIX-filtered
    empty_unfiltered = _sample_macro_report("FOMC", "QQQ", num_events=0)
    assert build_macro_editorial_hook(empty_unfiltered) == "QQQ FOMC Macro Catalyst Event Study"

    empty_filtered = _sample_macro_report("CPI", "GLD", num_events=0, vix_min=35.0)
    assert build_macro_editorial_hook(empty_filtered) == "No CPI releases matched T-1 VIX ≥ 35 for GLD"


# ---------------------------------------------------------------------------
# 2. HTML Renderer Unit Tests
# ---------------------------------------------------------------------------


def test_render_macro_card_html_full_report() -> None:
    report = _sample_macro_report("FOMC", "SPY", num_events=8)
    html_out = render_macro_card_html(report)

    assert "<!DOCTYPE html>" in html_out
    assert "width: 1200px" in html_out
    assert "height: 675px" in html_out
    assert "#0D0F12" in html_out
    assert "#13161B" in html_out
    assert "#1A1E25" in html_out
    assert "#252A34" in html_out
    assert "#E5A93B" in html_out
    assert "IBM Plex Sans" in html_out
    assert "IBM Plex Mono" in html_out
    assert "Cascadia" not in html_out
    assert "font-weight: 800" not in html_out

    assert "FOMC" in html_out
    assert "SPY" in html_out
    assert "AVG ABS DAY-1 MOVE" in html_out
    assert "AVG / MED DAY-1" in html_out
    assert "WIN RATE (GREEN)" in html_out
    assert "AVG 5D DRIFT" in html_out
    assert "T-1 VIX REGIME" in html_out
    assert "FRED MACRO SNAPSHOT" in html_out
    assert "CPIAUCSL" in html_out
    assert "315.42" in html_out
    assert "DFF" in html_out
    assert "4.33%" in html_out
    assert "DGS10" in html_out
    assert "4.21%" in html_out
    assert "<svg" in html_out
    assert "T-1 VIX 15.4" in html_out
    assert "▲ +1.45%" in html_out
    assert "▼ -0.82%" in html_out
    assert "Official Fed/BLS Calendar" in html_out
    assert "CATALYST TERMINAL" in html_out
    # Unfiltered report should not emit a VIX filter pill in header
    assert 'class="vix-pill' not in html_out


def test_render_macro_card_html_with_vix_filter_and_label_thinning() -> None:
    # 24 events supplied -> chart caps at 20 bars and thins `%` value labels cleanly
    report = _sample_macro_report("CPI", "QQQ", num_events=24, vix_max=20.0)
    html_out = render_macro_card_html(report.model_dump())

    assert 'class="vix-pill mono">T-1 VIX ≤ 20<' in html_out
    assert "Latest 20 of 24 Releases" in html_out
    assert "When T-1 VIX ≤ 20" in html_out

    svg_match = re.search(r"<svg.*?</svg>", html_out, flags=re.DOTALL)
    assert svg_match is not None
    svg_block = svg_match.group(0)

    bar_rects = re.findall(r"<rect\b", svg_block)
    assert len(bar_rects) == 20

    # Halo-styled value labels are thinned when >= 16 bars (strictly fewer than 20)
    val_labels = re.findall(r'paint-order:stroke;[^>]*>([+-]\d+\.\d%)</text>', svg_block)
    assert 6 <= len(val_labels) < 20
    # Peak move (+3.4%) and latest bar (+1.4% / +1.45% -> +1.4%) must survive thinning
    assert "+3.4%" in val_labels


def test_render_macro_card_html_handles_empty_events_and_missing_fred() -> None:
    report = _sample_macro_report("NFP", "IWM", num_events=0, include_fred=False)
    html_out = render_macro_card_html(report)

    assert "NFP" in html_out
    assert "IWM" in html_out
    assert "No historical macro events match the selected filter" in html_out
    assert "No recent macro events available" in html_out
    assert "FRED MACRO SNAPSHOT" in html_out
    assert html_out.count("N/A") >= 5


def test_render_macro_card_html_escapes_untrusted_text() -> None:
    payload = _sample_macro_report("FOMC", "SPY", num_events=2).model_dump()
    payload["event_name"] = '<script>alert("xss")</script>'
    payload["as_of"] = '2026-12-08"><img src=x onerror=alert(1)>'
    payload["events"][0]["event_date"] = "<svg onload=alert(2)>"

    html_out = render_macro_card_html(payload)

    assert '<script>alert("xss")</script>' not in html_out
    assert "&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;" in html_out
    assert "<img src=x onerror=alert(1)>" not in html_out
    assert "<svg onload=alert(2)>" not in html_out


# ---------------------------------------------------------------------------
# 3. Mocked Headless Browser PNG Renderer Tests
# ---------------------------------------------------------------------------


def test_render_macro_card_png_bytes_success(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake_browser = tmp_path / "msedge.exe"
    fake_browser.write_text("", encoding="utf-8")
    captured_cmd: list[str] = []

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        captured_cmd.extend(cmd)
        screenshot_arg = next(a for a in cmd if a.startswith("--screenshot="))
        out_path = Path(screenshot_arg.split("=", 1)[1])
        out_path.write_bytes(FAKE_PNG_BYTES)
        return subprocess.CompletedProcess(cmd, returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(macro_card_renderer, "_find_browser", lambda: fake_browser)
    monkeypatch.setattr(macro_card_renderer.subprocess, "run", fake_run)

    result = render_macro_card_png_bytes(_sample_macro_report("FOMC", "SPY"))
    assert result == FAKE_PNG_BYTES
    assert "--headless=new" in captured_cmd
    assert "--window-size=1200,675" in captured_cmd
    assert "--force-device-scale-factor=2" in captured_cmd
    assert "--virtual-time-budget=2500" in captured_cmd


def test_render_macro_card_png_bytes_error_paths(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # 1. Missing browser
    def raise_missing() -> Path:
        raise BrowserNotFoundError("No headless browser found")

    monkeypatch.setattr(macro_card_renderer, "_find_browser", raise_missing)
    with pytest.raises(BrowserNotFoundError):
        render_macro_card_png_bytes(_sample_macro_report())

    fake_browser = tmp_path / "msedge.exe"
    fake_browser.write_text("", encoding="utf-8")
    monkeypatch.setattr(macro_card_renderer, "_find_browser", lambda: fake_browser)

    # 2. Non-zero exit code
    monkeypatch.setattr(
        macro_card_renderer.subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(cmd, returncode=1, stdout=b"", stderr=b"boom"),
    )
    with pytest.raises(CardRenderError, match="exited with code 1"):
        render_macro_card_png_bytes(_sample_macro_report())

    # 3. Timeout
    def raise_timeout(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=5)

    monkeypatch.setattr(macro_card_renderer.subprocess, "run", raise_timeout)
    with pytest.raises(CardRenderError, match="timed out"):
        render_macro_card_png_bytes(_sample_macro_report(), timeout_seconds=5)

    # 4. Zero-byte / missing screenshot output
    monkeypatch.setattr(
        macro_card_renderer.subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(cmd, returncode=0, stdout=b"", stderr=b""),
    )
    with pytest.raises(CardRenderError, match="produced no PNG output"):
        render_macro_card_png_bytes(_sample_macro_report())


# ---------------------------------------------------------------------------
# 4. FastAPI Macro Card Endpoint Tests (Inline, Download, Cache, Errors)
# ---------------------------------------------------------------------------


def test_macro_card_png_endpoint_inline_download_and_cache(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _clear_macro_png_cache()
    cache = SQLiteCache(tmp_path / "macro_cards_cache.sqlite3")
    stub = StubMacroService(cache=cache)
    test_app = _build_test_app(stub)

    rendered_calls: list[tuple[str, str, float | None, float | None]] = []

    def fake_renderer(report: dict[str, Any]) -> bytes:
        rendered_calls.append(
            (report["event_type"], report["asset"], report["vix_min"], report["vix_max"])
        )
        return FAKE_PNG_BYTES

    monkeypatch.setattr(macro_cards_api, "render_macro_card_png_bytes", fake_renderer)
    client = TestClient(test_app)

    try:
        # 1. Default inline rendering (case-insensitive event & asset + blank VIX params)
        r1 = client.get("/api/v1/macro/fomc/card.png?asset=spy&vix_min=&vix_max=&refresh=false")
        assert r1.status_code == 200
        assert r1.headers["content-type"] == "image/png"
        assert r1.headers["content-disposition"] == 'inline; filename="FOMC_SPY_macro_card.png"'
        assert r1.headers["cache-control"] == "public, max-age=300"
        assert r1.content == FAKE_PNG_BYTES
        assert len(rendered_calls) == 1
        assert rendered_calls[-1] == ("FOMC", "SPY", None, None)

        # 2. Second identical request -> hits in-memory PNG cache (renderer NOT called again)
        r2 = client.get("/api/v1/macro/FOMC/card.png?asset=SPY")
        assert r2.status_code == 200
        assert r2.content == FAKE_PNG_BYTES
        assert len(rendered_calls) == 1

        # 3. Download mode + refresh=true -> bypasses PNG cache & returns attachment
        r3 = client.get("/api/v1/macro/FOMC/card.png?asset=SPY&download=true&refresh=true")
        assert r3.status_code == 200
        assert r3.headers["content-disposition"] == 'attachment; filename="FOMC_SPY_macro_card.png"'
        assert r3.headers["cache-control"] == "no-cache"
        assert len(rendered_calls) == 2

        # 4. Different VIX filter -> distinct PNG cache entry
        r4 = client.get("/api/v1/macro/FOMC/card.png?asset=SPY&vix_min=20&vix_max=30")
        assert r4.status_code == 200
        assert len(rendered_calls) == 3
        assert rendered_calls[-1] == ("FOMC", "SPY", 20.0, 30.0)

        # 5. Clearing PNG cache forces re-render
        _clear_macro_png_cache()
        r5 = client.get("/api/v1/macro/FOMC/card.png?asset=SPY")
        assert r5.status_code == 200
        assert len(rendered_calls) == 4

        # 6. Custom US equity ticker (e.g. NVDA) renders PNG card cleanly
        r6 = client.get("/api/v1/macro/FOMC/card.png?asset=nvda")
        assert r6.status_code == 200
        assert r6.headers["content-type"] == "image/png"
        assert r6.headers["content-disposition"] == 'inline; filename="FOMC_NVDA_macro_card.png"'
        assert rendered_calls[-1] == ("FOMC", "NVDA", None, None)
    finally:
        _clear_macro_png_cache()


def test_macro_card_png_endpoint_error_mappings(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _clear_macro_png_cache()
    cache = SQLiteCache(tmp_path / "macro_cards_err.sqlite3")
    stub = StubMacroService(cache=cache)
    client = TestClient(_build_test_app(stub))

    try:
        # 400 invalid event type / asset / VIX parameters
        assert client.get("/api/v1/macro/GDP/card.png?asset=SPY").status_code == 400
        assert client.get("/api/v1/macro/FOMC/card.png?asset=BAD$$$").status_code in (400, 422)
        assert client.get("/api/v1/macro/FOMC/card.png?asset=<script>").status_code in (400, 422)
        assert client.get("/api/v1/macro/FOMC/card.png?asset=SPY&vix_min=bad").status_code == 400
        assert client.get("/api/v1/macro/FOMC/card.png?asset=SPY&vix_min=30&vix_max=15").status_code == 400
        assert client.get("/api/v1/macro/FOMC/card.png?asset=SPY&vix_max=200").status_code == 400

        # 503 browser unavailable
        def raise_no_browser(_report: dict[str, Any]) -> bytes:
            raise BrowserNotFoundError("Headless Edge not installed")

        monkeypatch.setattr(macro_cards_api, "render_macro_card_png_bytes", raise_no_browser)
        r_no_browser = client.get("/api/v1/macro/FOMC/card.png?asset=SPY")
        assert r_no_browser.status_code == 503
        assert "temporarily unavailable" in r_no_browser.json()["detail"].lower()
        assert "Headless Edge" not in r_no_browser.json()["detail"]

        # 503 card render error
        def raise_render_err(_report: dict[str, Any]) -> bytes:
            raise CardRenderError("Headless browser crashed")

        monkeypatch.setattr(macro_cards_api, "render_macro_card_png_bytes", raise_render_err)
        r_render_err = client.get("/api/v1/macro/CPI/card.png?asset=QQQ")
        assert r_render_err.status_code == 503
        assert "unable to render" in r_render_err.json()["detail"].lower()
        assert "crashed" not in r_render_err.json()["detail"]

        # 503 upstream macro data unavailable
        failing_stub = StubMacroService(cache=cache, fail_upstream=True)
        failing_client = TestClient(_build_test_app(failing_stub))
        r_upstream = failing_client.get("/api/v1/macro/NFP/card.png?asset=TLT")
        assert r_upstream.status_code == 503
    finally:
        _clear_macro_png_cache()
