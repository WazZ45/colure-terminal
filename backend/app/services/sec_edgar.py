"""
SEC EDGAR US-GAAP XBRL fundamentals parser, HTTP client, and caching service.

Uses official public SEC EDGAR endpoints (keyless, requires descriptive User-Agent):
- Ticker -> CIK registry: https://www.sec.gov/files/company_tickers.json (cached 7 days)
- Company XBRL facts:     https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json (cached 24 hours)

Pure XBRL parser functions separate standalone single-quarter filings (70..115 days)
from full-year 10-K filings (330..385 days), deduplicate restated filings by keeping
the most recently filed observation per period end, derive standalone Q4 values from
10-K minus (Q1 + Q2 + Q3) so consecutive quarterly histories have zero Q4 gaps, and
compute YoY revenue growth and profitability margins.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import logging
import math
import os
import re
import socket
import threading
from typing import Any, Callable, Literal, Protocol

import requests
import urllib3.util.connection as urllib3_cn

# Enforce IPv4 in urllib3/requests to prevent 17-21s Windows IPv6 SYN timeouts on SEC hosts
urllib3_cn.allowed_gai_family = lambda: socket.AF_INET

from app.config import settings
from app.db.cache import SQLiteCache
from app.models.fundamentals import (
    FundamentalQuarter,
    FundamentalsResponse,
    FundamentalsSummary,
)

logger = logging.getLogger(__name__)

DEFAULT_CONTACT_EMAIL = "contact@colureterminal.com"


def get_sec_user_agent() -> str:
    """Return an SEC EDGAR Fair Access-compliant User-Agent header value."""
    configured = os.getenv("SEC_USER_AGENT", "").strip()
    if configured:
        return configured
    contact_email = os.getenv("CONTACT_EMAIL", "").strip() or DEFAULT_CONTACT_EMAIL
    return f"Colure/1.0 ({contact_email})"


def get_sec_headers() -> dict[str, str]:
    """Build request headers for SEC EDGAR endpoints with a dynamic User-Agent."""
    return {
        "User-Agent": get_sec_user_agent(),
        "Accept-Encoding": "gzip, deflate",
    }


SEC_HEADERS: dict[str, str] = get_sec_headers()

SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_COMPANY_FACTS_URL_TEMPLATE = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"

TICKER_CIK_CACHE_KEY = "sec:ticker_cik_map"
TICKER_CIK_TTL_SECONDS = 7 * 24 * 3600  # 7 days
FUNDAMENTALS_TTL_SECONDS = 24 * 3600  # 24 hours

TICKER_PATTERN = re.compile(r"^[A-Z0-9.\-]{1,10}$")

# Ordered XBRL tag priority per metric (US-GAAP primary, IFRS fallback)
US_GAAP_REVENUE_TAGS: tuple[str, ...] = (
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "Revenues",
    "SalesRevenueNet",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "InterestAndDividendIncomeOperating",
    "RevenuesNetOfInterestExpense",
)
IFRS_REVENUE_TAGS: tuple[str, ...] = (
    "Revenue",
    "RevenueFromContractsWithCustomers",
)

US_GAAP_NET_INCOME_TAGS: tuple[str, ...] = (
    "NetIncomeLoss",
    "ProfitLoss",
)
IFRS_NET_INCOME_TAGS: tuple[str, ...] = (
    "ProfitLoss",
    "ProfitLossAttributableToOwnersOfParent",
)

US_GAAP_GROSS_PROFIT_TAGS: tuple[str, ...] = ("GrossProfit",)
IFRS_GROSS_PROFIT_TAGS: tuple[str, ...] = ("GrossProfit",)

US_GAAP_OPERATING_INCOME_TAGS: tuple[str, ...] = ("OperatingIncomeLoss",)
IFRS_OPERATING_INCOME_TAGS: tuple[str, ...] = ("ProfitLossFromOperatingActivities",)

_QUARTER_MIN_DAYS = 70
_QUARTER_MAX_DAYS = 115
_FY_MIN_DAYS = 330
_FY_MAX_DAYS = 385
_YOY_MIN_DAYS = 330
_YOY_MAX_DAYS = 400

_QUARTERLY_FORMS = frozenset({"10-Q", "10-Q/A", "6-K"})
_ANNUAL_FORMS = frozenset({"10-K", "10-K/A", "20-F", "20-F/A"})
_ALLOWED_FORMS = _QUARTERLY_FORMS | _ANNUAL_FORMS


class FundamentalsNotFoundError(ValueError):
    """Raised when a ticker is unknown to SEC EDGAR or has no usable XBRL facts."""


class SecEdgarUnavailableError(RuntimeError):
    """Raised when SEC EDGAR upstream endpoints cannot be reached or return an error."""


class SecEdgarClientProtocol(Protocol):
    """Injectable protocol for fetching SEC EDGAR ticker mappings and company XBRL facts."""

    def fetch_ticker_cik_map(self) -> dict[str, dict[str, str]]: ...

    def fetch_company_facts(self, cik: str) -> dict[str, Any]: ...


_SEC_HTTP_SESSION: requests.Session | None = None
_SEC_HTTP_LOCK = threading.Lock()


def _get_sec_http_session() -> requests.Session:
    global _SEC_HTTP_SESSION
    if _SEC_HTTP_SESSION is None:
        with _SEC_HTTP_LOCK:
            if _SEC_HTTP_SESSION is None:
                sess = requests.Session()
                sess.headers.update(get_sec_headers())
                _SEC_HTTP_SESSION = sess
    return _SEC_HTTP_SESSION


class SecEdgarClient:
    """Thin IPv4 Keep-Alive HTTP client for public SEC EDGAR JSON APIs (keyless, User-Agent compliant)."""

    def __init__(self, timeout: float = 10.0) -> None:
        self.timeout = timeout

    def fetch_ticker_cik_map(self) -> dict[str, dict[str, str]]:
        try:
            resp = _get_sec_http_session().get(
                SEC_TICKERS_URL,
                headers=get_sec_headers(),
                timeout=self.timeout,
            )
            resp.raise_for_status()
            raw = resp.json()
        except requests.RequestException as exc:
            raise SecEdgarUnavailableError(f"Failed to fetch SEC ticker registry: {exc}") from exc
        except ValueError as exc:
            raise SecEdgarUnavailableError(f"Malformed JSON from SEC ticker registry: {exc}") from exc

        return normalize_ticker_cik_payload(raw)

    def fetch_company_facts(self, cik: str) -> dict[str, Any]:
        try:
            cik_int = int(cik)
        except (TypeError, ValueError) as exc:
            raise FundamentalsNotFoundError(f"Invalid SEC CIK: '{cik}'") from exc

        url = SEC_COMPANY_FACTS_URL_TEMPLATE.format(cik=cik_int)
        try:
            resp = _get_sec_http_session().get(
                url,
                headers=get_sec_headers(),
                timeout=self.timeout,
            )
            if resp.status_code == 404:
                raise FundamentalsNotFoundError(f"No SEC EDGAR XBRL facts found for CIK {cik_int:010d}.")
            resp.raise_for_status()
            payload = resp.json()
        except FundamentalsNotFoundError:
            raise
        except requests.RequestException as exc:
            raise SecEdgarUnavailableError(f"Failed to fetch SEC XBRL facts for CIK {cik_int:010d}: {exc}") from exc
        except ValueError as exc:
            raise SecEdgarUnavailableError(f"Malformed XBRL JSON for CIK {cik_int:010d}: {exc}") from exc

        if not isinstance(payload, dict):
            raise SecEdgarUnavailableError(f"Unexpected XBRL payload format for CIK {cik_int:010d}.")
        return payload


def normalize_ticker_cik_payload(raw: Any) -> dict[str, dict[str, str]]:
    """Normalize SEC's ``company_tickers.json`` payload into ``{TICKER: {cik, title}}``."""
    if not isinstance(raw, dict):
        raise SecEdgarUnavailableError("Unexpected SEC company_tickers.json structure.")

    mapping: dict[str, dict[str, str]] = {}
    for entry in raw.values():
        if not isinstance(entry, dict):
            continue
        raw_ticker = entry.get("ticker")
        raw_cik = entry.get("cik_str")
        if not raw_ticker or raw_cik is None:
            continue
        try:
            cik_padded = f"{int(raw_cik):010d}"
        except (TypeError, ValueError):
            continue
        ticker_key = str(raw_ticker).strip().upper()
        title = str(entry.get("title") or ticker_key).strip()
        if ticker_key:
            mapping[ticker_key] = {"cik": cik_padded, "title": title}
    return mapping


# ---------------------------------------------------------------------------
# Pure XBRL Parser Functions
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PeriodFact:
    """Single deduplicated USD XBRL fact spanning ``start`` through ``end``."""

    start: date
    end: date
    val: float
    filed: date
    form: str  # "10-Q" or "10-K"
    fy: int | None
    fp: str | None
    accn: str = ""


def _parse_iso_date(raw: Any) -> date | None:
    if not isinstance(raw, str) or len(raw) < 10:
        return None
    try:
        return datetime.strptime(raw[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _parse_finite_float(raw: Any) -> float | None:
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(val):
        return None
    return val


def _normalize_form(raw_form: Any, *, is_annual_duration: bool) -> str | None:
    if raw_form is None or str(raw_form).strip() == "":
        return "10-K" if is_annual_duration else "10-Q"
    upper = str(raw_form).strip().upper()
    if upper not in _ALLOWED_FORMS:
        return None
    if upper in _ANNUAL_FORMS:
        return "10-K"
    return "10-Q"


def _extract_tag_entries(
    facts_root: dict[str, Any],
    taxonomy: str,
    tag: str,
) -> list[dict[str, Any]]:
    tax_block = facts_root.get(taxonomy)
    if not isinstance(tax_block, dict):
        return []
    concept = tax_block.get(tag)
    if not isinstance(concept, dict):
        return []
    units = concept.get("units")
    if not isinstance(units, dict):
        return []
    usd_entries = units.get("USD")
    if not isinstance(usd_entries, list):
        return []
    return [e for e in usd_entries if isinstance(e, dict)]


def _adjust_comparative_fy(fy: int | None, end_date: date, filed_date: date) -> int | None:
    """Adjust filing ``fy`` when only a prior-year comparative observation is available."""
    if fy is None:
        return None
    lag_days = (filed_date - end_date).days
    if lag_days > 210:
        year_shift = round(lag_days / 365.25)
        return fy - year_shift
    return fy


def _deduplicate_by_end(observations: list[PeriodFact]) -> dict[date, PeriodFact]:
    """
    Deduplicate observations sharing the same ``end`` date.

    - Keeps the **latest** ``filed`` entry's monetary value (so restated/updated
      figures always win).
    - Preserves fiscal period metadata (``fy``, ``fp``, ``form``) from the earliest
      filing for that period end so prior-year comparative columns in next year's
      10-Q/10-K do not overwrite the quarter's true fiscal year.
    """
    grouped: dict[date, list[PeriodFact]] = {}
    for obs in observations:
        grouped.setdefault(obs.end, []).append(obs)

    result: dict[date, PeriodFact] = {}
    for end_date, items in grouped.items():
        latest = max(items, key=lambda x: (x.filed, x.accn))
        earliest = min(items, key=lambda x: (x.filed, x.accn))
        true_fy = _adjust_comparative_fy(earliest.fy, end_date, earliest.filed)
        result[end_date] = PeriodFact(
            start=latest.start,
            end=end_date,
            val=latest.val,
            filed=latest.filed,
            form=earliest.form,
            fy=true_fy,
            fp=earliest.fp,
            accn=latest.accn,
        )
    return result


def _parse_metric_series(
    facts_root: dict[str, Any],
    us_gaap_tags: tuple[str, ...],
    ifrs_tags: tuple[str, ...],
) -> tuple[dict[date, PeriodFact], dict[date, PeriodFact]]:
    """
    Extract deduplicated standalone quarters and full-year facts for one metric.

    Tags are evaluated in priority order: higher-priority tags take precedence for
    any period end they cover, while lower-priority tags seamlessly fill earlier
    periods (e.g. pre-ASC 606 tag transitions) or IFRS filers.
    """
    standalone_by_end: dict[date, PeriodFact] = {}
    fy_by_end: dict[date, PeriodFact] = {}

    tag_sequence: list[tuple[str, str]] = [
        ("us-gaap", t) for t in us_gaap_tags
    ] + [
        ("ifrs-full", t) for t in ifrs_tags
    ]

    for taxonomy, tag in tag_sequence:
        raw_entries = _extract_tag_entries(facts_root, taxonomy, tag)
        if not raw_entries:
            continue

        tag_quarters: list[PeriodFact] = []
        tag_annuals: list[PeriodFact] = []

        for entry in raw_entries:
            start_d = _parse_iso_date(entry.get("start"))
            end_d = _parse_iso_date(entry.get("end"))
            val = _parse_finite_float(entry.get("val"))
            if start_d is None or end_d is None or val is None or end_d <= start_d:
                continue

            duration_days = (end_d - start_d).days
            is_quarter = _QUARTER_MIN_DAYS <= duration_days <= _QUARTER_MAX_DAYS
            is_annual = _FY_MIN_DAYS <= duration_days <= _FY_MAX_DAYS
            if not is_quarter and not is_annual:
                continue

            norm_form = _normalize_form(entry.get("form"), is_annual_duration=is_annual)
            if norm_form is None:
                continue
            if is_annual and norm_form != "10-K":
                continue

            filed_d = _parse_iso_date(entry.get("filed")) or end_d
            raw_fy = entry.get("fy")
            fy_int: int | None = None
            if raw_fy is not None and not isinstance(raw_fy, bool):
                try:
                    fy_int = int(raw_fy)
                except (TypeError, ValueError):
                    fy_int = None

            raw_fp = entry.get("fp")
            fp_str = str(raw_fp).strip().upper() if raw_fp else None
            accn = str(entry.get("accn") or "")

            fact = PeriodFact(
                start=start_d,
                end=end_d,
                val=val,
                filed=filed_d,
                form=norm_form,
                fy=fy_int,
                fp=fp_str,
                accn=accn,
            )
            if is_quarter:
                tag_quarters.append(fact)
            else:
                tag_annuals.append(fact)

        for end_d, fact in _deduplicate_by_end(tag_quarters).items():
            standalone_by_end.setdefault(end_d, fact)
        for end_d, fact in _deduplicate_by_end(tag_annuals).items():
            fy_by_end.setdefault(end_d, fact)

    return standalone_by_end, fy_by_end


def _derive_missing_q4s(
    standalone_by_end: dict[date, PeriodFact],
    fy_by_end: dict[date, PeriodFact],
) -> dict[date, PeriodFact]:
    """
    Derive standalone Q4 facts from 10-K full-year entries when Q4 is not directly
    reported as a standalone quarter: ``Q4 = FY - (Q1 + Q2 + Q3)``.
    """
    merged = dict(standalone_by_end)
    existing_ends = list(merged.keys())

    for fy_end, fy_fact in sorted(fy_by_end.items()):
        # Skip if a standalone quarter already covers this fiscal year-end
        if any(abs((q_end - fy_end).days) <= 5 for q_end in existing_ends):
            continue

        # Collect standalone Q1, Q2, Q3 falling strictly within this fiscal year
        candidates = sorted(
            (
                q
                for q in standalone_by_end.values()
                if q.start >= fy_fact.start - timedelta(days=7)
                and q.end > fy_fact.start + timedelta(days=50)
                and q.end <= fy_fact.end - timedelta(days=55)
            ),
            key=lambda q: q.end,
        )

        if len(candidates) != 3:
            continue

        q1, q2, q3 = candidates
        # Verify the 3 quarters are distinct, sequential, and leave a ~1-quarter Q4 gap
        if (q2.end - q1.end).days < 60 or (q3.end - q2.end).days < 60:
            continue
        q4_days = (fy_fact.end - q3.end).days
        if not (65 <= q4_days <= 120):
            continue

        q4_val = fy_fact.val - (q1.val + q2.val + q3.val)
        q4_fy = fy_fact.fy if fy_fact.fy is not None else fy_fact.end.year
        merged[fy_end] = PeriodFact(
            start=q3.end + timedelta(days=1),
            end=fy_end,
            val=q4_val,
            filed=fy_fact.filed,
            form="10-K",
            fy=q4_fy,
            fp="Q4",
            accn=fy_fact.accn,
        )
        existing_ends.append(fy_end)

    return merged


def _build_metric_quarters(
    facts_root: dict[str, Any],
    us_gaap_tags: tuple[str, ...],
    ifrs_tags: tuple[str, ...],
) -> dict[date, PeriodFact]:
    standalone, annual = _parse_metric_series(facts_root, us_gaap_tags, ifrs_tags)
    return _derive_missing_q4s(standalone, annual)


def _format_fiscal_label(fact: PeriodFact) -> str:
    if fact.fp in {"Q1", "Q2", "Q3", "Q4"} and fact.fy is not None:
        return f"{fact.fp} {fact.fy}"
    if fact.fp == "FY" and fact.fy is not None:
        return f"Q4 {fact.fy}"
    cal_q = (fact.end.month - 1) // 3 + 1
    return f"Q{cal_q} {fact.end.year}"


def _classify_revenue_trend(
    latest_yoy_pct: float | None,
) -> Literal["Expanding", "Stable", "Contracting", "N/A"]:
    if latest_yoy_pct is None:
        return "N/A"
    if latest_yoy_pct >= 5.0:
        return "Expanding"
    if latest_yoy_pct <= -5.0:
        return "Contracting"
    return "Stable"


def parse_company_fundamentals(
    *,
    ticker: str,
    cik: str,
    company_name: str,
    company_facts: dict[str, Any],
    quarters: int = 8,
    as_of: str | None = None,
) -> FundamentalsResponse:
    """
    Parse SEC EDGAR ``companyfacts`` JSON into a validated ``FundamentalsResponse``.

    Pure function (zero network / I/O). Raises ``FundamentalsNotFoundError`` when no
    quarterly USD revenue or net income facts can be extracted.
    """
    facts_root = company_facts.get("facts")
    if not isinstance(facts_root, dict):
        raise FundamentalsNotFoundError(f"No XBRL facts block found for '{ticker}'.")

    rev_map = _build_metric_quarters(facts_root, US_GAAP_REVENUE_TAGS, IFRS_REVENUE_TAGS)
    net_map = _build_metric_quarters(facts_root, US_GAAP_NET_INCOME_TAGS, IFRS_NET_INCOME_TAGS)
    gross_map = _build_metric_quarters(facts_root, US_GAAP_GROSS_PROFIT_TAGS, IFRS_GROSS_PROFIT_TAGS)
    op_map = _build_metric_quarters(facts_root, US_GAAP_OPERATING_INCOME_TAGS, IFRS_OPERATING_INCOME_TAGS)

    all_period_ends = sorted(set(rev_map.keys()) | set(net_map.keys()), reverse=True)
    if not all_period_ends:
        raise FundamentalsNotFoundError(f"No quarterly US-GAAP/IFRS fundamentals found for '{ticker}'.")

    # Compute YoY revenue growth across full history before slicing to requested quarters
    yoy_by_end: dict[date, float | None] = {}
    rev_dates = sorted(rev_map.keys())
    for end_d in all_period_ends:
        cur_rev = rev_map.get(end_d)
        if cur_rev is None:
            yoy_by_end[end_d] = None
            continue
        prior_candidates = [
            prev_d
            for prev_d in rev_dates
            if _YOY_MIN_DAYS <= (end_d - prev_d).days <= _YOY_MAX_DAYS
        ]
        if not prior_candidates:
            yoy_by_end[end_d] = None
            continue
        prior_end = min(prior_candidates, key=lambda p: abs((end_d - p).days - 365))
        prev_val = rev_map[prior_end].val
        if prev_val > 0:
            yoy_by_end[end_d] = round(((cur_rev.val - prev_val) / prev_val) * 100.0, 2)
        else:
            yoy_by_end[end_d] = None

    selected_ends = all_period_ends[:quarters]
    quarter_models: list[FundamentalQuarter] = []

    for end_d in selected_ends:
        rev_fact = rev_map.get(end_d)
        net_fact = net_map.get(end_d)
        gross_fact = gross_map.get(end_d)
        op_fact = op_map.get(end_d)

        primary = rev_fact or net_fact
        assert primary is not None

        rev_val = rev_fact.val if rev_fact is not None else None
        net_val = net_fact.val if net_fact is not None else None
        gross_val = gross_fact.val if gross_fact is not None else None
        op_val = op_fact.val if op_fact is not None else None

        rev_musd = round(rev_val / 1e6, 2) if rev_val is not None else None
        net_musd = round(net_val / 1e6, 2) if net_val is not None else None

        has_pos_rev = rev_val is not None and rev_val > 0
        net_margin = round((net_val / rev_val) * 100.0, 2) if (has_pos_rev and net_val is not None) else None
        gross_margin = round((gross_val / rev_val) * 100.0, 2) if (has_pos_rev and gross_val is not None) else None
        op_margin = round((op_val / rev_val) * 100.0, 2) if (has_pos_rev and op_val is not None) else None

        quarter_models.append(
            FundamentalQuarter(
                period_end=end_d.isoformat(),
                fiscal_label=_format_fiscal_label(primary),
                form=primary.form,
                revenue_musd=rev_musd,
                revenue_yoy_pct=yoy_by_end.get(end_d),
                net_income_musd=net_musd,
                net_margin_pct=net_margin,
                gross_margin_pct=gross_margin,
                operating_margin_pct=op_margin,
            )
        )

    latest = quarter_models[0]
    net_margins = [q.net_margin_pct for q in quarter_models if q.net_margin_pct is not None]
    avg_net_margin = round(sum(net_margins) / len(net_margins), 2) if net_margins else None

    summary = FundamentalsSummary(
        quarters_available=len(quarter_models),
        latest_revenue_musd=latest.revenue_musd,
        latest_revenue_yoy_pct=latest.revenue_yoy_pct,
        latest_net_margin_pct=latest.net_margin_pct,
        avg_net_margin_pct=avg_net_margin,
        latest_gross_margin_pct=latest.gross_margin_pct,
        revenue_trend=_classify_revenue_trend(latest.revenue_yoy_pct),
    )

    entity_name = str(company_facts.get("entityName") or company_name or ticker).strip()
    report_as_of = as_of or date.today().isoformat()

    return FundamentalsResponse(
        ticker=ticker,
        cik=cik,
        company_name=entity_name,
        as_of=report_as_of,
        source="SEC EDGAR XBRL",
        cached=False,
        summary=summary,
        quarters=quarter_models,
    )


# ---------------------------------------------------------------------------
# Service Layer with SQLite Caching + Stale-While-Revalidate
# ---------------------------------------------------------------------------


def _hydrate_cached_fundamentals(cached_payload: dict[str, Any]) -> FundamentalsResponse:
    payload = dict(cached_payload)
    payload["cached"] = True
    return FundamentalsResponse.model_validate(payload)


class FundamentalsService:
    """Orchestrates SEC EDGAR lookups, XBRL parsing, SQLite caching, and SWR."""

    def __init__(
        self,
        cache: SQLiteCache | None = None,
        ttl_seconds: int = FUNDAMENTALS_TTL_SECONDS,
        ticker_map_ttl_seconds: int = TICKER_CIK_TTL_SECONDS,
        client: SecEdgarClientProtocol | None = None,
        stale_while_revalidate: bool = False,
    ) -> None:
        self.cache = cache or SQLiteCache(settings.cache_db_path)
        self.ttl_seconds = ttl_seconds
        self.ticker_map_ttl_seconds = ticker_map_ttl_seconds
        self.client: SecEdgarClientProtocol = client or SecEdgarClient()
        self.stale_while_revalidate = stale_while_revalidate
        self._refresh_lock = threading.Lock()
        self._refreshing_keys: set[str] = set()

    def _schedule_background_refresh(self, cache_key: str, refresh_fn: Callable[[], None]) -> None:
        with self._refresh_lock:
            if cache_key in self._refreshing_keys:
                return
            self._refreshing_keys.add(cache_key)

        def _worker() -> None:
            try:
                refresh_fn()
            except Exception as exc:
                logger.warning("Background SWR refresh failed for %s: %s", cache_key, exc)
            finally:
                with self._refresh_lock:
                    self._refreshing_keys.discard(cache_key)

        threading.Thread(target=_worker, name=f"swr-{cache_key}", daemon=True).start()

    def _get_ticker_cik_map(self, *, force_refresh: bool = False) -> dict[str, dict[str, str]]:
        cached_map, is_stale = self.cache.get_with_meta(TICKER_CIK_CACHE_KEY)

        if not force_refresh and isinstance(cached_map, dict):
            if not is_stale:
                return cached_map
            if self.stale_while_revalidate:
                def _bg_refresh_map() -> None:
                    fresh_map = self.client.fetch_ticker_cik_map()
                    self.cache.set(
                        TICKER_CIK_CACHE_KEY,
                        fresh_map,
                        ttl_seconds=self.ticker_map_ttl_seconds,
                    )

                self._schedule_background_refresh(TICKER_CIK_CACHE_KEY, _bg_refresh_map)
                return cached_map

        try:
            fresh_map = self.client.fetch_ticker_cik_map()
        except SecEdgarUnavailableError as exc:
            if isinstance(cached_map, dict):
                logger.warning("SEC ticker map refresh failed (%s); using stale cached map", exc)
                return cached_map
            raise

        self.cache.set(TICKER_CIK_CACHE_KEY, fresh_map, ttl_seconds=self.ticker_map_ttl_seconds)
        return fresh_map

    def _resolve_ticker_cik(self, ticker_symbol: str, *, force_refresh: bool = False) -> tuple[str, str]:
        ticker_map = self._get_ticker_cik_map(force_refresh=False)
        entry = self._lookup_ticker_entry(ticker_map, ticker_symbol)
        if entry is None and force_refresh:
            ticker_map = self._get_ticker_cik_map(force_refresh=True)
            entry = self._lookup_ticker_entry(ticker_map, ticker_symbol)
        if entry is None:
            raise FundamentalsNotFoundError(f"Ticker '{ticker_symbol}' not found in SEC EDGAR registry.")
        return entry["cik"], entry.get("title", ticker_symbol)

    @staticmethod
    def _lookup_ticker_entry(
        ticker_map: dict[str, dict[str, str]],
        ticker_symbol: str,
    ) -> dict[str, str] | None:
        if ticker_symbol in ticker_map:
            return ticker_map[ticker_symbol]
        # SEC uses hyphenated share-class tickers (e.g. BRK-B); accept dotted variants too
        if "." in ticker_symbol:
            alt = ticker_symbol.replace(".", "-")
            if alt in ticker_map:
                return ticker_map[alt]
        elif "-" in ticker_symbol:
            alt = ticker_symbol.replace("-", ".")
            if alt in ticker_map:
                return ticker_map[alt]
        return None

    def _fetch_and_compute(
        self,
        ticker_symbol: str,
        quarters: int,
        *,
        force_refresh: bool = False,
    ) -> FundamentalsResponse:
        cik, company_name = self._resolve_ticker_cik(ticker_symbol, force_refresh=force_refresh)
        company_facts = self.client.fetch_company_facts(cik)
        return parse_company_fundamentals(
            ticker=ticker_symbol,
            cik=cik,
            company_name=company_name,
            company_facts=company_facts,
            quarters=quarters,
        )

    def get_fundamentals(
        self,
        raw_ticker: str,
        quarters: int = 8,
        force_refresh: bool = False,
    ) -> FundamentalsResponse:
        ticker_symbol = raw_ticker.strip().upper()
        if not TICKER_PATTERN.match(ticker_symbol):
            raise ValueError(f"Invalid ticker symbol: '{raw_ticker}'")
        if quarters < 4 or quarters > 16:
            raise ValueError("Parameter 'quarters' must be between 4 and 16.")

        cache_key = f"sec:fundamentals:{ticker_symbol}:q{quarters}"
        cached_payload, is_stale = self.cache.get_with_meta(cache_key)

        if not force_refresh and cached_payload is not None:
            if not is_stale:
                return _hydrate_cached_fundamentals(cached_payload)
            if self.stale_while_revalidate:
                def _bg_refresh() -> None:
                    fresh = self._fetch_and_compute(ticker_symbol, quarters=quarters)
                    self.cache.set(cache_key, fresh.model_dump(), ttl_seconds=self.ttl_seconds)

                self._schedule_background_refresh(cache_key, _bg_refresh)
                return _hydrate_cached_fundamentals(cached_payload)

        try:
            report = self._fetch_and_compute(
                ticker_symbol,
                quarters=quarters,
                force_refresh=force_refresh,
            )
        except SecEdgarUnavailableError as exc:
            if cached_payload is not None:
                logger.warning(
                    "SEC EDGAR fetch failed for %s (%s); serving stale cached fundamentals",
                    ticker_symbol,
                    exc,
                )
                return _hydrate_cached_fundamentals(cached_payload)
            raise

        self.cache.set(cache_key, report.model_dump(), ttl_seconds=self.ttl_seconds)
        return report
