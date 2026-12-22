"""
Earnings data orchestration service.

Fetches market prices, historical earnings dates, and options chains through an
injectable ``MarketDataProvider`` (defaulting to ``YFinanceProvider``),
delegates calculations to pure analytics functions (including Black-Scholes IV
solving), caches results in SQLite, and gracefully serves stale cached payloads
when upstream data fetches fail.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import logging
import math
import os
import re
import threading
import time
from datetime import date, datetime, timedelta
from typing import Any, Callable, Literal
from zoneinfo import ZoneInfo

from app.config import settings
from app.db.cache import SQLiteCache
from app.services.memory import trim_process_memory
from app.models.earnings import (
    AtmOptionsGreeks,
    CalendarEarningsItem,
    CalendarEarningsResponse,
    EarningsReportResponse,
    OptionGreeks,
    OptionsImpliedMove,
    ScreenerResponse,
    ScreenerRow,
    TickerContext,
    UpcomingEarningsItem,
    UpcomingEarningsResponse,
)
from app.services.analytics import (
    RawEarningsRelease,
    bs_greeks,
    classify_options_valuation,
    compute_earnings_events,
    compute_earnings_summary,
    compute_price_context,
    decompose_pure_earnings_move,
    solve_implied_volatility,
)
from app.services.providers import (
    MarketDataProvider,
    OptionContract,
    ProviderError,
    YFinanceProvider,
)
from app.services.rust_bridge import get_rust_engine

logger = logging.getLogger(__name__)

TICKER_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,9}$")
DEFAULT_RISK_FREE_RATE = 0.04  # ~4% annualized US T-bill baseline
_NY_TZ = ZoneInfo("America/New_York")

QUICK_WATCH_WARMUP_TICKERS: tuple[str, ...] = (
    "NVDA",
    "AVGO",
    "AAPL",
    "MSFT",
    "META",
    "AMZN",
    "TSLA",
    "MU",
)


def us_market_now() -> datetime:
    """Return current wall-clock time in US Eastern Time (America/New_York)."""
    return datetime.now(_NY_TZ)


def us_market_today() -> date:
    """Return current calendar date in US Eastern Time (America/New_York)."""
    return us_market_now().date()


def _is_release_past(earnings_date: date, session: str, now_et: datetime) -> bool:
    """
    Return True once an earnings release has already occurred in US Eastern time:
    - Any date strictly before today (ET)
    - Same-day BMO release after 10:00 ET (market open)
    - Same-day AMC release after 20:00 ET (US after-hours close)
    """
    today_et = now_et.date()
    if earnings_date < today_et:
        return True
    if earnings_date == today_et:
        sess = (session or "").upper()
        if sess == "BMO" and now_et.hour >= 10:
            return True
        if sess == "AMC" and now_et.hour >= 20:
            return True
    return False


def _hydrate_upcoming_response(
    cached_payload: dict[str, Any],
    *,
    now_et: datetime,
    window_days: int,
) -> tuple[UpcomingEarningsResponse, bool]:
    """
    Recompute `days_until` live against US Eastern Time, drop already-reported events,
    and indicate whether a US day rollover or dropped event requires a background refresh.
    """
    today_et = now_et.date()
    today_iso = today_et.isoformat()
    payload = dict(cached_payload)
    cached_as_of = str(payload.get("as_of") or "")
    raw_items = payload.get("items") or []

    fresh_items: list[UpcomingEarningsItem] = []
    dropped_any = False

    for raw in raw_items:
        try:
            item = UpcomingEarningsItem.model_validate(raw)
            ev_date = date.fromisoformat(item.earnings_date)
        except Exception:
            dropped_any = True
            continue

        if _is_release_past(ev_date, item.session, now_et):
            dropped_any = True
            continue

        delta = (ev_date - today_et).days
        if delta > window_days:
            continue

        fresh_items.append(item.model_copy(update={"days_until": delta}))

    fresh_items.sort(key=lambda x: (x.days_until, x.ticker))
    response = UpcomingEarningsResponse(
        as_of=today_iso,
        window_days=int(payload.get("window_days") or window_days),
        watchlist_size=int(payload.get("watchlist_size") or len(fresh_items)),
        cached=True,
        items=fresh_items,
    )
    needs_eod_refresh = (cached_as_of != today_iso) or dropped_any
    return response, needs_eod_refresh

ALLOWED_SECTORS: tuple[str, ...] = (
    "Tech & AI",
    "Semis",
    "Software",
    "Financials",
    "Healthcare",
    "Consumer",
    "Energy & Ind",
    "Fintech & Growth",
)

WATCHLIST_SECTORS: dict[str, str] = {
    # Tech & AI (12)
    "NVDA": "Tech & AI",
    "AAPL": "Tech & AI",
    "MSFT": "Tech & AI",
    "AMZN": "Tech & AI",
    "META": "Tech & AI",
    "GOOGL": "Tech & AI",
    "TSLA": "Tech & AI",
    "NFLX": "Tech & AI",
    "CSCO": "Tech & AI",
    "IBM": "Tech & AI",
    "DELL": "Tech & AI",
    "ANET": "Tech & AI",
    # Semis (16)
    "AVGO": "Semis",
    "AMD": "Semis",
    "MU": "Semis",
    "QCOM": "Semis",
    "INTC": "Semis",
    "TXN": "Semis",
    "AMAT": "Semis",
    "LRCX": "Semis",
    "KLAC": "Semis",
    "MRVL": "Semis",
    "ARM": "Semis",
    "TSM": "Semis",
    "ASML": "Semis",
    "SMCI": "Semis",
    "ON": "Semis",
    "ADI": "Semis",
    # Software (16)
    "PLTR": "Software",
    "ORCL": "Software",
    "CRM": "Software",
    "ADBE": "Software",
    "CRWD": "Software",
    "PANW": "Software",
    "DDOG": "Software",
    "NOW": "Software",
    "SNOW": "Software",
    "APP": "Software",
    "NET": "Software",
    "ZS": "Software",
    "FTNT": "Software",
    "WDAY": "Software",
    "INTU": "Software",
    "MDB": "Software",
    # Financials (10)
    "JPM": "Financials",
    "GS": "Financials",
    "BAC": "Financials",
    "MS": "Financials",
    "WFC": "Financials",
    "C": "Financials",
    "BLK": "Financials",
    "SCHW": "Financials",
    "AXP": "Financials",
    "SPGI": "Financials",
    # Healthcare (10)
    "LLY": "Healthcare",
    "UNH": "Healthcare",
    "JNJ": "Healthcare",
    "ABBV": "Healthcare",
    "MRK": "Healthcare",
    "TMO": "Healthcare",
    "ABT": "Healthcare",
    "ISRG": "Healthcare",
    "AMGN": "Healthcare",
    "PFE": "Healthcare",
    # Consumer (12)
    "COST": "Consumer",
    "WMT": "Consumer",
    "HD": "Consumer",
    "DIS": "Consumer",
    "NKE": "Consumer",
    "MCD": "Consumer",
    "SBUX": "Consumer",
    "TGT": "Consumer",
    "LOW": "Consumer",
    "BKNG": "Consumer",
    "CMG": "Consumer",
    "LULU": "Consumer",
    # Energy & Ind (12)
    "XOM": "Energy & Ind",
    "CVX": "Energy & Ind",
    "COP": "Energy & Ind",
    "SLB": "Energy & Ind",
    "CAT": "Energy & Ind",
    "DE": "Energy & Ind",
    "GE": "Energy & Ind",
    "HON": "Energy & Ind",
    "RTX": "Energy & Ind",
    "LMT": "Energy & Ind",
    "BA": "Energy & Ind",
    "UPS": "Energy & Ind",
    # Fintech & Growth (12)
    "V": "Fintech & Growth",
    "MA": "Fintech & Growth",
    "PYPL": "Fintech & Growth",
    "COIN": "Fintech & Growth",
    "MSTR": "Fintech & Growth",
    "HOOD": "Fintech & Growth",
    "ABNB": "Fintech & Growth",
    "UBER": "Fintech & Growth",
    "SHOP": "Fintech & Growth",
    "DASH": "Fintech & Growth",
    "SOFI": "Fintech & Growth",
    "SPOT": "Fintech & Growth",
}

DEFAULT_WATCHLIST: tuple[str, ...] = tuple(WATCHLIST_SECTORS.keys())


MARKET_DIRECTORY_CACHE_KEY = "market:equity_directory"
MARKET_DIRECTORY_TTL_SECONDS = 24 * 3600  # 24 hours

_NASDAQ_SECTOR_MAP: dict[str, str] = {
    "technology": "Tech & AI",
    "telecommunications": "Tech & AI",
    "finance": "Financials",
    "health care": "Healthcare",
    "healthcare": "Healthcare",
    "consumer discretionary": "Consumer",
    "consumer staples": "Consumer",
    "energy": "Energy & Ind",
    "industrials": "Energy & Ind",
    "basic materials": "Energy & Ind",
    "utilities": "Energy & Ind",
    "real estate": "Financials",
}


def get_ticker_sector(ticker: str, fallback_nasdaq_sector: str | None = None) -> str:
    """Return the canonical Screener sector label for a ticker, falling back to Nasdaq sector if known."""
    mapped = WATCHLIST_SECTORS.get(ticker.strip().upper())
    if mapped:
        return mapped
    if fallback_nasdaq_sector:
        cand = _NASDAQ_SECTOR_MAP.get(fallback_nasdaq_sector.strip().lower())
        if cand:
            return cand
    return "Other"


class TickerNotFoundError(ValueError):
    """Raised when no usable market or earnings data exists for a ticker."""


def _contract_mid_price(contract: OptionContract) -> float | None:
    if (
        contract.bid is not None
        and contract.ask is not None
        and contract.bid > 0
        and contract.ask > 0
    ):
        return (contract.bid + contract.ask) / 2.0
    if contract.last_price is not None and contract.last_price > 0:
        return contract.last_price
    return None


def _extract_atm_snapshot(
    provider: MarketDataProvider,
    ticker_symbol: str,
    expiry: str,
    spot_price: float,
    dte_days: int,
    risk_free_rate: float = DEFAULT_RISK_FREE_RATE,
) -> dict[str, Any] | None:
    """
    Return ATM strike, call/put mid prices, and annualized ATM implied volatility.
    Prefers solving IV directly from option mid prices via Black-Scholes so stale
    off-hours feed IV values never corrupt term-structure decomposition.
    """
    try:
        chain = provider.get_option_chain(ticker_symbol, expiry)
    except ProviderError as exc:
        logger.warning(
            "Options chain unavailable for %s expiry %s: %s",
            ticker_symbol,
            expiry,
            exc,
        )
        return None

    if chain is None or not chain.calls or not chain.puts:
        return None

    calls_by_strike: dict[float, OptionContract] = {}
    for contract in chain.calls:
        calls_by_strike.setdefault(contract.strike, contract)

    puts_by_strike: dict[float, OptionContract] = {}
    for contract in chain.puts:
        puts_by_strike.setdefault(contract.strike, contract)

    common_strikes = sorted(set(calls_by_strike).intersection(puts_by_strike))
    if not common_strikes:
        return None

    atm_strike = float(min(common_strikes, key=lambda k: abs(float(k) - spot_price)))
    call_contract = calls_by_strike[atm_strike]
    put_contract = puts_by_strike[atm_strike]

    call_mid = _contract_mid_price(call_contract)
    put_mid = _contract_mid_price(put_contract)
    if call_mid is None or put_mid is None:
        return None

    # 1. Primary: solve IV directly from call & put mid prices using Black-Scholes
    #    (automatically uses compiled Rust engine when available, else pure Python)
    time_years = max(dte_days, 1) / 365.0
    rust_engine = get_rust_engine()
    iv_solver = rust_engine.solve_implied_volatility if rust_engine is not None else solve_implied_volatility

    solved_ivs: list[float] = []
    call_iv = iv_solver(
        market_price=call_mid,
        spot=spot_price,
        strike=atm_strike,
        time_years=time_years,
        rate=risk_free_rate,
        option_type="call",
    )
    put_iv = iv_solver(
        market_price=put_mid,
        spot=spot_price,
        strike=atm_strike,
        time_years=time_years,
        rate=risk_free_rate,
        option_type="put",
    )
    if call_iv is not None:
        solved_ivs.append(call_iv)
    if put_iv is not None:
        solved_ivs.append(put_iv)

    iv_source: Literal["black_scholes_solver", "market_feed", "unavailable"] = "unavailable"
    atm_iv: float | None = None

    if solved_ivs:
        atm_iv = round(sum(solved_ivs) / len(solved_ivs), 4)
        iv_source = "black_scholes_solver"
    else:
        # 2. Fallback: market feed IV if within sensible bounds
        feed_ivs: list[float] = []
        for raw_iv in (call_contract.implied_volatility, put_contract.implied_volatility):
            if raw_iv is not None and 0.01 < raw_iv < 5.0:
                feed_ivs.append(raw_iv)
        if feed_ivs:
            atm_iv = round(sum(feed_ivs) / len(feed_ivs), 4)
            iv_source = "market_feed"

    return {
        "atm_strike": atm_strike,
        "call_mid": round(call_mid, 2),
        "put_mid": round(put_mid, 2),
        "atm_iv": atm_iv,
        "iv_source": iv_source,
    }


def _compute_atm_greeks(
    spot_price: float,
    atm_strike: float,
    dte_days: int,
    post_iv: float | None,
    risk_free_rate: float = DEFAULT_RISK_FREE_RATE,
) -> AtmOptionsGreeks | None:
    """Compute ATM Call/Put Black-Scholes Greeks via Rust engine (or pure-Python fallback)."""
    if post_iv is None or post_iv <= 0 or dte_days < 0:
        return None

    time_years = max(dte_days, 1) / 365.0
    rust_engine = get_rust_engine()
    greeks_fn = rust_engine.bs_greeks if rust_engine is not None else bs_greeks
    engine_name: Literal["rust", "python"] = "rust" if rust_engine is not None else "python"

    call_g = greeks_fn(
        spot=spot_price,
        strike=atm_strike,
        time_years=time_years,
        rate=risk_free_rate,
        sigma=post_iv,
        option_type="call",
    )
    put_g = greeks_fn(
        spot=spot_price,
        strike=atm_strike,
        time_years=time_years,
        rate=risk_free_rate,
        sigma=post_iv,
        option_type="put",
    )
    if call_g is None or put_g is None:
        return None

    return AtmOptionsGreeks(
        call=OptionGreeks(
            price=call_g["price"],
            delta=call_g["delta"],
            gamma=call_g["gamma"],
            vega_per_1pct=call_g["vega_per_1pct"],
            theta_daily=call_g["theta_daily"],
        ),
        put=OptionGreeks(
            price=put_g["price"],
            delta=put_g["delta"],
            gamma=put_g["gamma"],
            vega_per_1pct=put_g["vega_per_1pct"],
            theta_daily=put_g["theta_daily"],
        ),
        straddle_theta_daily=round(call_g["theta_daily"] + put_g["theta_daily"], 4),
        straddle_vega_per_1pct=round(call_g["vega_per_1pct"] + put_g["vega_per_1pct"], 4),
        engine=engine_name,
    )


def _read_single_cache_entry(
    cache: SQLiteCache | None,
    cache_key: str,
    sym: str,
) -> dict[str, Any]:
    if cache is None:
        return {}
    getter = getattr(cache, "get_json_field", None)
    if callable(getter):
        entry = getter(cache_key, sym, allow_stale=True)
        return entry if isinstance(entry, dict) else {}
    return {}


def _lookup_cached_ticker_context(
    ticker_symbol: str,
    cache: SQLiteCache | None,
    *,
    existing: TickerContext | None = None,
    price_ctx: dict[str, float | None] | None = None,
) -> tuple[TickerContext | None, str | None]:
    """
    Build a lightweight ``TickerContext`` for a single ticker strictly from local
    SQLite cache (``json_extract`` ~150 bytes/key — zero multi-MB JSON parse)
    merged with optional bar-derived 52W range metrics.
    """
    sym = ticker_symbol.strip().upper()
    dir_entry = _read_single_cache_entry(cache, MARKET_DIRECTORY_CACHE_KEY, sym)

    from app.services.sec_bulk_frames import SEC_BULK_FUNDAMENTALS_CACHE_KEY

    bulk_entry = _read_single_cache_entry(cache, SEC_BULK_FUNDAMENTALS_CACHE_KEY, sym)

    # Start with existing / bar-derived values so 52W metrics persist on cached reads
    base = existing.model_dump() if existing is not None else {}
    if price_ctx:
        for k, v in price_ctx.items():
            if v is not None:
                base[k] = v

    fallback_name: str | None = None
    if dir_entry:
        raw_name = dir_entry.get("name")
        if isinstance(raw_name, str) and raw_name.strip():
            fallback_name = raw_name.strip()
        mc_val = dir_entry.get("mc")
        if isinstance(mc_val, (int, float)) and mc_val > 0:
            base["market_cap_musd"] = float(mc_val)
        vol_val = dir_entry.get("vol")
        if isinstance(vol_val, (int, float)) and vol_val >= 0:
            base["volume"] = int(vol_val)
        chg_val = dir_entry.get("chg")
        if isinstance(chg_val, (int, float)):
            base["change_pct"] = float(chg_val)
        ind_val = dir_entry.get("ind")
        if isinstance(ind_val, str) and ind_val.strip():
            base["industry"] = ind_val.strip()
        ctry_val = dir_entry.get("ctry")
        if isinstance(ctry_val, str) and ctry_val.strip():
            base["country"] = ctry_val.strip()
        ipo_val = dir_entry.get("ipo")
        if isinstance(ipo_val, int):
            base["ipo_year"] = ipo_val
        nasdaq_sec = dir_entry.get("sec") if isinstance(dir_entry.get("sec"), str) else None
        base["sector"] = get_ticker_sector(sym, fallback_nasdaq_sector=nasdaq_sec)
    elif sym in WATCHLIST_SECTORS:
        base["sector"] = WATCHLIST_SECTORS[sym]

    if bulk_entry:
        if isinstance(bulk_entry.get("ttm_rev"), (int, float)):
            base["ttm_revenue_musd"] = float(bulk_entry["ttm_rev"])
        if isinstance(bulk_entry.get("ttm_ni"), (int, float)):
            base["ttm_net_income_musd"] = float(bulk_entry["ttm_ni"])
        if isinstance(bulk_entry.get("yoy"), (int, float)):
            base["revenue_yoy_pct"] = float(bulk_entry["yoy"])
        if isinstance(bulk_entry.get("nm"), (int, float)):
            base["net_margin_pct"] = float(bulk_entry["nm"])
        if isinstance(bulk_entry.get("gm"), (int, float)):
            base["gross_margin_pct"] = float(bulk_entry["gm"])
        if isinstance(bulk_entry.get("om"), (int, float)):
            base["operating_margin_pct"] = float(bulk_entry["om"])
        if isinstance(bulk_entry.get("cash"), (int, float)) and bulk_entry["cash"] >= 0:
            base["cash_musd"] = float(bulk_entry["cash"])

    # Overlay fresher individual 8Q SEC fundamentals if already cached for this ticker
    if cache is not None:
        fund_payload, _ = cache.get_with_meta(f"sec:fundamentals:{sym}:q8")
        if isinstance(fund_payload, dict):
            fsum = fund_payload.get("summary")
            if isinstance(fsum, dict):
                if isinstance(fsum.get("latest_revenue_yoy_pct"), (int, float)):
                    base["revenue_yoy_pct"] = float(fsum["latest_revenue_yoy_pct"])
                if isinstance(fsum.get("latest_net_margin_pct"), (int, float)):
                    base["net_margin_pct"] = float(fsum["latest_net_margin_pct"])
                if isinstance(fsum.get("latest_gross_margin_pct"), (int, float)):
                    base["gross_margin_pct"] = float(fsum["latest_gross_margin_pct"])
            fquarters = fund_payload.get("quarters")
            if isinstance(fquarters, list) and fquarters:
                latest_fq = max(
                    (q for q in fquarters if isinstance(q, dict)),
                    key=lambda q: str(q.get("period_end") or ""),
                    default=None,
                )
                if isinstance(latest_fq, dict) and isinstance(latest_fq.get("operating_margin_pct"), (int, float)):
                    base["operating_margin_pct"] = float(latest_fq["operating_margin_pct"])
                if (base.get("ttm_revenue_musd") is None or base.get("ttm_net_income_musd") is None) and len(fquarters) >= 4:
                    sorted_q = sorted(
                        (q for q in fquarters if isinstance(q, dict)),
                        key=lambda q: str(q.get("period_end") or ""),
                        reverse=True,
                    )[:4]
                    q_revs = [q.get("revenue_musd") for q in sorted_q]
                    if base.get("ttm_revenue_musd") is None and all(isinstance(x, (int, float)) for x in q_revs):
                        base["ttm_revenue_musd"] = sum(float(x) for x in q_revs)
                    q_nis = [q.get("net_income_musd") for q in sorted_q]
                    if base.get("ttm_net_income_musd") is None and all(isinstance(x, (int, float)) for x in q_nis):
                        base["ttm_net_income_musd"] = sum(float(x) for x in q_nis)

    mc_musd = base.get("market_cap_musd")
    ttm_ni = base.get("ttm_net_income_musd")
    ttm_rev = base.get("ttm_revenue_musd")
    if isinstance(mc_musd, (int, float)) and mc_musd > 0:
        if isinstance(ttm_ni, (int, float)) and ttm_ni > 0:
            raw_pe = mc_musd / ttm_ni
            if 0.1 <= raw_pe <= 999.0:
                base["pe_ratio"] = round(raw_pe, 2)
        if isinstance(ttm_rev, (int, float)) and ttm_rev > 0:
            raw_ps = mc_musd / ttm_rev
            if 0.01 <= raw_ps <= 500.0:
                base["ps_ratio"] = round(raw_ps, 2)

    has_any = any(v is not None for v in base.values())
    if not has_any:
        return None, fallback_name
    return TickerContext.model_validate(base), fallback_name


def _hydrate_cached_report(
    cached_payload: dict[str, Any],
    cache: SQLiteCache | None = None,
    *,
    include_context: bool = True,
) -> EarningsReportResponse:
    """Validate a cached report payload and hydrate missing ATM Greeks, company name & context locally."""
    payload = dict(cached_payload)
    payload["cached"] = True
    report = EarningsReportResponse.model_validate(payload)
    if report.company_name is None and cache is not None:
        from app.services.providers.sec_earnings_fast import lookup_cached_company_name

        report.company_name = lookup_cached_company_name(report.ticker, cache)
    if include_context and cache is not None:
        ctx, dir_name = _lookup_cached_ticker_context(report.ticker, cache, existing=report.context)
        if ctx is not None:
            report.context = ctx
        if report.company_name is None and dir_name:
            report.company_name = dir_name
    oi = report.options_implied
    if oi is not None and oi.atm_greeks is None and oi.post_earnings_atm_iv is not None:
        oi.atm_greeks = _compute_atm_greeks(
            spot_price=oi.spot_price,
            atm_strike=oi.atm_strike,
            dte_days=oi.dte_days,
            post_iv=oi.post_earnings_atm_iv,
        )
    return report


def merge_scraped_eps_into_report(
    report: EarningsReportResponse,
    scraped_releases: list[RawEarningsRelease],
) -> tuple[EarningsReportResponse, bool]:
    """
    Merge historical EPS estimate/actual/surprise values from a full calendar scrape
    onto fast-path SEC 8-K events (matching within ±4 calendar days) and recompute summary.
    """
    candidates = [
        rel
        for rel in scraped_releases
        if rel.eps_actual is not None or rel.eps_estimate is not None
    ]
    if not candidates or not report.events:
        return report, False

    used_indices: set[int] = set()
    updated_events = []
    changed = False

    for ev in report.events:
        if ev.eps_actual is not None and ev.eps_estimate is not None:
            updated_events.append(ev)
            continue

        try:
            ev_date = date.fromisoformat(ev.earnings_date)
        except ValueError:
            updated_events.append(ev)
            continue

        best_idx: int | None = None
        best_diff = 999
        for idx, rel in enumerate(candidates):
            if idx in used_indices:
                continue
            diff = abs((rel.earnings_date - ev_date).days)
            if diff <= 4 and diff < best_diff:
                best_diff = diff
                best_idx = idx

        if best_idx is None:
            updated_events.append(ev)
            continue

        used_indices.add(best_idx)
        rel = candidates[best_idx]
        new_est = ev.eps_estimate if ev.eps_estimate is not None else rel.eps_estimate
        new_act = ev.eps_actual if ev.eps_actual is not None else rel.eps_actual
        new_surp = ev.eps_surprise_pct if ev.eps_surprise_pct is not None else rel.eps_surprise_pct

        if (new_est, new_act, new_surp) != (ev.eps_estimate, ev.eps_actual, ev.eps_surprise_pct):
            changed = True
            updated_events.append(
                ev.model_copy(
                    update={
                        "eps_estimate": new_est,
                        "eps_actual": new_act,
                        "eps_surprise_pct": new_surp,
                    }
                )
            )
        else:
            updated_events.append(ev)

    if not changed:
        return report, False

    new_summary = compute_earnings_summary(updated_events)
    enriched = report.model_copy(
        update={
            "events": updated_events,
            "summary": new_summary,
            "cached": False,
        }
    )
    return enriched, True


class EarningsService:
    def __init__(
        self,
        cache: SQLiteCache | None = None,
        ttl_seconds: int | None = None,
        provider: MarketDataProvider | None = None,
        stale_while_revalidate: bool = False,
    ) -> None:
        self.cache = cache or SQLiteCache(settings.cache_db_path)
        self.ttl_seconds = ttl_seconds if ttl_seconds is not None else settings.earnings_cache_ttl_seconds
        self.provider: MarketDataProvider = provider or YFinanceProvider(cache=self.cache)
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

    def _persist_implied_snapshot(self, report: EarningsReportResponse) -> None:
        """Persist pre-earnings options implied move snapshot for post-release scorecard grading."""
        oi = report.options_implied
        if oi is None or not oi.next_earnings_date:
            return
        try:
            next_dt = date.fromisoformat(oi.next_earnings_date)
        except ValueError:
            return
        if next_dt < us_market_today():
            return
        if oi.pure_earnings_implied_move_pct is not None and math.isfinite(oi.pure_earnings_implied_move_pct) and oi.pure_earnings_implied_move_pct > 0:
            implied_val = float(oi.pure_earnings_implied_move_pct)
            is_pure = True
        elif oi.total_expiry_implied_move_pct is not None and math.isfinite(oi.total_expiry_implied_move_pct) and oi.total_expiry_implied_move_pct > 0:
            implied_val = float(oi.total_expiry_implied_move_pct)
            is_pure = False
        else:
            return
        snap_key = f"implied_snap:{report.ticker}:{oi.next_earnings_date}"
        try:
            self.cache.set(
                snap_key,
                {
                    "ticker": report.ticker,
                    "earnings_date": oi.next_earnings_date,
                    "implied_move_pct": round(implied_val, 2),
                    "is_pure_implied": is_pure,
                    "valuation_vs_history": oi.valuation_vs_history,
                    "captured_as_of": report.as_of,
                },
                ttl_seconds=120 * 86400,
            )
        except Exception as exc:
            logger.debug("Unable to persist implied snapshot for %s: %s", report.ticker, exc)

    def get_earnings_report(
        self,
        raw_ticker: str,
        quarters: int = 12,
        force_refresh: bool = False,
    ) -> EarningsReportResponse:
        ticker_symbol = raw_ticker.strip().upper()
        if not TICKER_PATTERN.match(ticker_symbol) or ".." in ticker_symbol:
            raise ValueError(f"Invalid ticker symbol: '{raw_ticker}'")

        cache_key = f"earnings:{ticker_symbol}:q{quarters}"
        neg_key = f"notfound:{ticker_symbol}"

        if not force_refresh and self.cache.get(neg_key) is not None:
            raise TickerNotFoundError(f"No historical price data found for '{ticker_symbol}'.")

        cached_payload, is_stale = self.cache.get_with_meta(cache_key)
        if cached_payload is not None and not is_stale:
            # Auto-invalidate at US day rollover if the stock's scheduled catalyst date has passed
            oi_raw = cached_payload.get("options_implied")
            next_ed_str = oi_raw.get("next_earnings_date") if isinstance(oi_raw, dict) else None
            if isinstance(next_ed_str, str) and next_ed_str:
                try:
                    if date.fromisoformat(next_ed_str) < us_market_today():
                        is_stale = True
                except ValueError:
                    pass

        if not force_refresh and cached_payload is not None:
            if not is_stale:
                return _hydrate_cached_report(cached_payload, self.cache)
            if self.stale_while_revalidate:
                def _bg_refresh() -> None:
                    fresh = self._fetch_and_compute(ticker_symbol, quarters=quarters)
                    self.cache.set(cache_key, fresh.model_dump(), ttl_seconds=self.ttl_seconds)
                    self._persist_implied_snapshot(fresh)

                self._schedule_background_refresh(cache_key, _bg_refresh)
                return _hydrate_cached_report(cached_payload, self.cache)

        try:
            report = self._fetch_and_compute(ticker_symbol, quarters=quarters)
        except TickerNotFoundError:
            if cached_payload is not None:
                logger.warning(
                    "Upstream returned empty for %s; serving stale cached report",
                    ticker_symbol,
                )
                return _hydrate_cached_report(cached_payload, self.cache)
            self.cache.set(neg_key, {"missing": True}, ttl_seconds=600)
            raise
        except Exception as exc:
            if cached_payload is not None:
                logger.warning(
                    "Upstream fetch failed for %s (%s); serving stale cached report",
                    ticker_symbol,
                    exc,
                )
                return _hydrate_cached_report(cached_payload, self.cache)
            raise

        self.cache.delete(neg_key)
        self.cache.set(cache_key, report.model_dump(), ttl_seconds=self.ttl_seconds)
        self._persist_implied_snapshot(report)

        if (
            self.stale_while_revalidate
            and getattr(self.provider, "supports_background_eps_enrichment", False)
            and any(ev.eps_actual is None for ev in report.events[4:])
        ):
            self._schedule_background_eps_enrichment(cache_key, ticker_symbol, quarters)

        return report

    def _schedule_background_eps_enrichment(
        self,
        cache_key: str,
        ticker_symbol: str,
        quarters: int,
    ) -> None:
        scrape_fn = getattr(self.provider, "get_scraped_earnings_dates", None)
        if not callable(scrape_fn):
            return

        def _bg_enrich() -> None:
            scraped = scrape_fn(ticker_symbol, limit=quarters + 12, background=True)
            if not scraped:
                return
            cached_payload, _ = self.cache.get_with_meta(cache_key)
            if cached_payload is None:
                return
            current_report = EarningsReportResponse.model_validate(cached_payload)
            enriched_report, changed = merge_scraped_eps_into_report(current_report, scraped)
            if changed:
                self.cache.set(cache_key, enriched_report.model_dump(), ttl_seconds=self.ttl_seconds)

        self._schedule_background_refresh(f"enrich:{cache_key}", _bg_enrich)

    def get_upcoming_earnings(
        self,
        days: int = 60,
        force_refresh: bool = False,
        watchlist: tuple[str, ...] = DEFAULT_WATCHLIST,
    ) -> UpcomingEarningsResponse:
        cache_key = f"upcoming:d{days}:w{len(watchlist)}"
        now_et = us_market_now()
        cached_payload, is_stale = self.cache.get_with_meta(cache_key)

        if not force_refresh and cached_payload is not None:
            hydrated, needs_eod_refresh = _hydrate_upcoming_response(
                cached_payload,
                now_et=now_et,
                window_days=days,
            )
            effective_stale = is_stale or needs_eod_refresh
            if not effective_stale:
                return hydrated
            if self.stale_while_revalidate:
                def _bg_refresh_upcoming() -> None:
                    fresh = self._fetch_upcoming_calendar(days=days, watchlist=watchlist)
                    self.cache.set(cache_key, fresh.model_dump(), ttl_seconds=max(self.ttl_seconds, 21600))

                self._schedule_background_refresh(cache_key, _bg_refresh_upcoming)
                return hydrated

        try:
            response = self._fetch_upcoming_calendar(days=days, watchlist=watchlist)
        except Exception as exc:
            if cached_payload is not None:
                logger.warning(
                    "Upstream upcoming calendar fetch failed (%s); serving stale cached calendar",
                    exc,
                )
                hydrated, _ = _hydrate_upcoming_response(
                    cached_payload,
                    now_et=now_et,
                    window_days=days,
                )
                return hydrated
            raise

        # Cache calendar for 6 hours (auto-rolls over on US Eastern midnight as well)
        self.cache.set(cache_key, response.model_dump(), ttl_seconds=max(self.ttl_seconds, 21600))
        return response

    def get_earnings_calendar(
        self,
        *,
        start_date: date,
        end_date: date,
        force_refresh: bool = False,
    ) -> CalendarEarningsResponse:
        """
        Return market-wide US earnings calendar entries across `[start_date, end_date]`
        (weekdays), powered by Nasdaq's daily earnings calendar with per-day SQLite caching
        and automatic fallback/enrichment from our tracked upcoming watchlist for far-future dates.
        """
        from app.services.providers.nasdaq_direct import fetch_nasdaq_daily_earnings_calendar

        if end_date < start_date:
            start_date, end_date = end_date, start_date

        today_et = us_market_today()
        weekdays: list[date] = []
        cursor = start_date
        while cursor <= end_date:
            if cursor.weekday() < 5:
                weekdays.append(cursor)
            cursor += timedelta(days=1)

        per_day_rows: dict[str, list[dict[str, Any]]] = {}
        stale_fallback: dict[str, list[dict[str, Any]]] = {}
        missing_dates: list[date] = []

        for d in weekdays:
            iso = d.isoformat()
            day_key = f"cal_day:{iso}"
            cached_day, is_stale = self.cache.get_with_meta(day_key)
            if isinstance(cached_day, dict) and isinstance(cached_day.get("items"), list):
                stale_fallback[iso] = cached_day["items"]
                if not force_refresh and not is_stale:
                    per_day_rows[iso] = cached_day["items"]
                    continue
            missing_dates.append(d)

        all_cached = len(missing_dates) == 0 and len(weekdays) > 0

        if missing_dates:
            def _fetch_one(target_date: date) -> tuple[str, list[dict[str, Any]] | None]:
                iso_d = target_date.isoformat()
                try:
                    rows = fetch_nasdaq_daily_earnings_calendar(target_date)
                    return iso_d, rows
                except Exception as exc:
                    logger.warning("Nasdaq daily calendar fetch failed for %s: %s", iso_d, exc)
                    return iso_d, None

            with ThreadPoolExecutor(max_workers=min(6, len(missing_dates))) as pool:
                for iso_d, rows in pool.map(_fetch_one, missing_dates):
                    if rows is not None:
                        per_day_rows[iso_d] = rows
                        d_obj = date.fromisoformat(iso_d)
                        # Past completed days rarely change -> 24h TTL; current/upcoming -> 6h TTL
                        ttl = 86400 if d_obj < (today_et - timedelta(days=1)) else 21600
                        self.cache.set(
                            f"cal_day:{iso_d}",
                            {"as_of": today_et.isoformat(), "items": rows},
                            ttl_seconds=ttl,
                        )
                    elif iso_d in stale_fallback:
                        per_day_rows[iso_d] = stale_fallback[iso_d]
                    else:
                        per_day_rows[iso_d] = []

        # Combine by (earnings_date, ticker) so Nasdaq rows take precedence
        merged: dict[tuple[str, str], dict[str, Any]] = {}
        for iso_d, rows in per_day_rows.items():
            for row in rows:
                if not isinstance(row, dict):
                    continue
                sym = str(row.get("ticker") or "").strip().upper()
                if not sym:
                    continue
                merged[(iso_d, sym)] = dict(row)

        # Merge cached upcoming watchlist items so far-future months (60-90d out) are also populated
        start_iso = start_date.isoformat()
        end_iso = end_date.isoformat()
        upcoming_items: list[dict[str, Any]] = []
        for win in (90, 60):
            cached_up = self.cache.get(f"upcoming:d{win}:w{len(DEFAULT_WATCHLIST)}")
            if isinstance(cached_up, dict) and isinstance(cached_up.get("items"), list):
                upcoming_items = cached_up["items"]
                break

        needs_dir = bool(upcoming_items) or any(
            row.get("market_cap_musd") is None or not row.get("company_name") for row in merged.values()
        )
        dir_map: dict[str, Any] = {}
        if needs_dir:
            directory = self.cache.get(MARKET_DIRECTORY_CACHE_KEY, allow_stale=True)
            if isinstance(directory, dict):
                dir_map = directory

        if dir_map:
            for (_, sym), row in merged.items():
                profile = dir_map.get(sym)
                if not isinstance(profile, dict):
                    continue
                if row.get("market_cap_musd") is None and isinstance(profile.get("mc"), (int, float)) and profile["mc"] > 0:
                    row["market_cap_musd"] = float(profile["mc"])
                if not row.get("company_name") and profile.get("name"):
                    row["company_name"] = profile.get("name")

        if upcoming_items:
            for raw in upcoming_items:
                if not isinstance(raw, dict):
                    continue
                iso_d = str(raw.get("earnings_date") or "")[:10]
                sym = str(raw.get("ticker") or "").strip().upper()
                if not iso_d or not sym or iso_d < start_iso or iso_d > end_iso:
                    continue
                key = (iso_d, sym)
                if key in merged:
                    existing = merged[key]
                    if existing.get("eps_estimate") is None and raw.get("eps_estimate") is not None:
                        existing["eps_estimate"] = raw.get("eps_estimate")
                    if existing.get("session") == "TBD" and raw.get("session") in ("BMO", "AMC"):
                        existing["session"] = raw.get("session")
                    continue
                profile = dir_map.get(sym) if isinstance(dir_map.get(sym), dict) else {}
                merged[key] = {
                    "ticker": sym,
                    "company_name": profile.get("name"),
                    "earnings_date": iso_d,
                    "session": raw.get("session") if raw.get("session") in ("BMO", "AMC") else "TBD",
                    "eps_estimate": raw.get("eps_estimate"),
                    "eps_actual": None,
                    "market_cap_musd": profile.get("mc"),
                    "source": "watchlist",
                }

        items: list[CalendarEarningsItem] = []
        for (iso_d, sym), row in merged.items():
            try:
                d_obj = date.fromisoformat(iso_d)
            except ValueError:
                continue
            sess_raw = str(row.get("session") or "TBD").upper()
            sess: Literal["BMO", "AMC", "TBD"] = (
                sess_raw if sess_raw in ("BMO", "AMC", "TBD") else "TBD"
            )
            items.append(
                CalendarEarningsItem(
                    ticker=sym,
                    company_name=row.get("company_name"),
                    earnings_date=iso_d,
                    session=sess,
                    days_until=(d_obj - today_et).days,
                    eps_estimate=row.get("eps_estimate"),
                    eps_actual=row.get("eps_actual"),
                    market_cap_musd=row.get("market_cap_musd"),
                    source="watchlist" if row.get("source") == "watchlist" else "nasdaq",
                )
            )

        items.sort(
            key=lambda it: (
                it.earnings_date,
                -(it.market_cap_musd if it.market_cap_musd is not None else -1.0),
                it.ticker,
            )
        )

        return CalendarEarningsResponse(
            as_of=today_et.isoformat(),
            start_date=start_iso,
            end_date=end_iso,
            total_count=len(items),
            cached=all_cached,
            items=items,
        )

    def prewarm_cold_cache(
        self,
        *,
        tickers: tuple[str, ...] | None = None,
        quarters: int = 12,
        upcoming_days: int = 60,
        inter_ticker_delay: float = 0.15,
        sleep_fn: Callable[[float], None] = time.sleep,
        max_workers: int = 2,
        limit: int | None = None,
    ) -> dict[str, int]:
        """
        Politely warm missing cold-start cache entries (60D upcoming calendar +
        full 100-ticker institutional watchlist) so fresh Render instances serve a
        deeply populated Screener without blocking live requests or tripping rate limits.
        """
        summary = {"upcoming_warmed": 0, "warmed": 0, "skipped": 0, "failed": 0}
        upcoming_tickers: list[str] = []

        upcoming_key = f"upcoming:d{upcoming_days}:w{len(DEFAULT_WATCHLIST)}"
        cached_upcoming = self.cache.get(upcoming_key)
        if cached_upcoming is None:
            try:
                upcoming_resp = self.get_upcoming_earnings(days=upcoming_days, force_refresh=False)
                summary["upcoming_warmed"] = 1
                upcoming_tickers = [item.ticker for item in upcoming_resp.items]
            except Exception as exc:
                logger.warning("Cold-start upcoming calendar pre-warm skipped: %s", exc)
        elif isinstance(cached_upcoming.get("items"), list):
            upcoming_tickers = [
                str(item.get("ticker", "")).strip().upper()
                for item in cached_upcoming["items"]
                if isinstance(item, dict) and item.get("ticker")
            ]

        if tickers is None:
            # Prioritize Quick Watch 8, then soonest upcoming earnings, then remaining watchlist
            ordered: list[str] = []
            seen_order: set[str] = set()
            for sym in (*QUICK_WATCH_WARMUP_TICKERS, *upcoming_tickers, *DEFAULT_WATCHLIST):
                clean = sym.strip().upper()
                if clean and clean not in seen_order:
                    seen_order.add(clean)
                    ordered.append(clean)
            if limit is None:
                raw_env_limit = os.getenv("CATALYST_PREWARM_LIMIT", "").strip()
                if raw_env_limit.isdigit() and int(raw_env_limit) > 0:
                    limit = int(raw_env_limit)
            if limit is not None and limit > 0:
                ordered = ordered[:limit]
            target_tickers: tuple[str, ...] = tuple(ordered)
        else:
            target_tickers = tickers

        pending_tickers: list[str] = []
        for raw_sym in target_tickers:
            sym = raw_sym.strip().upper()
            if not sym or not TICKER_PATTERN.match(sym) or ".." in sym:
                continue
            cache_key = f"earnings:{sym}:q{quarters}"
            if self.cache.get(cache_key) is not None:
                summary["skipped"] += 1
                continue
            pending_tickers.append(sym)

        effective_workers = max(1, int(max_workers))
        use_concurrent = (
            effective_workers > 1
            and sleep_fn is time.sleep
            and len(pending_tickers) > 1
        )

        if not use_concurrent:
            for idx, sym in enumerate(pending_tickers):
                try:
                    self.get_earnings_report(sym, quarters=quarters, force_refresh=False)
                    summary["warmed"] += 1
                except Exception as exc:
                    summary["failed"] += 1
                    logger.warning("Cold-start pre-warm failed for %s: %s", sym, exc)
                if inter_ticker_delay > 0 and idx < len(pending_tickers) - 1:
                    sleep_fn(inter_ticker_delay)
            return summary

        queue_lock = threading.Lock()
        summary_lock = threading.Lock()
        next_idx = 0
        total_pending = len(pending_tickers)

        def _prewarm_worker() -> None:
            nonlocal next_idx
            while True:
                with queue_lock:
                    if next_idx >= total_pending:
                        return
                    sym = pending_tickers[next_idx]
                    next_idx += 1
                    has_more = next_idx < total_pending

                try:
                    self.get_earnings_report(sym, quarters=quarters, force_refresh=False)
                    with summary_lock:
                        summary["warmed"] += 1
                        warmed_so_far = summary["warmed"]
                    if warmed_so_far % 10 == 0:
                        trim_process_memory()
                except Exception as exc:
                    with summary_lock:
                        summary["failed"] += 1
                    logger.warning("Cold-start pre-warm failed for %s: %s", sym, exc)

                if inter_ticker_delay > 0 and has_more:
                    sleep_fn(inter_ticker_delay)

        worker_count = min(effective_workers, total_pending)
        with ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="prewarm") as pool:
            futures = [pool.submit(_prewarm_worker) for _ in range(worker_count)]
            for fut in as_completed(futures):
                fut.result()

        return summary

    def warm_market_directory(self, force_refresh: bool = False) -> int:
        """Fetch and cache Nasdaq US equity Market Cap / Volume / Industry directory (1 call, 24h TTL)."""
        if not force_refresh:
            cached = self.cache.get(MARKET_DIRECTORY_CACHE_KEY)
            if isinstance(cached, dict) and cached:
                return len(cached)
        from app.services.providers.nasdaq_direct import fetch_nasdaq_market_directory

        directory = fetch_nasdaq_market_directory()
        count = len(directory)
        if directory:
            self.cache.set(MARKET_DIRECTORY_CACHE_KEY, directory, ttl_seconds=MARKET_DIRECTORY_TTL_SECONDS)
        del directory
        trim_process_memory()
        return count

    def get_screener(
        self,
        quarters: int = 12,
        watchlist: tuple[str, ...] = DEFAULT_WATCHLIST,
        *,
        universe: Literal["catalyst", "all"] = "catalyst",
        page: int | None = None,
        page_size: int | None = None,
        search: str = "",
        tickers: set[str] | None = None,
        preset: str = "all",
        sector: str = "",
        country: str = "",
        mcap: str = "",
        price: str = "",
        chg: str = "",
        vol: str = "",
        pe: str = "",
        ps: str = "",
        yoy: str = "",
        nm: str = "",
        gm: str = "",
        om: str = "",
        trend: str = "",
        window: str = "",
        min_implied: str = "",
        iv: str = "",
        min_beat: str = "",
        drift: str = "",
        sort: str = "",
        sort_dir: str = "",
    ) -> ScreenerResponse:
        """
        Aggregate cross-ticker equity & catalyst metrics strictly from local SQLite cache
        with zero external network calls. Supports both deep catalyst studies (`universe='catalyst'`)
        and the full ~5,700+ US equity market (`universe='all'`).
        """
        from app.services.screener_engine import filter_sort_paginate_screener
        from app.services.sec_bulk_frames import SEC_BULK_FUNDAMENTALS_CACHE_KEY

        today = us_market_today()
        today_iso = today.isoformat()

        # Discover all cached deep-study earnings keys for this quarter bucket
        candidate_symbols: list[str] = list(watchlist)
        suffix = f":q{quarters}"
        try:
            for key in self.cache.list_keys_by_prefix("earnings:", suffix):
                if key.startswith("earnings:") and key.endswith(suffix):
                    extra_sym = key[len("earnings:") : -len(suffix)].strip().upper()
                    if extra_sym and TICKER_PATTERN.match(extra_sym) and ".." not in extra_sym:
                        candidate_symbols.append(extra_sym)
        except Exception as exc:
            logger.debug("Optional extra cached screener key discovery skipped: %s", exc)

        # Zero-JSON-parse metadata check so snapshot hits allocate 0 MB of SQLite JSON blobs
        market_dir_ts = self.cache.get_updated_at(MARKET_DIRECTORY_CACHE_KEY)
        bulk_fund_ts = self.cache.get_updated_at(SEC_BULK_FUNDAMENTALS_CACHE_KEY)

        # Short-lived in-memory snapshot cache to serve 5,700-stock filter/sort/page queries in <10ms
        snap_cache_key = (
            quarters,
            universe,
            len(candidate_symbols),
            market_dir_ts,
            bulk_fund_ts,
            today_iso,
        )
        now_mono = time.monotonic()
        snap_attr = getattr(self, "_screener_snapshot_cache", None)
        if (
            isinstance(snap_attr, tuple)
            and len(snap_attr) == 4
            and snap_attr[0] == snap_cache_key
            and (now_mono - snap_attr[1]) < 60.0
        ):
            assembled_rows: list[ScreenerRow] = snap_attr[2]
            catalyst_count: int = snap_attr[3]
        else:
            market_dir_raw, _ = self.cache.get_with_meta(MARKET_DIRECTORY_CACHE_KEY)
            market_dir: dict[str, dict[str, Any]] = market_dir_raw if isinstance(market_dir_raw, dict) else {}

            bulk_fund_raw, _ = self.cache.get_with_meta(SEC_BULK_FUNDAMENTALS_CACHE_KEY)
            bulk_fund: dict[str, dict[str, Any]] = bulk_fund_raw if isinstance(bulk_fund_raw, dict) else {}
            def _extract_fund_metrics(
                sym_key: str,
                mc_musd: float | None,
                *,
                allow_individual_lookup: bool = True,
            ) -> tuple[
                float | None,
                float | None,
                float | None,
                float | None,
                float | None,
                float | None,
                float | None,
                float | None,
                float | None,
                str | None,
            ]:
                bf = bulk_fund.get(sym_key) if isinstance(bulk_fund.get(sym_key), dict) else {}
                latest_rev: float | None = float(bf["q_rev"]) if isinstance(bf.get("q_rev"), (int, float)) else None
                ttm_rev: float | None = float(bf["ttm_rev"]) if isinstance(bf.get("ttm_rev"), (int, float)) else None
                ttm_ni: float | None = float(bf["ttm_ni"]) if isinstance(bf.get("ttm_ni"), (int, float)) else None
                rev_yoy: float | None = float(bf["yoy"]) if isinstance(bf.get("yoy"), (int, float)) else None
                net_m: float | None = float(bf["nm"]) if isinstance(bf.get("nm"), (int, float)) else None
                gross_m: float | None = float(bf["gm"]) if isinstance(bf.get("gm"), (int, float)) else None
                op_m: float | None = float(bf["om"]) if isinstance(bf.get("om"), (int, float)) else None
                cash_m: float | None = float(bf["cash"]) if isinstance(bf.get("cash"), (int, float)) else None
                rev_tr: str | None = str(bf["trend"]) if isinstance(bf.get("trend"), str) and bf["trend"] else None

                if allow_individual_lookup:
                    fund_payload, _ = self.cache.get_with_meta(f"sec:fundamentals:{sym_key}:q8")
                    if isinstance(fund_payload, dict):
                        fsum = fund_payload.get("summary")
                        if isinstance(fsum, dict):
                            if isinstance(fsum.get("latest_revenue_musd"), (int, float)):
                                latest_rev = float(fsum["latest_revenue_musd"])
                            if isinstance(fsum.get("latest_revenue_yoy_pct"), (int, float)):
                                rev_yoy = float(fsum["latest_revenue_yoy_pct"])
                            if isinstance(fsum.get("latest_net_margin_pct"), (int, float)):
                                net_m = float(fsum["latest_net_margin_pct"])
                            if isinstance(fsum.get("latest_gross_margin_pct"), (int, float)):
                                gross_m = float(fsum["latest_gross_margin_pct"])
                            if isinstance(fsum.get("revenue_trend"), str) and fsum["revenue_trend"].strip():
                                rev_tr = fsum["revenue_trend"].strip()
                        fquarters = fund_payload.get("quarters")
                        if isinstance(fquarters, list) and fquarters:
                            latest_fq = max(
                                (q for q in fquarters if isinstance(q, dict)),
                                key=lambda q: str(q.get("period_end") or ""),
                                default=None,
                            )
                            if isinstance(latest_fq, dict):
                                if isinstance(latest_fq.get("operating_margin_pct"), (int, float)):
                                    op_m = float(latest_fq["operating_margin_pct"])
                                if rev_yoy is None and isinstance(latest_fq.get("revenue_yoy_pct"), (int, float)):
                                    rev_yoy = float(latest_fq["revenue_yoy_pct"])
                            # Derive TTM revenue & net income from last 4 quarters if bulk missing
                            if (ttm_rev is None or ttm_ni is None) and len(fquarters) >= 4:
                                sorted_q = sorted(
                                    (q for q in fquarters if isinstance(q, dict)),
                                    key=lambda q: str(q.get("period_end") or ""),
                                    reverse=True,
                                )[:4]
                                q_revs = [q.get("revenue_musd") for q in sorted_q]
                                if ttm_rev is None and all(isinstance(x, (int, float)) for x in q_revs):
                                    ttm_rev = sum(float(x) for x in q_revs)
                                q_nis = [q.get("net_income_musd") for q in sorted_q]
                                if ttm_ni is None and all(isinstance(x, (int, float)) for x in q_nis):
                                    ttm_ni = sum(float(x) for x in q_nis)

                pe_val: float | None = None
                if mc_musd is not None and mc_musd > 0 and ttm_ni is not None and ttm_ni > 0:
                    raw_pe = mc_musd / ttm_ni
                    if 0.1 <= raw_pe <= 999.0:
                        pe_val = round(raw_pe, 2)

                ps_val: float | None = None
                if mc_musd is not None and mc_musd > 0 and ttm_rev is not None and ttm_rev > 0:
                    raw_ps = mc_musd / ttm_rev
                    if 0.01 <= raw_ps <= 500.0:
                        ps_val = round(raw_ps, 2)

                return latest_rev, ttm_ni, cash_m, rev_yoy, net_m, gross_m, op_m, pe_val, ps_val, rev_tr

            catalyst_rows_by_sym: dict[str, ScreenerRow] = {}
            seen: set[str] = set()

            for raw_sym in candidate_symbols:
                sym = raw_sym.strip().upper()
                if not sym or sym in seen:
                    continue
                seen.add(sym)

                cache_key = f"earnings:{sym}:q{quarters}"
                cached_payload, is_stale = self.cache.get_with_meta(cache_key)
                if cached_payload is None:
                    continue

                try:
                    report = _hydrate_cached_report(cached_payload, self.cache, include_context=False)
                except Exception as exc:
                    logger.warning("Skipping invalid cached report for %s in screener: %s", sym, exc)
                    continue

                oi = report.options_implied
                summary = report.summary
                events = report.events

                next_earnings_date = oi.next_earnings_date if oi is not None else None
                days_until_earnings: int | None = None
                if next_earnings_date:
                    try:
                        days_until_earnings = (date.fromisoformat(next_earnings_date) - today).days
                    except ValueError:
                        days_until_earnings = None

                implied_move_pct: float | None = None
                is_pure_implied = False
                if oi is not None:
                    if oi.pure_earnings_implied_move_pct is not None:
                        implied_move_pct = oi.pure_earnings_implied_move_pct
                        is_pure_implied = True
                    elif oi.total_expiry_implied_move_pct is not None:
                        implied_move_pct = oi.total_expiry_implied_move_pct
                        is_pure_implied = False

                valuation_vs_history: Literal["Rich", "Fair", "Cheap", "N/A"] = (
                    oi.valuation_vs_history if oi is not None else "N/A"
                )

                up_rate_pct: float | None = None
                if events:
                    up_days = sum(1 for e in events if e.day1_move_pct > 0)
                    up_rate_pct = round(up_days / len(events) * 100.0, 1)

                exceed_rate_pct: float | None = None
                if implied_move_pct is not None and events:
                    exceed_count = sum(1 for e in events if abs(e.day1_move_pct) > implied_move_pct)
                    exceed_rate_pct = round(exceed_count / len(events) * 100.0, 1)

                gap_events = [e for e in events if e.gap_behavior != "Flat Open"]
                follow_through_pct: float | None = None
                intraday_style: Literal["Momentum", "Mean-Rev", "Balanced", "N/A"] = "N/A"
                if gap_events:
                    follow_through_count = sum(1 for e in gap_events if e.gap_behavior.endswith("& Go"))
                    follow_through_pct = round(follow_through_count / len(gap_events) * 100.0, 1)
                    if follow_through_pct >= 55.0:
                        intraday_style = "Momentum"
                    elif follow_through_pct <= 45.0:
                        intraday_style = "Mean-Rev"
                    else:
                        intraday_style = "Balanced"

                straddle_theta_daily: float | None = (
                    oi.atm_greeks.straddle_theta_daily
                    if oi is not None and oi.atm_greeks is not None
                    else None
                )
                atm_iv_pct: float | None = (
                    round(float(oi.post_earnings_atm_iv) * 100.0, 1)
                    if oi is not None and oi.post_earnings_atm_iv is not None
                    else None
                )

                dir_entry = market_dir.get(sym) if isinstance(market_dir.get(sym), dict) else {}
                mc_val = dir_entry.get("mc")
                market_cap_musd = float(mc_val) if isinstance(mc_val, (int, float)) and mc_val > 0 else None
                vol_val = dir_entry.get("vol")
                volume = int(vol_val) if isinstance(vol_val, (int, float)) and vol_val >= 0 else None
                chg_val = dir_entry.get("chg")
                change_pct = float(chg_val) if isinstance(chg_val, (int, float)) else None
                industry = str(dir_entry.get("ind") or "").strip() or None
                nasdaq_sec = str(dir_entry.get("sec") or "").strip() or None
                country_str = str(dir_entry.get("ctry") or "").strip() or None
                ipo_val = dir_entry.get("ipo")
                ipo_year = int(ipo_val) if isinstance(ipo_val, int) else None

                (
                    latest_revenue_musd,
                    net_income_musd,
                    cash_musd,
                    revenue_yoy_pct,
                    net_margin_pct,
                    gross_margin_pct,
                    operating_margin_pct,
                    pe_ratio,
                    ps_ratio,
                    revenue_trend,
                ) = _extract_fund_metrics(sym, market_cap_musd, allow_individual_lookup=True)

                catalyst_rows_by_sym[sym] = ScreenerRow(
                    ticker=report.ticker,
                    company_name=report.company_name or dir_entry.get("name"),
                    sector=get_ticker_sector(sym, fallback_nasdaq_sector=nasdaq_sec),
                    industry=industry,
                    country=country_str,
                    ipo_year=ipo_year,
                    as_of=report.as_of,
                    spot_price=report.spot_price,
                    change_pct=change_pct,
                    market_cap_musd=market_cap_musd,
                    volume=volume,
                    pe_ratio=pe_ratio,
                    ps_ratio=ps_ratio,
                    quarters_analyzed=report.quarters_analyzed,
                    has_catalyst_study=True,
                    next_earnings_date=next_earnings_date,
                    days_until_earnings=days_until_earnings,
                    implied_move_pct=implied_move_pct,
                    is_pure_implied=is_pure_implied,
                    atm_iv_pct=atm_iv_pct,
                    avg_realized_move_pct=summary.avg_realized_move_pct,
                    median_realized_move_pct=summary.median_realized_move_pct,
                    valuation_vs_history=valuation_vs_history,
                    eps_beat_rate_pct=summary.eps_beat_rate_pct,
                    up_rate_pct=up_rate_pct,
                    exceed_rate_pct=exceed_rate_pct,
                    follow_through_pct=follow_through_pct,
                    intraday_style=intraday_style,
                    gap_up_fade_rate_pct=summary.gap_up_fade_rate_pct,
                    avg_drift_5d_pct=summary.avg_drift_5d_pct,
                    avg_drift_20d_pct=summary.avg_drift_20d_pct,
                    straddle_theta_daily=straddle_theta_daily,
                    latest_revenue_musd=latest_revenue_musd,
                    net_income_musd=net_income_musd,
                    cash_musd=cash_musd,
                    revenue_yoy_pct=revenue_yoy_pct,
                    net_margin_pct=net_margin_pct,
                    gross_margin_pct=gross_margin_pct,
                    operating_margin_pct=operating_margin_pct,
                    revenue_trend=revenue_trend,
                    stale=is_stale,
                )

            catalyst_count = len(catalyst_rows_by_sym)

            if universe == "all" and market_dir:
                assembled_rows = list(catalyst_rows_by_sym.values())
                for sym, dir_entry in market_dir.items():
                    if sym in catalyst_rows_by_sym or not isinstance(dir_entry, dict):
                        continue
                    mc_val = dir_entry.get("mc")
                    px_val = dir_entry.get("px")
                    if not isinstance(mc_val, (int, float)) or mc_val <= 0:
                        continue
                    if not isinstance(px_val, (int, float)) or px_val <= 0:
                        continue
                    mc_musd = float(mc_val)
                    vol_val = dir_entry.get("vol")
                    chg_val = dir_entry.get("chg")
                    ipo_val = dir_entry.get("ipo")

                    (
                        latest_revenue_musd,
                        net_income_musd,
                        cash_musd,
                        revenue_yoy_pct,
                        net_margin_pct,
                        gross_margin_pct,
                        operating_margin_pct,
                        pe_ratio,
                        ps_ratio,
                        revenue_trend,
                    ) = _extract_fund_metrics(sym, mc_musd, allow_individual_lookup=False)

                    assembled_rows.append(
                        ScreenerRow(
                            ticker=sym,
                            company_name=str(dir_entry.get("name") or "").strip() or None,
                            sector=get_ticker_sector(sym, fallback_nasdaq_sector=dir_entry.get("sec")),
                            industry=str(dir_entry.get("ind") or "").strip() or None,
                            country=str(dir_entry.get("ctry") or "").strip() or None,
                            ipo_year=int(ipo_val) if isinstance(ipo_val, int) else None,
                            as_of=today_iso,
                            spot_price=float(px_val),
                            change_pct=float(chg_val) if isinstance(chg_val, (int, float)) else None,
                            market_cap_musd=mc_musd,
                            volume=int(vol_val) if isinstance(vol_val, (int, float)) and vol_val >= 0 else None,
                            pe_ratio=pe_ratio,
                            ps_ratio=ps_ratio,
                            quarters_analyzed=0,
                            has_catalyst_study=False,
                            latest_revenue_musd=latest_revenue_musd,
                            net_income_musd=net_income_musd,
                            cash_musd=cash_musd,
                            revenue_yoy_pct=revenue_yoy_pct,
                            net_margin_pct=net_margin_pct,
                            gross_margin_pct=gross_margin_pct,
                            operating_margin_pct=operating_margin_pct,
                            revenue_trend=revenue_trend,
                            stale=False,
                        )
                    )
                # Default sort for full US market: Market Cap descending (AAPL, MSFT, NVDA...)
                assembled_rows.sort(
                    key=lambda r: (
                        0 if r.market_cap_musd is not None else 1,
                        -(r.market_cap_musd or 0.0),
                        r.ticker,
                    )
                )
            else:
                assembled_rows = list(catalyst_rows_by_sym.values())
                assembled_rows.sort(
                    key=lambda row: (
                        0 if (row.days_until_earnings is not None and row.days_until_earnings >= 0) else 1,
                        row.days_until_earnings
                        if (row.days_until_earnings is not None and row.days_until_earnings >= 0)
                        else 0,
                        row.ticker,
                    )
                )

            self._screener_snapshot_cache = (snap_cache_key, now_mono, assembled_rows, catalyst_count)
            del market_dir, market_dir_raw, bulk_fund, bulk_fund_raw, catalyst_rows_by_sym
            trim_process_memory()

        # Apply server-side filtering, sorting, and pagination
        eff_page = page
        eff_page_size = page_size
        if universe == "all" and eff_page is None and eff_page_size is None:
            eff_page = 1
            eff_page_size = 50

        eff_sort = sort
        eff_dir = sort_dir
        if not eff_sort and universe == "all":
            eff_sort = "market_cap_musd"
            eff_dir = "desc"

        page_items, filtered_count, resolved_page, resolved_size, total_pages = filter_sort_paginate_screener(
            assembled_rows,
            search=search,
            tickers=tickers,
            preset=preset,
            sector=sector,
            country=country,
            mcap=mcap,
            price=price,
            chg=chg,
            vol=vol,
            pe=pe,
            ps=ps,
            yoy=yoy,
            nm=nm,
            gm=gm,
            om=om,
            trend=trend,
            window=window,
            min_implied=min_implied,
            iv=iv,
            min_beat=min_beat,
            drift=drift,
            sort=eff_sort,
            sort_dir=eff_dir,
            page=eff_page,
            page_size=eff_page_size,
        )

        return ScreenerResponse(
            as_of=today_iso,
            quarters=quarters,
            universe=universe,
            watchlist_size=len(watchlist),
            cached_count=len(assembled_rows),
            catalyst_count=catalyst_count,
            total_universe=len(assembled_rows),
            filtered_count=filtered_count,
            page=resolved_page,
            page_size=resolved_size,
            total_pages=total_pages,
            items=page_items,
        )

    def _fetch_single_upcoming(
        self,
        ticker_symbol: str,
        now_et: datetime,
        days: int,
    ) -> UpcomingEarningsItem | None:
        today_et = now_et.date()

        if getattr(self.provider, "supports_fast_upcoming_lookup", False):
            fast_fn = getattr(self.provider, "get_upcoming_release", None)
            if callable(fast_fn):
                rel = fast_fn(ticker_symbol)
                if rel is None or rel.eps_actual is not None or _is_release_past(rel.earnings_date, rel.session, now_et):
                    return None
                delta = (rel.earnings_date - today_et).days
                if delta < 0 or delta > days:
                    return None
                return UpcomingEarningsItem(
                    ticker=ticker_symbol,
                    earnings_date=rel.earnings_date.isoformat(),
                    session=rel.session,
                    days_until=delta,
                    eps_estimate=rel.eps_estimate,
                )

        releases = self.provider.get_earnings_dates(ticker_symbol, limit=6)
        if not releases:
            return None

        best: UpcomingEarningsItem | None = None
        for rel in releases:
            if rel.eps_actual is not None or _is_release_past(rel.earnings_date, rel.session, now_et):
                continue

            delta = (rel.earnings_date - today_et).days
            if delta < 0 or delta > days:
                continue

            candidate = UpcomingEarningsItem(
                ticker=ticker_symbol,
                earnings_date=rel.earnings_date.isoformat(),
                session=rel.session,
                days_until=delta,
                eps_estimate=rel.eps_estimate,
            )
            if best is None or candidate.days_until < best.days_until:
                best = candidate

        return best

    def _fetch_upcoming_calendar(
        self,
        days: int,
        watchlist: tuple[str, ...],
    ) -> UpcomingEarningsResponse:
        now_et = us_market_now()
        today_et = now_et.date()
        items: list[UpcomingEarningsItem] = []
        failed_count = 0

        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = {
                pool.submit(self._fetch_single_upcoming, sym, now_et, days): sym
                for sym in watchlist
            }
            for fut in as_completed(futures):
                sym = futures[fut]
                try:
                    item = fut.result()
                except Exception as exc:
                    failed_count += 1
                    logger.warning("Upcoming earnings fetch failed for %s: %s", sym, exc)
                    continue
                if item is not None:
                    items.append(item)

        if watchlist and failed_count == len(watchlist):
            raise ProviderError("All upstream upcoming earnings fetches failed.")

        items.sort(key=lambda x: (x.days_until, x.ticker))
        return UpcomingEarningsResponse(
            as_of=today_et.isoformat(),
            window_days=days,
            watchlist_size=len(watchlist),
            cached=False,
            items=items,
        )

    def _fetch_and_compute(self, ticker_symbol: str, quarters: int) -> EarningsReportResponse:
        today = us_market_today()
        start_date = (today - timedelta(days=365 * 6 + 30)).isoformat()

        # Validate ticker existence & fetch prices first via fast crumb-free v8/chart (~0.3-0.7s).
        # Invalid/unknown tickers fail fast (404) without ever touching or blocking yfinance!
        bars = self.provider.get_daily_bars(ticker_symbol, start_date=start_date)
        if not bars:
            raise TickerNotFoundError(f"No historical price data found for '{ticker_symbol}'.")

        def _safe_expirations() -> list[str]:
            try:
                return list(self.provider.get_options_expirations(ticker_symbol) or [])
            except ProviderError as exc:
                logger.warning("Options expirations unavailable for %s: %s", ticker_symbol, exc)
                return []

        with ThreadPoolExecutor(max_workers=2) as pool:
            rel_fut = pool.submit(self.provider.get_earnings_dates, ticker_symbol, quarters + 12)
            exp_fut = pool.submit(_safe_expirations)
            all_releases = rel_fut.result()
            prefetched_expirations = exp_fut.result()

        if not all_releases:
            raise TickerNotFoundError(f"No earnings calendar data found for '{ticker_symbol}'.")

        next_earnings_date: date | None = None
        releases: list[RawEarningsRelease] = []

        for rel in all_releases:
            if rel.earnings_date >= today and rel.eps_actual is None:
                if next_earnings_date is None or rel.earnings_date < next_earnings_date:
                    next_earnings_date = rel.earnings_date
                continue

            if rel.earnings_date > today:
                continue

            releases.append(rel)

        events = compute_earnings_events(bars, releases, max_quarters=quarters)
        summary = compute_earnings_summary(events)
        price_ctx = compute_price_context(bars)

        spot_price = round(bars[-1].close, 2)
        options_implied = self._build_options_implied(
            ticker_symbol=ticker_symbol,
            spot_price=spot_price,
            as_of_date=bars[-1].trading_date,
            next_earnings_date=next_earnings_date,
            avg_realized_move_pct=summary.avg_realized_move_pct,
            expirations=prefetched_expirations,
        )

        from app.services.providers.sec_earnings_fast import lookup_cached_company_name

        ticker_ctx, dir_name = _lookup_cached_ticker_context(
            ticker_symbol,
            self.cache,
            price_ctx=price_ctx,
        )
        company_name = lookup_cached_company_name(ticker_symbol, self.cache) or dir_name

        return EarningsReportResponse(
            ticker=ticker_symbol,
            company_name=company_name,
            as_of=bars[-1].trading_date.isoformat(),
            spot_price=spot_price,
            quarters_analyzed=len(events),
            cached=False,
            summary=summary,
            options_implied=options_implied,
            context=ticker_ctx,
            events=events,
        )

    def _build_options_implied(
        self,
        *,
        ticker_symbol: str,
        spot_price: float,
        as_of_date: date,
        next_earnings_date: date | None,
        avg_realized_move_pct: float | None,
        expirations: list[str] | None = None,
    ) -> OptionsImpliedMove | None:
        if expirations is None:
            try:
                expirations = list(self.provider.get_options_expirations(ticker_symbol) or [])
            except ProviderError as exc:
                logger.warning("Options expirations unavailable for %s: %s", ticker_symbol, exc)
                return None

        if not expirations:
            return None

        exp_dates = sorted(
            (exp, datetime.strptime(exp, "%Y-%m-%d").date()) for exp in expirations
        )

        selected_exp: tuple[str, date] | None = None
        pre_exp: tuple[str, date] | None = None
        is_earnings_exp = False

        if next_earnings_date is not None:
            for exp_str, exp_d in exp_dates:
                if exp_d < next_earnings_date and (exp_d - as_of_date).days >= 7:
                    pre_exp = (exp_str, exp_d)
                elif exp_d >= next_earnings_date:
                    selected_exp = (exp_str, exp_d)
                    is_earnings_exp = True
                    break

        if selected_exp is None:
            selected_exp = exp_dates[0]
            is_earnings_exp = False

        dte_days = max(0, (selected_exp[1] - as_of_date).days)
        post_snap = _extract_atm_snapshot(
            self.provider,
            ticker_symbol,
            selected_exp[0],
            spot_price,
            dte_days=dte_days,
        )
        if post_snap is None:
            return None

        pre_iv: float | None = None
        pre_exp_str: str | None = None
        if is_earnings_exp and pre_exp is not None:
            pre_dte = max(1, (pre_exp[1] - as_of_date).days)
            pre_snap = _extract_atm_snapshot(
                self.provider,
                ticker_symbol,
                pre_exp[0],
                spot_price,
                dte_days=pre_dte,
            )
            if pre_snap is not None and pre_snap["atm_iv"] is not None:
                pre_iv = float(pre_snap["atm_iv"])
                pre_exp_str = pre_exp[0]

        call_mid = float(post_snap["call_mid"])
        put_mid = float(post_snap["put_mid"])
        atm_strike = float(post_snap["atm_strike"])
        post_iv = float(post_snap["atm_iv"]) if post_snap["atm_iv"] is not None else None
        iv_source = post_snap["iv_source"]

        straddle_price = round(call_mid + put_mid, 2)
        straddle_pct = round((straddle_price / spot_price) * 100.0, 2)
        total_implied_pct = round(straddle_pct * 0.85, 2)

        pure_move_pct, note = decompose_pure_earnings_move(
            is_earnings_expiry=is_earnings_exp,
            post_dte_days=dte_days,
            total_expiry_implied_move_pct=total_implied_pct,
            pre_earnings_atm_iv=pre_iv,
            post_earnings_atm_iv=post_iv,
        )

        valuation = classify_options_valuation(pure_move_pct, avg_realized_move_pct)

        atm_greeks = _compute_atm_greeks(
            spot_price=spot_price,
            atm_strike=atm_strike,
            dte_days=dte_days,
            post_iv=post_iv,
        )

        return OptionsImpliedMove(
            spot_price=spot_price,
            next_earnings_date=next_earnings_date.isoformat() if next_earnings_date else None,
            selected_expiry=selected_exp[0],
            dte_days=dte_days,
            is_earnings_expiry=is_earnings_exp,
            atm_strike=atm_strike,
            call_mid=call_mid,
            put_mid=put_mid,
            straddle_price=straddle_price,
            straddle_pct=straddle_pct,
            total_expiry_implied_move_pct=total_implied_pct,
            pre_earnings_expiry=pre_exp_str,
            pre_earnings_atm_iv=pre_iv,
            post_earnings_atm_iv=post_iv,
            iv_source=iv_source,
            pure_earnings_implied_move_pct=pure_move_pct,
            valuation_vs_history=valuation,
            note=note,
            atm_greeks=atm_greeks,
        )
