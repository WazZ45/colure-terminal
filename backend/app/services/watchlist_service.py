"""Zero-network cache-only guest watchlist earnings enrichment service."""

from __future__ import annotations

from datetime import date, datetime
import re
from typing import Any

from app.models.watchlists import (
    WatchlistSummaryItem,
    WatchlistSummaryResponse,
    WatchlistSummaryStats,
)
from app.services.earnings_service import (
    DEFAULT_WATCHLIST,
    MARKET_DIRECTORY_CACHE_KEY,
    EarningsService,
    _is_release_past,
    get_ticker_sector,
    us_market_now,
)
from app.services.providers.sec_earnings_fast import lookup_cached_company_name

TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,9}$")
MAX_ITEMS_PER_WATCHLIST = 50


def parse_guest_tickers(raw_tickers: str, *, max_items: int = MAX_ITEMS_PER_WATCHLIST) -> list[str]:
    if not raw_tickers or not raw_tickers.strip():
        return []
    seen: set[str] = set()
    cleaned: list[str] = []
    for part in raw_tickers.split(","):
        sym = part.strip().upper()
        if not sym or ".." in sym or not TICKER_RE.fullmatch(sym):
            continue
        if sym in seen:
            continue
        seen.add(sym)
        cleaned.append(sym)
        if len(cleaned) >= max_items:
            break
    return cleaned


def _safe_float(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    return None


def _avg_rounded(values: list[float], digits: int = 1) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), digits)


class WatchlistService:
    """Fast cache-only summary enrichment for local browser Quick Watch lists."""

    def __init__(self, *, earnings_service: EarningsService) -> None:
        self.earnings_service = earnings_service

    def _load_cached_upcoming_map(
        self,
        now_et: datetime,
    ) -> dict[str, tuple[str, str | None]]:
        """
        Read cached upcoming earnings dates & sessions strictly from SQLiteCache.
        Returns ``{ticker: (earnings_date_iso, session_or_none)}`` keeping the soonest
        non-past upcoming event per ticker.
        """
        cache = self.earnings_service.cache
        preferred_keys: list[str] = [
            f"upcoming:d60:w{len(DEFAULT_WATCHLIST)}",
            f"upcoming:d90:w{len(DEFAULT_WATCHLIST)}",
            f"upcoming:d120:w{len(DEFAULT_WATCHLIST)}",
        ]
        batched_upcoming: dict[str, tuple[dict[str, Any], bool]] | None = None
        get_by_prefix = getattr(cache, "get_by_prefix", None)
        if callable(get_by_prefix):
            try:
                batched_upcoming = get_by_prefix("upcoming:", allow_stale=True)
            except Exception:
                batched_upcoming = None

        if batched_upcoming is not None:
            candidate_keys = [k for k in preferred_keys if k in batched_upcoming]
            for key in batched_upcoming:
                if key not in candidate_keys:
                    candidate_keys.append(key)
        else:
            candidate_keys = list(preferred_keys)
            try:
                for key in cache.list_keys_by_prefix("upcoming:"):
                    if key not in candidate_keys:
                        candidate_keys.append(key)
            except Exception:
                pass

        upcoming_map: dict[str, tuple[str, str | None]] = {}
        for key in candidate_keys:
            if batched_upcoming is not None:
                entry = batched_upcoming.get(key)
                payload = entry[0] if entry is not None else None
            else:
                payload, _ = cache.get_with_meta(key)
            if not isinstance(payload, dict):
                continue
            raw_items = payload.get("items")
            if not isinstance(raw_items, list):
                continue
            for raw in raw_items:
                if not isinstance(raw, dict):
                    continue
                sym = str(raw.get("ticker") or "").strip().upper()
                ev_iso = str(raw.get("earnings_date") or "").strip()[:10]
                if not sym or not ev_iso:
                    continue
                try:
                    ev_date = date.fromisoformat(ev_iso)
                except ValueError:
                    continue
                sess_raw = str(raw.get("session") or "").strip().upper()
                sess: str | None = sess_raw if sess_raw in ("BMO", "AMC", "TBD") else None
                if _is_release_past(ev_date, sess or "TBD", now_et):
                    continue
                existing = upcoming_map.get(sym)
                if existing is None or ev_iso < existing[0]:
                    upcoming_map[sym] = (ev_iso, sess)
                elif ev_iso == existing[0] and existing[1] in (None, "TBD") and sess in ("BMO", "AMC"):
                    upcoming_map[sym] = (ev_iso, sess)
        return upcoming_map

    def _enrich_item(
        self,
        *,
        ticker: str,
        position: int,
        quarters: int,
        today_et: date,
        upcoming_map: dict[str, tuple[str, str | None]],
        dir_entry: dict[str, Any] | None = None,
        report_payload: dict[str, Any] | None = None,
        use_preloaded: bool = False,
    ) -> WatchlistSummaryItem:
        cache = self.earnings_service.cache

        if dir_entry is None and not use_preloaded:
            dir_entry = {}
            getter = getattr(cache, "get_json_field", None)
            if callable(getter):
                raw_dir = getter(MARKET_DIRECTORY_CACHE_KEY, ticker, allow_stale=True)
                if isinstance(raw_dir, dict):
                    dir_entry = raw_dir
        elif dir_entry is None:
            dir_entry = {}

        if not use_preloaded:
            report_payload, _ = cache.get_with_meta(f"earnings:{ticker}:q{quarters}")
        has_cached_study = isinstance(report_payload, dict)
        report = report_payload if has_cached_study else {}

        summary = report.get("summary") if isinstance(report.get("summary"), dict) else {}
        oi = report.get("options_implied") if isinstance(report.get("options_implied"), dict) else {}

        company_name: str | None = None
        for cand in (report.get("company_name"), dir_entry.get("name")):
            if isinstance(cand, str) and cand.strip():
                company_name = cand.strip()
                break
        if company_name is None:
            company_name = lookup_cached_company_name(ticker, cache)

        nasdaq_sec = dir_entry.get("sec") if isinstance(dir_entry.get("sec"), str) else None
        sector = get_ticker_sector(ticker, fallback_nasdaq_sector=nasdaq_sec)

        spot_price = _safe_float(report.get("spot_price"))
        if spot_price is None:
            dir_px = _safe_float(dir_entry.get("px"))
            if dir_px is not None and dir_px > 0:
                spot_price = dir_px

        change_pct = _safe_float(dir_entry.get("chg"))
        mc_val = _safe_float(dir_entry.get("mc"))
        market_cap_musd = mc_val if (mc_val is not None and mc_val > 0) else None

        up_entry = upcoming_map.get(ticker)
        next_earnings_date: str | None = None
        next_earnings_session: str | None = None
        days_until_earnings: int | None = None

        oi_date_raw = str(oi.get("next_earnings_date") or "").strip()[:10]
        oi_date_obj: date | None = None
        if oi_date_raw:
            try:
                oi_date_obj = date.fromisoformat(oi_date_raw)
            except ValueError:
                oi_date_obj = None

        if up_entry is not None:
            next_earnings_date, next_earnings_session = up_entry
            if oi_date_obj is not None and oi_date_obj >= today_et and oi_date_raw < next_earnings_date:
                next_earnings_date = oi_date_raw
                next_earnings_session = None
        elif oi_date_obj is not None and oi_date_obj >= today_et:
            next_earnings_date = oi_date_raw

        if next_earnings_date:
            try:
                days_until_earnings = (date.fromisoformat(next_earnings_date) - today_et).days
            except ValueError:
                days_until_earnings = None

        implied_move_pct = _safe_float(oi.get("pure_earnings_implied_move_pct"))
        if implied_move_pct is None:
            implied_move_pct = _safe_float(oi.get("total_expiry_implied_move_pct"))

        avg_realized_move_pct = _safe_float(summary.get("avg_realized_move_pct"))
        median_realized_move_pct = _safe_float(summary.get("median_realized_move_pct"))
        beat_rate_pct = _safe_float(summary.get("eps_beat_rate_pct"))
        avg_drift_5d_pct = _safe_float(summary.get("avg_drift_5d_pct"))

        implied_vs_realized_ratio: float | None = None
        if (
            implied_move_pct is not None
            and avg_realized_move_pct is not None
            and avg_realized_move_pct > 0
        ):
            implied_vs_realized_ratio = round(implied_move_pct / avg_realized_move_pct, 2)

        return WatchlistSummaryItem(
            ticker=ticker,
            company_name=company_name,
            sector=sector,
            note="",
            position=position,
            added_at="",
            spot_price=spot_price,
            change_pct=change_pct,
            market_cap_musd=market_cap_musd,
            next_earnings_date=next_earnings_date,
            next_earnings_session=next_earnings_session,
            days_until_earnings=days_until_earnings,
            implied_move_pct=implied_move_pct,
            avg_realized_move_pct=avg_realized_move_pct,
            median_realized_move_pct=median_realized_move_pct,
            implied_vs_realized_ratio=implied_vs_realized_ratio,
            beat_rate_pct=beat_rate_pct,
            avg_drift_5d_pct=avg_drift_5d_pct,
            has_cached_study=has_cached_study,
        )

    def get_guest_summary(
        self,
        *,
        raw_tickers: str,
        quarters: int = 12,
    ) -> WatchlistSummaryResponse:
        sanitized = parse_guest_tickers(raw_tickers, max_items=MAX_ITEMS_PER_WATCHLIST)
        now_et = us_market_now()
        today_et = now_et.date()
        upcoming_map = self._load_cached_upcoming_map(now_et)
        cache = self.earnings_service.cache

        batched_reports: dict[str, tuple[dict[str, Any], bool]] | None = None
        get_many = getattr(cache, "get_many", None)
        if callable(get_many) and sanitized:
            try:
                report_keys = [f"earnings:{sym}:q{quarters}" for sym in sanitized]
                batched_reports = get_many(report_keys, allow_stale=True)
            except Exception:
                batched_reports = None

        preloaded_dir: dict[str, Any] | None = None
        if len(sanitized) > 3:
            raw_dir = cache.get(MARKET_DIRECTORY_CACHE_KEY, allow_stale=True)
            preloaded_dir = raw_dir if isinstance(raw_dir, dict) else {}

        items: list[WatchlistSummaryItem] = []
        for idx, sym in enumerate(sanitized):
            report_payload: dict[str, Any] | None = None
            use_preloaded_report = batched_reports is not None
            if batched_reports is not None:
                entry = batched_reports.get(f"earnings:{sym}:q{quarters}")
                if entry is not None:
                    report_payload = entry[0]

            dir_entry: dict[str, Any] | None = None
            if preloaded_dir is not None:
                raw_entry = preloaded_dir.get(sym)
                dir_entry = raw_entry if isinstance(raw_entry, dict) else {}
            elif not use_preloaded_report:
                dir_entry = None
            else:
                getter = getattr(cache, "get_json_field", None)
                if callable(getter):
                    raw_entry = getter(MARKET_DIRECTORY_CACHE_KEY, sym, allow_stale=True)
                    dir_entry = raw_entry if isinstance(raw_entry, dict) else {}
                else:
                    dir_entry = {}

            items.append(
                self._enrich_item(
                    ticker=sym,
                    position=idx,
                    quarters=quarters,
                    today_et=today_et,
                    upcoming_map=upcoming_map,
                    dir_entry=dir_entry,
                    report_payload=report_payload,
                    use_preloaded=use_preloaded_report,
                )
            )

        upcoming_7d = sum(
            1
            for it in items
            if it.days_until_earnings is not None and 0 <= it.days_until_earnings <= 7
        )
        upcoming_30d = sum(
            1
            for it in items
            if it.days_until_earnings is not None and 0 <= it.days_until_earnings <= 30
        )
        implied_vals = [it.implied_move_pct for it in items if it.implied_move_pct is not None]
        realized_vals = [it.avg_realized_move_pct for it in items if it.avg_realized_move_pct is not None]
        beat_vals = [it.beat_rate_pct for it in items if it.beat_rate_pct is not None]

        stats = WatchlistSummaryStats(
            total_tickers=len(items),
            upcoming_7d=upcoming_7d,
            upcoming_30d=upcoming_30d,
            avg_implied_move_pct=_avg_rounded(implied_vals, 1),
            avg_realized_move_pct=_avg_rounded(realized_vals, 1),
            avg_beat_rate_pct=_avg_rounded(beat_vals, 1),
        )

        return WatchlistSummaryResponse(
            as_of=today_et.isoformat(),
            quarters=quarters,
            watchlist=None,
            stats=stats,
            items=items,
        )
