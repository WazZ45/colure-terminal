"""Zero-latency Catalyst Radar aggregation service.

Reads strictly from cached earnings reports, persisted pre-earnings implied-move
snapshots, local macro calendars, and cached SPY macro studies — zero upstream
HTTP requests are ever made while serving ``GET /api/v1/radar``.
"""

from __future__ import annotations

from collections import OrderedDict
from datetime import date
import logging
import threading
import time
from typing import Any, Literal

from app.models.earnings import EarningsEvent, EarningsReportResponse
from app.models.macro import MacroReportResponse
from app.models.radar import (
    RadarMacroPulse,
    RadarOptionEdgeItem,
    RadarResponse,
    RadarScorecardItem,
    RadarStreakItem,
    RadarSummary,
    RadarUpcomingMacroItem,
)
from app.services.earnings_service import (
    DEFAULT_WATCHLIST,
    MARKET_DIRECTORY_CACHE_KEY,
    EarningsService,
    _hydrate_cached_report,
    get_ticker_sector,
    us_market_today,
)
from app.services.macro_service import SUPPORTED_EVENT_TYPES, MacroService

logger = logging.getLogger(__name__)

_MACRO_RELEASE_TIMES_ET: dict[str, str] = {
    "FOMC": "14:00 ET",
    "CPI": "08:30 ET",
    "NFP": "08:30 ET",
    "PCE": "08:30 ET",
}

_RADAR_SNAPSHOT_MAX = 16
_RADAR_SNAPSHOT_TTL_SECONDS = 60.0
_RADAR_SNAPSHOT_LOCK = threading.Lock()
_RADAR_SNAPSHOT_CACHE: OrderedDict[tuple[Any, ...], tuple[float, RadarResponse]] = OrderedDict()


def _classify_vix_regime(vix: float | None) -> tuple[Literal["low", "normal", "elevated", "high", "unknown"], str | None]:
    if vix is None:
        return "unknown", None
    if vix < 15.0:
        return "low", "< 15"
    if vix < 20.0:
        return "normal", "15–20"
    if vix < 25.0:
        return "elevated", "20–25"
    return "high", "≥ 25"


def _in_vix_regime(vix: float | None, regime: str) -> bool:
    if vix is None:
        return False
    if regime == "low":
        return vix < 15.0
    if regime == "normal":
        return 15.0 <= vix < 20.0
    if regime == "elevated":
        return 20.0 <= vix < 25.0
    if regime == "high":
        return vix >= 25.0
    return False


def _mean(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 2)


def _select_best_streak(
    report: EarningsReportResponse,
    *,
    company_name: str | None,
    sector: str,
    next_earnings_date: str | None,
    days_until_earnings: int | None,
) -> tuple[float, RadarStreakItem] | None:
    events = sorted(report.events, key=lambda e: e.earnings_date, reverse=True)
    if len(events) < 4:
        return None

    summary = report.summary
    candidates: list[tuple[float, RadarStreakItem]] = []

    def _push(
        *,
        streak_type: Literal["eps_beat", "gap_fade", "gap_go", "green_run", "red_run", "drift_5d"],
        streak_count: int,
        sample_size: int,
        rate_pct: float,
        metric_value: float | None = None,
        bonus: float = 0.0,
    ) -> None:
        score = float(rate_pct) + min(float(streak_count), 8.0) * 3.5 + bonus
        candidates.append(
            (
                score,
                RadarStreakItem(
                    ticker=report.ticker,
                    company_name=company_name,
                    sector=sector,
                    next_earnings_date=next_earnings_date,
                    days_until_earnings=days_until_earnings,
                    streak_type=streak_type,
                    streak_count=streak_count,
                    sample_size=sample_size,
                    rate_pct=round(float(rate_pct), 1),
                    metric_value=round(float(metric_value), 2) if metric_value is not None else None,
                    avg_realized_move_pct=summary.avg_realized_move_pct,
                ),
            )
        )

    # 1. Gap-Up & Fade tendency
    if (
        summary.gap_up_count >= 3
        and summary.gap_up_fade_rate_pct is not None
        and summary.gap_up_fade_rate_pct >= 65.0
    ):
        fade_cnt = max(1, int(round(summary.gap_up_count * summary.gap_up_fade_rate_pct / 100.0)))
        _push(
            streak_type="gap_fade",
            streak_count=fade_cnt,
            sample_size=summary.gap_up_count,
            rate_pct=summary.gap_up_fade_rate_pct,
            bonus=6.0,
        )

    # 2. Gap & Go follow-through tendency
    gap_events = [e for e in events if e.gap_behavior != "Flat Open"]
    if len(gap_events) >= 4:
        go_cnt = sum(1 for e in gap_events if e.gap_behavior.endswith("& Go"))
        go_rate = round(go_cnt / len(gap_events) * 100.0, 1)
        if go_rate >= 70.0:
            _push(
                streak_type="gap_go",
                streak_count=go_cnt,
                sample_size=len(gap_events),
                rate_pct=go_rate,
                bonus=4.0,
            )

    # 3. Consecutive EPS beats
    eps_events = [
        e for e in events if (e.eps_surprise_pct is not None) or (e.eps_actual is not None and e.eps_estimate is not None)
    ]
    beat_run = 0
    for ev in events:
        is_beat = (
            (ev.eps_surprise_pct is not None and ev.eps_surprise_pct > 0)
            or (ev.eps_surprise_pct is None and ev.eps_actual is not None and ev.eps_estimate is not None and ev.eps_actual > ev.eps_estimate)
        )
        if is_beat:
            beat_run += 1
        else:
            break
    if beat_run >= 4:
        beat_rate = summary.eps_beat_rate_pct if summary.eps_beat_rate_pct is not None else 100.0
        _push(
            streak_type="eps_beat",
            streak_count=beat_run,
            sample_size=max(len(eps_events), beat_run),
            rate_pct=beat_rate,
            bonus=2.0,
        )

    # 4. Consecutive green / red Day-1 reactions
    green_run = 0
    for ev in events:
        if ev.day1_move_pct > 0:
            green_run += 1
        else:
            break
    if green_run >= 3:
        avg_run = _mean([ev.day1_move_pct for ev in events[:green_run]])
        _push(
            streak_type="green_run",
            streak_count=green_run,
            sample_size=len(events),
            rate_pct=round(green_run / len(events) * 100.0, 1),
            metric_value=avg_run,
            bonus=5.0,
        )

    red_run = 0
    for ev in events:
        if ev.day1_move_pct < 0:
            red_run += 1
        else:
            break
    if red_run >= 3:
        avg_run = _mean([ev.day1_move_pct for ev in events[:red_run]])
        _push(
            streak_type="red_run",
            streak_count=red_run,
            sample_size=len(events),
            rate_pct=round(red_run / len(events) * 100.0, 1),
            metric_value=avg_run,
            bonus=5.0,
        )

    # 5. Persistent 5D post-earnings drift
    d5_events = [e for e in events if e.drift_5d_pct is not None]
    if len(d5_events) >= 4:
        d5_vals = [float(e.drift_5d_pct) for e in d5_events if e.drift_5d_pct is not None]
        avg_d5 = sum(d5_vals) / len(d5_vals)
        if abs(avg_d5) >= 2.5:
            sign = 1 if avg_d5 > 0 else -1
            same_sign_cnt = sum(1 for v in d5_vals if (v > 0 and sign > 0) or (v < 0 and sign < 0))
            consistency = round(same_sign_cnt / len(d5_vals) * 100.0, 1)
            if consistency >= 70.0:
                _push(
                    streak_type="drift_5d",
                    streak_count=same_sign_cnt,
                    sample_size=len(d5_vals),
                    rate_pct=consistency,
                    metric_value=avg_d5,
                    bonus=3.0,
                )

    if not candidates:
        return None
    candidates.sort(key=lambda pair: (-pair[0], -pair[1].streak_count, pair[1].ticker))
    return candidates[0]


class RadarService:
    """Builds the Catalyst Radar view strictly from local SQLite caches & calendars."""

    def __init__(self, earnings_service: EarningsService, macro_service: MacroService) -> None:
        self.earnings_service = earnings_service
        self.macro_service = macro_service

    def _collect_cached_reports(self, quarters: int) -> list[EarningsReportResponse]:
        cache = self.earnings_service.cache
        suffix = f":q{quarters}"
        candidate_symbols: list[str] = []
        seen: set[str] = set()

        def _add_sym(sym: str) -> None:
            clean = sym.strip().upper()
            if clean and clean not in seen:
                seen.add(clean)
                candidate_symbols.append(clean)

        batched_entries: dict[str, tuple[dict[str, Any], bool]] | None = None
        get_by_prefix = getattr(cache, "get_by_prefix", None)
        if callable(get_by_prefix):
            try:
                batched_entries = get_by_prefix("earnings:", suffix=suffix, allow_stale=True)
                for key in batched_entries:
                    parts = key.split(":")
                    if len(parts) == 3 and parts[0] == "earnings" and parts[2] == f"q{quarters}":
                        _add_sym(parts[1])
            except Exception as exc:
                logger.debug("Radar batch cache scan failed: %s", exc)
                batched_entries = None

        if batched_entries is None:
            try:
                for key in cache.list_keys_by_prefix("earnings:", suffix=suffix):
                    parts = key.split(":")
                    if len(parts) == 3 and parts[0] == "earnings" and parts[2] == f"q{quarters}":
                        _add_sym(parts[1])
            except Exception as exc:
                logger.debug("Radar cache key scan failed: %s", exc)

        for sym in DEFAULT_WATCHLIST:
            _add_sym(sym)

        reports: list[EarningsReportResponse] = []
        for sym in candidate_symbols:
            cache_key = f"earnings:{sym}:q{quarters}"
            if batched_entries is not None:
                entry = batched_entries.get(cache_key)
                payload = entry[0] if entry is not None else None
            else:
                payload, _ = cache.get_with_meta(cache_key)
            if not isinstance(payload, dict):
                continue
            try:
                reports.append(_hydrate_cached_report(payload, cache, include_context=False))
            except Exception as exc:
                logger.warning("Skipping invalid cached report for %s in radar: %s", sym, exc)
        return reports

    def _build_macro_section(
        self,
        today: date,
    ) -> tuple[RadarMacroPulse | None, list[RadarUpcomingMacroItem]]:
        try:
            upcoming_resp = self.macro_service.get_upcoming_macro(days=90, as_of=today)
            raw_items = upcoming_resp.items
        except Exception as exc:
            logger.warning("Radar macro calendar unavailable: %s", exc)
            return None, []

        upcoming_list: list[RadarUpcomingMacroItem] = []
        for item in raw_items[:4]:
            ev_type = str(item.event_type).upper()
            raw_time = str(getattr(item, "release_time_et", "") or "").strip()
            if raw_time:
                time_et = raw_time if raw_time.upper().endswith("ET") else f"{raw_time} ET"
            else:
                time_et = _MACRO_RELEASE_TIMES_ET.get(ev_type, "08:30 ET")
            upcoming_list.append(
                RadarUpcomingMacroItem(
                    event_type=ev_type,
                    event_name=item.event_name,
                    release_date=item.event_date,
                    days_until=item.days_until,
                    release_time_et=time_et,
                )
            )

        if not upcoming_list:
            return None, []

        next_ev = upcoming_list[0]
        macro_cache = self.macro_service.cache

        # Load cached SPY macro study for the next upcoming event and discover freshest prior_vix
        cached_reports_by_ev: dict[str, MacroReportResponse] = {}
        latest_vix_date = ""
        current_vix: float | None = None

        macro_keys = [
            f"macro:report:{ev_type}:SPY:vmin=none:vmax=none"
            for ev_type in SUPPORTED_EVENT_TYPES
        ]
        batched_macro: dict[str, tuple[dict[str, Any], bool]] | None = None
        get_many = getattr(macro_cache, "get_many", None)
        if callable(get_many):
            try:
                batched_macro = get_many(macro_keys, allow_stale=True)
            except Exception:
                batched_macro = None

        for ev_type in SUPPORTED_EVENT_TYPES:
            key = f"macro:report:{ev_type}:SPY:vmin=none:vmax=none"
            if batched_macro is not None:
                entry = batched_macro.get(key)
                payload = entry[0] if entry is not None else None
            else:
                payload = macro_cache.get(key, allow_stale=True)
            if not isinstance(payload, dict):
                continue
            try:
                m_report = MacroReportResponse.model_validate(payload)
            except Exception:
                continue
            cached_reports_by_ev[ev_type] = m_report
            for ev in m_report.events:
                if ev.vix_prior_close is not None and ev.event_date >= latest_vix_date:
                    latest_vix_date = ev.event_date
                    current_vix = round(float(ev.vix_prior_close), 2)

        regime, regime_range = _classify_vix_regime(current_vix)
        target_report = cached_reports_by_ev.get(next_ev.event_type)

        pulse = RadarMacroPulse(
            event_type=next_ev.event_type,
            event_name=next_ev.event_name,
            release_date=next_ev.release_date,
            days_until=next_ev.days_until,
            release_time_et=next_ev.release_time_et,
            asset="SPY",
            current_vix=current_vix,
            vix_regime=regime,
            vix_regime_range=regime_range,
            has_cached_study=target_report is not None,
        )

        if target_report is not None and target_report.events:
            pulse.overall_sample_size = len(target_report.events)
            pulse.overall_avg_abs_pct = target_report.summary.avg_abs_move_pct
            pulse.overall_up_rate_pct = target_report.summary.up_rate_pct

            if regime != "unknown":
                bucket = [e for e in target_report.events if _in_vix_regime(e.vix_prior_close, regime)]
                if bucket:
                    pulse.regime_sample_size = len(bucket)
                    pulse.regime_avg_day1_pct = _mean([e.day1_move_pct for e in bucket])
                    pulse.regime_avg_abs_pct = _mean([abs(e.day1_move_pct) for e in bucket])
                    pulse.regime_up_rate_pct = round(
                        sum(1 for e in bucket if e.day1_move_pct > 0) / len(bucket) * 100.0,
                        1,
                    )
                    d5 = [e.drift_5d_pct for e in bucket if e.drift_5d_pct is not None]
                    pulse.regime_avg_drift_5d_pct = _mean([float(v) for v in d5])

        return pulse, upcoming_list

    def get_radar(
        self,
        *,
        window_days: int = 14,
        quarters: int = 12,
        scorecard_days: int = 45,
    ) -> RadarResponse:
        today = us_market_today()
        today_iso = today.isoformat()
        cache = self.earnings_service.cache
        macro_cache = self.macro_service.cache

        snap_key_tuple: tuple[Any, ...] = (
            id(cache),
            id(macro_cache),
            getattr(cache, "mutation_version", -1),
            getattr(macro_cache, "mutation_version", -1),
            today_iso,
            window_days,
            quarters,
            scorecard_days,
        )
        now_mono = time.monotonic()
        with _RADAR_SNAPSHOT_LOCK:
            cached_snap = _RADAR_SNAPSHOT_CACHE.get(snap_key_tuple)
            if cached_snap is not None and (now_mono - cached_snap[0]) < _RADAR_SNAPSHOT_TTL_SECONDS:
                _RADAR_SNAPSHOT_CACHE.move_to_end(snap_key_tuple)
                return cached_snap[1].model_copy(deep=True)

        market_dir_raw = cache.get(MARKET_DIRECTORY_CACHE_KEY, allow_stale=True)
        market_dir: dict[str, Any] = market_dir_raw if isinstance(market_dir_raw, dict) else {}

        reports = self._collect_cached_reports(quarters=quarters)
        upcoming_in_window = 0

        implied_snaps_map: dict[str, tuple[dict[str, Any], bool]] | None = None
        get_by_prefix = getattr(cache, "get_by_prefix", None)
        if callable(get_by_prefix):
            try:
                implied_snaps_map = get_by_prefix("implied_snap:", allow_stale=True)
            except Exception:
                implied_snaps_map = None

        edge_candidates: list[RadarOptionEdgeItem] = []
        streak_candidates: list[tuple[int, float, int, RadarStreakItem]] = []
        all_scorecard_items: list[RadarScorecardItem] = []

        for report in reports:
            sym = report.ticker.upper()
            dir_entry = market_dir.get(sym) if isinstance(market_dir.get(sym), dict) else {}
            company_name = report.company_name or (str(dir_entry.get("name") or "").strip() or None)
            sector = get_ticker_sector(sym, fallback_nasdaq_sector=dir_entry.get("sec"))

            oi = report.options_implied
            summary = report.summary
            events = report.events

            next_earnings_date = oi.next_earnings_date if oi is not None else None
            days_until: int | None = None
            if next_earnings_date:
                try:
                    days_until = (date.fromisoformat(next_earnings_date) - today).days
                except ValueError:
                    days_until = None

            if days_until is not None and days_until >= 0:
                if window_days == 0 or days_until <= window_days:
                    upcoming_in_window += 1

            # --- 1. Options Edge (Rich / Cheap) ---
            implied_move: float | None = None
            is_pure = False
            if oi is not None:
                if oi.pure_earnings_implied_move_pct is not None and oi.pure_earnings_implied_move_pct > 0:
                    implied_move = float(oi.pure_earnings_implied_move_pct)
                    is_pure = True
                elif oi.total_expiry_implied_move_pct is not None and oi.total_expiry_implied_move_pct > 0:
                    implied_move = float(oi.total_expiry_implied_move_pct)
                    is_pure = False

            avg_realized = summary.avg_realized_move_pct
            if (
                oi is not None
                and implied_move is not None
                and implied_move <= 45.0
                and report.spot_price >= 5.0
                and avg_realized is not None
                and avg_realized > 0
                and oi.valuation_vs_history in ("Rich", "Cheap")
            ):
                premium_pct = round(((implied_move - float(avg_realized)) / float(avg_realized)) * 100.0, 1)
                exceed_rate: float | None = None
                if events:
                    exceed_rate = round(
                        sum(1 for e in events if abs(e.day1_move_pct) > implied_move) / len(events) * 100.0,
                        1,
                    )
                atm_iv_pct = (
                    round(float(oi.post_earnings_atm_iv) * 100.0, 1)
                    if oi.post_earnings_atm_iv is not None
                    else None
                )
                theta_daily = oi.atm_greeks.straddle_theta_daily if oi.atm_greeks is not None else None
                edge_candidates.append(
                    RadarOptionEdgeItem(
                        ticker=sym,
                        company_name=company_name,
                        sector=sector,
                        spot_price=report.spot_price,
                        next_earnings_date=next_earnings_date,
                        days_until_earnings=days_until,
                        implied_move_pct=round(implied_move, 2),
                        is_pure_implied=is_pure,
                        avg_realized_move_pct=round(float(avg_realized), 2),
                        premium_pct=premium_pct,
                        valuation_vs_history=oi.valuation_vs_history,
                        atm_iv_pct=atm_iv_pct,
                        exceed_rate_pct=exceed_rate,
                        straddle_theta_daily=theta_daily,
                    )
                )

            # --- 2. Behavioral Streaks ---
            best_streak = _select_best_streak(
                report,
                company_name=company_name,
                sector=sector,
                next_earnings_date=next_earnings_date,
                days_until_earnings=days_until,
            )
            if best_streak is not None:
                score, st_item = best_streak
                is_upcoming_priority = 0 if (days_until is not None and 0 <= days_until <= 30) else 1
                streak_candidates.append((is_upcoming_priority, -score, -st_item.streak_count, st_item))

            # --- 3. Recent Earnings Scorecard (#4.1) ---
            if events:
                ordered = sorted(events, key=lambda e: e.reaction_date, reverse=True)
                latest: EarningsEvent = ordered[0]
                prior: list[EarningsEvent] = ordered[1:]
                try:
                    days_ago = (today - date.fromisoformat(latest.reaction_date)).days
                except ValueError:
                    days_ago = -1

                if days_ago >= 0:
                    snap_key = f"implied_snap:{sym}:{latest.earnings_date}"
                    if implied_snaps_map is not None:
                        snap_entry = implied_snaps_map.get(snap_key)
                        snap = snap_entry[0] if snap_entry is not None else None
                    else:
                        snap = cache.get(snap_key, allow_stale=True)
                    expected_move: float | None = None
                    expected_source: Literal["pre_earnings_options", "historical_avg"] = "historical_avg"

                    if (
                        isinstance(snap, dict)
                        and isinstance(snap.get("implied_move_pct"), (int, float))
                        and float(snap["implied_move_pct"]) > 0
                    ):
                        expected_move = round(float(snap["implied_move_pct"]), 2)
                        expected_source = "pre_earnings_options"
                    elif prior:
                        prior_mean = _mean([abs(e.day1_move_pct) for e in prior])
                        if prior_mean is not None and prior_mean > 0:
                            expected_move = prior_mean
                            expected_source = "historical_avg"
                    elif avg_realized is not None and avg_realized > 0:
                        expected_move = round(float(avg_realized), 2)
                        expected_source = "historical_avg"

                    move_ratio: float | None = None
                    verdict: Literal["exceeded", "inline", "contained", "n_a"] = "n_a"
                    if expected_move is not None and expected_move > 0:
                        move_ratio = round(abs(latest.day1_move_pct) / expected_move, 2)
                        if move_ratio >= 1.15:
                            verdict = "exceeded"
                        elif move_ratio < 0.85:
                            verdict = "contained"
                        else:
                            verdict = "inline"

                    all_scorecard_items.append(
                        RadarScorecardItem(
                            ticker=sym,
                            company_name=company_name,
                            sector=sector,
                            earnings_date=latest.earnings_date,
                            reaction_date=latest.reaction_date,
                            session=latest.session,
                            days_ago=days_ago,
                            eps_surprise_pct=latest.eps_surprise_pct,
                            expected_move_pct=expected_move,
                            expected_source=expected_source,
                            actual_move_pct=latest.day1_move_pct,
                            actual_abs_move_pct=abs(latest.day1_move_pct),
                            move_ratio=move_ratio,
                            verdict=verdict,
                            gap_behavior=latest.gap_behavior,
                            drift_5d_pct=latest.drift_5d_pct,
                        )
                    )

        # Window filtering & fallback for Rich / Cheap anomalies
        window_fallback = False
        if window_days > 0:
            scoped = [
                it for it in edge_candidates
                if it.days_until_earnings is not None and 0 <= it.days_until_earnings <= window_days
            ]
            if not scoped:
                upcoming_all = [
                    it for it in edge_candidates
                    if it.days_until_earnings is not None and it.days_until_earnings >= 0
                ]
                scoped = upcoming_all if upcoming_all else edge_candidates
                if scoped:
                    window_fallback = True
        else:
            scoped = edge_candidates

        rich_options = sorted(
            [it for it in scoped if it.valuation_vs_history == "Rich"],
            key=lambda it: (
                -it.premium_pct,
                it.days_until_earnings if (it.days_until_earnings is not None and it.days_until_earnings >= 0) else 9999,
                it.ticker,
            ),
        )[:6]

        cheap_options = sorted(
            [it for it in scoped if it.valuation_vs_history == "Cheap"],
            key=lambda it: (
                it.premium_pct,
                it.days_until_earnings if (it.days_until_earnings is not None and it.days_until_earnings >= 0) else 9999,
                it.ticker,
            ),
        )[:6]

        streak_candidates.sort(key=lambda row: (row[0], row[1], row[2], row[3].ticker))
        streaks = [row[3] for row in streak_candidates[:8]]

        # Scorecard window filtering & fallback
        all_scorecard_items.sort(key=lambda it: (it.reaction_date, it.actual_abs_move_pct), reverse=True)
        in_sc_window = [it for it in all_scorecard_items if it.days_ago <= scorecard_days]
        scorecard_fallback = False
        if len(in_sc_window) >= 6:
            recent_scorecard = in_sc_window[:15]
        elif all_scorecard_items:
            recent_scorecard = all_scorecard_items[:15]
            scorecard_fallback = len(in_sc_window) < len(recent_scorecard)
        else:
            recent_scorecard = []

        ratio_items = [it for it in recent_scorecard if it.move_ratio is not None]
        avg_move_ratio = (
            round(sum(float(it.move_ratio) for it in ratio_items if it.move_ratio is not None) / len(ratio_items), 2)
            if ratio_items
            else None
        )
        exceeded_rate_pct = (
            round(sum(1 for it in ratio_items if it.verdict == "exceeded") / len(ratio_items) * 100.0, 1)
            if ratio_items
            else None
        )

        macro_pulse, upcoming_macro = self._build_macro_section(today=today)

        response = RadarResponse(
            as_of=today_iso,
            quarters=quarters,
            window_days=window_days,
            window_fallback=window_fallback,
            scorecard_window_days=scorecard_days,
            scorecard_fallback=scorecard_fallback,
            summary=RadarSummary(
                studied_tickers=len(reports),
                upcoming_in_window=upcoming_in_window,
                rich_count=sum(1 for it in scoped if it.valuation_vs_history == "Rich"),
                cheap_count=sum(1 for it in scoped if it.valuation_vs_history == "Cheap"),
                streaks_count=len(streaks),
                scorecard_count=len(recent_scorecard),
                avg_move_ratio=avg_move_ratio,
                exceeded_rate_pct=exceeded_rate_pct,
            ),
            macro_pulse=macro_pulse,
            upcoming_macro=upcoming_macro,
            rich_options=rich_options,
            cheap_options=cheap_options,
            streaks=streaks,
            recent_scorecard=recent_scorecard,
        )
        store_key_tuple: tuple[Any, ...] = (
            id(cache),
            id(macro_cache),
            getattr(cache, "mutation_version", -1),
            getattr(macro_cache, "mutation_version", -1),
            today_iso,
            window_days,
            quarters,
            scorecard_days,
        )
        with _RADAR_SNAPSHOT_LOCK:
            _RADAR_SNAPSHOT_CACHE[store_key_tuple] = (time.monotonic(), response)
            _RADAR_SNAPSHOT_CACHE.move_to_end(store_key_tuple)
            while len(_RADAR_SNAPSHOT_CACHE) > _RADAR_SNAPSHOT_MAX:
                _RADAR_SNAPSHOT_CACHE.popitem(last=False)
        return response.model_copy(deep=True)
