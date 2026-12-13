"""Deterministic tests for macroeconomic catalyst analytics, calendar, and FastAPI router (zero live network)."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.macro import get_macro_service, router as macro_router
from app.db.cache import SQLiteCache
from app.services.analytics import DailyBar
from app.services.macro_analytics import (
    compute_macro_reactions,
    compute_macro_summary,
    filter_upcoming_macro_events,
)
from app.services.macro_service import (
    DEFAULT_CALENDAR_PATH,
    MacroAssetNotFoundError,
    MacroDataUnavailableError,
    MacroService,
    load_macro_calendar,
    parse_fred_csv,
)


def _generate_trading_bars(
    start: date,
    count: int,
    base_price: float = 100.0,
    holidays: set[date] | None = None,
) -> list[DailyBar]:
    """Generate consecutive weekday trading bars skipping optional market holidays."""
    skipped = holidays or set()
    bars: list[DailyBar] = []
    cur = start
    while len(bars) < count:
        if cur.weekday() < 5 and cur not in skipped:
            bars.append(DailyBar(trading_date=cur, open=base_price, close=base_price))
        cur += timedelta(days=1)
    return bars


# ---------------------------------------------------------------------------
# 1. Curated Macro Calendar Tests
# ---------------------------------------------------------------------------


def test_macro_calendar_loads_and_has_valid_verified_dates() -> None:
    cal = load_macro_calendar(DEFAULT_CALENDAR_PATH)
    assert "metadata" in cal
    assert "sources" in cal["metadata"]
    assert set(cal["events"].keys()) == {"FOMC", "CPI", "NFP", "PCE"}

    for ev_type in ("FOMC", "CPI", "NFP", "PCE"):
        raw_dates = cal["events"][ev_type]["dates"]
        parsed = [date.fromisoformat(d) for d in raw_dates]
        assert parsed == sorted(set(parsed)), f"{ev_type} dates must be strictly sorted & unique"
        assert all(d.weekday() < 5 for d in parsed), f"{ev_type} dates must fall on weekdays"

    # Official Federal Reserve FOMC schedule has exactly 8 scheduled meetings per year (2022-2026)
    fomc_dates = [date.fromisoformat(d) for d in cal["events"]["FOMC"]["dates"]]
    for year in range(2022, 2027):
        yr_count = sum(1 for d in fomc_dates if d.year == year)
        assert yr_count == 8, f"Expected 8 FOMC meetings in {year}, got {yr_count}"

    # Spot-check verified official historical & scheduled dates
    assert "2022-03-16" in cal["events"]["FOMC"]["dates"]  # 2022 liftoff
    assert "2024-09-18" in cal["events"]["FOMC"]["dates"]  # Sept 2024 50bp cut
    assert "2026-12-09" in cal["events"]["FOMC"]["dates"]
    assert "2023-04-07" in cal["events"]["NFP"]["dates"]  # Good Friday NFP release
    assert "2025-12-18" in cal["events"]["CPI"]["dates"]  # Rescheduled Nov 2025 CPI


# ---------------------------------------------------------------------------
# 2. Pure Analytics & Holiday Reaction Mapping Tests
# ---------------------------------------------------------------------------


def test_macro_reaction_metrics_holiday_mapping_and_summary() -> None:
    # Simulate Good Friday market holiday (2023-04-07): NFP released on 2023-04-07 reacts on Monday 2023-04-10
    good_friday = date(2023, 4, 7)
    bars = _generate_trading_bars(date(2023, 3, 27), count=30, base_price=100.0, holidays={good_friday})
    date_idx = {b.trading_date: i for i, b in enumerate(bars)}

    # Event 1: Good Friday NFP (2023-04-07) -> reacts on Monday 2023-04-10 (prior close is Thursday 2023-04-06 = 100)
    mon_idx = date_idx[date(2023, 4, 10)]
    bars[mon_idx] = DailyBar(trading_date=date(2023, 4, 10), open=101.0, close=104.0)  # +4.0% day1
    bars[mon_idx + 5] = DailyBar(trading_date=bars[mon_idx + 5].trading_date, open=105.0, close=109.2)  # +5.0% 5d drift

    # Event 2: Normal trading-day CPI (2023-04-12) -> reacts on 2023-04-12 (prior close 2023-04-11 = 100)
    cpi_idx = date_idx[date(2023, 4, 12)]
    bars[cpi_idx] = DailyBar(trading_date=date(2023, 4, 12), open=99.0, close=98.0)  # -2.0% day1
    bars[cpi_idx + 5] = DailyBar(trading_date=bars[cpi_idx + 5].trading_date, open=97.0, close=96.04)  # -2.0% 5d drift

    # Event 3: Future event after last bar -> must be ignored
    future_event = bars[-1].trading_date + timedelta(days=10)

    reactions = compute_macro_reactions(
        bars=bars,
        event_dates=[good_friday, date(2023, 4, 12), future_event],
    )
    assert len(reactions) == 2

    # Results are sorted most recent event_date first
    ev_cpi, ev_nfp = reactions[0], reactions[1]
    assert ev_cpi.event_date == "2023-04-12"
    assert ev_cpi.reaction_date == "2023-04-12"
    assert ev_cpi.day1_move_pct == -2.0
    assert ev_cpi.drift_5d_pct == -2.0

    assert ev_nfp.event_date == "2023-04-07"
    assert ev_nfp.reaction_date == "2023-04-10"
    assert ev_nfp.day1_move_pct == 4.0
    assert ev_nfp.drift_5d_pct == 5.0

    summary = compute_macro_summary(reactions)
    assert summary.events_analyzed == 2
    assert summary.avg_move_pct == 1.0  # (4.0 + -2.0) / 2
    assert summary.median_move_pct == 1.0
    assert summary.avg_abs_move_pct == 3.0  # (4.0 + 2.0) / 2
    assert summary.up_rate_pct == 50.0
    assert summary.avg_drift_5d_pct == 1.5  # (5.0 + -2.0) / 2


def test_compute_macro_summary_empty() -> None:
    summary = compute_macro_summary([])
    assert summary.events_analyzed == 0
    assert summary.avg_move_pct is None
    assert summary.median_move_pct is None
    assert summary.avg_abs_move_pct is None
    assert summary.up_rate_pct is None
    assert summary.avg_drift_5d_pct is None


# ---------------------------------------------------------------------------
# 3. Prior-Close VIX Regime Filtering (Strict No Look-Ahead Bias)
# ---------------------------------------------------------------------------


def test_vix_prior_close_no_look_ahead_bias_and_filtering() -> None:
    bars = _generate_trading_bars(date(2024, 1, 2), count=25, base_price=100.0)
    vix_bars = _generate_trading_bars(date(2024, 1, 2), count=25, base_price=15.0)

    # Event A at index 5: prior close (idx 4) VIX = 14.2 (low vol), event-day (idx 5) VIX spikes to 29.5!
    ev_a = bars[5].trading_date
    bars[5] = DailyBar(trading_date=ev_a, open=100.0, close=97.0)  # -3.0%
    vix_bars[4] = DailyBar(trading_date=vix_bars[4].trading_date, open=14.0, close=14.2)
    vix_bars[5] = DailyBar(trading_date=ev_a, open=15.0, close=29.5)  # T0 spike MUST NOT leak!

    # Event B at index 12: prior close (idx 11) VIX = 24.8 (high vol), event-day (idx 12) VIX crushes to 16.0!
    ev_b = bars[12].trading_date
    bars[12] = DailyBar(trading_date=ev_b, open=100.0, close=102.5)  # +2.5%
    vix_bars[11] = DailyBar(trading_date=vix_bars[11].trading_date, open=24.0, close=24.8)
    vix_bars[12] = DailyBar(trading_date=ev_b, open=22.0, close=16.0)  # T0 crush MUST NOT leak!

    # Unfiltered: verify prior closes match T-1 strictly
    all_reactions = compute_macro_reactions(bars, [ev_a, ev_b], vix_bars=vix_bars)
    assert len(all_reactions) == 2
    by_date = {r.event_date: r for r in all_reactions}
    assert by_date[ev_a.isoformat()].vix_prior_close == 14.2
    assert by_date[ev_b.isoformat()].vix_prior_close == 24.8

    # Low-VIX filter (vix_max=20.0): must keep Event A (prior=14.2) and exclude Event B (prior=24.8)
    low_vol = compute_macro_reactions(bars, [ev_a, ev_b], vix_bars=vix_bars, vix_max=20.0)
    assert [r.event_date for r in low_vol] == [ev_a.isoformat()]

    # High-VIX filter (vix_min=20.0): must keep Event B (prior=24.8) and exclude Event A (prior=14.2)
    high_vol = compute_macro_reactions(bars, [ev_a, ev_b], vix_bars=vix_bars, vix_min=20.0)
    assert [r.event_date for r in high_vol] == [ev_b.isoformat()]

    # Missing VIX bars + active filter -> excludes events cleanly
    no_vix_filtered = compute_macro_reactions(bars, [ev_a, ev_b], vix_bars=[], vix_min=10.0)
    assert no_vix_filtered == []

    # Invalid range raises ValueError
    with pytest.raises(ValueError, match="vix_min"):
        compute_macro_reactions(bars, [ev_a], vix_bars=vix_bars, vix_min=30.0, vix_max=15.0)


# ---------------------------------------------------------------------------
# 4. FRED CSV Parsing & Zero Look-Ahead Matching + Upcoming Calendar Filter
# ---------------------------------------------------------------------------


def test_fred_csv_parsing_and_event_matching_no_look_ahead() -> None:
    csv_payload = (
        "observation_date,DFF\n"
        "2024-03-19,5.33\n"
        "2024-03-20,.\n"
        "2024-03-21,5.25\n"
    )
    parsed = parse_fred_csv(csv_payload, series_id="DFF")
    assert parsed == {date(2024, 3, 19): 5.33, date(2024, 3, 21): 5.25}

    # Legacy DATE column header also supported
    legacy_csv = "DATE,CPIAUCSL\n2024-02-01,311.054\n2024-03-01,312.230\n"
    legacy_parsed = parse_fred_csv(legacy_csv, series_id="CPIAUCSL", min_date=date(2024, 3, 1))
    assert legacy_parsed == {date(2024, 3, 1): 312.23}

    bars = _generate_trading_bars(date(2024, 3, 15), count=12, base_price=100.0)
    # Event on 2024-03-20 must match 2024-03-19 (5.33), NEVER future 2024-03-21 (5.25)
    reactions = compute_macro_reactions(
        bars=bars,
        event_dates=[date(2024, 3, 20)],
        fred_series_values=parsed,
    )
    assert len(reactions) == 1
    assert reactions[0].fred_value == 5.33


def test_filter_upcoming_macro_events_window_and_sorting() -> None:
    cal = load_macro_calendar(DEFAULT_CALENDAR_PATH)
    items = filter_upcoming_macro_events(cal["events"], as_of=date(2026, 12, 9), days=60)
    assert len(items) >= 4
    assert all(0 <= item.days_until <= 60 for item in items)
    assert items == sorted(items, key=lambda i: (i.days_until, i.event_type))
    # 2026-12-09 FOMC is 0 days away; 2026-12-10 CPI is 1 day away
    assert items[0].event_type == "FOMC"
    assert items[0].event_date == "2026-12-09"
    assert items[0].days_until == 0
    assert items[1].event_type == "CPI"
    assert items[1].event_date == "2026-12-10"
    assert items[1].days_until == 1


# ---------------------------------------------------------------------------
# 5. FastAPI Router & SQLite Cache Integration Tests (Zero Live Network)
# ---------------------------------------------------------------------------


class StubMacroService(MacroService):
    """Subclass overriding network fetches so router + SQLiteCache run deterministically."""

    def __init__(
        self,
        cache: SQLiteCache,
        *,
        fail_upstream: bool = False,
        missing_symbols: set[str] | None = None,
    ) -> None:
        super().__init__(cache=cache, ttl_seconds=3600)
        self.fail_upstream = fail_upstream
        self.missing_symbols = missing_symbols or set()
        self.bar_fetch_calls = 0
        self.fred_fetch_calls = 0

    def _fetch_daily_bars(self, symbol: str, start_date: str) -> list[DailyBar]:
        self.bar_fetch_calls += 1
        if self.fail_upstream:
            raise MacroDataUnavailableError(f"Upstream unavailable for {symbol}")
        if symbol in self.missing_symbols:
            raise MacroAssetNotFoundError(f"No historical price data found for '{symbol}'.")

        bars = _generate_trading_bars(date(2024, 1, 2), count=70, base_price=100.0 if symbol != "^VIX" else 18.0)
        by_date = {b.trading_date: i for i, b in enumerate(bars)}

        if symbol == "^VIX":
            # Make prior close before 2024-01-31 FOMC = 13.5 and before 2024-03-20 FOMC = 22.0
            for d, lvl in ((date(2024, 1, 30), 13.5), (date(2024, 3, 19), 22.0)):
                if d in by_date:
                    bars[by_date[d]] = DailyBar(trading_date=d, open=lvl, close=lvl)
        else:
            for d, px in ((date(2024, 1, 31), 98.5), (date(2024, 3, 20), 101.2)):
                if d in by_date:
                    bars[by_date[d]] = DailyBar(trading_date=d, open=100.0, close=px)

        return bars

    def _fetch_fred_series(self, series_id: str, *, force_refresh: bool = False) -> dict[date, float]:
        self.fred_fetch_calls += 1
        samples = {
            "DFF": {date(2024, 1, 31): 5.33, date(2024, 3, 20): 5.33},
            "CPIAUCSL": {date(2024, 1, 1): 309.685, date(2024, 3, 1): 312.23},
            "DGS10": {date(2024, 1, 31): 3.99, date(2024, 3, 20): 4.27},
        }
        return samples.get(series_id, {})


def _build_test_app(stub: StubMacroService) -> FastAPI:
    test_app = FastAPI()
    test_app.include_router(macro_router, prefix="/api/v1")
    test_app.dependency_overrides[get_macro_service] = lambda: stub
    return test_app


def test_macro_router_upcoming_and_report_caching(tmp_path: Path) -> None:
    cache = SQLiteCache(tmp_path / "macro_test_cache.sqlite3")
    stub = StubMacroService(cache=cache)
    client = TestClient(_build_test_app(stub))

    # 1. /upcoming must route to upcoming endpoint (not swallowed by /{event_type})
    u1 = client.get("/api/v1/macro/upcoming?days=60")
    assert u1.status_code == 200
    u1_data = u1.json()
    assert u1_data["window_days"] == 60
    assert u1_data["cached"] is False
    assert isinstance(u1_data["items"], list)

    u2 = client.get("/api/v1/macro/upcoming?days=60")
    assert u2.status_code == 200
    assert u2.json()["cached"] is True

    # 2. Case-insensitive /{event_type} + asset -> cache miss, then hit, then refresh bypass
    r1 = client.get("/api/v1/macro/fomc?asset=spy")
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["event_type"] == "FOMC"
    assert d1["asset"] == "SPY"
    assert d1["cached"] is False
    assert d1["fred_series"] == "DFF"
    assert d1["latest_fred_values"]["DFF"] == 5.33
    assert d1["summary"]["events_analyzed"] == 2
    first_bar_calls = stub.bar_fetch_calls

    r2 = client.get("/api/v1/macro/FOMC?asset=SPY")
    assert r2.status_code == 200
    assert r2.json()["cached"] is True
    assert stub.bar_fetch_calls == first_bar_calls

    r3 = client.get("/api/v1/macro/FOMC?asset=SPY&refresh=true")
    assert r3.status_code == 200
    assert r3.json()["cached"] is False
    assert stub.bar_fetch_calls > first_bar_calls

    # 3. Empty string query params (?vix_min=&vix_max=) handled cleanly without 422
    r_empty = client.get("/api/v1/macro/CPI?asset=QQQ&vix_min=&vix_max=&refresh=false")
    assert r_empty.status_code == 200
    assert r_empty.json()["vix_min"] is None
    assert r_empty.json()["vix_max"] is None

    # 4. VIX regime filter returns only events matching prior-close VIX bounds
    r_vix = client.get("/api/v1/macro/FOMC?asset=SPY&vix_min=20&vix_max=30")
    assert r_vix.status_code == 200
    vix_data = r_vix.json()
    assert vix_data["summary"]["events_analyzed"] == 1
    assert vix_data["events"][0]["event_date"] == "2024-03-20"
    assert vix_data["events"][0]["vix_prior_close"] == 22.0


def test_macro_router_validation_and_upstream_errors(tmp_path: Path) -> None:
    cache = SQLiteCache(tmp_path / "macro_err_cache.sqlite3")
    stub = StubMacroService(cache=cache)
    client = TestClient(_build_test_app(stub))

    # Unsupported event type -> 400
    assert client.get("/api/v1/macro/GDP?asset=SPY").status_code == 400
    # Invalid / unsafe asset strings -> 400
    for bad_asset in ("BAD$$$", "123ABC", "TOOLONGTICKER", "../etc", "<script>", "SPY;DROP"):
        assert client.get(f"/api/v1/macro/FOMC?asset={bad_asset}").status_code in (400, 422)
    # Inverted VIX bounds -> 400
    assert client.get("/api/v1/macro/FOMC?asset=SPY&vix_min=30&vix_max=15").status_code == 400
    # Non-numeric / out-of-range / NaN / Inf VIX query params -> 400
    assert client.get("/api/v1/macro/FOMC?asset=SPY&vix_min=abc").status_code == 400
    assert client.get("/api/v1/macro/FOMC?asset=SPY&vix_min=-5").status_code == 400
    assert client.get("/api/v1/macro/FOMC?asset=SPY&vix_max=200").status_code == 400
    assert client.get("/api/v1/macro/FOMC?asset=SPY&vix_min=nan").status_code == 400
    assert client.get("/api/v1/macro/FOMC?asset=SPY&vix_max=inf").status_code == 400
    assert client.get("/api/v1/macro/FOMC?asset=SPY&vix_min=-inf").status_code == 400
    assert client.get("/api/v1/macro/FOMC?asset=A..B").status_code == 400

    # All supported assets (SPY, QQQ, DIA, TLT, GLD, IWM, US10Y) & event types (FOMC, CPI, NFP, PCE) succeed
    for asset in ("SPY", "QQQ", "DIA", "TLT", "GLD", "IWM", "US10Y"):
        resp = client.get(f"/api/v1/macro/NFP?asset={asset}")
        assert resp.status_code == 200
        assert resp.json()["asset"] == asset
        assert resp.json()["fred_series"] == "DGS10"
        assert resp.json()["unit"] == ("bps" if asset == "US10Y" else "pct")

    r_pce = client.get("/api/v1/macro/pce?asset=SPY")
    assert r_pce.status_code == 200
    assert r_pce.json()["event_type"] == "PCE"
    assert r_pce.json()["fred_series"] == "PCEPI"

    # Upstream data failure -> 503
    failing_stub = StubMacroService(cache=cache, fail_upstream=True)
    failing_client = TestClient(_build_test_app(failing_stub))
    assert failing_client.get("/api/v1/macro/FOMC?asset=TLT").status_code == 503


def test_macro_router_custom_ticker_support_and_not_found(tmp_path: Path) -> None:
    cache = SQLiteCache(tmp_path / "macro_custom_ticker.sqlite3")
    stub = StubMacroService(cache=cache, missing_symbols={"NOPE999"})
    client = TestClient(_build_test_app(stub))

    # Custom US equity ticker (case-insensitive normalization) -> 200 with unit="pct"
    r_nvda = client.get("/api/v1/macro/FOMC?asset=nvda")
    assert r_nvda.status_code == 200
    data = r_nvda.json()
    assert data["event_type"] == "FOMC"
    assert data["asset"] == "NVDA"
    assert data["unit"] == "pct"
    assert data["summary"]["events_analyzed"] == 2
    assert data["cached"] is False

    # Second call hits cache
    r_nvda_cached = client.get("/api/v1/macro/FOMC?asset=NVDA")
    assert r_nvda_cached.status_code == 200
    assert r_nvda_cached.json()["cached"] is True

    # Class-share tickers with dot or hyphen (e.g. BRK-B, BRK.B) also accepted
    r_brk = client.get("/api/v1/macro/CPI?asset=BRK-B")
    assert r_brk.status_code == 200
    assert r_brk.json()["asset"] == "BRK-B"
    assert r_brk.json()["unit"] == "pct"

    # Unknown custom ticker with no market bars -> clean HTTP 404
    r_missing = client.get("/api/v1/macro/FOMC?asset=NOPE999")
    assert r_missing.status_code == 404


def test_compute_macro_reactions_bps_yield_mode() -> None:
    # Yield series in percentage points (like Yahoo ^TNX): 4.20% -> 4.32% (+12.0 bps), 5D -> 4.25% (-7.0 bps)
    bars = [
        DailyBar(trading_date=date(2024, 1, 30), open=4.18, close=4.20),
        DailyBar(trading_date=date(2024, 1, 31), open=4.20, close=4.32),
        DailyBar(trading_date=date(2024, 2, 1), open=4.32, close=4.30),
        DailyBar(trading_date=date(2024, 2, 2), open=4.30, close=4.28),
        DailyBar(trading_date=date(2024, 2, 5), open=4.28, close=4.27),
        DailyBar(trading_date=date(2024, 2, 6), open=4.27, close=4.26),
        DailyBar(trading_date=date(2024, 2, 7), open=4.26, close=4.25),
    ]
    reactions = compute_macro_reactions(
        bars=bars,
        event_dates=[date(2024, 1, 31)],
        move_mode="bps",
    )
    assert len(reactions) == 1
    assert reactions[0].day1_move_pct == 12.0
    assert reactions[0].drift_5d_pct == -7.0
