"""
Phase 0 Data Verification Prototype
-----------------------------------
Validates free data sources for the Catalyst & Earnings Backtest Terminal:
1. US Stock historical OHLCV + Earnings dates (BMO/AMC-aware) via yfinance
2. Post-earnings reaction metrics: Gap %, Intraday %, Day-1 Move %, Gap & Go / Fade, 5D & 20D Drift
3. Options chain ATM straddle -> Implied Move vs Historical Realized Move
4. Macro data sanity check via FRED public CSV endpoint (no API key required)

Usage:
    python scripts/phase0_verify.py NVDA
    python scripts/phase0_verify.py NVDA AAPL TSLA --quarters 12
    python scripts/phase0_verify.py NVDA --json
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd
import requests
import yfinance as yf


@dataclass
class EarningsEventMetric:
    earnings_date: str
    session: str  # BMO (Before Market Open) or AMC (After Market Close)
    reaction_date: str
    eps_estimate: float | None
    eps_actual: float | None
    eps_surprise_pct: float | None
    gap_pct: float
    intraday_pct: float
    day1_move_pct: float
    abs_move_pct: float
    gap_behavior: str
    drift_5d_pct: float | None
    drift_20d_pct: float | None


@dataclass
class ImpliedMoveEstimate:
    spot_price: float
    next_earnings_date: str | None
    selected_expiry: str
    is_earnings_expiry: bool
    atm_strike: float
    call_mid: float
    put_mid: float
    straddle_price: float
    straddle_pct: float
    implied_move_pct: float  # Standard ~0.85 * ATM straddle / spot approximation
    valuation_vs_history: str  # Rich / Fair / Cheap / N/A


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


def _classify_gap_behavior(gap_pct: float, intraday_pct: float, threshold: float = 0.5) -> str:
    if gap_pct >= threshold:
        return "Gap-Up & Go" if intraday_pct >= 0 else "Gap-Up & Fade"
    if gap_pct <= -threshold:
        return "Gap-Down & Go" if intraday_pct <= 0 else "Gap-Down & Bounce"
    return "Flat Open"


def analyze_earnings(ticker_symbol: str, max_quarters: int = 12) -> dict[str, Any]:
    ticker = yf.Ticker(ticker_symbol)

    # 1. Fetch daily OHLCV history (6 years covers ~20 quarters + 20D post-drift)
    hist = ticker.history(period="6y", auto_adjust=True)
    if hist.empty:
        raise RuntimeError(f"No price history returned for {ticker_symbol}")

    hist = hist.copy()
    hist.index = pd.to_datetime(hist.index).tz_localize(None).normalize()
    trading_dates: list[date] = [ts.date() for ts in hist.index]
    date_to_idx: dict[date, int] = {d: i for i, d in enumerate(trading_dates)}

    # 2. Fetch earnings dates (includes future + historical with timestamps)
    ed_df = ticker.get_earnings_dates(limit=max_quarters + 12)
    if ed_df is None or ed_df.empty:
        raise RuntimeError(f"No earnings dates returned for {ticker_symbol}")

    today = date.today()
    next_earnings_date: date | None = None
    historical_events: list[EarningsEventMetric] = []

    for ts, row in ed_df.iterrows():
        ts_pd = pd.Timestamp(ts)
        if ts_pd.tzinfo is not None:
            ts_ny = ts_pd.tz_convert("America/New_York")
        else:
            ts_ny = ts_pd

        ev_date = ts_ny.date()
        eps_est = _safe_float(row.get("EPS Estimate"))
        eps_act = _safe_float(row.get("Reported EPS"))
        eps_surp = _safe_float(row.get("Surprise(%)"))

        # Future earnings: reported EPS is missing or date is in the future
        if ev_date >= today and eps_act is None:
            if next_earnings_date is None or ev_date < next_earnings_date:
                next_earnings_date = ev_date
            continue

        if ev_date > today:
            continue

        session = "BMO" if ts_ny.hour < 12 else "AMC"

        # Determine reaction day T0
        # BMO -> reaction is on ev_date (or next trading day if holiday)
        # AMC -> reaction is on the trading day strictly AFTER ev_date
        t0_idx: int | None = None
        if session == "BMO":
            if ev_date in date_to_idx:
                t0_idx = date_to_idx[ev_date]
            else:
                for i, d in enumerate(trading_dates):
                    if d > ev_date:
                        t0_idx = i
                        break
        else:
            for i, d in enumerate(trading_dates):
                if d > ev_date:
                    t0_idx = i
                    break

        if t0_idx is None or t0_idx == 0:
            continue

        prev_close = float(hist.iloc[t0_idx - 1]["Close"])
        t0_open = float(hist.iloc[t0_idx]["Open"])
        t0_close = float(hist.iloc[t0_idx]["Close"])

        if prev_close <= 0 or t0_open <= 0 or t0_close <= 0:
            continue

        gap_pct = (t0_open - prev_close) / prev_close * 100.0
        intraday_pct = (t0_close - t0_open) / t0_open * 100.0
        day1_move_pct = (t0_close - prev_close) / prev_close * 100.0
        abs_move_pct = abs(day1_move_pct)

        drift_5d = None
        if t0_idx + 5 < len(hist):
            c5 = float(hist.iloc[t0_idx + 5]["Close"])
            drift_5d = round((c5 - t0_close) / t0_close * 100.0, 2)

        drift_20d = None
        if t0_idx + 20 < len(hist):
            c20 = float(hist.iloc[t0_idx + 20]["Close"])
            drift_20d = round((c20 - t0_close) / t0_close * 100.0, 2)

        historical_events.append(
            EarningsEventMetric(
                earnings_date=ev_date.isoformat(),
                session=session,
                reaction_date=trading_dates[t0_idx].isoformat(),
                eps_estimate=eps_est,
                eps_actual=eps_act,
                eps_surprise_pct=eps_surp,
                gap_pct=round(gap_pct, 2),
                intraday_pct=round(intraday_pct, 2),
                day1_move_pct=round(day1_move_pct, 2),
                abs_move_pct=round(abs_move_pct, 2),
                gap_behavior=_classify_gap_behavior(gap_pct, intraday_pct),
                drift_5d_pct=drift_5d,
                drift_20d_pct=drift_20d,
            )
        )

        if len(historical_events) >= max_quarters:
            break

    # 3. Aggregate summary statistics
    abs_moves = [e.abs_move_pct for e in historical_events]
    avg_abs_move = round(float(np.mean(abs_moves)), 2) if abs_moves else None
    median_abs_move = round(float(np.median(abs_moves)), 2) if abs_moves else None

    eps_events = [e for e in historical_events if e.eps_actual is not None and e.eps_estimate is not None]
    beat_count = sum(1 for e in eps_events if e.eps_actual > e.eps_estimate)  # type: ignore[operator]
    beat_rate_pct = round(beat_count / len(eps_events) * 100.0, 1) if eps_events else None

    gap_ups = [e for e in historical_events if e.gap_behavior.startswith("Gap-Up")]
    gap_up_fade_count = sum(1 for e in gap_ups if e.gap_behavior == "Gap-Up & Fade")
    gap_up_fade_rate = round(gap_up_fade_count / len(gap_ups) * 100.0, 1) if gap_ups else None

    gap_downs = [e for e in historical_events if e.gap_behavior.startswith("Gap-Down")]
    gap_down_bounce_count = sum(1 for e in gap_downs if e.gap_behavior == "Gap-Down & Bounce")
    gap_down_bounce_rate = round(gap_down_bounce_count / len(gap_downs) * 100.0, 1) if gap_downs else None

    drifts_5d = [e.drift_5d_pct for e in historical_events if e.drift_5d_pct is not None]
    drifts_20d = [e.drift_20d_pct for e in historical_events if e.drift_20d_pct is not None]

    # 4. Options Implied Move estimation
    spot_price = round(float(hist.iloc[-1]["Close"]), 2)
    implied_move = _estimate_implied_move(ticker, spot_price, next_earnings_date, avg_abs_move)

    return {
        "ticker": ticker_symbol.upper(),
        "as_of": trading_dates[-1].isoformat(),
        "spot_price": spot_price,
        "quarters_analyzed": len(historical_events),
        "summary": {
            "avg_realized_move_pct": avg_abs_move,
            "median_realized_move_pct": median_abs_move,
            "eps_beat_rate_pct": beat_rate_pct,
            "gap_up_count": len(gap_ups),
            "gap_up_fade_rate_pct": gap_up_fade_rate,
            "gap_down_count": len(gap_downs),
            "gap_down_bounce_rate_pct": gap_down_bounce_rate,
            "avg_drift_5d_pct": round(float(np.mean(drifts_5d)), 2) if drifts_5d else None,
            "avg_drift_20d_pct": round(float(np.mean(drifts_20d)), 2) if drifts_20d else None,
        },
        "options_implied": asdict(implied_move) if implied_move else None,
        "events": [asdict(e) for e in historical_events],
    }


def _estimate_implied_move(
    ticker: yf.Ticker,
    spot_price: float,
    next_earnings_date: date | None,
    avg_realized_move_pct: float | None,
) -> ImpliedMoveEstimate | None:
    expirations = list(ticker.options or [])
    if not expirations:
        return None

    exp_dates = [(exp, datetime.strptime(exp, "%Y-%m-%d").date()) for exp in expirations]
    selected_exp: str | None = None
    is_earnings_exp = False

    if next_earnings_date is not None:
        for exp_str, exp_d in exp_dates:
            if exp_d >= next_earnings_date:
                selected_exp = exp_str
                is_earnings_exp = True
                break

    if selected_exp is None:
        # Fallback to nearest available expiration
        selected_exp = exp_dates[0][0]
        is_earnings_exp = False

    chain = ticker.option_chain(selected_exp)
    calls = chain.calls
    puts = chain.puts
    if calls.empty or puts.empty:
        return None

    common_strikes = sorted(set(calls["strike"]).intersection(set(puts["strike"])))
    if not common_strikes:
        return None

    atm_strike = min(common_strikes, key=lambda k: abs(float(k) - spot_price))
    call_row = calls.loc[calls["strike"] == atm_strike].iloc[0]
    put_row = puts.loc[puts["strike"] == atm_strike].iloc[0]

    call_mid = _mid_price(call_row)
    put_mid = _mid_price(put_row)
    if call_mid is None or put_mid is None:
        return None

    straddle_price = call_mid + put_mid
    straddle_pct = (straddle_price / spot_price) * 100.0
    implied_move_pct = straddle_pct * 0.85

    valuation = "N/A"
    if avg_realized_move_pct and avg_realized_move_pct > 0 and is_earnings_exp:
        ratio = implied_move_pct / avg_realized_move_pct
        if ratio >= 1.15:
            valuation = "Rich (Options Expensive vs History)"
        elif ratio <= 0.85:
            valuation = "Cheap (Options Underpriced vs History)"
        else:
            valuation = "Fair (In Line with History)"

    return ImpliedMoveEstimate(
        spot_price=spot_price,
        next_earnings_date=next_earnings_date.isoformat() if next_earnings_date else None,
        selected_expiry=selected_exp,
        is_earnings_expiry=is_earnings_exp,
        atm_strike=float(atm_strike),
        call_mid=round(call_mid, 2),
        put_mid=round(put_mid, 2),
        straddle_price=round(straddle_price, 2),
        straddle_pct=round(straddle_pct, 2),
        implied_move_pct=round(implied_move_pct, 2),
        valuation_vs_history=valuation,
    )


def verify_fred_macro() -> dict[str, Any]:
    """Quick sanity check: pull latest US CPI & Fed Funds Rate from FRED public CSV (no key)."""
    series = {
        "CPIAUCSL": "US CPI (All Urban Consumers)",
        "DFF": "Effective Federal Funds Rate (%)",
        "DGS10": "US 10-Year Treasury Yield (%)",
    }
    results: dict[str, Any] = {}
    for code, label in series.items():
        url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={code}"
        resp = requests.get(url, timeout=15)
        resp.raise_for_status()
        lines = [ln.strip() for ln in resp.text.splitlines() if ln.strip() and not ln.endswith(".")]
        last_date, last_val = lines[-1].split(",")
        results[code] = {"label": label, "latest_date": last_date, "value": float(last_val)}
    return results


def print_report(result: dict[str, Any]) -> None:
    s = result["summary"]
    opt = result["options_implied"]
    print("=" * 78)
    print(f" {result['ticker']} — EARNINGS MEMORY REPORT (as of {result['as_of']}, Spot: ${result['spot_price']})")
    print("=" * 78)
    print(f" Quarters Analyzed     : {result['quarters_analyzed']}")
    print(f" Avg Realized Move     : ±{s['avg_realized_move_pct']}%  (Median: ±{s['median_realized_move_pct']}%)")
    print(f" EPS Beat Rate         : {s['eps_beat_rate_pct']}%")
    print(f" Gap-Up Fade Rate      : {s['gap_up_fade_rate_pct']}% ({s['gap_up_count']} gap-ups)")
    print(f" Gap-Down Bounce Rate  : {s['gap_down_bounce_rate_pct']}% ({s['gap_down_count']} gap-downs)")
    print(f" Avg Post-Drift (5D/20D): {s['avg_drift_5d_pct']}% / {s['avg_drift_20d_pct']}%")

    if opt:
        tag = "Earnings Expiry" if opt["is_earnings_expiry"] else "Nearest Expiry (Earnings Not Listed Yet)"
        print("-" * 78)
        print(f" Options Implied Move  : ±{opt['implied_move_pct']}% (ATM Straddle: ±{opt['straddle_pct']}%, ${opt['straddle_price']})")
        print(f" Next Earnings / Exp   : {opt['next_earnings_date'] or 'N/A'}  |  Exp: {opt['selected_expiry']} [{tag}]")
        print(f" ATM Strike            : ${opt['atm_strike']} (Call Mid: ${opt['call_mid']}, Put Mid: ${opt['put_mid']})")
        print(f" Pricing vs History    : {opt['valuation_vs_history']}")

    print("-" * 78)
    print(f" {'Date':<11} {'Sess':<4} {'ReactDay':<11} {'Surp%':>7} {'Gap%':>7} {'Intra%':>7} {'Day1%':>7} {'5D%':>7}  Behavior")
    for e in result["events"][:8]:
        surp = f"{e['eps_surprise_pct']:+.1f}%" if e["eps_surprise_pct"] is not None else "   N/A"
        d5 = f"{e['drift_5d_pct']:+.1f}%" if e["drift_5d_pct"] is not None else "   N/A"
        print(
            f" {e['earnings_date']:<11} {e['session']:<4} {e['reaction_date']:<11} "
            f"{surp:>7} {e['gap_pct']:>+6.1f}% {e['intraday_pct']:>+6.1f}% "
            f"{e['day1_move_pct']:>+6.1f}% {d5:>7}  {e['gap_behavior']}"
        )
    print()


def main() -> None:
    parser = argparse.ArgumentParser(description="Phase 0 Data Verification for Earnings & Macro Catalyst Terminal")
    parser.add_argument("tickers", nargs="+", help="US ticker symbols, e.g. NVDA AAPL TSLA")
    parser.add_argument("--quarters", type=int, default=12, help="Number of historical quarters to analyze")
    parser.add_argument("--json", action="store_true", help="Output raw JSON (API contract preview)")
    parser.add_argument("--macro", action="store_true", help="Also run FRED macro data sanity check")
    args = parser.parse_args()

    payload: dict[str, Any] = {"stocks": []}
    for sym in args.tickers:
        res = analyze_earnings(sym, max_quarters=args.quarters)
        payload["stocks"].append(res)
        if not args.json:
            print_report(res)

    if args.macro:
        macro_res = verify_fred_macro()
        payload["macro_fred_check"] = macro_res
        if not args.json:
            print("=" * 78)
            print(" FRED MACRO DATA SANITY CHECK (Free Public CSV, No API Key)")
            print("=" * 78)
            for code, info in macro_res.items():
                print(f" {code:<10} | {info['label']:<35} | {info['latest_date']} : {info['value']}")
            print()

    if args.json:
        print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
