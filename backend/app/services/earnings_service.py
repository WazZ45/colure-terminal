"""
Earnings data orchestration service.

Fetches market prices, historical earnings dates, and options chains via yfinance,
delegates calculations to pure analytics functions, and caches results in SQLite.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime
from typing import Any

import pandas as pd
import yfinance as yf

from app.config import settings
from app.db.cache import SQLiteCache
from app.models.earnings import EarningsReportResponse, OptionsImpliedMove
from app.services.analytics import (
    DailyBar,
    RawEarningsRelease,
    classify_options_valuation,
    compute_earnings_events,
    compute_earnings_summary,
    decompose_pure_earnings_move,
)

TICKER_PATTERN = re.compile(r"^[A-Z0-9.\-]{1,10}$")


class TickerNotFoundError(ValueError):
    """Raised when no usable market or earnings data exists for a ticker."""


def _safe_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
        return None if (math.isnan(f) or math.isinf(f)) else round(f, 4)
    except (TypeError, ValueError):
        return None


def _mid_price(row: pd.Series) -> float | None:
    bid = _safe_float(row.get("bid"))
    ask = _safe_float(row.get("ask"))
    last = _safe_float(row.get("lastPrice"))
    if bid is not None and ask is not None and bid > 0 and ask > 0:
        return (bid + ask) / 2.0
    if last is not None and last > 0:
        return last
    return None


def _extract_atm_snapshot(
    ticker: yf.Ticker,
    expiry: str,
    spot_price: float,
) -> dict[str, float | None] | None:
    """Return ATM strike, call/put mid prices, and average ATM implied volatility for an expiry."""
    chain = ticker.option_chain(expiry)
    calls = chain.calls
    puts = chain.puts
    if calls.empty or puts.empty:
        return None

    common_strikes = sorted(set(calls["strike"]).intersection(set(puts["strike"])))
    if not common_strikes:
        return None

    atm_strike = float(min(common_strikes, key=lambda k: abs(float(k) - spot_price)))
    call_row = calls.loc[calls["strike"] == atm_strike].iloc[0]
    put_row = puts.loc[puts["strike"] == atm_strike].iloc[0]

    call_mid = _mid_price(call_row)
    put_mid = _mid_price(put_row)
    if call_mid is None or put_mid is None:
        return None

    ivs: list[float] = []
    for raw_iv in (call_row.get("impliedVolatility"), put_row.get("impliedVolatility")):
        iv = _safe_float(raw_iv)
        if iv is not None and 0.01 < iv < 5.0:
            ivs.append(iv)
    atm_iv = round(sum(ivs) / len(ivs), 4) if ivs else None

    return {
        "atm_strike": atm_strike,
        "call_mid": round(call_mid, 2),
        "put_mid": round(put_mid, 2),
        "atm_iv": atm_iv,
    }


class EarningsService:
    def __init__(self, cache: SQLiteCache | None = None, ttl_seconds: int | None = None) -> None:
        self.cache = cache or SQLiteCache(settings.cache_db_path)
        self.ttl_seconds = ttl_seconds if ttl_seconds is not None else settings.earnings_cache_ttl_seconds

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
        if not force_refresh:
            cached_payload = self.cache.get(cache_key)
            if cached_payload is not None:
                cached_payload["cached"] = True
                return EarningsReportResponse.model_validate(cached_payload)

        report = self._fetch_and_compute(ticker_symbol, quarters=quarters)
        self.cache.set(cache_key, report.model_dump(), ttl_seconds=self.ttl_seconds)
        return report

    def _fetch_and_compute(self, ticker_symbol: str, quarters: int) -> EarningsReportResponse:
        ticker = yf.Ticker(ticker_symbol)

        hist = ticker.history(period="6y", auto_adjust=True)
        if hist is None or hist.empty:
            raise TickerNotFoundError(f"No historical price data found for '{ticker_symbol}'.")

        hist = hist.copy()
        hist.index = pd.to_datetime(hist.index).tz_localize(None).normalize()

        bars = [
            DailyBar(
                trading_date=ts.date(),
                open=float(row["Open"]),
                close=float(row["Close"]),
            )
            for ts, row in hist.iterrows()
        ]

        ed_df = ticker.get_earnings_dates(limit=quarters + 12)
        if ed_df is None or ed_df.empty:
            raise TickerNotFoundError(f"No earnings calendar data found for '{ticker_symbol}'.")

        today = date.today()
        next_earnings_date: date | None = None
        releases: list[RawEarningsRelease] = []

        for ts, row in ed_df.iterrows():
            ts_pd = pd.Timestamp(ts)
            ts_ny = ts_pd.tz_convert("America/New_York") if ts_pd.tzinfo is not None else ts_pd
            ev_date = ts_ny.date()

            eps_est = _safe_float(row.get("EPS Estimate"))
            eps_act = _safe_float(row.get("Reported EPS"))
            eps_surp = _safe_float(row.get("Surprise(%)"))

            if ev_date >= today and eps_act is None:
                if next_earnings_date is None or ev_date < next_earnings_date:
                    next_earnings_date = ev_date
                continue

            if ev_date > today:
                continue

            session = "BMO" if ts_ny.hour < 12 else "AMC"
            releases.append(
                RawEarningsRelease(
                    earnings_date=ev_date,
                    session=session,
                    eps_estimate=eps_est,
                    eps_actual=eps_act,
                    eps_surprise_pct=eps_surp,
                )
            )

        events = compute_earnings_events(bars, releases, max_quarters=quarters)
        summary = compute_earnings_summary(events)

        spot_price = round(bars[-1].close, 2)
        options_implied = self._build_options_implied(
            ticker=ticker,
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
        ticker: yf.Ticker,
        spot_price: float,
        as_of_date: date,
        next_earnings_date: date | None,
        avg_realized_move_pct: float | None,
    ) -> OptionsImpliedMove | None:
        expirations = list(ticker.options or [])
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
                if exp_d < next_earnings_date and (exp_d - as_of_date).days >= 3:
                    pre_exp = (exp_str, exp_d)
                elif exp_d >= next_earnings_date:
                    selected_exp = (exp_str, exp_d)
                    is_earnings_exp = True
                    break

        if selected_exp is None:
            selected_exp = exp_dates[0]
            is_earnings_exp = False

        post_snap = _extract_atm_snapshot(ticker, selected_exp[0], spot_price)
        if post_snap is None:
            return None

        pre_iv: float | None = None
        pre_exp_str: str | None = None
        if is_earnings_exp and pre_exp is not None:
            pre_snap = _extract_atm_snapshot(ticker, pre_exp[0], spot_price)
            if pre_snap is not None and pre_snap["atm_iv"] is not None:
                pre_iv = float(pre_snap["atm_iv"])
                pre_exp_str = pre_exp[0]

        call_mid = float(post_snap["call_mid"])  # type: ignore[arg-type]
        put_mid = float(post_snap["put_mid"])  # type: ignore[arg-type]
        atm_strike = float(post_snap["atm_strike"])  # type: ignore[arg-type]
        post_iv = float(post_snap["atm_iv"]) if post_snap["atm_iv"] is not None else None

        straddle_price = round(call_mid + put_mid, 2)
        straddle_pct = round((straddle_price / spot_price) * 100.0, 2)
        total_implied_pct = round(straddle_pct * 0.85, 2)
        dte_days = max(0, (selected_exp[1] - as_of_date).days)

        pure_move_pct, note = decompose_pure_earnings_move(
            is_earnings_expiry=is_earnings_exp,
            post_dte_days=dte_days,
            total_expiry_implied_move_pct=total_implied_pct,
            pre_earnings_atm_iv=pre_iv,
            post_earnings_atm_iv=post_iv,
        )

        valuation = classify_options_valuation(pure_move_pct, avg_realized_move_pct)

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
            pure_earnings_implied_move_pct=pure_move_pct,
            valuation_vs_history=valuation,
            note=note,
        )
