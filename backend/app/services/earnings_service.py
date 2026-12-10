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
import re
import threading
from datetime import date, datetime, timedelta
from typing import Any, Callable, Literal

from app.config import settings
from app.db.cache import SQLiteCache
from app.models.earnings import (
    AtmOptionsGreeks,
    EarningsReportResponse,
    OptionGreeks,
    OptionsImpliedMove,
    UpcomingEarningsItem,
    UpcomingEarningsResponse,
)
from app.services.analytics import (
    RawEarningsRelease,
    bs_greeks,
    classify_options_valuation,
    compute_earnings_events,
    compute_earnings_summary,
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

TICKER_PATTERN = re.compile(r"^[A-Z0-9.\-]{1,10}$")
DEFAULT_RISK_FREE_RATE = 0.04  # ~4% annualized US T-bill baseline

DEFAULT_WATCHLIST: tuple[str, ...] = (
    "NVDA",
    "AAPL",
    "MSFT",
    "AMZN",
    "META",
    "GOOGL",
    "TSLA",
    "AMD",
    "AVGO",
    "NFLX",
    "ORCL",
    "CRM",
    "COST",
    "JPM",
    "GS",
    "PLTR",
    "COIN",
    "MU",
    "ADBE",
    "QCOM",
)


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


def _hydrate_cached_report(cached_payload: dict[str, Any]) -> EarningsReportResponse:
    """Validate a cached report payload and hydrate missing ATM Greeks locally if IV is present."""
    payload = dict(cached_payload)
    payload["cached"] = True
    report = EarningsReportResponse.model_validate(payload)
    oi = report.options_implied
    if oi is not None and oi.atm_greeks is None and oi.post_earnings_atm_iv is not None:
        oi.atm_greeks = _compute_atm_greeks(
            spot_price=oi.spot_price,
            atm_strike=oi.atm_strike,
            dte_days=oi.dte_days,
            post_iv=oi.post_earnings_atm_iv,
        )
    return report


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
        self.provider: MarketDataProvider = provider or YFinanceProvider()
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

    def get_earnings_report(
        self,
        raw_ticker: str,
        quarters: int = 12,
        force_refresh: bool = False,
    ) -> EarningsReportResponse:
        ticker_symbol = raw_ticker.strip().upper()
        if not TICKER_PATTERN.match(ticker_symbol):
            raise ValueError(f"Invalid ticker symbol: '{raw_ticker}'")

        cache_key = f"earnings:{ticker_symbol}:q{quarters}"
        cached_payload, is_stale = self.cache.get_with_meta(cache_key)

        if not force_refresh and cached_payload is not None:
            if not is_stale:
                return _hydrate_cached_report(cached_payload)
            if self.stale_while_revalidate:
                def _bg_refresh() -> None:
                    fresh = self._fetch_and_compute(ticker_symbol, quarters=quarters)
                    self.cache.set(cache_key, fresh.model_dump(), ttl_seconds=self.ttl_seconds)

                self._schedule_background_refresh(cache_key, _bg_refresh)
                return _hydrate_cached_report(cached_payload)

        try:
            report = self._fetch_and_compute(ticker_symbol, quarters=quarters)
        except Exception as exc:
            if cached_payload is not None:
                logger.warning(
                    "Upstream fetch failed for %s (%s); serving stale cached report",
                    ticker_symbol,
                    exc,
                )
                return _hydrate_cached_report(cached_payload)
            raise

        self.cache.set(cache_key, report.model_dump(), ttl_seconds=self.ttl_seconds)
        return report

    def get_upcoming_earnings(
        self,
        days: int = 60,
        force_refresh: bool = False,
        watchlist: tuple[str, ...] = DEFAULT_WATCHLIST,
    ) -> UpcomingEarningsResponse:
        cache_key = f"upcoming:d{days}:w{len(watchlist)}"
        cached_payload, is_stale = self.cache.get_with_meta(cache_key)

        if not force_refresh and cached_payload is not None:
            if not is_stale:
                cached_payload["cached"] = True
                return UpcomingEarningsResponse.model_validate(cached_payload)
            if self.stale_while_revalidate:
                def _bg_refresh_upcoming() -> None:
                    fresh = self._fetch_upcoming_calendar(days=days, watchlist=watchlist)
                    self.cache.set(cache_key, fresh.model_dump(), ttl_seconds=max(self.ttl_seconds, 21600))

                self._schedule_background_refresh(cache_key, _bg_refresh_upcoming)
                cached_payload["cached"] = True
                return UpcomingEarningsResponse.model_validate(cached_payload)

        try:
            response = self._fetch_upcoming_calendar(days=days, watchlist=watchlist)
        except Exception as exc:
            if cached_payload is not None:
                logger.warning(
                    "Upstream upcoming calendar fetch failed (%s); serving stale cached calendar",
                    exc,
                )
                cached_payload["cached"] = True
                return UpcomingEarningsResponse.model_validate(cached_payload)
            raise

        # Cache calendar for 6 hours (upcoming earnings dates rarely shift intra-day)
        self.cache.set(cache_key, response.model_dump(), ttl_seconds=max(self.ttl_seconds, 21600))
        return response

    def _fetch_single_upcoming(self, ticker_symbol: str, today: date, days: int) -> UpcomingEarningsItem | None:
        releases = self.provider.get_earnings_dates(ticker_symbol, limit=6)
        if not releases:
            return None

        best: UpcomingEarningsItem | None = None
        for rel in releases:
            if rel.earnings_date < today or rel.eps_actual is not None:
                continue

            delta = (rel.earnings_date - today).days
            if delta > days:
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
        today = date.today()
        items: list[UpcomingEarningsItem] = []
        failed_count = 0

        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = {
                pool.submit(self._fetch_single_upcoming, sym, today, days): sym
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
            as_of=today.isoformat(),
            window_days=days,
            watchlist_size=len(watchlist),
            cached=False,
            items=items,
        )

    def _fetch_and_compute(self, ticker_symbol: str, quarters: int) -> EarningsReportResponse:
        today = date.today()
        start_date = (today - timedelta(days=365 * 6 + 30)).isoformat()

        # Validate ticker existence & fetch prices first via fast crumb-free v8/chart (~0.3-0.7s).
        # Invalid/unknown tickers fail fast (404) without ever touching or blocking yfinance!
        bars = self.provider.get_daily_bars(ticker_symbol, start_date=start_date)
        if not bars:
            raise TickerNotFoundError(f"No historical price data found for '{ticker_symbol}'.")

        all_releases = self.provider.get_earnings_dates(ticker_symbol, limit=quarters + 12)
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

        spot_price = round(bars[-1].close, 2)
        options_implied = self._build_options_implied(
            ticker_symbol=ticker_symbol,
            spot_price=spot_price,
            as_of_date=bars[-1].trading_date,
            next_earnings_date=next_earnings_date,
            avg_realized_move_pct=summary.avg_realized_move_pct,
        )

        return EarningsReportResponse(
            ticker=ticker_symbol,
            as_of=bars[-1].trading_date.isoformat(),
            spot_price=spot_price,
            quarters_analyzed=len(events),
            cached=False,
            summary=summary,
            options_implied=options_implied,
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
