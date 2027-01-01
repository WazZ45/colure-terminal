"""Deterministic zero-network tests for the pure-Python Pillow 2400x1350 retina PNG renderer."""

from __future__ import annotations

from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageStat
import pytest

import app.api.v1.cards as cards_api
from app.api.v1.cards import _clear_png_cache, router as cards_router
from app.api.v1.earnings import get_earnings_service
from app.api.v1.macro import get_macro_service
from app.api.v1.macro_cards import _clear_macro_png_cache, router as macro_cards_router
from app.db.cache import SQLiteCache
from app.models.earnings import (
    AtmOptionsGreeks,
    EarningsEvent,
    EarningsReportResponse,
    EarningsSummary,
    OptionGreeks,
    OptionsImpliedMove,
)
from app.models.macro import (
    MacroEventReaction,
    MacroReportResponse,
    MacroSummary,
)
from app.services import card_renderer, macro_card_renderer
from app.services.analytics import DailyBar
from app.services.card_renderer import (
    BrowserNotFoundError,
    CardRenderError,
    render_card_png_bytes,
)
from app.services.earnings_service import EarningsService
from app.services.macro_card_renderer import render_macro_card_png_bytes
from app.services.macro_service import MacroService
from app.services.pillow_card_renderer import (
    CARD_HEIGHT,
    CARD_WIDTH,
    render_earnings_card_png_pillow,
    render_macro_card_png_pillow,
)
from app.services.providers import ProviderError

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _assert_valid_retina_png(png_bytes: bytes) -> Image.Image:
    assert isinstance(png_bytes, bytes)
    assert png_bytes.startswith(PNG_SIGNATURE)
    assert len(png_bytes) > 15_000

    img = Image.open(BytesIO(png_bytes))
    assert img.format == "PNG"
    assert img.size == (CARD_WIDTH, CARD_HEIGHT)
    assert img.size == (2400, 1350)

    # Verify image is rich and non-blank across all RGB channels
    stat = ImageStat.Stat(img.convert("RGB"))
    assert max(stat.stddev) > 12.0
    assert min(stat.stddev) > 8.0
    return img


def _sample_earnings_report(
    ticker: str = "NVDA",
    *,
    num_events: int = 12,
    include_options: bool = True,
    include_greeks: bool = True,
) -> EarningsReportResponse:
    base = date(2026, 11, 18)
    moves = [8.4, -3.2, 11.6, 5.1, -6.4, 9.2, 2.8, -1.9, 14.3, -4.7, 6.5, 3.9]
    events: list[EarningsEvent] = []
    for i in range(num_events):
        ed = base - timedelta(days=i * 91)
        m = moves[i % len(moves)]
        gap = round(m * 0.65, 1)
        intra = round(m - gap, 1)
        if gap >= 0.5:
            beh = "Gap-Up & Go" if intra >= 0 else "Gap-Up & Fade"
        elif gap <= -0.5:
            beh = "Gap-Down & Go" if intra <= 0 else "Gap-Down & Bounce"
        else:
            beh = "Flat Open"
        events.append(
            EarningsEvent(
                earnings_date=ed.isoformat(),
                session="AMC",
                reaction_date=(ed + timedelta(days=1)).isoformat(),
                eps_estimate=0.80,
                eps_actual=0.89 if i % 4 != 3 else 0.76,
                eps_surprise_pct=11.2 if i % 4 != 3 else -5.0,
                gap_pct=gap,
                intraday_pct=intra,
                day1_move_pct=m,
                abs_move_pct=abs(m),
                gap_behavior=beh,  # type: ignore[arg-type]
                drift_5d_pct=round(m * 0.25, 2),
                drift_20d_pct=round(m * 0.6, 2),
            )
        )

    summary = (
        EarningsSummary(
            avg_realized_move_pct=round(sum(e.abs_move_pct for e in events) / len(events), 2),
            median_realized_move_pct=5.8,
            eps_beat_rate_pct=75.0,
            gap_up_count=sum(1 for e in events if e.gap_pct >= 0.5),
            gap_up_fade_rate_pct=25.0,
            gap_down_count=sum(1 for e in events if e.gap_pct <= -0.5),
            gap_down_bounce_rate_pct=50.0,
            avg_drift_5d_pct=1.45,
            avg_drift_20d_pct=4.2,
        )
        if events
        else EarningsSummary()
    )

    atm_greeks = (
        AtmOptionsGreeks(
            call=OptionGreeks(price=6.40, delta=0.52, gamma=0.0185, vega_per_1pct=0.14, theta_daily=-0.92),
            put=OptionGreeks(price=6.10, delta=-0.48, gamma=0.0185, vega_per_1pct=0.14, theta_daily=-0.88),
            straddle_theta_daily=-1.80,
            straddle_vega_per_1pct=0.28,
            engine="rust",
        )
        if (include_options and include_greeks)
        else None
    )

    options_implied = (
        OptionsImpliedMove(
            spot_price=127.53,
            next_earnings_date="2027-02-24",
            selected_expiry="2027-02-26",
            dte_days=14,
            is_earnings_expiry=True,
            atm_strike=128.0,
            call_mid=6.40,
            put_mid=6.10,
            straddle_price=12.50,
            straddle_pct=9.80,
            total_expiry_implied_move_pct=8.33,
            pre_earnings_expiry="2027-02-19",
            pre_earnings_atm_iv=0.48,
            post_earnings_atm_iv=0.685,
            iv_source="black_scholes_solver",
            pure_earnings_implied_move_pct=7.85,
            valuation_vs_history="Rich",
            note="Near-term expiry implies single-event earnings move.",
            atm_greeks=atm_greeks,
        )
        if include_options
        else None
    )

    return EarningsReportResponse(
        ticker=ticker,
        company_name="NVIDIA Corporation",
        as_of="2026-12-08",
        spot_price=127.53,
        quarters_analyzed=len(events),
        cached=False,
        summary=summary,
        options_implied=options_implied,
        events=events,
    )


def _sample_macro_report(
    event_type: str = "FOMC",
    asset: str = "SPY",
    *,
    unit: str = "pct",
    num_events: int = 18,
    vix_min: float | None = None,
    vix_max: float | None = None,
) -> MacroReportResponse:
    base = date(2026, 11, 5)
    raw_moves = (
        [11.5, -8.2, 6.4, -14.8, 9.1, -3.5, 4.8, -10.2, 7.6, -5.0, 2.3, -6.8]
        if unit == "bps"
        else [1.45, -0.82, 0.64, -1.95, 2.15, -0.45, 0.92, -1.18, 0.35, -0.74, 1.12, -0.58]
    )
    events: list[MacroEventReaction] = []
    for i in range(num_events):
        ed = base - timedelta(days=i * 42)
        m = raw_moves[i % len(raw_moves)]
        events.append(
            MacroEventReaction(
                event_date=ed.isoformat(),
                reaction_date=ed.isoformat(),
                day1_move_pct=m,
                drift_5d_pct=round(m * 0.35, 2),
                vix_prior_close=16.5 + (i % 6) * 1.8,
                fred_value=4.33,
            )
        )

    if events:
        moves = [e.day1_move_pct for e in events]
        summary = MacroSummary(
            events_analyzed=len(events),
            avg_move_pct=round(sum(moves) / len(moves), 2),
            median_move_pct=round(sorted(moves)[len(moves) // 2], 2),
            avg_abs_move_pct=round(sum(abs(m) for m in moves) / len(moves), 2),
            up_rate_pct=round(sum(1 for m in moves if m > 0) / len(moves) * 100.0, 1),
            avg_drift_5d_pct=round(
                sum(e.drift_5d_pct for e in events if e.drift_5d_pct is not None) / len(events), 2
            ),
        )
    else:
        summary = MacroSummary(events_analyzed=0)

    return MacroReportResponse(
        event_type=event_type,  # type: ignore[arg-type]
        event_name="Federal Reserve Rate Decision (FOMC)",
        asset=asset,
        unit=unit,  # type: ignore[arg-type]
        as_of="2026-12-08",
        vix_min=vix_min,
        vix_max=vix_max,
        fred_series="DFF",
        latest_fred_values={"CPIAUCSL": 315.42, "DFF": 4.33, "DGS10": 4.21},
        cached=False,
        summary=summary,
        events=events,
    )


# ---------------------------------------------------------------------------
# 1. Direct Pillow Earnings Card Tests
# ---------------------------------------------------------------------------


def test_pillow_earnings_card_full_with_greeks() -> None:
    report = _sample_earnings_report("NVDA", num_events=12, include_options=True, include_greeks=True)
    png_bytes = render_earnings_card_png_pillow(report.model_dump())
    _assert_valid_retina_png(png_bytes)

    # Also accepts Pydantic model directly
    png_model = render_earnings_card_png_pillow(report)
    _assert_valid_retina_png(png_model)


def test_pillow_earnings_card_without_options_and_empty_events() -> None:
    no_opt = _sample_earnings_report("AAPL", num_events=8, include_options=False)
    _assert_valid_retina_png(render_earnings_card_png_pillow(no_opt))

    no_greeks = _sample_earnings_report("MSFT", num_events=6, include_options=True, include_greeks=False)
    _assert_valid_retina_png(render_earnings_card_png_pillow(no_greeks))

    empty = _sample_earnings_report("EMPTY", num_events=0, include_options=False)
    _assert_valid_retina_png(render_earnings_card_png_pillow(empty))


# ---------------------------------------------------------------------------
# 2. Direct Pillow Macro Card Tests (SPY % and US10Y bps)
# ---------------------------------------------------------------------------


def test_pillow_macro_card_spy_pct_and_us10y_bps() -> None:
    spy_report = _sample_macro_report("FOMC", "SPY", unit="pct", num_events=18, vix_max=22.0)
    _assert_valid_retina_png(render_macro_card_png_pillow(spy_report, theme="light"))
    _assert_valid_retina_png(render_macro_card_png_pillow(spy_report, theme="dark"))

    us10y_report = _sample_macro_report("FOMC", "US10Y", unit="bps", num_events=12)
    _assert_valid_retina_png(render_macro_card_png_pillow(us10y_report.model_dump(), theme="light"))
    _assert_valid_retina_png(render_macro_card_png_pillow(us10y_report.model_dump(), theme="dark"))

    empty_macro = _sample_macro_report("CPI", "QQQ", unit="pct", num_events=0, vix_min=35.0)
    _assert_valid_retina_png(render_macro_card_png_pillow(empty_macro, theme="light"))
    _assert_valid_retina_png(render_macro_card_png_pillow(empty_macro, theme="dark"))


# ---------------------------------------------------------------------------
# 3. Backend Selector & Auto Fallback Tests
# ---------------------------------------------------------------------------


def test_card_backend_pillow_skips_chromium(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CATALYST_CARD_BACKEND", "pillow")

    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("Chromium subprocess must not be invoked when CATALYST_CARD_BACKEND=pillow")

    monkeypatch.setattr(card_renderer, "_find_browser", boom)
    monkeypatch.setattr(macro_card_renderer, "_find_browser", boom)

    earn_png = render_card_png_bytes(_sample_earnings_report("NVDA"))
    _assert_valid_retina_png(earn_png)

    macro_png = render_macro_card_png_bytes(_sample_macro_report("FOMC", "SPY"))
    _assert_valid_retina_png(macro_png)


def test_card_backend_auto_falls_back_to_pillow_on_chromium_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CATALYST_CARD_BACKEND", "auto")
    monkeypatch.delenv("CATALYST_CARD_FALLBACK_PILLOW", raising=False)

    def missing_browser() -> Path:
        raise BrowserNotFoundError("No Chromium installed in container")

    monkeypatch.setattr(card_renderer, "_find_browser", missing_browser)
    monkeypatch.setattr(macro_card_renderer, "_find_browser", missing_browser)

    _assert_valid_retina_png(render_card_png_bytes(_sample_earnings_report("NVDA")))
    _assert_valid_retina_png(render_macro_card_png_bytes(_sample_macro_report("FOMC", "US10Y", unit="bps")))

    # When CATALYST_CARD_FALLBACK_PILLOW=0, auto mode propagates the error
    monkeypatch.setenv("CATALYST_CARD_FALLBACK_PILLOW", "0")
    with pytest.raises(BrowserNotFoundError):
        render_card_png_bytes(_sample_earnings_report("NVDA"))
    with pytest.raises(BrowserNotFoundError):
        render_macro_card_png_bytes(_sample_macro_report("FOMC", "SPY"))


# ---------------------------------------------------------------------------
# 4. End-to-End FastAPI TestClient Tests with CATALYST_CARD_BACKEND=pillow
# ---------------------------------------------------------------------------


class _StubEarningsService(EarningsService):
    def __init__(self, cache: SQLiteCache, *, fail_provider: bool = False) -> None:
        super().__init__(cache=cache, ttl_seconds=3600)
        self.fail_provider = fail_provider

    def _fetch_and_compute(self, ticker_symbol: str, quarters: int) -> EarningsReportResponse:
        if self.fail_provider:
            raise ProviderError("Upstream connection reset from /app/internal/secret")
        return _sample_earnings_report(ticker=ticker_symbol, num_events=min(quarters, 12))


class _StubMacroService(MacroService):
    def __init__(self, cache: SQLiteCache) -> None:
        super().__init__(cache=cache, ttl_seconds=3600)

    def _fetch_daily_bars(self, symbol: str, start_date: str) -> list[DailyBar]:
        bars: list[DailyBar] = []
        cur = date(2024, 1, 2)
        while len(bars) < 70:
            if cur.weekday() < 5:
                px = 17.5 if symbol == "^VIX" else (4.25 if symbol == "^TNX" else 500.0)
                bars.append(DailyBar(trading_date=cur, open=px, close=px))
            cur += timedelta(days=1)
        by_date = {b.trading_date: i for i, b in enumerate(bars)}
        if symbol != "^VIX":
            delta = 0.08 if symbol == "^TNX" else 6.5
            for d, mult in ((date(2024, 1, 31), -1.0), (date(2024, 3, 20), 1.0)):
                if d in by_date:
                    base_px = bars[by_date[d]].open
                    bars[by_date[d]] = DailyBar(trading_date=d, open=base_px, close=base_px + mult * delta)
        return bars

    def _fetch_fred_series(self, series_id: str, *, force_refresh: bool = False) -> dict[date, float]:
        return {
            "DFF": {date(2024, 3, 20): 5.33},
            "CPIAUCSL": {date(2024, 3, 1): 312.23},
            "DGS10": {date(2024, 3, 20): 4.27},
        }.get(series_id, {})


def test_fastapi_card_endpoints_end_to_end_with_pillow(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CATALYST_CARD_BACKEND", "pillow")
    _clear_png_cache()
    _clear_macro_png_cache()

    cache = SQLiteCache(tmp_path / "e2e_pillow.sqlite3")
    earn_stub = _StubEarningsService(cache=cache)
    macro_stub = _StubMacroService(cache=cache)

    test_app = FastAPI()
    test_app.include_router(cards_router, prefix="/api/v1")
    test_app.include_router(macro_cards_router, prefix="/api/v1")
    test_app.dependency_overrides[get_earnings_service] = lambda: earn_stub
    test_app.dependency_overrides[get_macro_service] = lambda: macro_stub

    client = TestClient(test_app)
    try:
        r_earn = client.get("/api/v1/earnings/NVDA/card.png")
        assert r_earn.status_code == 200
        assert r_earn.headers["content-type"] == "image/png"
        assert 'filename="NVDA_earnings_card.png"' in r_earn.headers["content-disposition"]
        _assert_valid_retina_png(r_earn.content)

        r_macro = client.get("/api/v1/macro/FOMC/card.png?asset=SPY")
        assert r_macro.status_code == 200
        assert r_macro.headers["content-type"] == "image/png"
        assert 'filename="FOMC_SPY_macro_card.png"' in r_macro.headers["content-disposition"]
        _assert_valid_retina_png(r_macro.content)

        r_macro_bps = client.get("/api/v1/macro/FOMC/card.png?asset=US10Y")
        assert r_macro_bps.status_code == 200
        assert r_macro_bps.headers["content-type"] == "image/png"
        assert 'filename="FOMC_US10Y_macro_card.png"' in r_macro_bps.headers["content-disposition"]
        _assert_valid_retina_png(r_macro_bps.content)
    finally:
        _clear_png_cache()
        _clear_macro_png_cache()


def test_earnings_card_endpoint_provider_error_and_path_sanitization(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _clear_png_cache()
    cache = SQLiteCache(tmp_path / "err_pillow.sqlite3")

    # 1. ProviderError -> HTTP 503 with clean non-leaking message
    failing_stub = _StubEarningsService(cache=cache, fail_provider=True)
    app_fail = FastAPI()
    app_fail.include_router(cards_router, prefix="/api/v1")
    app_fail.dependency_overrides[get_earnings_service] = lambda: failing_stub

    r_prov = TestClient(app_fail).get("/api/v1/earnings/NVDA/card.png")
    assert r_prov.status_code == 503
    assert "temporarily unavailable" in r_prov.json()["detail"].lower()
    assert "/app/internal" not in r_prov.json()["detail"]

    # 2. CardRenderError containing internal path -> sanitized in HTTP 503 detail
    ok_stub = _StubEarningsService(cache=cache, fail_provider=False)
    app_ok = FastAPI()
    app_ok.include_router(cards_router, prefix="/api/v1")
    app_ok.dependency_overrides[get_earnings_service] = lambda: ok_stub

    def raise_path_leak(_report: dict[str, Any]) -> bytes:
        raise CardRenderError(r"Failed to launch C:\Users\secret\msedge.exe")

    monkeypatch.setattr(cards_api, "render_card_png_bytes", raise_path_leak)
    try:
        r_err = TestClient(app_ok).get("/api/v1/earnings/NVDA/card.png")
        assert r_err.status_code == 503
        assert "secret" not in r_err.json()["detail"]
        assert "msedge" not in r_err.json()["detail"]
    finally:
        _clear_png_cache()


def test_pillow_cards_embed_cached_logos_and_monogram_fallback() -> None:
    """Verify real cached PNG logos and monogram fallbacks render cleanly into Earnings & Radar cards."""
    import time

    import app.api.v1.logos as logos_api
    from app.services.pillow_card_renderer import render_radar_card_png_pillow

    # Create a tiny valid opaque red PNG logo in memory
    logo_img = Image.new("RGBA", (64, 64), (220, 40, 40, 255))
    buf = BytesIO()
    logo_img.save(buf, format="PNG")
    fake_logo_png = buf.getvalue()

    logos_api._clear_logo_cache()
    try:
        logos_api._LOGO_CACHE["NVDA"] = (fake_logo_png, "image/png", time.time() + 3600)
        assert logos_api.get_cached_logo_png_bytes("NVDA", allow_network=False) == fake_logo_png
        assert logos_api.get_cached_logo_png_bytes("AMD", allow_network=False) is None

        # Earnings card with real cached logo (NVDA) and monogram fallback (AMD), light & dark
        nvda_png = render_earnings_card_png_pillow(_sample_earnings_report("NVDA"), theme="light")
        nvda_dark_png = render_earnings_card_png_pillow(_sample_earnings_report("NVDA"), theme="dark")
        amd_png = render_earnings_card_png_pillow(_sample_earnings_report("AMD"), theme="light")
        img_nvda = _assert_valid_retina_png(nvda_png)
        _assert_valid_retina_png(nvda_dark_png)
        _assert_valid_retina_png(amd_png)

        # Verify the masthead logo box (x=96..180, y=76..160) actually contains red logo pixels
        logo_crop = img_nvda.crop((96, 76, 180, 160)).convert("RGB")
        r_ch, g_ch, _b_ch = logo_crop.split()
        assert max(r_ch.get_flattened_data()) > 200
        assert min(g_ch.get_flattened_data()) < 100

        # Radar card with one cached logo (NVDA) and one monogram fallback (AMD), light & dark
        radar_payload = {
            "as_of": "2026-12-23",
            "window_days": 14,
            "window_fallback": False,
            "summary": {
                "studied_tickers": 2,
                "upcoming_in_window": 2,
                "rich_count": 1,
                "cheap_count": 1,
                "avg_move_ratio": 1.05,
                "exceeded_rate_pct": 50.0,
            },
            "macro_pulse": None,
            "rich_options": [
                {
                    "ticker": "NVDA",
                    "company_name": "NVIDIA Corp",
                    "next_earnings_date": "2027-01-05",
                    "days_until_earnings": 13,
                    "implied_move_pct": 9.5,
                    "avg_realized_move_pct": 6.2,
                    "premium_pct": 53.2,
                }
            ],
            "cheap_options": [
                {
                    "ticker": "AMD",
                    "company_name": "Advanced Micro Devices",
                    "next_earnings_date": "2027-01-06",
                    "days_until_earnings": 14,
                    "implied_move_pct": 4.8,
                    "avg_realized_move_pct": 7.5,
                    "premium_pct": -36.0,
                }
            ],
        }
        _assert_valid_retina_png(render_radar_card_png_pillow(radar_payload, theme="light"))
        _assert_valid_retina_png(render_radar_card_png_pillow(radar_payload, theme="dark"))
    finally:
        logos_api._clear_logo_cache()


# ---------------------------------------------------------------------------
# 5. Bilingual (EN / TR) Card Localization Tests
# ---------------------------------------------------------------------------


def test_pillow_cards_turkish_localization_differs_from_english() -> None:
    from app.services.pillow_card_renderer import render_radar_card_png_pillow

    # Earnings: light & dark, with options, without options, empty
    full_earn = _sample_earnings_report("NVDA", num_events=12, include_options=True, include_greeks=True)
    en_earn_l = render_earnings_card_png_pillow(full_earn, theme="light", lang="en")
    tr_earn_l = render_earnings_card_png_pillow(full_earn, theme="light", lang="tr")
    _assert_valid_retina_png(tr_earn_l)
    assert en_earn_l != tr_earn_l

    tr_earn_d = render_earnings_card_png_pillow(full_earn, theme="dark", lang="tr")
    _assert_valid_retina_png(tr_earn_d)
    assert tr_earn_d != render_earnings_card_png_pillow(full_earn, theme="dark", lang="en")

    _assert_valid_retina_png(
        render_earnings_card_png_pillow(_sample_earnings_report("AAPL", num_events=6, include_options=False), lang="tr")
    )
    _assert_valid_retina_png(
        render_earnings_card_png_pillow(_sample_earnings_report("EMPTY", num_events=0, include_options=False), lang="tr")
    )

    # Macro: SPY %, US10Y bps, VIX-filtered, empty
    nfp_spy = _sample_macro_report("NFP", "SPY", unit="pct", num_events=18, vix_max=22.0)
    en_macro = render_macro_card_png_pillow(nfp_spy, theme="dark", lang="en")
    tr_macro = render_macro_card_png_pillow(nfp_spy, theme="dark", lang="tr")
    _assert_valid_retina_png(tr_macro)
    assert en_macro != tr_macro

    _assert_valid_retina_png(
        render_macro_card_png_pillow(_sample_macro_report("FOMC", "US10Y", unit="bps", num_events=12), lang="tr")
    )
    _assert_valid_retina_png(
        render_macro_card_png_pillow(_sample_macro_report("CPI", "QQQ", unit="pct", num_events=0, vix_min=35.0), lang="tr")
    )

    # Radar: populated & empty, light & dark
    radar_payload = {
        "as_of": "2026-12-23",
        "window_days": 14,
        "summary": {
            "studied_tickers": 2,
            "upcoming_in_window": 2,
            "rich_count": 1,
            "cheap_count": 1,
            "avg_move_ratio": 1.05,
        },
        "macro_pulse": {
            "event_type": "NFP",
            "event_name": "US Non-Farm Payrolls",
            "days_until": 7,
            "release_time_et": "08:30 ET",
            "current_vix": 16.4,
            "vix_regime": "normal",
            "has_cached_study": True,
            "regime_avg_abs_pct": 0.96,
            "regime_up_rate_pct": 49.0,
        },
        "rich_options": [
            {
                "ticker": "NVDA",
                "company_name": "NVIDIA Corp",
                "next_earnings_date": "2027-01-05",
                "days_until_earnings": 13,
                "implied_move_pct": 9.5,
                "avg_realized_move_pct": 6.2,
                "premium_pct": 53.2,
            }
        ],
        "cheap_options": [
            {
                "ticker": "AMD",
                "company_name": "Advanced Micro Devices",
                "next_earnings_date": "2027-01-06",
                "days_until_earnings": 0,
                "implied_move_pct": 4.8,
                "avg_realized_move_pct": 7.5,
                "premium_pct": -36.0,
            }
        ],
    }
    en_radar = render_radar_card_png_pillow(radar_payload, theme="light", lang="en")
    tr_radar = render_radar_card_png_pillow(radar_payload, theme="light", lang="tr")
    _assert_valid_retina_png(tr_radar)
    assert en_radar != tr_radar
    _assert_valid_retina_png(render_radar_card_png_pillow(radar_payload, theme="dark", lang="tr"))

    empty_radar = {
        "as_of": "2026-12-23",
        "window_days": 0,
        "summary": {"studied_tickers": 0, "rich_count": 0, "cheap_count": 0},
        "macro_pulse": None,
        "rich_options": [],
        "cheap_options": [],
    }
    _assert_valid_retina_png(render_radar_card_png_pillow(empty_radar, theme="light", lang="tr"))


def test_fastapi_card_endpoints_turkish_and_cache_isolation(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from app.api.v1.radar import _clear_radar_png_cache, get_radar_service, router as radar_router
    from app.services.radar_service import RadarService

    monkeypatch.setenv("CATALYST_CARD_BACKEND", "pillow")
    _clear_png_cache()
    _clear_macro_png_cache()
    _clear_radar_png_cache()

    cache = SQLiteCache(tmp_path / "tr_cards.sqlite3")
    earn_stub = _StubEarningsService(cache=cache)
    macro_stub = _StubMacroService(cache=cache)
    radar_stub = RadarService(earnings_service=earn_stub, macro_service=macro_stub)

    test_app = FastAPI()
    test_app.include_router(cards_router, prefix="/api/v1")
    test_app.include_router(macro_cards_router, prefix="/api/v1")
    test_app.include_router(radar_router, prefix="/api/v1")
    test_app.dependency_overrides[get_earnings_service] = lambda: earn_stub
    test_app.dependency_overrides[get_macro_service] = lambda: macro_stub
    test_app.dependency_overrides[get_radar_service] = lambda: radar_stub

    client = TestClient(test_app)
    try:
        # Earnings EN vs TR cache isolation & filename
        r_e_en = client.get("/api/v1/earnings/NVDA/card.png")
        r_e_tr = client.get("/api/v1/earnings/NVDA/card.png?lang=tr&download=true")
        assert r_e_en.status_code == 200 and r_e_tr.status_code == 200
        assert 'filename="NVDA_earnings_card.png"' in r_e_en.headers["content-disposition"]
        assert 'attachment; filename="NVDA_earnings_card_tr.png"' == r_e_tr.headers["content-disposition"]
        assert r_e_en.content != r_e_tr.content
        _assert_valid_retina_png(r_e_tr.content)

        # Macro EN vs TR cache isolation & filename
        r_m_en = client.get("/api/v1/macro/FOMC/card.png?asset=SPY")
        r_m_tr = client.get("/api/v1/macro/FOMC/card.png?asset=SPY&lang=tr&download=true")
        assert r_m_en.status_code == 200 and r_m_tr.status_code == 200
        assert 'filename="FOMC_SPY_macro_card.png"' in r_m_en.headers["content-disposition"]
        assert 'attachment; filename="FOMC_SPY_macro_card_tr.png"' == r_m_tr.headers["content-disposition"]
        assert r_m_en.content != r_m_tr.content
        _assert_valid_retina_png(r_m_tr.content)

        # Radar EN vs TR cache isolation & filename
        r_r_en = client.get("/api/v1/radar/card.png?window_days=14")
        r_r_tr = client.get("/api/v1/radar/card.png?window_days=14&lang=tr&download=true")
        assert r_r_en.status_code == 200 and r_r_tr.status_code == 200
        assert 'filename="colure_radar_14d_card.png"' in r_r_en.headers["content-disposition"]
        assert 'attachment; filename="colure_radar_14d_card_tr.png"' == r_r_tr.headers["content-disposition"]
        assert r_r_en.content != r_r_tr.content
        _assert_valid_retina_png(r_r_tr.content)
    finally:
        _clear_png_cache()
        _clear_macro_png_cache()
        _clear_radar_png_cache()


def test_static_modal_card_lang_toggle_wiring() -> None:
    static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    cards_js = (static_dir / "js" / "cards.js").read_text(encoding="utf-8")
    i18n_js = (static_dir / "js" / "i18n.js").read_text(encoding="utf-8")
    assert 'id="modal-card-lang-toggle"' in index_html
    assert 'data-card-lang="tr"' in index_html
    assert "setModalCardLang" in cards_js
    assert "syncOpenCardModal" in cards_js
    assert i18n_js.count('"modal.card_lang_aria"') >= 2
