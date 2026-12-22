"""
SEC EDGAR XBRL Bulk Frames aggregator for 5,000+ US equities.

Fetches official keyless US-GAAP cross-company frame snapshots
(`https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/{period}.json`)
to compute TTM/quarterly revenue, YoY revenue growth, profitability margins,
net income, and cash across the full US equity market in a handful of HTTP calls.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
import logging
import math
import time
from typing import Any, Callable

from app.db.cache import SQLiteCache
from app.services.memory import trim_process_memory
from app.services.sec_edgar import (
    TICKER_CIK_CACHE_KEY,
    TICKER_CIK_TTL_SECONDS,
    SecEdgarClient,
    _get_sec_http_session,
    get_sec_headers,
)

logger = logging.getLogger(__name__)

SEC_BULK_FUNDAMENTALS_CACHE_KEY = "sec:bulk_fundamentals"
SEC_BULK_FUNDAMENTALS_TTL_SECONDS = 24 * 3600  # 24 hours
SEC_FRAMES_URL_TEMPLATE = "https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/{period}.json"

_REVENUE_FRAME_TAGS: tuple[str, ...] = (
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "Revenues",
    "SalesRevenueNet",
    "InterestAndDividendIncomeOperating",
)


def _recent_quarter_periods(today: date | None = None) -> list[str]:
    """Return the 6 most recent calendar quarter frame labels (newest first), e.g. CY2026Q3..CY2025Q2."""
    d = today or date.today()
    cur_q = (d.month - 1) // 3 + 1
    # Start from the most recently completed quarter (cur_q - 1)
    y = d.year
    q = cur_q - 1
    if q <= 0:
        q = 4
        y -= 1
    out: list[str] = []
    for _ in range(6):
        out.append(f"CY{y}Q{q}")
        q -= 1
        if q <= 0:
            q = 4
            y -= 1
    return out


def _prev_year_period(period: str) -> str:
    """Convert 'CY2026Q3' -> 'CY2025Q3'."""
    if len(period) == 8 and period.startswith("CY") and period[6] == "Q":
        return f"CY{int(period[2:6]) - 1}{period[6:]}"
    return period


def _fetch_single_frame(tag: str, period: str, timeout: float = 12.0) -> dict[str, float]:
    """Fetch a single SEC XBRL frame and return `{cik_10d: value_usd}`."""
    url = SEC_FRAMES_URL_TEMPLATE.format(tag=tag, period=period)
    sess = _get_sec_http_session()
    try:
        resp = sess.get(url, headers=get_sec_headers(), timeout=timeout)
    except Exception as exc:
        logger.debug("SEC frame fetch error for %s/%s: %s", tag, period, exc)
        return {}
    try:
        if resp.status_code != 200:
            return {}
        try:
            payload = resp.json()
        except ValueError:
            return {}
        return parse_sec_frame_payload(payload if isinstance(payload, dict) else {})
    finally:
        resp.close()


def parse_sec_frame_payload(payload: dict[str, Any]) -> dict[str, float]:
    """Parse an SEC XBRL frame JSON payload into `{zero_padded_cik: val_usd}`."""
    rows = payload.get("data")
    if not isinstance(rows, list):
        return {}
    out: dict[str, float] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_cik = row.get("cik")
        raw_val = row.get("val")
        if raw_cik is None or raw_val is None or isinstance(raw_val, bool):
            continue
        try:
            cik_str = f"{int(raw_cik):010d}"
            val_f = float(raw_val)
        except (TypeError, ValueError):
            continue
        if math.isnan(val_f) or math.isinf(val_f):
            continue
        out[cik_str] = val_f
    return out


def build_bulk_fundamentals_from_frames(
    *,
    cik_to_tickers: dict[str, list[str]],
    rev_by_period: dict[str, dict[str, float]],
    ni_by_period: dict[str, dict[str, float]],
    gp_by_period: dict[str, dict[str, float]],
    op_by_period: dict[str, dict[str, float]],
    cash_by_cik: dict[str, float],
    annual_rev_by_cik: dict[str, float],
    annual_ni_by_cik: dict[str, float],
    quarter_periods: list[str],
) -> dict[str, dict[str, Any]]:
    """
    Pure, deterministic aggregator turning SEC XBRL frame maps into compact
    per-ticker fundamentals metrics (`q_rev`, `ttm_rev`, `ttm_ni`, `yoy`,
    `nm`, `gm`, `om`, `cash`, `trend`).
    """
    result: dict[str, dict[str, Any]] = {}
    all_ciks = (
        set(annual_rev_by_cik.keys())
        | set(annual_ni_by_cik.keys())
        | set(cash_by_cik.keys())
        | {cik for m in rev_by_period.values() for cik in m}
        | {cik for m in ni_by_period.values() for cik in m}
    )

    for cik in all_ciks:
        tickers = cik_to_tickers.get(cik)
        if not tickers:
            continue

        # Latest available quarterly revenue + same-quarter prior year for YoY %
        latest_q_period: str | None = None
        q_rev_usd: float | None = None
        for p in quarter_periods[:3]:
            v = rev_by_period.get(p, {}).get(cik)
            if v is not None and v > 0:
                latest_q_period = p
                q_rev_usd = v
                break

        yoy_pct: float | None = None
        if latest_q_period is not None and q_rev_usd is not None:
            prev_p = _prev_year_period(latest_q_period)
            prev_v = rev_by_period.get(prev_p, {}).get(cik)
            if prev_v is not None and abs(prev_v) >= 1_000_000.0:
                raw_yoy = (q_rev_usd - prev_v) / abs(prev_v) * 100.0
                if -99.9 <= raw_yoy <= 5000.0:
                    yoy_pct = round(raw_yoy, 1)

        # True 4-quarter TTM revenue & net income when available, else annual FY frame
        rev_4q_vals = [rev_by_period.get(p, {}).get(cik) for p in quarter_periods[:4]]
        if all(v is not None for v in rev_4q_vals):
            ttm_rev_usd: float | None = sum(v for v in rev_4q_vals if v is not None)
        else:
            ttm_rev_usd = annual_rev_by_cik.get(cik)

        ni_4q_vals = [ni_by_period.get(p, {}).get(cik) for p in quarter_periods[:4]]
        if all(v is not None for v in ni_4q_vals):
            ttm_ni_usd: float | None = sum(v for v in ni_4q_vals if v is not None)
        else:
            ttm_ni_usd = annual_ni_by_cik.get(cik)

        # Latest quarter Net Income, Gross Profit, Operating Income (aligned to latest_q_period if possible)
        search_periods = [latest_q_period, *quarter_periods[:3]] if latest_q_period else quarter_periods[:3]
        q_ni_usd: float | None = None
        q_gp_usd: float | None = None
        q_op_usd: float | None = None
        for p in search_periods:
            if not p:
                continue
            if q_ni_usd is None and cik in ni_by_period.get(p, {}):
                q_ni_usd = ni_by_period[p][cik]
            if q_gp_usd is None and cik in gp_by_period.get(p, {}):
                q_gp_usd = gp_by_period[p][cik]
            if q_op_usd is None and cik in op_by_period.get(p, {}):
                q_op_usd = op_by_period[p][cik]

        # Profitability margins
        nm_pct: float | None = None
        if ttm_rev_usd is not None and ttm_rev_usd > 0 and ttm_ni_usd is not None:
            raw_nm = ttm_ni_usd / ttm_rev_usd * 100.0
            if -500.0 <= raw_nm <= 200.0:
                nm_pct = round(raw_nm, 1)
        elif q_rev_usd is not None and q_rev_usd > 0 and q_ni_usd is not None:
            raw_nm = q_ni_usd / q_rev_usd * 100.0
            if -500.0 <= raw_nm <= 200.0:
                nm_pct = round(raw_nm, 1)

        gm_pct: float | None = None
        if q_rev_usd is not None and q_rev_usd > 0 and q_gp_usd is not None:
            raw_gm = q_gp_usd / q_rev_usd * 100.0
            if -200.0 <= raw_gm <= 100.0:
                gm_pct = round(raw_gm, 1)

        om_pct: float | None = None
        if q_rev_usd is not None and q_rev_usd > 0 and q_op_usd is not None:
            raw_om = q_op_usd / q_rev_usd * 100.0
            if -500.0 <= raw_om <= 150.0:
                om_pct = round(raw_om, 1)

        cash_usd = cash_by_cik.get(cik)

        trend: str | None = None
        if yoy_pct is not None:
            if yoy_pct >= 5.0:
                trend = "Expanding"
            elif yoy_pct <= -5.0:
                trend = "Contracting"
            else:
                trend = "Stable"

        entry: dict[str, Any] = {}
        if q_rev_usd is not None:
            entry["q_rev"] = round(q_rev_usd / 1_000_000.0, 1)
        if ttm_rev_usd is not None and ttm_rev_usd > 0:
            entry["ttm_rev"] = round(ttm_rev_usd / 1_000_000.0, 1)
        if ttm_ni_usd is not None:
            entry["ttm_ni"] = round(ttm_ni_usd / 1_000_000.0, 1)
        if yoy_pct is not None:
            entry["yoy"] = yoy_pct
        if nm_pct is not None:
            entry["nm"] = nm_pct
        if gm_pct is not None:
            entry["gm"] = gm_pct
        if om_pct is not None:
            entry["om"] = om_pct
        if cash_usd is not None and cash_usd >= 0:
            entry["cash"] = round(cash_usd / 1_000_000.0, 1)
        if trend is not None:
            entry["trend"] = trend

        if entry:
            for sym in tickers:
                result[sym] = entry

    return result


def warm_sec_bulk_fundamentals(
    cache: SQLiteCache,
    *,
    force_refresh: bool = False,
    today: date | None = None,
    frame_fetcher: Callable[[str, str], dict[str, float]] = _fetch_single_frame,
) -> int:
    """
    Fetch and cache bulk SEC EDGAR XBRL fundamentals across ~5,000 US equities (24h TTL).
    Polite concurrency (4 workers) respects SEC's 10 req/sec fair-access guideline.
    """
    if not force_refresh:
        existing = cache.get(SEC_BULK_FUNDAMENTALS_CACHE_KEY)
        if isinstance(existing, dict) and existing:
            return len(existing)

    # Load or fetch ticker -> CIK map
    ticker_cik_map = cache.get(TICKER_CIK_CACHE_KEY)
    if not isinstance(ticker_cik_map, dict) or not ticker_cik_map:
        ticker_cik_map = SecEdgarClient().fetch_ticker_cik_map()
        if ticker_cik_map:
            cache.set(TICKER_CIK_CACHE_KEY, ticker_cik_map, ttl_seconds=TICKER_CIK_TTL_SECONDS)

    cik_to_tickers: dict[str, list[str]] = {}
    for sym, meta in (ticker_cik_map or {}).items():
        if isinstance(meta, dict) and meta.get("cik"):
            cik = str(meta["cik"]).zfill(10)
            cik_to_tickers.setdefault(cik, []).append(str(sym).strip().upper())

    if not cik_to_tickers:
        return 0

    d = today or date.today()
    q_periods = _recent_quarter_periods(d)
    prev_yr_periods = [_prev_year_period(p) for p in q_periods[:3]]
    rev_periods = list(dict.fromkeys([*q_periods[:4], *prev_yr_periods]))
    annual_period = f"CY{d.year - 1}"
    cash_periods = [f"{p}I" for p in q_periods[:2]]

    jobs: list[tuple[str, str, str]] = []
    for p in rev_periods:
        for tag in _REVENUE_FRAME_TAGS:
            jobs.append(("rev", p, tag))
    for tag in _REVENUE_FRAME_TAGS:
        jobs.append(("ann_rev", annual_period, tag))
    for p in q_periods[:4]:
        jobs.append(("ni", p, "NetIncomeLoss"))
    jobs.append(("ann_ni", annual_period, "NetIncomeLoss"))
    for p in q_periods[:2]:
        jobs.append(("gp", p, "GrossProfit"))
        jobs.append(("op", p, "OperatingIncomeLoss"))
    for cp in cash_periods:
        jobs.append(("cash", cp, "CashAndCashEquivalentsAtCarryingValue"))

    rev_prio_by_period: dict[str, dict[str, tuple[int, float]]] = {}
    ann_rev_prio_by_cik: dict[str, tuple[int, float]] = {}
    ni_by_period: dict[str, dict[str, float]] = {}
    gp_by_period: dict[str, dict[str, float]] = {}
    op_by_period: dict[str, dict[str, float]] = {}
    annual_ni_by_cik: dict[str, float] = {}
    cash_prio_by_cik: dict[str, tuple[int, float]] = {}

    tag_priority = {tag: idx for idx, tag in enumerate(_REVENUE_FRAME_TAGS)}
    cash_priority = {cp: idx for idx, cp in enumerate(cash_periods)}

    # Low-memory 2-worker pool: merges each frame incrementally and releases raw dicts immediately
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="sec-frames") as pool:
        futs = {pool.submit(frame_fetcher, tag, period): (kind, period, tag) for kind, period, tag in jobs}
        for fut in as_completed(futs):
            kind, period, tag = futs[fut]
            try:
                frame_data = fut.result()
            except Exception as exc:
                logger.debug("SEC bulk frame job %s failed: %s", (kind, period, tag), exc)
                continue
            if not frame_data:
                continue

            if kind == "rev":
                prio = tag_priority.get(tag, 99)
                bucket = rev_prio_by_period.setdefault(period, {})
                for cik, val in frame_data.items():
                    prev = bucket.get(cik)
                    if prev is None or prio < prev[0]:
                        bucket[cik] = (prio, val)
            elif kind == "ann_rev":
                prio = tag_priority.get(tag, 99)
                for cik, val in frame_data.items():
                    prev = ann_rev_prio_by_cik.get(cik)
                    if prev is None or prio < prev[0]:
                        ann_rev_prio_by_cik[cik] = (prio, val)
            elif kind == "ni":
                ni_by_period[period] = frame_data
            elif kind == "ann_ni":
                annual_ni_by_cik = frame_data
            elif kind == "gp":
                gp_by_period[period] = frame_data
            elif kind == "op":
                op_by_period[period] = frame_data
            elif kind == "cash":
                prio = cash_priority.get(period, 99)
                for cik, val in frame_data.items():
                    prev = cash_prio_by_cik.get(cik)
                    if prev is None or prio < prev[0]:
                        cash_prio_by_cik[cik] = (prio, val)

    rev_by_period = {p: {cik: val for cik, (_, val) in m.items()} for p, m in rev_prio_by_period.items()}
    annual_rev_by_cik = {cik: val for cik, (_, val) in ann_rev_prio_by_cik.items()}
    cash_by_cik = {cik: val for cik, (_, val) in cash_prio_by_cik.items()}
    del rev_prio_by_period, ann_rev_prio_by_cik, cash_prio_by_cik

    t0 = time.monotonic()
    bulk_map = build_bulk_fundamentals_from_frames(
        cik_to_tickers=cik_to_tickers,
        rev_by_period=rev_by_period,
        ni_by_period=ni_by_period,
        gp_by_period=gp_by_period,
        op_by_period=op_by_period,
        cash_by_cik=cash_by_cik,
        annual_rev_by_cik=annual_rev_by_cik,
        annual_ni_by_cik=annual_ni_by_cik,
        quarter_periods=q_periods,
    )
    count = len(bulk_map)
    if bulk_map:
        cache.set(SEC_BULK_FUNDAMENTALS_CACHE_KEY, bulk_map, ttl_seconds=SEC_BULK_FUNDAMENTALS_TTL_SECONDS)
    logger.info("Aggregated SEC EDGAR bulk fundamentals for %d tickers in %.2fs", count, time.monotonic() - t0)
    del bulk_map, rev_by_period, ni_by_period, gp_by_period, op_by_period, cash_by_cik, annual_rev_by_cik, annual_ni_by_cik, cik_to_tickers, ticker_cik_map
    trim_process_memory()
    return count
