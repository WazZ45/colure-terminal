"""
Direct IPv4 Keep-Alive Nasdaq public JSON client for options chains & upcoming earnings dates.

Serves as a crumb-free, cloud-IP-resilient fallback whenever Yahoo Finance's `/v1/test/getcrumb`
rate-limits shared cloud datacenter IPs (HTTP 429 on Render/AWS/GCP). Works for both Nasdaq-
and NYSE-listed US equities without any API keys.
"""

from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
import logging
import math
import re
import threading
import time
from typing import Any, Literal
from urllib.parse import quote
from zoneinfo import ZoneInfo

try:
    from curl_cffi import CurlOpt
    from curl_cffi import requests as cffi_requests
except Exception:  # pragma: no cover - optional fallback if curl_cffi unavailable
    CurlOpt = None  # type: ignore[assignment]
    cffi_requests = None  # type: ignore[assignment]

from app.services.analytics import RawEarningsRelease
from app.services.providers.base import OptionChainData, OptionContract, ProviderError

logger = logging.getLogger(__name__)

_NY_TZ = ZoneInfo("America/New_York")
_NASDAQ_HEADERS: dict[str, str] = {
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://www.nasdaq.com",
    "Referer": "https://www.nasdaq.com/",
}

_THREAD_LOCAL = threading.local()

_CHAINS_CACHE_LOCK = threading.Lock()
_NASDAQ_CHAINS_CACHE: dict[str, tuple[float, dict[str, OptionChainData]]] = {}
_CHAINS_CACHE_TTL_SECONDS = 60.0

_MONTH_DATE_RE = re.compile(r"([A-Z][a-z]{2,8}\s+\d{1,2},\s+\d{4})")
_SLASH_DATE_RE = re.compile(r"(\d{1,2}/\d{1,2}/\d{4})")
_NASDAQ_TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,9}$")


def _validate_nasdaq_ticker(ticker: str) -> str:
    key = ticker.strip().upper()
    if not _NASDAQ_TICKER_RE.fullmatch(key) or ".." in key:
        raise ProviderError(f"Invalid ticker symbol for Nasdaq API: '{ticker}'")
    return key


def _get_thread_session() -> Any:
    if cffi_requests is None or CurlOpt is None:
        raise ProviderError("curl_cffi is not available for Nasdaq direct JSON client.")
    sess = getattr(_THREAD_LOCAL, "nasdaq_session", None)
    if sess is None:
        sess = cffi_requests.Session(
            impersonate="chrome",
            curl_options={CurlOpt.IPRESOLVE: 1},
        )
        _THREAD_LOCAL.nasdaq_session = sess
    return sess


def _parse_num(raw: Any) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        f = float(raw)
        return None if (math.isnan(f) or math.isinf(f) or f < 0) else round(f, 4)
    text = str(raw).strip().replace("$", "").replace(",", "")
    if not text or text in ("--", "-", "N/A", "null", "None"):
        return None
    try:
        f = float(text)
    except ValueError:
        return None
    if math.isnan(f) or math.isinf(f) or f < 0:
        return None
    return round(f, 4)


def _parse_signed_num(raw: Any) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        f = float(raw)
        return None if (math.isnan(f) or math.isinf(f)) else round(f, 4)
    text = str(raw).strip().replace("$", "").replace(",", "").replace("%", "")
    if not text or text.lower() in ("--", "-", "n/a", "null", "none"):
        return None
    try:
        f = float(text)
    except ValueError:
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return round(f, 4)


def _parse_fiscal_quarter_end(raw: Any) -> date | None:
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    for fmt in ("%b %Y", "%B %Y"):
        try:
            dt = datetime.strptime(cleaned, fmt)
            last_day = calendar.monthrange(dt.year, dt.month)[1]
            return date(dt.year, dt.month, last_day)
        except ValueError:
            continue
    for fmt in ("%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None


def _parse_expiry_group(label: str) -> str | None:
    cleaned = label.strip()
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(cleaned, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def parse_nasdaq_option_chain_payload(payload: dict[str, Any]) -> dict[str, OptionChainData]:
    """Parse a Nasdaq `/api/quote/{ticker}/option-chain` JSON payload into `{expiry_iso: OptionChainData}`."""
    data = payload.get("data")
    if not isinstance(data, dict):
        return {}
    table = data.get("table")
    if not isinstance(table, dict):
        return {}
    rows = table.get("rows")
    if not isinstance(rows, list):
        return {}

    calls_by_exp: dict[str, list[OptionContract]] = {}
    puts_by_exp: dict[str, list[OptionContract]] = {}
    current_expiry: str | None = None

    for row in rows:
        if not isinstance(row, dict):
            continue
        group_label = row.get("expirygroup")
        if isinstance(group_label, str) and group_label.strip():
            parsed_exp = _parse_expiry_group(group_label)
            if parsed_exp:
                current_expiry = parsed_exp
                calls_by_exp.setdefault(current_expiry, [])
                puts_by_exp.setdefault(current_expiry, [])
            continue

        if current_expiry is None:
            continue

        strike = _parse_num(row.get("strike"))
        if strike is None or strike <= 0:
            continue

        c_bid = _parse_num(row.get("c_Bid"))
        c_ask = _parse_num(row.get("c_Ask"))
        c_last = _parse_num(row.get("c_Last"))
        if any(v is not None and v > 0 for v in (c_bid, c_ask, c_last)):
            calls_by_exp[current_expiry].append(
                OptionContract(
                    strike=strike,
                    bid=c_bid,
                    ask=c_ask,
                    last_price=c_last,
                    implied_volatility=None,
                )
            )

        p_bid = _parse_num(row.get("p_Bid"))
        p_ask = _parse_num(row.get("p_Ask"))
        p_last = _parse_num(row.get("p_Last"))
        if any(v is not None and v > 0 for v in (p_bid, p_ask, p_last)):
            puts_by_exp[current_expiry].append(
                OptionContract(
                    strike=strike,
                    bid=p_bid,
                    ask=p_ask,
                    last_price=p_last,
                    implied_volatility=None,
                )
            )

    chains: dict[str, OptionChainData] = {}
    for exp_iso in sorted(calls_by_exp.keys()):
        calls = calls_by_exp.get(exp_iso, [])
        puts = puts_by_exp.get(exp_iso, [])
        if calls and puts:
            chains[exp_iso] = OptionChainData(
                expiry=exp_iso,
                calls=tuple(calls),
                puts=tuple(puts),
            )
    return chains


def _fetch_all_nasdaq_chains(ticker: str) -> dict[str, OptionChainData]:
    key = _validate_nasdaq_ticker(ticker)
    now = time.monotonic()
    with _CHAINS_CACHE_LOCK:
        cached = _NASDAQ_CHAINS_CACHE.get(key)
        if cached is not None and (now - cached[0]) <= _CHAINS_CACHE_TTL_SECONDS:
            return cached[1]

    sess = _get_thread_session()
    today_et = datetime.now(_NY_TZ).date()
    from_date = today_et.isoformat()
    to_date = (today_et + timedelta(days=180)).isoformat()
    url = f"https://api.nasdaq.com/api/quote/{quote(key, safe='')}/option-chain"
    params = {
        "assetclass": "stocks",
        "limit": "500",
        "fromdate": from_date,
        "todate": to_date,
        "excode": "oprac",
        "callput": "callput",
        "money": "at",
        "type": "all",
    }

    try:
        resp = sess.get(url, params=params, headers=_NASDAQ_HEADERS, timeout=8.0)
    except Exception as exc:
        raise ProviderError(f"Nasdaq option-chain GET failed for {key}: {exc}") from exc

    if resp.status_code != 200:
        raise ProviderError(f"Nasdaq option-chain HTTP {resp.status_code} for {key}")

    try:
        payload = resp.json()
    except ValueError as exc:
        raise ProviderError(f"Nasdaq option-chain invalid JSON for {key}: {exc}") from exc

    chains = parse_nasdaq_option_chain_payload(payload if isinstance(payload, dict) else {})
    resp.close()
    del payload
    with _CHAINS_CACHE_LOCK:
        cutoff = now - _CHAINS_CACHE_TTL_SECONDS
        stale_keys = [k for k, (ts, _) in _NASDAQ_CHAINS_CACHE.items() if ts < cutoff]
        for k in stale_keys:
            _NASDAQ_CHAINS_CACHE.pop(k, None)
        while len(_NASDAQ_CHAINS_CACHE) >= 16:
            oldest_key = min(_NASDAQ_CHAINS_CACHE.items(), key=lambda item: item[1][0])[0]
            _NASDAQ_CHAINS_CACHE.pop(oldest_key, None)
        _NASDAQ_CHAINS_CACHE[key] = (time.monotonic(), chains)
    return chains


def fetch_nasdaq_options_expirations(ticker: str) -> list[str]:
    """Fetch sorted ISO option expiration dates via Nasdaq's crumb-free public option-chain API."""
    chains = _fetch_all_nasdaq_chains(ticker)
    return sorted(chains.keys())


def fetch_nasdaq_option_chain(ticker: str, expiry: str) -> OptionChainData | None:
    """Fetch ATM option chain for `expiry` (`YYYY-MM-DD`) via Nasdaq's public option-chain API."""
    chains = _fetch_all_nasdaq_chains(ticker)
    return chains.get(expiry)


def parse_nasdaq_earnings_date_payload(
    payload: dict[str, Any],
    *,
    today_et: date | None = None,
) -> RawEarningsRelease | None:
    """Parse `/api/analyst/{ticker}/earnings-date` JSON into an upcoming `RawEarningsRelease`."""
    data = payload.get("data")
    if not isinstance(data, dict):
        return None

    ref_today = today_et or datetime.now(_NY_TZ).date()
    announcement = str(data.get("announcement") or "")
    report_text = str(data.get("reportText") or "")

    ev_date: date | None = None
    m_month = _MONTH_DATE_RE.search(announcement) or _MONTH_DATE_RE.search(report_text)
    if m_month:
        token = m_month.group(1)
        for fmt in ("%b %d, %Y", "%B %d, %Y"):
            try:
                ev_date = datetime.strptime(token, fmt).date()
                break
            except ValueError:
                continue

    if ev_date is None:
        m_slash = _SLASH_DATE_RE.search(report_text) or _SLASH_DATE_RE.search(announcement)
        if m_slash:
            try:
                ev_date = datetime.strptime(m_slash.group(1), "%m/%d/%Y").date()
            except ValueError:
                ev_date = None

    if ev_date is None or ev_date < ref_today:
        return None

    lower_text = f"{announcement} {report_text}".lower()
    session: Literal["BMO", "AMC"] = "BMO" if "before market open" in lower_text else "AMC"
    return RawEarningsRelease(
        earnings_date=ev_date,
        session=session,
        eps_estimate=None,
        eps_actual=None,
        eps_surprise_pct=None,
    )


def fetch_nasdaq_upcoming_release(ticker: str) -> RawEarningsRelease | None:
    """Fetch the next scheduled earnings release via Nasdaq's crumb-free analyst endpoint."""
    key = _validate_nasdaq_ticker(ticker)
    sess = _get_thread_session()
    url = f"https://api.nasdaq.com/api/analyst/{quote(key, safe='')}/earnings-date"
    try:
        resp = sess.get(url, headers=_NASDAQ_HEADERS, timeout=8.0)
    except Exception as exc:
        raise ProviderError(f"Nasdaq earnings-date GET failed for {key}: {exc}") from exc

    if resp.status_code == 404:
        return None
    if resp.status_code != 200:
        raise ProviderError(f"Nasdaq earnings-date HTTP {resp.status_code} for {key}")

    try:
        payload = resp.json()
    except ValueError as exc:
        raise ProviderError(f"Nasdaq earnings-date invalid JSON for {key}: {exc}") from exc

    return parse_nasdaq_earnings_date_payload(payload if isinstance(payload, dict) else {})


def parse_nasdaq_earnings_surprises_payload(
    payload: dict[str, Any],
) -> list[tuple[date, float | None, float | None, float | None]]:
    """
    Parse `/api/company/{ticker}/earnings-surprise` JSON into a list of
    `(fiscal_quarter_end, eps_estimate, eps_actual, eps_surprise_pct)` tuples
    sorted newest fiscal quarter first.
    """
    data = payload.get("data")
    if not isinstance(data, dict):
        return []
    table = data.get("earningsSurpriseTable")
    if not isinstance(table, dict):
        return []
    rows = table.get("rows")
    if not isinstance(rows, list):
        return []

    parsed: list[tuple[date, float | None, float | None, float | None]] = []
    seen_quarters: set[date] = set()

    for row in rows:
        if not isinstance(row, dict):
            continue
        q_end = _parse_fiscal_quarter_end(row.get("fiscalQtrEnd"))
        if q_end is None or q_end in seen_quarters:
            continue

        est = _parse_signed_num(row.get("consensusForecast"))
        act = _parse_signed_num(row.get("eps"))
        if est is None and act is None:
            continue

        surp_raw = _parse_signed_num(row.get("percentageSurprise"))
        surp_pct = round(surp_raw, 2) if surp_raw is not None else None
        if surp_pct is None and est is not None and act is not None and abs(est) > 1e-9:
            surp_pct = round((act - est) / abs(est) * 100.0, 2)

        seen_quarters.add(q_end)
        parsed.append((q_end, est, act, surp_pct))

    parsed.sort(key=lambda item: item[0], reverse=True)
    return parsed


def fetch_nasdaq_earnings_surprises(
    ticker: str,
) -> list[tuple[date, float | None, float | None, float | None]]:
    """Fetch recent quarterly consensus/actual EPS surprises via Nasdaq's crumb-free public endpoint."""
    key = _validate_nasdaq_ticker(ticker)
    sess = _get_thread_session()
    url = f"https://api.nasdaq.com/api/company/{quote(key, safe='')}/earnings-surprise"
    try:
        resp = sess.get(url, headers=_NASDAQ_HEADERS, timeout=8.0)
    except Exception as exc:
        raise ProviderError(f"Nasdaq earnings-surprise GET failed for {key}: {exc}") from exc

    if resp.status_code == 404:
        return []
    if resp.status_code != 200:
        raise ProviderError(f"Nasdaq earnings-surprise HTTP {resp.status_code} for {key}")

    try:
        payload = resp.json()
    except ValueError as exc:
        raise ProviderError(f"Nasdaq earnings-surprise invalid JSON for {key}: {exc}") from exc

    return parse_nasdaq_earnings_surprises_payload(payload if isinstance(payload, dict) else {})


def parse_nasdaq_market_directory_payload(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Parse Nasdaq's full US equity screener payload into a compact symbol -> profile dict."""
    data = payload.get("data")
    if not isinstance(data, dict):
        return {}
    rows = data.get("rows")
    if not isinstance(rows, list):
        return {}

    directory: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_sym = str(row.get("symbol") or "").strip().upper()
        if not raw_sym or not _NASDAQ_TICKER_RE.fullmatch(raw_sym) or ".." in raw_sym:
            continue

        mc_raw = _parse_num(row.get("marketCap"))
        mc_musd = round(mc_raw / 1_000_000.0, 2) if (mc_raw is not None and mc_raw > 0) else None
        price_raw = _parse_num(row.get("lastsale"))
        chg_pct = _parse_signed_num(row.get("pctchange"))
        net_chg = _parse_signed_num(row.get("netchange"))
        vol_raw = _parse_num(row.get("volume"))
        vol_int = int(vol_raw) if (vol_raw is not None and vol_raw >= 0) else None
        name = str(row.get("name") or "").strip() or None
        industry = str(row.get("industry") or "").strip() or None
        sector = str(row.get("sector") or "").strip() or None
        country = str(row.get("country") or "").strip() or None
        ipo_raw = str(row.get("ipoyear") or "").strip()
        ipo_year = int(ipo_raw) if ipo_raw.isdigit() and 1800 <= int(ipo_raw) <= 2100 else None

        entry: dict[str, Any] = {}
        if name:
            # Strip noisy suffix like " Common Stock" for cleaner UI display
            clean_name = re.sub(r"\s+(?:Common Stock|Ordinary Shares|Class [A-Z] Common Stock)$", "", name, flags=re.I).strip()
            entry["name"] = clean_name or name
        if price_raw is not None and price_raw > 0:
            entry["px"] = round(price_raw, 2)
        if chg_pct is not None:
            entry["chg"] = round(chg_pct, 2)
        if net_chg is not None:
            entry["nchg"] = round(net_chg, 2)
        if mc_musd is not None:
            entry["mc"] = mc_musd
        if vol_int is not None:
            entry["vol"] = vol_int
        if industry:
            entry["ind"] = industry
        if sector:
            entry["sec"] = sector
        if country:
            entry["ctry"] = country
        if ipo_year is not None:
            entry["ipo"] = ipo_year
        if entry:
            directory[raw_sym] = entry

    return directory


def fetch_nasdaq_market_directory(timeout: float = 20.0) -> dict[str, dict[str, Any]]:
    """
    Fetch Market Cap, Volume, and Industry for all US-listed equities in one crumb-free call.
    """
    sess = _get_thread_session()
    url = "https://api.nasdaq.com/api/screener/stocks?tableonly=true&limit=25&download=true"
    try:
        resp = sess.get(url, headers=_NASDAQ_HEADERS, timeout=timeout)
    except Exception as exc:
        raise ProviderError(f"Nasdaq market directory GET failed: {exc}") from exc

    try:
        if resp.status_code != 200:
            raise ProviderError(f"Nasdaq market directory HTTP {resp.status_code}")

        try:
            payload = resp.json()
        except ValueError as exc:
            raise ProviderError(f"Nasdaq market directory invalid JSON: {exc}") from exc

        return parse_nasdaq_market_directory_payload(payload if isinstance(payload, dict) else {})
    finally:
        resp.close()


_NASDAQ_CALENDAR_MAX_PER_DAY = 60


def parse_nasdaq_daily_calendar_payload(
    payload: dict[str, Any],
    *,
    report_date: date,
    max_items: int = _NASDAQ_CALENDAR_MAX_PER_DAY,
) -> list[dict[str, Any]]:
    """
    Parse Nasdaq `/api/calendar/earnings?date=YYYY-MM-DD` payload into normalized
    per-company calendar rows sorted by Market Cap descending.
    """
    data = payload.get("data")
    if not isinstance(data, dict):
        return []
    rows = data.get("rows")
    if not isinstance(rows, list):
        return []

    date_iso = report_date.isoformat()
    parsed: list[dict[str, Any]] = []
    seen: set[str] = set()

    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_sym = str(row.get("symbol") or "").strip().upper()
        if not raw_sym or raw_sym in seen or not _NASDAQ_TICKER_RE.fullmatch(raw_sym) or ".." in raw_sym:
            continue
        seen.add(raw_sym)

        raw_time = str(row.get("time") or "").strip().lower()
        if "pre-market" in raw_time:
            session = "BMO"
        elif "after-hours" in raw_time:
            session = "AMC"
        else:
            session = "TBD"

        raw_name = str(row.get("name") or "").strip()
        clean_name = (
            re.sub(
                r"\s+(?:Common Stock|Ordinary Shares|Class [A-Z] Common Stock)$",
                "",
                raw_name,
                flags=re.I,
            ).strip()
            if raw_name
            else None
        )

        mc_raw = _parse_num(row.get("marketCap"))
        mc_musd = round(mc_raw / 1_000_000.0, 2) if (mc_raw is not None and mc_raw > 0) else None
        eps_est = _parse_signed_num(row.get("epsForecast"))
        eps_act = _parse_signed_num(row.get("eps"))

        parsed.append(
            {
                "ticker": raw_sym,
                "company_name": clean_name or None,
                "earnings_date": date_iso,
                "session": session,
                "eps_estimate": eps_est,
                "eps_actual": eps_act,
                "market_cap_musd": mc_musd,
                "source": "nasdaq",
            }
        )

    parsed.sort(
        key=lambda item: (
            -(item["market_cap_musd"] if item["market_cap_musd"] is not None else -1.0),
            "." in item["ticker"],
            item["ticker"],
        )
    )

    # Deduplicate same-day dual share classes (e.g. LEN + LEN.B, HEI + HEI.A, BF.A + BF.B)
    deduped: list[dict[str, Any]] = []
    seen_roots: set[str] = set()
    for item in parsed:
        sym = item["ticker"]
        root = sym.split(".", 1)[0]
        if "." in sym and root in seen_roots:
            continue
        seen_roots.add(root)
        deduped.append(item)

    return deduped[:max_items] if max_items > 0 else deduped


def fetch_nasdaq_daily_earnings_calendar(
    report_date: date,
    *,
    timeout: float = 8.0,
    max_items: int = _NASDAQ_CALENDAR_MAX_PER_DAY,
) -> list[dict[str, Any]]:
    """Fetch all US-listed companies scheduled to report earnings on `report_date`."""
    sess = _get_thread_session()
    url = "https://api.nasdaq.com/api/calendar/earnings"
    params = {"date": report_date.isoformat()}
    try:
        resp = sess.get(url, params=params, headers=_NASDAQ_HEADERS, timeout=timeout)
    except Exception as exc:
        raise ProviderError(f"Nasdaq earnings calendar GET failed for {report_date}: {exc}") from exc

    try:
        if resp.status_code == 404:
            return []
        if resp.status_code != 200:
            raise ProviderError(f"Nasdaq earnings calendar HTTP {resp.status_code} for {report_date}")
        try:
            payload = resp.json()
        except ValueError as exc:
            raise ProviderError(f"Nasdaq earnings calendar invalid JSON for {report_date}: {exc}") from exc
        return parse_nasdaq_daily_calendar_payload(
            payload if isinstance(payload, dict) else {},
            report_date=report_date,
            max_items=max_items,
        )
    finally:
        resp.close()

