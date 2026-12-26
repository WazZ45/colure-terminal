"""
Direct IPv4 Keep-Alive Yahoo Finance JSON client (`quoteSummary` & `v7/options`).

Bypasses `yfinance`'s global `SingletonMeta` session mutation, persistent SQLite cookie
cache corruption, and 30-second `guce.yahoo.com/consent` fallback stalls by maintaining
a thread-safe, IPv4-enforced `curl_cffi` Keep-Alive session with fast 4-second crumb
initialization and automatic 1-shot crumb refresh on HTTP 401/403.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
import logging
import math
import threading
import time
from typing import Any, Literal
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
_YAHOO_HOSTS: tuple[str, ...] = (
    "https://query2.finance.yahoo.com",
    "https://query1.finance.yahoo.com",
)

_SESSION_LOCK = threading.Lock()
_THREAD_LOCAL = threading.local()
_DIRECT_SESSION: Any = None
_DIRECT_CRUMB: str | None = None
_CRUMB_COOKIES: dict[str, str] = {}
_CRUMB_GENERATION: int = 0
_CRUMB_COOLDOWN_UNTIL: float = 0.0
_CRUMB_429_COOLDOWN_SECONDS = 180.0


def _snapshot_cookies(sess: Any) -> dict[str, str]:
    cookies_obj = getattr(sess, "cookies", None)
    if cookies_obj is None:
        return {}
    try:
        return {str(k): str(v) for k, v in cookies_obj.items()}
    except Exception:
        pass
    try:
        return {str(c.name): str(c.value) for c in cookies_obj}
    except Exception:
        return {}


def _get_thread_session(cookies: dict[str, str], gen: int) -> Any:
    if cffi_requests is None or CurlOpt is None:
        raise ProviderError("curl_cffi is not available for direct Yahoo JSON client.")
    sess = getattr(_THREAD_LOCAL, "session", None)
    if sess is None:
        sess = cffi_requests.Session(
            impersonate="chrome",
            curl_options={CurlOpt.IPRESOLVE: 1},
        )
        _THREAD_LOCAL.session = sess
        _THREAD_LOCAL.gen = -1
    if getattr(_THREAD_LOCAL, "gen", -1) != gen:
        try:
            sess.cookies.clear()
        except Exception:
            pass
        if cookies:
            try:
                sess.cookies.update(cookies)
            except Exception:
                for ck, cv in cookies.items():
                    try:
                        sess.cookies.set(ck, cv)
                    except Exception:
                        pass
        _THREAD_LOCAL.gen = gen
    return sess

_CHAIN_CACHE_LOCK = threading.Lock()
_RECENT_CHAIN_CACHE: dict[tuple[str, str], tuple[float, OptionChainData]] = {}
_CHAIN_CACHE_TTL_SECONDS = 30.0


def _safe_float(val: Any) -> float | None:
    if isinstance(val, dict):
        val = val.get("raw")
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return None if (math.isnan(f) or math.isinf(f)) else round(f, 4)
    except (TypeError, ValueError):
        return None


def _init_session_and_crumb_locked(timeout: float = 4.0) -> tuple[Any, str]:
    """Initialize or refresh the IPv4 `curl_cffi` session and Yahoo crumb (caller holds `_SESSION_LOCK`)."""
    global _DIRECT_SESSION, _DIRECT_CRUMB, _CRUMB_COOKIES, _CRUMB_GENERATION, _CRUMB_COOLDOWN_UNTIL

    if cffi_requests is None or CurlOpt is None:
        raise ProviderError("curl_cffi is not available for direct Yahoo JSON client.")

    now = time.monotonic()
    if now < _CRUMB_COOLDOWN_UNTIL:
        raise ProviderError("Yahoo Finance crumb rate-limited (cooldown active).")

    if _DIRECT_SESSION is None:
        _DIRECT_SESSION = cffi_requests.Session(
            impersonate="chrome",
            curl_options={CurlOpt.IPRESOLVE: 1},
        )

    # Acquire anonymous A3 cookie from fc.yahoo.com (returns HTTP 404 with Set-Cookie)
    try:
        _DIRECT_SESSION.get("https://fc.yahoo.com", timeout=timeout, allow_redirects=True)
    except Exception as exc:
        logger.debug("fc.yahoo.com cookie seed warning: %s", exc)

    last_exc: Exception | None = None
    saw_429 = False
    for host in _YAHOO_HOSTS:
        try:
            resp = _DIRECT_SESSION.get(
                f"{host}/v1/test/getcrumb",
                timeout=timeout,
                allow_redirects=True,
            )
            text = (resp.text or "").strip()
            if resp.status_code == 200 and text and not text.startswith("<") and not text.startswith("{"):
                _DIRECT_CRUMB = text
                _CRUMB_COOKIES = _snapshot_cookies(_DIRECT_SESSION)
                _CRUMB_GENERATION += 1
                _CRUMB_COOLDOWN_UNTIL = 0.0
                return _DIRECT_SESSION, _DIRECT_CRUMB
            if resp.status_code == 429:
                saw_429 = True
            last_exc = RuntimeError(f"HTTP {resp.status_code} crumb response from {host}")
        except Exception as exc:
            last_exc = exc

    if saw_429:
        _CRUMB_COOLDOWN_UNTIL = time.monotonic() + _CRUMB_429_COOLDOWN_SECONDS
    raise ProviderError(f"Failed to initialize Yahoo Finance crumb: {last_exc}")


def warmup_yahoo_direct_crumb(timeout: float = 4.0) -> str | None:
    """Pre-establish IPv4 Keep-Alive TLS connection and Yahoo crumb at startup."""
    with _SESSION_LOCK:
        if _DIRECT_SESSION is not None and _DIRECT_CRUMB:
            return _DIRECT_CRUMB
        try:
            _, crumb = _init_session_and_crumb_locked(timeout=timeout)
            return crumb
        except Exception as exc:
            logger.debug("Direct Yahoo crumb warm-up skipped: %s", exc)
            return None


def _yahoo_direct_get_json(
    path: str,
    *,
    params: dict[str, Any] | None = None,
    timeout: float = 5.0,
) -> dict[str, Any]:
    """
    Execute a thread-safe IPv4 Keep-Alive GET against Yahoo Finance JSON APIs,
    holding `_SESSION_LOCK` only during crumb initialization/refresh so concurrent
    requests execute their network I/O in parallel on thread-local sessions.
    """
    global _DIRECT_CRUMB

    with _SESSION_LOCK:
        if _DIRECT_SESSION is None or not _DIRECT_CRUMB:
            _init_session_and_crumb_locked(timeout=min(timeout, 4.0))
        crumb = _DIRECT_CRUMB or ""
        cookies = dict(_CRUMB_COOKIES)
        gen = _CRUMB_GENERATION

    thread_sess = _get_thread_session(cookies, gen)
    last_exc: Exception | None = None
    for attempt in range(2):
        req_params = dict(params or {})
        req_params["crumb"] = crumb
        host = _YAHOO_HOSTS[attempt % len(_YAHOO_HOSTS)]
        url = f"{host}{path}"
        try:
            resp = thread_sess.get(url, params=req_params, timeout=timeout)
        except Exception as exc:
            last_exc = exc
            continue

        if resp.status_code == 404:
            return {}

        if resp.status_code in (401, 403) and attempt == 0:
            with _SESSION_LOCK:
                if _CRUMB_GENERATION == gen or not _DIRECT_CRUMB:
                    _DIRECT_CRUMB = None
                    _init_session_and_crumb_locked(timeout=min(timeout, 4.0))
                crumb = _DIRECT_CRUMB or ""
                cookies = dict(_CRUMB_COOKIES)
                gen = _CRUMB_GENERATION
            thread_sess = _get_thread_session(cookies, gen)
            continue

        if resp.status_code == 429 or resp.status_code >= 500:
            last_exc = ProviderError(f"HTTP {resp.status_code} from {url}")
            continue

        try:
            payload = resp.json()
        except ValueError as exc:
            last_exc = exc
            continue

        return payload if isinstance(payload, dict) else {}

    raise ProviderError(f"Yahoo direct JSON GET {path} failed: {last_exc}")


def fetch_yahoo_quote_summary_earnings(
    ticker: str,
) -> tuple[RawEarningsRelease | None, list[tuple[date, float | None, float | None, float | None]]]:
    """
    Fetch upcoming earnings date (`calendarEvents`) and last 4Q consensus/actual EPS
    (`earningsHistory`) in a single ~200ms JSON request.
    """
    payload = _yahoo_direct_get_json(
        f"/v10/finance/quoteSummary/{ticker}",
        params={"modules": "calendarEvents,earningsHistory"},
        timeout=4.5,
    )
    results = ((payload.get("quoteSummary") or {}).get("result")) or []
    if not results or not isinstance(results[0], dict):
        return None, []

    res0 = results[0]
    today = datetime.now(_NY_TZ).date()
    upcoming: RawEarningsRelease | None = None

    cal_earnings = ((res0.get("calendarEvents") or {}).get("earnings")) or {}
    if isinstance(cal_earnings, dict):
        eps_avg = _safe_float(cal_earnings.get("earningsAverage"))
        ed_entries = cal_earnings.get("earningsDate") or []
        candidates: list[tuple[date, Literal["BMO", "AMC"]]] = []
        for item in ed_entries:
            if not isinstance(item, dict):
                continue
            raw_ts = item.get("raw")
            fmt_str = item.get("fmt")
            ev_d: date | None = None
            sess_label: Literal["BMO", "AMC"] = "AMC"
            if isinstance(raw_ts, (int, float)):
                dt_ny = datetime.fromtimestamp(int(raw_ts), tz=_NY_TZ)
                ev_d = dt_ny.date()
                sess_label = "BMO" if dt_ny.hour < 12 else "AMC"
            elif isinstance(fmt_str, str) and len(fmt_str) >= 10:
                try:
                    ev_d = date.fromisoformat(fmt_str[:10])
                except ValueError:
                    ev_d = None
            if ev_d is not None and ev_d >= today:
                candidates.append((ev_d, sess_label))

        if candidates:
            candidates.sort(key=lambda pair: pair[0])
            best_date, best_sess = candidates[0]
            upcoming = RawEarningsRelease(
                earnings_date=best_date,
                session=best_sess,
                eps_estimate=eps_avg,
                eps_actual=None,
                eps_surprise_pct=None,
            )

    recent_eps: list[tuple[date, float | None, float | None, float | None]] = []
    eh_list = ((res0.get("earningsHistory") or {}).get("history")) or []
    if isinstance(eh_list, list):
        for entry in eh_list:
            if not isinstance(entry, dict):
                continue
            q_obj = entry.get("quarter") or {}
            q_end: date | None = None
            if isinstance(q_obj, dict):
                fmt_q = q_obj.get("fmt")
                raw_q = q_obj.get("raw")
                if isinstance(fmt_q, str) and len(fmt_q) >= 10:
                    try:
                        q_end = date.fromisoformat(fmt_q[:10])
                    except ValueError:
                        q_end = None
                if q_end is None and isinstance(raw_q, (int, float)):
                    q_end = datetime.fromtimestamp(int(raw_q), tz=timezone.utc).date()
            if q_end is None:
                continue

            est = _safe_float(entry.get("epsEstimate"))
            act = _safe_float(entry.get("epsActual"))
            surp_raw = _safe_float(entry.get("surprisePercent"))
            surp_pct = round(surp_raw * 100.0, 2) if surp_raw is not None else None
            recent_eps.append((q_end, est, act, surp_pct))

    return upcoming, recent_eps


def _parse_v7_contracts(raw_list: Any) -> tuple[OptionContract, ...]:
    if not isinstance(raw_list, list):
        return ()
    contracts: list[OptionContract] = []
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        strike = _safe_float(item.get("strike"))
        if strike is None:
            continue
        contracts.append(
            OptionContract(
                strike=float(strike),
                bid=_safe_float(item.get("bid")),
                ask=_safe_float(item.get("ask")),
                last_price=_safe_float(item.get("lastPrice")),
                implied_volatility=_safe_float(item.get("impliedVolatility")),
            )
        )
    return tuple(contracts)


def _cache_option_block(ticker: str, opt_block: dict[str, Any]) -> None:
    exp_ts = opt_block.get("expirationDate")
    if not isinstance(exp_ts, (int, float)):
        return
    exp_iso = datetime.fromtimestamp(int(exp_ts), tz=timezone.utc).date().isoformat()
    calls = _parse_v7_contracts(opt_block.get("calls"))
    puts = _parse_v7_contracts(opt_block.get("puts"))
    if not calls or not puts:
        return
    chain = OptionChainData(expiry=exp_iso, calls=calls, puts=puts)
    now = time.monotonic()
    with _CHAIN_CACHE_LOCK:
        cutoff = now - _CHAIN_CACHE_TTL_SECONDS
        stale_keys = [k for k, (ts, _) in _RECENT_CHAIN_CACHE.items() if ts < cutoff]
        for k in stale_keys:
            _RECENT_CHAIN_CACHE.pop(k, None)
        while len(_RECENT_CHAIN_CACHE) >= 24:
            oldest_key = min(_RECENT_CHAIN_CACHE.items(), key=lambda item: item[1][0])[0]
            _RECENT_CHAIN_CACHE.pop(oldest_key, None)
        _RECENT_CHAIN_CACHE[(ticker.upper(), exp_iso)] = (now, chain)


def fetch_yahoo_v7_options_expirations(ticker: str) -> list[str]:
    """Fetch sorted ISO option expiration dates via `/v7/finance/options/{ticker}` (~230ms)."""
    payload = _yahoo_direct_get_json(f"/v7/finance/options/{ticker}", timeout=5.0)
    results = ((payload.get("optionChain") or {}).get("result")) or []
    if not results or not isinstance(results[0], dict):
        return []

    res0 = results[0]
    raw_exps = res0.get("expirationDates") or []
    expirations = sorted(
        {
            datetime.fromtimestamp(int(ts), tz=timezone.utc).date().isoformat()
            for ts in raw_exps
            if isinstance(ts, (int, float))
        }
    )

    opt_blocks = res0.get("options") or []
    if isinstance(opt_blocks, list) and opt_blocks and isinstance(opt_blocks[0], dict):
        _cache_option_block(ticker, opt_blocks[0])

    return expirations


def fetch_yahoo_v7_option_chain(ticker: str, expiry: str) -> OptionChainData | None:
    """Fetch option chain for `expiry` (`YYYY-MM-DD`) via `/v7/finance/options/{ticker}?date=...`."""
    key = (ticker.upper(), expiry)
    now = time.monotonic()
    with _CHAIN_CACHE_LOCK:
        cached = _RECENT_CHAIN_CACHE.get(key)
        if cached is not None and (now - cached[0]) <= _CHAIN_CACHE_TTL_SECONDS:
            return cached[1]

    exp_dt = datetime.fromisoformat(expiry).replace(tzinfo=timezone.utc)
    exp_ts = int(exp_dt.timestamp())

    payload = _yahoo_direct_get_json(
        f"/v7/finance/options/{ticker}",
        params={"date": exp_ts},
        timeout=5.0,
    )
    results = ((payload.get("optionChain") or {}).get("result")) or []
    if not results or not isinstance(results[0], dict):
        return None

    opt_blocks = results[0].get("options") or []
    if not isinstance(opt_blocks, list) or not opt_blocks or not isinstance(opt_blocks[0], dict):
        return None

    block = opt_blocks[0]
    calls = _parse_v7_contracts(block.get("calls"))
    puts = _parse_v7_contracts(block.get("puts"))
    if not calls or not puts:
        return None

    chain = OptionChainData(expiry=expiry, calls=calls, puts=puts)
    with _CHAIN_CACHE_LOCK:
        _RECENT_CHAIN_CACHE[key] = (time.monotonic(), chain)
    return chain
