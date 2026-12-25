"""Multi-watchlist CRUD & zero-network cached earnings enrichment service."""

from __future__ import annotations

from datetime import date, datetime, timezone
import re
from typing import Any

from app.db.user_store import (
    DefaultWatchlistDeleteError,
    UserStore,
    WatchlistLimitError,
)
from app.models.watchlists import (
    AddWatchlistItemRequest,
    AddWatchlistItemResponse,
    DeleteWatchlistItemResponse,
    DeleteWatchlistResponse,
    ReorderWatchlistResponse,
    UpdateWatchlistItemRequest,
    UpdateWatchlistItemResponse,
    WatchlistItemPublic,
    WatchlistListResponse,
    WatchlistMeta,
    WatchlistPublic,
    WatchlistResponse,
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
MAX_WATCHLISTS_PER_USER = 10
MAX_ITEMS_PER_WATCHLIST = 50
MAX_WATCHLIST_NAME_LEN = 48
MAX_ITEM_NOTE_LEN = 240


class WatchlistServiceError(Exception):
    """Domain exception carrying an HTTP status code and safe user-facing message."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def validate_watchlist_name(raw_name: str) -> str:
    cleaned = str(raw_name or "").strip()
    if not cleaned:
        raise WatchlistServiceError(400, "Watchlist name cannot be empty.")
    if len(cleaned) > MAX_WATCHLIST_NAME_LEN:
        raise WatchlistServiceError(
            400,
            f"Watchlist name must be {MAX_WATCHLIST_NAME_LEN} characters or fewer.",
        )
    return cleaned


def validate_ticker(raw_ticker: str) -> str:
    sym = str(raw_ticker or "").strip().upper()
    if not sym or ".." in sym or not TICKER_RE.fullmatch(sym):
        raise WatchlistServiceError(400, "Invalid ticker symbol.")
    return sym


def validate_note(raw_note: str) -> str:
    cleaned = str(raw_note or "").strip()
    if len(cleaned) > MAX_ITEM_NOTE_LEN:
        raise WatchlistServiceError(
            400,
            f"Note must be {MAX_ITEM_NOTE_LEN} characters or fewer.",
        )
    return cleaned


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
    """Orchestrates multi-watchlist persistence and fast cache-only summary enrichment."""

    def __init__(
        self,
        *,
        store: UserStore | None = None,
        earnings_service: EarningsService,
    ) -> None:
        self.store = store
        self.earnings_service = earnings_service

    def _require_store(self) -> UserStore:
        if self.store is None:
            raise RuntimeError("UserStore is not configured.")
        return self.store

    # ------------------------------------------------------------------
    # CRUD operations
    # ------------------------------------------------------------------

    def list_watchlists(self, user_id: str) -> WatchlistListResponse:
        rows = self._require_store().list_watchlists_with_tickers(user_id, _utc_now_iso())
        return WatchlistListResponse(
            watchlists=[WatchlistPublic.model_validate(row) for row in rows]
        )

    def create_watchlist(self, user_id: str, name: str) -> WatchlistResponse:
        clean_name = validate_watchlist_name(name)
        try:
            created = self._require_store().create_watchlist(
                user_id=user_id,
                name=clean_name,
                now_iso=_utc_now_iso(),
                max_watchlists=MAX_WATCHLISTS_PER_USER,
            )
        except WatchlistLimitError as exc:
            raise WatchlistServiceError(400, str(exc)) from exc
        return WatchlistResponse(watchlist=WatchlistPublic.model_validate(created))

    def rename_watchlist(self, user_id: str, watchlist_id: str, name: str) -> WatchlistResponse:
        clean_name = validate_watchlist_name(name)
        updated = self._require_store().rename_watchlist(
            user_id=user_id,
            watchlist_id=watchlist_id,
            name=clean_name,
            now_iso=_utc_now_iso(),
        )
        if updated is None:
            raise WatchlistServiceError(404, "Watchlist not found.")
        return WatchlistResponse(watchlist=WatchlistPublic.model_validate(updated))

    def delete_watchlist(self, user_id: str, watchlist_id: str) -> DeleteWatchlistResponse:
        try:
            deleted = self._require_store().delete_watchlist(user_id=user_id, watchlist_id=watchlist_id)
        except DefaultWatchlistDeleteError as exc:
            raise WatchlistServiceError(400, str(exc)) from exc
        if not deleted:
            raise WatchlistServiceError(404, "Watchlist not found.")
        return DeleteWatchlistResponse(deleted=True, id=watchlist_id)

    def add_item(
        self,
        user_id: str,
        watchlist_id: str,
        req: AddWatchlistItemRequest,
    ) -> AddWatchlistItemResponse:
        sym = validate_ticker(req.ticker)
        clean_note = validate_note(req.note)
        note_explicitly_set = "note" in req.model_fields_set
        try:
            result = self._require_store().add_watchlist_item(
                user_id=user_id,
                watchlist_id=watchlist_id,
                ticker=sym,
                note=clean_note,
                now_iso=_utc_now_iso(),
                update_note_if_exists=note_explicitly_set,
                max_items=MAX_ITEMS_PER_WATCHLIST,
            )
        except WatchlistLimitError as exc:
            raise WatchlistServiceError(400, str(exc)) from exc
        if result is None:
            raise WatchlistServiceError(404, "Watchlist not found.")
        item_dict, tickers = result
        return AddWatchlistItemResponse(
            item=WatchlistItemPublic.model_validate(item_dict),
            tickers=tickers,
        )

    def update_item(
        self,
        user_id: str,
        watchlist_id: str,
        raw_ticker: str,
        req: UpdateWatchlistItemRequest,
    ) -> UpdateWatchlistItemResponse:
        sym = validate_ticker(raw_ticker)
        clean_note = validate_note(req.note) if req.note is not None else None
        if req.position is not None and req.position < 0:
            raise WatchlistServiceError(400, "Position must be a non-negative integer.")
        updated = self._require_store().update_watchlist_item(
            user_id=user_id,
            watchlist_id=watchlist_id,
            ticker=sym,
            note=clean_note,
            position=req.position,
            now_iso=_utc_now_iso(),
        )
        if updated is None:
            raise WatchlistServiceError(404, "Watchlist or ticker item not found.")
        return UpdateWatchlistItemResponse(item=WatchlistItemPublic.model_validate(updated))

    def delete_item(
        self,
        user_id: str,
        watchlist_id: str,
        raw_ticker: str,
    ) -> DeleteWatchlistItemResponse:
        sym = validate_ticker(raw_ticker)
        tickers = self._require_store().delete_watchlist_item(
            user_id=user_id,
            watchlist_id=watchlist_id,
            ticker=sym,
            now_iso=_utc_now_iso(),
        )
        if tickers is None:
            raise WatchlistServiceError(404, "Watchlist or ticker item not found.")
        return DeleteWatchlistItemResponse(deleted=True, ticker=sym, tickers=tickers)

    def reorder_items(
        self,
        user_id: str,
        watchlist_id: str,
        raw_tickers: list[str],
    ) -> ReorderWatchlistResponse:
        tickers = self._require_store().reorder_watchlist_items(
            user_id=user_id,
            watchlist_id=watchlist_id,
            ordered_tickers=raw_tickers,
            now_iso=_utc_now_iso(),
        )
        if tickers is None:
            raise WatchlistServiceError(404, "Watchlist not found.")
        return ReorderWatchlistResponse(tickers=tickers)

    # ------------------------------------------------------------------
    # Zero-network cache-only enriched earnings summary
    # ------------------------------------------------------------------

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
        candidate_keys: list[str] = [
            f"upcoming:d60:w{len(DEFAULT_WATCHLIST)}",
            f"upcoming:d90:w{len(DEFAULT_WATCHLIST)}",
            f"upcoming:d120:w{len(DEFAULT_WATCHLIST)}",
        ]
        try:
            for key in cache.list_keys_by_prefix("upcoming:"):
                if key not in candidate_keys:
                    candidate_keys.append(key)
        except Exception:
            pass

        upcoming_map: dict[str, tuple[str, str | None]] = {}
        for key in candidate_keys:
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
        note: str,
        position: int,
        added_at: str,
        quarters: int,
        today_et: date,
        upcoming_map: dict[str, tuple[str, str | None]],
    ) -> WatchlistSummaryItem:
        cache = self.earnings_service.cache

        # 1. Single-ticker SQLite json_extract (~150 bytes, zero multi-MB directory parse)
        dir_entry: dict[str, Any] = {}
        getter = getattr(cache, "get_json_field", None)
        if callable(getter):
            raw_dir = getter(MARKET_DIRECTORY_CACHE_KEY, ticker, allow_stale=True)
            if isinstance(raw_dir, dict):
                dir_entry = raw_dir

        # 2. Cached earnings report for requested quarters bucket (allow stale, zero network)
        report_payload, _ = cache.get_with_meta(f"earnings:{ticker}:q{quarters}")
        has_cached_study = isinstance(report_payload, dict)
        report = report_payload if has_cached_study else {}

        summary = report.get("summary") if isinstance(report.get("summary"), dict) else {}
        oi = report.get("options_implied") if isinstance(report.get("options_implied"), dict) else {}

        # Company name priority: cached report -> Nasdaq directory -> SEC cached name map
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

        # Next earnings date & session: merge cached upcoming map + options_implied.next_earnings_date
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

        # Earnings & options metrics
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
            note=note,
            position=position,
            added_at=added_at,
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

    def _build_summary_response(
        self,
        *,
        watchlist_meta: WatchlistMeta | None,
        entries: list[dict[str, Any]],
        quarters: int,
    ) -> WatchlistSummaryResponse:
        now_et = us_market_now()
        today_et = now_et.date()
        upcoming_map = self._load_cached_upcoming_map(now_et)

        items: list[WatchlistSummaryItem] = []
        for idx, entry in enumerate(entries):
            items.append(
                self._enrich_item(
                    ticker=str(entry["ticker"]),
                    note=str(entry.get("note") or ""),
                    position=int(entry.get("position", idx)),
                    added_at=str(entry.get("added_at") or ""),
                    quarters=quarters,
                    today_et=today_et,
                    upcoming_map=upcoming_map,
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
            watchlist=watchlist_meta,
            stats=stats,
            items=items,
        )

    def get_watchlist_summary(
        self,
        *,
        user_id: str,
        watchlist_id: str,
        quarters: int = 12,
    ) -> WatchlistSummaryResponse:
        wl = self._require_store().get_watchlist(user_id, watchlist_id)
        if wl is None:
            raise WatchlistServiceError(404, "Watchlist not found.")
        meta = WatchlistMeta(
            id=wl["id"],
            name=wl["name"],
            is_default=wl["is_default"],
            position=wl["position"],
            item_count=wl["item_count"],
            created_at=wl["created_at"],
            updated_at=wl["updated_at"],
        )
        return self._build_summary_response(
            watchlist_meta=meta,
            entries=wl["items"],
            quarters=quarters,
        )

    def get_guest_summary(
        self,
        *,
        raw_tickers: str,
        quarters: int = 12,
    ) -> WatchlistSummaryResponse:
        sanitized = parse_guest_tickers(raw_tickers, max_items=MAX_ITEMS_PER_WATCHLIST)
        entries = [
            {
                "ticker": sym,
                "note": "",
                "position": idx,
                "added_at": "",
            }
            for idx, sym in enumerate(sanitized)
        ]
        return self._build_summary_response(
            watchlist_meta=None,
            entries=entries,
            quarters=quarters,
        )
