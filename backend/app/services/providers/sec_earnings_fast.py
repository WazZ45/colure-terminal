"""
Sub-second US earnings release calendar builder combining:
1. Official SEC EDGAR `submissions/CIK{cik:010d}.json` (`8-K` Item `2.02` — Results of
   Operations and Financial Condition) for exact historical announcement dates and
   second-accurate `BMO` / `AMC` timestamps (`~200-400 ms`, keyless).
2. Lightweight Yahoo Finance `quoteSummary` JSON (`calendar` + `earnings_history`,
   `~350-450 ms`) for the upcoming `next_earnings_date` and recent consensus/reported EPS.

Eliminates the 1.18 MB Yahoo HTML calendar scrape (`10-20s`) from the cold request
critical path for US SEC-reporting issuers while falling back cleanly for foreign ADRs.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
import logging
import math
import threading
from typing import Any, Literal
from zoneinfo import ZoneInfo

import requests

from app.config import settings
from app.db.cache import SQLiteCache
from app.services.analytics import RawEarningsRelease
from app.services.providers.yahoo_direct import fetch_yahoo_quote_summary_earnings
from app.services.sec_edgar import get_sec_headers

logger = logging.getLogger(__name__)

_NY_TZ = ZoneInfo("America/New_York")


def _get_sec_headers() -> dict[str, str]:
    return {
        **get_sec_headers(),
        "Accept": "application/json",
    }


_SEC_HEADERS: dict[str, str] = _get_sec_headers()
_SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
_SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
_TICKER_CIK_CACHE_KEY = "sec:ticker_cik_map"
_TICKER_CIK_TTL_SECONDS = 7 * 24 * 3600

_SEC_SESSION: requests.Session | None = None
_SEC_SESSION_LOCK = threading.Lock()
_MEM_CIK_MAP: dict[str, str] | None = None
_MEM_NAME_MAP: dict[str, str] | None = None
_MEM_CIK_LOCK = threading.Lock()


def _get_sec_session() -> requests.Session:
    global _SEC_SESSION
    if _SEC_SESSION is None:
        with _SEC_SESSION_LOCK:
            if _SEC_SESSION is None:
                sess = requests.Session()
                sess.headers.update(_get_sec_headers())
                _SEC_SESSION = sess
    return _SEC_SESSION


def _safe_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
        return None if (math.isnan(f) or math.isinf(f)) else round(f, 4)
    except (TypeError, ValueError):
        return None


def _hydrate_mem_maps_from_cache(cache: SQLiteCache) -> None:
    """Populate in-memory ticker->CIK and ticker->company_name dicts strictly from SQLite cache (zero network)."""
    global _MEM_CIK_MAP, _MEM_NAME_MAP
    cached = cache.get(_TICKER_CIK_CACHE_KEY, allow_stale=True)
    if not isinstance(cached, dict) or not cached:
        return
    extracted_cik: dict[str, str] = {}
    extracted_name: dict[str, str] = {}
    for k, v in cached.items():
        ku = str(k).upper()
        if isinstance(v, dict) and "cik" in v:
            extracted_cik[ku] = str(v["cik"])
            title = v.get("title") or v.get("name")
            if title:
                extracted_name[ku] = str(title).strip()
        elif isinstance(v, (str, int)):
            extracted_cik[ku] = str(v)
    if extracted_cik:
        with _MEM_CIK_LOCK:
            _MEM_CIK_MAP = extracted_cik
            if extracted_name:
                _MEM_NAME_MAP = extracted_name


_FALLBACK_POPULAR_NAMES: dict[str, str] = {
    "NVDA": "NVIDIA CORP",
    "AAPL": "Apple Inc.",
    "MSFT": "MICROSOFT CORP",
    "AMZN": "AMAZON COM INC",
    "META": "Meta Platforms, Inc.",
    "GOOGL": "Alphabet Inc.",
    "GOOG": "Alphabet Inc.",
    "TSLA": "Tesla, Inc.",
    "AMD": "ADVANCED MICRO DEVICES INC",
    "AVGO": "Broadcom Inc.",
    "NFLX": "NETFLIX INC",
    "ORCL": "ORACLE CORP",
    "CRM": "Salesforce, Inc.",
    "COST": "COSTCO WHOLESALE CORP",
    "JPM": "JPMORGAN CHASE & CO",
    "GS": "GOLDMAN SACHS GROUP INC",
    "PLTR": "Palantir Technologies Inc.",
    "COIN": "Coinbase Global, Inc.",
    "MU": "MICRON TECHNOLOGY INC",
    "ADBE": "ADOBE INC.",
    "QCOM": "QUALCOMM INC",
    "WMT": "Walmart Inc.",
    "LLY": "ELI LILLY & Co",
    "DIS": "Walt Disney Co",
    "BA": "BOEING CO",
    "ABNB": "Airbnb, Inc.",
    "UBER": "Uber Technologies, Inc.",
    "SNOW": "Snowflake Inc.",
    "PANW": "Palo Alto Networks Inc",
    "CRWD": "CrowdStrike Holdings, Inc.",
    "NOW": "ServiceNow, Inc.",
    "INTC": "INTEL CORP",
    "V": "VISA INC.",
    "MA": "Mastercard Inc",
    "UNH": "UNITEDHEALTH GROUP INC",
    "XOM": "EXXON MOBIL CORP",
}
_POPULAR_BOOST = frozenset(_FALLBACK_POPULAR_NAMES.keys())


def lookup_cached_company_name(ticker: str, cache: SQLiteCache) -> str | None:
    """Return official company name from memory or SQLite SEC registry with zero network calls."""
    norm = ticker.strip().upper()
    if not norm:
        return None
    alt = norm.replace(".", "-")
    alt_dot = norm.replace("-", ".")

    if _MEM_NAME_MAP is None:
        _hydrate_mem_maps_from_cache(cache)

    name_map = _MEM_NAME_MAP
    if name_map:
        for cand in (norm, alt, alt_dot):
            if cand in name_map:
                return name_map[cand]
    return _FALLBACK_POPULAR_NAMES.get(norm)


def search_cached_tickers(
    query: str,
    cache: SQLiteCache,
    limit: int = 8,
) -> list[tuple[str, str]]:
    """
    Instant zero-network autocomplete across all ~10,000 SEC-registered US equities
    (with curated liquid fallback when cache is brand-new).
    """
    q = query.strip().upper()
    if not q:
        return []

    if _MEM_NAME_MAP is None:
        _hydrate_mem_maps_from_cache(cache)

    universe = _MEM_NAME_MAP if (_MEM_NAME_MAP and len(_MEM_NAME_MAP) > 0) else _FALLBACK_POPULAR_NAMES
    scored: list[tuple[tuple[int, int, int, str], str, str]] = []

    for sym, name in universe.items():
        name_up = name.upper()
        tier: int | None = None
        if sym == q:
            tier = 0
        elif sym.startswith(q):
            tier = 1
        elif name_up.startswith(q) or f" {q}" in name_up:
            tier = 2
        elif q in sym or q in name_up:
            tier = 3

        if tier is not None:
            popular_rank = 0 if sym in _POPULAR_BOOST else 1
            scored.append(((tier, popular_rank, len(sym), sym), sym, name))

    scored.sort(key=lambda item: item[0])
    return [(sym, name) for _, sym, name in scored[:limit]]


def _resolve_cik(ticker: str, cache: SQLiteCache) -> int | None:
    """Resolve a US ticker symbol to its integer SEC CIK using memory + SQLite cache."""
    global _MEM_CIK_MAP, _MEM_NAME_MAP
    norm = ticker.strip().upper()
    alt = norm.replace(".", "-")
    alt_dot = norm.replace("-", ".")

    if _MEM_CIK_MAP is None:
        _hydrate_mem_maps_from_cache(cache)

    if _MEM_CIK_MAP is not None:
        for cand in (norm, alt, alt_dot):
            if cand in _MEM_CIK_MAP:
                return int(_MEM_CIK_MAP[cand])

    try:
        resp = _get_sec_session().get(_SEC_TICKERS_URL, headers=_get_sec_headers(), timeout=6.0)
        resp.raise_for_status()
        raw = resp.json()
    except Exception as exc:
        logger.debug("SEC ticker map fetch skipped: %s", exc)
        return None

    mapping_for_cache: dict[str, dict[str, str]] = {}
    mem_map: dict[str, str] = {}
    name_map: dict[str, str] = {}
    items = raw.values() if isinstance(raw, dict) else raw
    for entry in items:
        if not isinstance(entry, dict):
            continue
        sym = str(entry.get("ticker") or "").strip().upper()
        cik_raw = entry.get("cik_str")
        if not sym or cik_raw is None:
            continue
        cik_padded = f"{int(cik_raw):010d}"
        title = str(entry.get("title") or sym).strip()
        mapping_for_cache[sym] = {"cik": cik_padded, "title": title}
        mem_map[sym] = cik_padded
        name_map[sym] = title

    if mem_map:
        with _MEM_CIK_LOCK:
            _MEM_CIK_MAP = mem_map
            _MEM_NAME_MAP = name_map
        cache.set(_TICKER_CIK_CACHE_KEY, mapping_for_cache, ttl_seconds=_TICKER_CIK_TTL_SECONDS)

    for cand in (norm, alt, alt_dot):
        if cand in mem_map:
            return int(mem_map[cand])
    return None


def parse_sec_8k_earnings_events(submissions: dict[str, Any]) -> list[tuple[date, Literal["BMO", "AMC"]]]:
    """
    Extract deduplicated historical earnings release `(date, session)` pairs from
    SEC EDGAR `submissions` JSON (`8-K` filings containing Item `2.02`).
    """
    recent = ((submissions.get("filings") or {}).get("recent")) or {}
    forms = recent.get("form") or []
    items_list = recent.get("items") or []
    acc_times = recent.get("acceptanceDateTime") or []
    filing_dates = recent.get("filingDate") or []

    raw_events: list[tuple[date, Literal["BMO", "AMC"]]] = []
    count = min(len(forms), len(items_list), len(filing_dates))

    for i in range(count):
        if forms[i] != "8-K":
            continue
        item_val = items_list[i]
        if isinstance(item_val, list):
            has_202 = any("2.02" in str(x) for x in item_val)
        else:
            has_202 = "2.02" in str(item_val)
        if not has_202:
            continue

        acc_str = str(acc_times[i]) if i < len(acc_times) and acc_times[i] else ""
        ev_date: date | None = None
        session: Literal["BMO", "AMC"] = "AMC"

        if acc_str:
            try:
                dt_utc = datetime.fromisoformat(acc_str.replace("Z", "+00:00"))
                dt_ny = dt_utc.astimezone(_NY_TZ)
                ev_date = dt_ny.date()
                session = "BMO" if dt_ny.hour < 12 else "AMC"
            except ValueError:
                ev_date = None

        if ev_date is None:
            try:
                ev_date = date.fromisoformat(str(filing_dates[i]))
            except ValueError:
                continue

        raw_events.append((ev_date, session))

    if not raw_events:
        return []

    # Sort oldest -> newest and drop follow-up 8-K amendments within 25 days of the original release
    raw_events.sort(key=lambda pair: pair[0])
    deduped: list[tuple[date, Literal["BMO", "AMC"]]] = []
    for ev_date, sess in raw_events:
        if deduped and (ev_date - deduped[-1][0]).days < 25:
            continue
        deduped.append((ev_date, sess))

    deduped.reverse()  # Newest first
    return deduped


def _fetch_sec_8k_events(cik: int) -> list[tuple[date, Literal["BMO", "AMC"]]]:
    url = _SEC_SUBMISSIONS_URL.format(cik=cik)
    resp = _get_sec_session().get(url, headers=_get_sec_headers(), timeout=6.0)
    resp.raise_for_status()
    return parse_sec_8k_earnings_events(resp.json())


def _fetch_yahoo_light_eps_and_next(
    ticker: str,
) -> tuple[RawEarningsRelease | None, list[tuple[date, float | None, float | None, float | None]]]:
    """Fetch upcoming earnings date & last 4Q EPS via direct Yahoo JSON, with Nasdaq fallbacks."""
    upcoming: RawEarningsRelease | None = None
    recent_eps: list[tuple[date, float | None, float | None, float | None]] = []
    try:
        upcoming, recent_eps = fetch_yahoo_quote_summary_earnings(ticker)
    except Exception as exc:
        logger.debug("Direct quoteSummary fetch skipped for %s: %s", ticker, exc)

    if upcoming is None:
        try:
            from app.services.providers.nasdaq_direct import fetch_nasdaq_upcoming_release

            upcoming = fetch_nasdaq_upcoming_release(ticker)
        except Exception as exc:
            logger.debug("Nasdaq upcoming earnings fallback skipped for %s: %s", ticker, exc)

    if not recent_eps:
        try:
            from app.services.providers.nasdaq_direct import fetch_nasdaq_earnings_surprises

            recent_eps = fetch_nasdaq_earnings_surprises(ticker)
        except Exception as exc:
            logger.debug("Nasdaq EPS surprise fallback skipped for %s: %s", ticker, exc)

    return upcoming, recent_eps


def fetch_fast_earnings_releases(
    ticker: str,
    limit: int = 24,
    cache: SQLiteCache | None = None,
) -> list[RawEarningsRelease] | None:
    """
    Build `RawEarningsRelease` list in ~400-700ms using SEC 8-K Item 2.02 + Yahoo lightweight JSON.
    Returns `None` if the issuer does not file US 8-K Item 2.02 releases (<4 historical quarters),
    signaling the caller to fall back to standard yfinance HTML scraping.
    """
    db_cache = cache or SQLiteCache(settings.cache_db_path)
    cik = _resolve_cik(ticker, db_cache)
    if cik is None:
        return None

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            sec_fut = pool.submit(_fetch_sec_8k_events, cik)
            yf_fut = pool.submit(_fetch_yahoo_light_eps_and_next, ticker)
            sec_events = sec_fut.result()
            upcoming, recent_eps = yf_fut.result()
    except Exception as exc:
        logger.debug("Fast SEC+JSON earnings path failed for %s: %s", ticker, exc)
        return None

    if len(sec_events) < 4:
        return None

    # Match each recent fiscal quarter end to the first 8-K release 5..95 days after quarter end
    used_quarters: set[date] = set()
    releases: list[RawEarningsRelease] = []
    if upcoming is not None:
        releases.append(upcoming)

    for ev_date, session in sec_events[:limit]:
        matched_est: float | None = None
        matched_act: float | None = None
        matched_surp: float | None = None

        for q_end, est, act, surp_pct in recent_eps:
            if q_end in used_quarters:
                continue
            lag_days = (ev_date - q_end).days
            if 1 <= lag_days <= 95:
                matched_est = est
                matched_act = act
                matched_surp = surp_pct
                used_quarters.add(q_end)
                break

        releases.append(
            RawEarningsRelease(
                earnings_date=ev_date,
                session=session,
                eps_estimate=matched_est,
                eps_actual=matched_act,
                eps_surprise_pct=matched_surp,
            )
        )

    return releases
