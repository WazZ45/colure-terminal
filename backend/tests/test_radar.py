"""Comprehensive tests for Catalyst Radar service, API, SEO route, and static UI."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app.api.v1.radar import get_radar_service
from app.db.cache import SQLiteCache
from app.main import app
from app.models.earnings import (
    EarningsEvent,
    EarningsReportResponse,
    EarningsSummary,
    OptionsImpliedMove,
)
from app.models.macro import MacroEventReaction, MacroReportResponse, MacroSummary
from app.services.earnings_service import EarningsService, us_market_today
from app.services.macro_service import MacroService
from app.services.radar_service import RadarService


def _mk_event(
    days_ago: int,
    *,
    day1_move: float,
    gap_pct: float = 2.0,
    intraday_pct: float = 1.0,
    gap_behavior: str = "Gap-Up & Go",
    eps_surprise: float | None = 5.0,
    drift_5d: float | None = 1.0,
    session: str = "AMC",
) -> EarningsEvent:
    rx_dt = us_market_today() - timedelta(days=days_ago)
    ed_dt = rx_dt - timedelta(days=1)
    return EarningsEvent(
        earnings_date=ed_dt.isoformat(),
        session=session,  # type: ignore[arg-type]
        reaction_date=rx_dt.isoformat(),
        eps_estimate=1.0,
        eps_actual=1.05 if (eps_surprise or 0) >= 0 else 0.95,
        eps_surprise_pct=eps_surprise,
        gap_pct=gap_pct,
        intraday_pct=intraday_pct,
        day1_move_pct=day1_move,
        abs_move_pct=abs(day1_move),
        gap_behavior=gap_behavior,  # type: ignore[arg-type]
        drift_5d_pct=drift_5d,
        drift_20d_pct=None,
    )


def _mk_report(
    ticker: str,
    *,
    next_in_days: int | None,
    implied_move: float | None,
    avg_realized: float,
    valuation: str = "Rich",
    events: list[EarningsEvent] | None = None,
    gap_up_count: int = 0,
    gap_up_fade_rate_pct: float | None = None,
    eps_beat_rate_pct: float | None = 80.0,
    pure: bool = True,
) -> EarningsReportResponse:
    today = us_market_today()
    next_date = (today + timedelta(days=next_in_days)).isoformat() if next_in_days is not None else None
    oi = None
    if implied_move is not None:
        oi = OptionsImpliedMove(
            spot_price=150.0,
            next_earnings_date=next_date,
            selected_expiry=(today + timedelta(days=max((next_in_days or 7) + 2, 7))).isoformat(),
            dte_days=max((next_in_days or 7) + 2, 7),
            is_earnings_expiry=next_in_days is not None,
            atm_strike=150.0,
            call_mid=5.0,
            put_mid=5.0,
            straddle_price=10.0,
            straddle_pct=6.67,
            total_expiry_implied_move_pct=implied_move,
            post_earnings_atm_iv=0.58,
            iv_source="black_scholes_solver",
            pure_earnings_implied_move_pct=implied_move if pure else None,
            valuation_vs_history=valuation,  # type: ignore[arg-type]
        )
    ev_list = events if events is not None else [
        _mk_event(10, day1_move=4.0),
        _mk_event(100, day1_move=-3.0),
        _mk_event(190, day1_move=5.0),
        _mk_event(280, day1_move=-4.0),
    ]
    return EarningsReportResponse(
        ticker=ticker,
        company_name=f"{ticker} Corp",
        as_of=today.isoformat(),
        spot_price=150.0,
        quarters_analyzed=len(ev_list),
        summary=EarningsSummary(
            avg_realized_move_pct=avg_realized,
            median_realized_move_pct=avg_realized,
            eps_beat_rate_pct=eps_beat_rate_pct,
            gap_up_count=gap_up_count,
            gap_up_fade_rate_pct=gap_up_fade_rate_pct,
        ),
        options_implied=oi,
        events=ev_list,
    )


def _read_static_css(static_dir: Path) -> str:
    parts = [(static_dir / "styles.css").read_text(encoding="utf-8")]
    for p in sorted((static_dir / "css").glob("*.css")):
        parts.append(p.read_text(encoding="utf-8"))
    return "\n".join(parts)


def _read_static_js(static_dir: Path) -> str:
    parts = [(static_dir / "app.js").read_text(encoding="utf-8")]
    for p in sorted((static_dir / "js").glob("*.js")):
        parts.append(p.read_text(encoding="utf-8"))
    return "\n".join(parts)


def test_implied_snapshot_persistence_and_scorecard_sources(tmp_path: Path) -> None:
    """EarningsService persists pre-earnings implied snapshots and Radar prefers them over prior avg."""
    cache = SQLiteCache(tmp_path / "radar_snap.sqlite3")
    report = _mk_report("NVDA", next_in_days=10, implied_move=7.5, avg_realized=5.0, valuation="Rich")

    class _StubEarnings(EarningsService):
        def _fetch_and_compute(self, ticker_symbol: str, quarters: int) -> EarningsReportResponse:
            return report

    esvc = _StubEarnings(cache=cache, ttl_seconds=3600, stale_while_revalidate=False)
    esvc.get_earnings_report("NVDA", quarters=12)

    next_dt = report.options_implied.next_earnings_date  # type: ignore[union-attr]
    snap = cache.get(f"implied_snap:NVDA:{next_dt}")
    assert snap is not None
    assert snap["implied_move_pct"] == 7.5
    assert snap["is_pure_implied"] is True

    # Seed two tickers for scorecard: AAPL has pre-earnings options snapshot, MSFT uses prior historical avg
    aapl = _mk_report(
        "AAPL",
        next_in_days=50,
        implied_move=4.0,
        avg_realized=4.0,
        valuation="Fair",
        events=[
            _mk_event(5, day1_move=6.0),   # 6.0 / 4.0 = 1.50 -> exceeded
            _mk_event(95, day1_move=2.0),
            _mk_event(185, day1_move=-2.0),
            _mk_event(275, day1_move=3.0),
        ],
    )
    msft = _mk_report(
        "MSFT",
        next_in_days=55,
        implied_move=5.0,
        avg_realized=5.0,
        valuation="Fair",
        events=[
            _mk_event(8, day1_move=2.0),   # prior avg = (4+4+4)/3 = 4.0 -> 2.0/4.0 = 0.50 -> contained
            _mk_event(98, day1_move=4.0),
            _mk_event(188, day1_move=-4.0),
            _mk_event(278, day1_move=4.0),
        ],
    )
    cache.set("earnings:AAPL:q12", aapl.model_dump(), ttl_seconds=3600)
    cache.set(
        f"implied_snap:AAPL:{aapl.events[0].earnings_date}",
        {"ticker": "AAPL", "earnings_date": aapl.events[0].earnings_date, "implied_move_pct": 4.0},
        ttl_seconds=3600,
    )
    cache.set("earnings:MSFT:q12", msft.model_dump(), ttl_seconds=3600)

    msvc = MacroService(cache=SQLiteCache(tmp_path / "macro.sqlite3"))
    radar = RadarService(earnings_service=esvc, macro_service=msvc).get_radar(window_days=14, quarters=12)

    by_ticker = {it.ticker: it for it in radar.recent_scorecard}
    assert by_ticker["AAPL"].expected_source == "pre_earnings_options"
    assert by_ticker["AAPL"].expected_move_pct == 4.0
    assert by_ticker["AAPL"].move_ratio == 1.5
    assert by_ticker["AAPL"].verdict == "exceeded"

    assert by_ticker["MSFT"].expected_source == "historical_avg"
    assert by_ticker["MSFT"].expected_move_pct == 4.0
    assert by_ticker["MSFT"].move_ratio == 0.5
    assert by_ticker["MSFT"].verdict == "contained"


def test_radar_rich_cheap_ranking_window_fallback_and_streaks(tmp_path: Path) -> None:
    """Verify Rich/Cheap ranking, narrow-window fallback, and unique highest-conviction streaks."""
    cache = SQLiteCache(tmp_path / "radar_edge.sqlite3")
    rich_hi = _mk_report("META", next_in_days=5, implied_move=10.0, avg_realized=5.0, valuation="Rich")   # +100%
    rich_lo = _mk_report("NFLX", next_in_days=10, implied_move=7.0, avg_realized=5.0, valuation="Rich")   # +40%
    cheap_hi = _mk_report(
        "AMD",
        next_in_days=7,
        implied_move=4.0,
        avg_realized=8.0,
        valuation="Cheap",
        gap_up_count=4,
        gap_up_fade_rate_pct=75.0,
        events=[
            _mk_event(12, day1_move=-2.0, eps_surprise=-1.0, gap_behavior="Gap-Up & Fade"),
            _mk_event(102, day1_move=3.0, eps_surprise=2.0, gap_behavior="Gap-Up & Fade"),
            _mk_event(192, day1_move=-1.5, eps_surprise=-2.0, gap_behavior="Gap-Up & Fade"),
            _mk_event(282, day1_move=1.5, eps_surprise=1.0, gap_behavior="Gap-Up & Go"),
        ],
    )
    far_rich = _mk_report("ORCL", next_in_days=45, implied_move=9.0, avg_realized=5.0, valuation="Rich")
    outlier_hi_iv = _mk_report("NOK", next_in_days=5, implied_move=80.0, avg_realized=7.0, valuation="Rich")
    outlier_penny = _mk_report("PENNY", next_in_days=5, implied_move=9.0, avg_realized=5.0, valuation="Rich")
    outlier_penny.spot_price = 3.5
    beat_streak = _mk_report(
        "AVGO",
        next_in_days=20,
        implied_move=5.0,
        avg_realized=5.0,
        valuation="Fair",
        events=[
            _mk_event(14, day1_move=5.0, eps_surprise=8.0, gap_behavior="Gap-Up & Go"),
            _mk_event(104, day1_move=3.0, eps_surprise=6.0, gap_behavior="Gap-Up & Go"),
            _mk_event(194, day1_move=4.0, eps_surprise=4.0, gap_behavior="Gap-Up & Go"),
            _mk_event(284, day1_move=2.0, eps_surprise=3.0, gap_behavior="Gap-Up & Go"),
        ],
    )
    red_run = _mk_report(
        "TSLA",
        next_in_days=25,
        implied_move=6.0,
        avg_realized=6.0,
        valuation="Fair",
        events=[
            _mk_event(15, day1_move=-5.0, eps_surprise=-3.0, gap_behavior="Flat Open"),
            _mk_event(105, day1_move=-4.0, eps_surprise=-2.0, gap_behavior="Gap-Down & Bounce"),
            _mk_event(195, day1_move=-6.0, eps_surprise=-5.0, gap_behavior="Flat Open"),
            _mk_event(285, day1_move=2.0, eps_surprise=1.0, gap_behavior="Gap-Up & Go"),
        ],
    )
    drift_co = _mk_report(
        "AMZN",
        next_in_days=12,
        implied_move=5.0,
        avg_realized=5.0,
        valuation="Fair",
        events=[
            _mk_event(20, day1_move=1.0, eps_surprise=1.0, drift_5d=4.2, gap_behavior="Flat Open"),
            _mk_event(110, day1_move=-1.0, eps_surprise=-1.0, drift_5d=3.8, gap_behavior="Flat Open"),
            _mk_event(200, day1_move=1.5, eps_surprise=2.0, drift_5d=4.5, gap_behavior="Flat Open"),
            _mk_event(290, day1_move=-0.5, eps_surprise=-0.5, drift_5d=3.0, gap_behavior="Flat Open"),
        ],
    )

    for rep in (rich_hi, rich_lo, cheap_hi, far_rich, outlier_hi_iv, outlier_penny, beat_streak, red_run, drift_co):
        cache.set(f"earnings:{rep.ticker}:q12", rep.model_dump(), ttl_seconds=3600)

    esvc = EarningsService(cache=cache, stale_while_revalidate=False)
    msvc = MacroService(cache=SQLiteCache(tmp_path / "macro_edge.sqlite3"))
    svc = RadarService(earnings_service=esvc, macro_service=msvc)

    res = svc.get_radar(window_days=14, quarters=12)
    assert res.window_fallback is False
    assert [it.ticker for it in res.rich_options] == ["META", "NFLX"]
    assert res.rich_options[0].premium_pct == 100.0
    assert [it.ticker for it in res.cheap_options] == ["AMD"]
    assert res.cheap_options[0].premium_pct == -50.0

    # At most one streak per ticker
    streak_tickers = [st.ticker for st in res.streaks]
    assert len(streak_tickers) == len(set(streak_tickers))
    streak_map = {st.ticker: st.streak_type for st in res.streaks}
    assert streak_map["AMD"] == "gap_fade"
    assert streak_map["TSLA"] == "red_run"
    assert streak_map["AMZN"] == "drift_5d"
    assert streak_map["AVGO"] in ("gap_go", "eps_beat", "green_run")

    # Narrow window with no matches stays strictly empty (no silent jump to all dates)
    cache_fb = SQLiteCache(tmp_path / "radar_fb.sqlite3")
    cache_fb.set("earnings:ORCL:q12", far_rich.model_dump(), ttl_seconds=3600)
    fb_svc = RadarService(
        earnings_service=EarningsService(cache=cache_fb, stale_while_revalidate=False),
        macro_service=msvc,
    )
    res_7 = fb_svc.get_radar(window_days=7, quarters=12)
    assert res_7.window_fallback is False
    assert res_7.rich_options == []
    assert res_7.cheap_options == []
    assert res_7.summary.upcoming_in_window == 0

    res_60 = fb_svc.get_radar(window_days=60, quarters=12)
    assert res_60.window_fallback is False
    assert [it.ticker for it in res_60.rich_options] == ["ORCL"]
    assert res_60.summary.upcoming_in_window == 1


def test_radar_macro_pulse_vix_regime_and_scorecard_fallback(tmp_path: Path) -> None:
    """Verify macro pulse computes SPY VIX regime stats from cached report and scorecard extends when sparse."""
    ecache = SQLiteCache(tmp_path / "e_macro.sqlite3")
    mcache = SQLiteCache(tmp_path / "m_macro.sqlite3")

    old_rep = _mk_report(
        "IBM",
        next_in_days=None,
        implied_move=None,
        avg_realized=4.0,
        events=[_mk_event(120, day1_move=4.0), _mk_event(210, day1_move=-4.0)],
    )
    ecache.set("earnings:IBM:q12", old_rep.model_dump(), ttl_seconds=3600)

    esvc = EarningsService(cache=ecache, stale_while_revalidate=False)
    msvc = MacroService(cache=mcache)
    upcoming = msvc.get_upcoming_macro(days=90, as_of=us_market_today()).items
    assert upcoming
    next_ev_type = upcoming[0].event_type

    # Seed cached SPY macro study with latest VIX = 17.5 ("normal": 15-20)
    m_report = MacroReportResponse(
        event_type=next_ev_type,
        event_name=upcoming[0].event_name,
        asset="SPY",
        unit="pct",
        as_of=us_market_today().isoformat(),
        summary=MacroSummary(
            events_analyzed=3,
            avg_abs_move_pct=1.0,
            up_rate_pct=66.7,
        ),
        events=[
            MacroEventReaction(
                event_date="2026-11-01",
                reaction_date="2026-11-01",
                vix_prior_close=17.5,
                day1_move_pct=0.8,
                drift_5d_pct=1.2,
            ),
            MacroEventReaction(
                event_date="2026-10-01",
                reaction_date="2026-10-01",
                vix_prior_close=18.2,
                day1_move_pct=0.4,
                drift_5d_pct=0.6,
            ),
            MacroEventReaction(
                event_date="2026-09-01",
                reaction_date="2026-09-01",
                vix_prior_close=27.0,
                day1_move_pct=-1.8,
                drift_5d_pct=-1.0,
            ),
        ],
    )
    mcache.set(f"macro:report:{next_ev_type}:SPY:vmin=none:vmax=none", m_report.model_dump(), ttl_seconds=3600)

    radar = RadarService(earnings_service=esvc, macro_service=msvc).get_radar(
        window_days=14, quarters=12, scorecard_days=45
    )
    assert radar.scorecard_fallback is True
    assert len(radar.recent_scorecard) == 1
    assert radar.macro_pulse is not None
    assert radar.macro_pulse.event_type == next_ev_type
    assert radar.macro_pulse.has_cached_study is True
    assert radar.macro_pulse.current_vix == 17.5
    assert radar.macro_pulse.vix_regime == "normal"
    assert radar.macro_pulse.regime_sample_size == 2
    assert radar.macro_pulse.regime_avg_day1_pct == 0.6
    assert radar.macro_pulse.regime_up_rate_pct == 100.0
    assert radar.macro_pulse.regime_avg_drift_5d_pct == 0.9


def test_radar_api_seo_route_sitemap_and_empty_cache(tmp_path: Path) -> None:
    """Verify GET /api/v1/radar, /radar HTML SEO route, /sitemap.xml, and 422 validation."""
    esvc = EarningsService(cache=SQLiteCache(tmp_path / "empty_e.sqlite3"), stale_while_revalidate=False)
    msvc = MacroService(cache=SQLiteCache(tmp_path / "empty_m.sqlite3"))
    rsvc = RadarService(earnings_service=esvc, macro_service=msvc)

    app.dependency_overrides[get_radar_service] = lambda: rsvc
    try:
        client = TestClient(app)

        r_ok = client.get("/api/v1/radar")
        assert r_ok.status_code == 200
        assert r_ok.headers.get("cache-control") == "no-store"
        body: dict[str, Any] = r_ok.json()
        assert body["summary"]["studied_tickers"] == 0
        assert body["rich_options"] == []
        assert body["cheap_options"] == []
        assert body["recent_scorecard"] == []
        assert body["warming_up"] is False

        r_bad = client.get("/api/v1/radar?window_days=999")
        assert r_bad.status_code == 422

        r_page = client.get("/radar")
        assert r_page.status_code == 200
        assert "Catalyst Radar" in r_page.text
        assert 'id="workspace-radar"' in r_page.text
        assert "/radar" in r_page.text

        r_map = client.get("/sitemap.xml")
        assert r_map.status_code == 200
        assert "/radar</loc>" in r_map.text
    finally:
        app.dependency_overrides.pop(get_radar_service, None)


def test_static_radar_frontend_wiring_and_i18n() -> None:
    """Verify Radar tab/workspace DOM, JS exports, CSS rules (no radial-gradient), and EN/TR i18n keys."""
    static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    styles_css = _read_static_css(static_dir)
    radar_js = (static_dir / "js" / "radar.js").read_text(encoding="utf-8")
    i18n_js = (static_dir / "js" / "i18n.js").read_text(encoding="utf-8")
    all_js = _read_static_js(static_dir)

    for elem_id in (
        "tab-radar",
        "workspace-radar",
        "radar-window-group",
        "radar-kpi-grid",
        "radar-macro-card",
        "radar-rich-list",
        "radar-cheap-list",
        "radar-streaks-grid",
        "radar-scorecard-table",
        "radar-scorecard-tbody",
        "radar-scorecard-filters",
    ):
        assert f'id="{elem_id}"' in index_html

    for fn in (
        "export async function loadRadar(",
        "export function renderRadar(",
        "export function setRadarWindow(",
        "export function setRadarScorecardFilter(",
    ):
        assert fn in radar_js

    assert 'activeTab: "radar"' in all_js
    assert '"/radar"' in all_js
    assert "workspace-radar active" in index_html
    assert ".workspace-radar.active" in styles_css
    assert ".radar-btn" in styles_css
    assert ".radar-content" in styles_css
    assert ".radar-macro-card" in styles_css
    assert ".radar-anomalies-grid" in styles_css
    assert "radial-gradient" not in styles_css

    assert 'id="radar-scorecard-filters" class="seg-group"' in index_html
    assert 'filter-pill' not in index_html.split('id="radar-scorecard-filters"')[1].split('</div>')[0]

    for key in (
        '"tab.radar":',
        '"page.title_radar":',
        '"radar.title":',
        '"radar.refresh":',
        '"radar.toast_refreshed":',
        '"radar.rich_title":',
        '"radar.cheap_title":',
        '"radar.streaks_title":',
        '"radar.sc_title":',
        '"radar.meta_warming":',
        '"radar.meta_warming_empty":',
    ):
        assert i18n_js.count(key) >= 2, f"Expected EN & TR entries for {key}"

    assert "scheduleRadarAutoRefresh" in radar_js


def test_radar_and_screener_cache_control_during_and_after_warmup(tmp_path: Path) -> None:
    """Verify Cloudflare-safe Cache-Control headers & warming_up flag across cold/warming/ready states."""
    from app.api.v1.earnings import get_earnings_service
    from app.services.warmup import mark_warmup_finished, mark_warmup_started, reset_warmup_state

    ecache = SQLiteCache(tmp_path / "e_cc.sqlite3")
    mcache = SQLiteCache(tmp_path / "m_cc.sqlite3")
    esvc = EarningsService(cache=ecache, stale_while_revalidate=False)
    msvc = MacroService(cache=mcache)
    rsvc = RadarService(earnings_service=esvc, macro_service=msvc)

    rep = _mk_report("NVDA", next_in_days=5, implied_move=9.0, avg_realized=6.0, valuation="Rich")
    ecache.set("earnings:NVDA:q12", rep.model_dump(), ttl_seconds=3600)

    # Pre-seed SPY macro report for every supported event so macro_pulse.has_cached_study is True
    for ev_type in ("FOMC", "CPI", "NFP", "PCE"):
        mrep = MacroReportResponse(
            event_type=ev_type,  # type: ignore[arg-type]
            event_name=ev_type,
            asset="SPY",
            as_of=us_market_today().isoformat(),
            summary=MacroSummary(events_analyzed=1, avg_abs_move_pct=1.0, up_rate_pct=100.0),
            events=[
                MacroEventReaction(
                    event_date=(us_market_today() - timedelta(days=30)).isoformat(),
                    reaction_date=(us_market_today() - timedelta(days=30)).isoformat(),
                    vix_prior_close=17.5,
                    day1_move_pct=1.0,
                    abs_move_pct=1.0,
                    drift_5d_pct=0.5,
                )
            ],
        )
        mcache.set(f"macro:report:{ev_type}:SPY:vmin=none:vmax=none", mrep.model_dump(), ttl_seconds=3600)

    app.dependency_overrides[get_radar_service] = lambda: rsvc
    app.dependency_overrides[get_earnings_service] = lambda: esvc
    try:
        client = TestClient(app)

        mark_warmup_started("warming_radar")
        r_warm = client.get("/api/v1/radar")
        assert r_warm.status_code == 200
        assert r_warm.headers.get("cache-control") == "no-store"
        assert r_warm.json()["warming_up"] is True

        s_warm = client.get("/api/v1/earnings/screener?universe=catalyst&quarters=12")
        assert s_warm.status_code == 200
        assert s_warm.headers.get("cache-control") == "no-store"
        assert s_warm.json()["warming_up"] is True

        mark_warmup_finished()
        r_ready = client.get("/api/v1/radar")
        assert r_ready.status_code == 200
        assert r_ready.headers.get("cache-control") == "public, max-age=60, s-maxage=300, stale-while-revalidate=600"
        assert r_ready.json()["warming_up"] is False

        s_ready = client.get("/api/v1/earnings/screener?universe=catalyst&quarters=12")
        assert s_ready.status_code == 200
        assert s_ready.headers.get("cache-control") == "public, max-age=60, s-maxage=300, stale-while-revalidate=600"
        assert s_ready.json()["warming_up"] is False
    finally:
        reset_warmup_state()
        app.dependency_overrides.pop(get_radar_service, None)
        app.dependency_overrides.pop(get_earnings_service, None)


def test_macro_prewarm_radar_warms_missing_and_skips_cached(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify MacroService.prewarm_radar_macro warms missing SPY studies and skips cached ones."""
    mcache = SQLiteCache(tmp_path / "m_prewarm.sqlite3")
    msvc = MacroService(cache=mcache)

    calls: list[str] = []

    def _fake_get_macro_report(event_type: str, asset: str = "SPY", force_refresh: bool = False) -> MacroReportResponse:
        calls.append(f"{event_type}:{asset}")
        rep = MacroReportResponse(
            event_type=event_type,  # type: ignore[arg-type]
            event_name=event_type,
            asset=asset,
            as_of=us_market_today().isoformat(),
            summary=MacroSummary(events_analyzed=0),
            events=[],
        )
        mcache.set(f"macro:report:{event_type}:{asset}:vmin=none:vmax=none", rep.model_dump(), ttl_seconds=3600)
        return rep

    # Seed FOMC as already cached
    seed = MacroReportResponse(
        event_type="FOMC",
        event_name="FOMC",
        asset="SPY",
        as_of=us_market_today().isoformat(),
        summary=MacroSummary(events_analyzed=0),
        events=[],
    )
    mcache.set("macro:report:FOMC:SPY:vmin=none:vmax=none", seed.model_dump(), ttl_seconds=3600)

    monkeypatch.setattr(msvc, "get_macro_report", _fake_get_macro_report)

    summary = msvc.prewarm_radar_macro(force_refresh=False)
    assert summary["skipped"] == 1
    assert summary["warmed"] == 3
    assert summary["failed"] == 0
    assert "FOMC:SPY" not in calls
    assert set(calls) == {"CPI:SPY", "NFP:SPY", "PCE:SPY"}


def test_radar_card_png_renderer_endpoint_and_og_image(tmp_path: Path) -> None:
    """Verify 2400x1350 Catalyst Radar PNG card rendering, API caching/headers, OG image, and UI wiring."""
    from io import BytesIO

    from PIL import Image

    from app.api.v1.radar import _clear_radar_png_cache
    from app.services.pillow_card_renderer import CARD_HEIGHT, CARD_WIDTH, render_radar_card_png_pillow
    from app.services.warmup import reset_warmup_state

    ecache = SQLiteCache(tmp_path / "e_card.sqlite3")
    mcache = SQLiteCache(tmp_path / "m_card.sqlite3")
    esvc = EarningsService(cache=ecache, stale_while_revalidate=False)
    msvc = MacroService(cache=mcache)
    rsvc = RadarService(earnings_service=esvc, macro_service=msvc)

    _clear_radar_png_cache()
    reset_warmup_state()
    app.dependency_overrides[get_radar_service] = lambda: rsvc
    try:
        client = TestClient(app)

        # 1. Empty radar still renders valid 2400x1350 PNG with no-store
        empty_png_resp = client.get("/api/v1/radar/card.png")
        assert empty_png_resp.status_code == 200
        assert empty_png_resp.headers["content-type"] == "image/png"
        assert empty_png_resp.headers.get("cache-control") == "no-store"
        assert empty_png_resp.content.startswith(b"\x89PNG\r\n\x1a\n")
        img_empty = Image.open(BytesIO(empty_png_resp.content))
        assert img_empty.size == (CARD_WIDTH, CARD_HEIGHT)

        # 2. Populate Rich, Cheap, and Macro Pulse -> renders populated card & caches publicly
        ecache.set(
            "earnings:NVDA:q12",
            _mk_report("NVDA", next_in_days=4, implied_move=11.0, avg_realized=6.5, valuation="Rich").model_dump(),
            ttl_seconds=3600,
        )
        ecache.set(
            "earnings:AMD:q12",
            _mk_report("AMD", next_in_days=6, implied_move=4.5, avg_realized=8.0, valuation="Cheap").model_dump(),
            ttl_seconds=3600,
        )
        for ev_type in ("FOMC", "CPI", "NFP", "PCE"):
            mrep = MacroReportResponse(
                event_type=ev_type,  # type: ignore[arg-type]
                event_name=ev_type,
                asset="SPY",
                as_of=us_market_today().isoformat(),
                summary=MacroSummary(events_analyzed=1, avg_abs_move_pct=1.1, up_rate_pct=100.0),
                events=[
                    MacroEventReaction(
                        event_date=(us_market_today() - timedelta(days=20)).isoformat(),
                        reaction_date=(us_market_today() - timedelta(days=20)).isoformat(),
                        vix_prior_close=18.2,
                        day1_move_pct=1.1,
                        abs_move_pct=1.1,
                        drift_5d_pct=0.6,
                    )
                ],
            )
            mcache.set(f"macro:report:{ev_type}:SPY:vmin=none:vmax=none", mrep.model_dump(), ttl_seconds=3600)

        pop_resp = client.get("/api/v1/radar/card.png?window_days=14&download=true")
        assert pop_resp.status_code == 200
        assert pop_resp.headers["content-type"] == "image/png"
        assert 'attachment; filename="colure_radar_14d_card.png"' == pop_resp.headers.get("content-disposition")
        assert pop_resp.headers.get("cache-control") == "public, max-age=300, s-maxage=300"
        img_pop = Image.open(BytesIO(pop_resp.content))
        assert img_pop.size == (CARD_WIDTH, CARD_HEIGHT)

        # Direct renderer check
        direct_bytes = render_radar_card_png_pillow(rsvc.get_radar(window_days=0).model_dump())
        assert direct_bytes.startswith(b"\x89PNG\r\n\x1a\n")

        # 3. /radar SEO OG image points at /api/v1/radar/card.png
        r_page = client.get("/radar")
        assert r_page.status_code == 200
        assert "/api/v1/radar/card.png" in r_page.text
    finally:
        _clear_radar_png_cache()
        reset_warmup_state()
        app.dependency_overrides.pop(get_radar_service, None)

    # 4. Static UI wiring & EN/TR i18n parity
    static_dir = Path(__file__).resolve().parents[1] / "app" / "static"
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    cards_js = (static_dir / "js" / "cards.js").read_text(encoding="utf-8")
    i18n_js = (static_dir / "js" / "i18n.js").read_text(encoding="utf-8")
    assert 'id="radar-share-btn"' in index_html
    assert 'id="radar-download-card-btn"' in index_html
    assert "export function buildRadarCardUrl(" in cards_js
    for key in (
        '"topbar.radar_png_title":',
        '"modal.radar_title":',
        '"share.open_radar_title":',
        '"share.x_radar_text":',
    ):
        assert i18n_js.count(key) >= 2, f"Expected EN & TR entries for {key}"
