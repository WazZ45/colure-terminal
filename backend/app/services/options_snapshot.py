"""ATM options snapshot extraction, Black-Scholes IV solving, and Greeks helpers."""

from __future__ import annotations

import logging
from typing import Any, Callable, Literal

from app.models.earnings import AtmOptionsGreeks, OptionGreeks
from app.services.analytics import bs_greeks, solve_implied_volatility
from app.services.providers import MarketDataProvider, OptionContract, ProviderError
from app.services.rust_bridge import get_rust_engine

logger = logging.getLogger(__name__)

DEFAULT_RISK_FREE_RATE = 0.04  # ~4% annualized US T-bill baseline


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
    *,
    rust_engine_fn: Callable[[], Any] | None = None,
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
    rust_engine = (rust_engine_fn or get_rust_engine)()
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
    *,
    rust_engine_fn: Callable[[], Any] | None = None,
) -> AtmOptionsGreeks | None:
    """Compute ATM Call/Put Black-Scholes Greeks via Rust engine (or pure-Python fallback)."""
    if post_iv is None or post_iv <= 0 or dte_days < 0:
        return None

    time_years = max(dte_days, 1) / 365.0
    rust_engine = (rust_engine_fn or get_rust_engine)()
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
