//! C-ABI Foreign Function Interface (FFI) exported by `catalyst_engine.dll` / `.so`.
//!
//! Designed for zero-dependency `ctypes` calls from Python (no MSVC/PyO3 build
//! requirement on Windows). Invalid/unsolvable results return `f64::NAN`.

use std::slice;

use crate::black_scholes::{
    bs_greeks, bs_option_price, bs_vega, decompose_pure_earnings_move, solve_implied_volatility,
    Greeks, OptionType,
};
use crate::event_study::{summarize_event_moves, EventStudySummary};

#[inline]
fn parse_opt_type(is_call: i32) -> OptionType {
    if is_call != 0 {
        OptionType::Call
    } else {
        OptionType::Put
    }
}

#[no_mangle]
pub extern "C" fn catalyst_bs_price(
    spot: f64,
    strike: f64,
    time_years: f64,
    rate: f64,
    sigma: f64,
    is_call: i32,
) -> f64 {
    bs_option_price(spot, strike, time_years, rate, sigma, parse_opt_type(is_call))
}

#[no_mangle]
pub extern "C" fn catalyst_bs_vega(
    spot: f64,
    strike: f64,
    time_years: f64,
    rate: f64,
    sigma: f64,
) -> f64 {
    bs_vega(spot, strike, time_years, rate, sigma)
}

#[no_mangle]
pub extern "C" fn catalyst_bs_greeks(
    spot: f64,
    strike: f64,
    time_years: f64,
    rate: f64,
    sigma: f64,
    is_call: i32,
) -> Greeks {
    bs_greeks(spot, strike, time_years, rate, sigma, parse_opt_type(is_call)).unwrap_or(Greeks {
        price: f64::NAN,
        delta: f64::NAN,
        gamma: f64::NAN,
        vega: f64::NAN,
        theta_annual: f64::NAN,
    })
}

#[no_mangle]
pub extern "C" fn catalyst_solve_iv(
    market_price: f64,
    spot: f64,
    strike: f64,
    time_years: f64,
    rate: f64,
    is_call: i32,
) -> f64 {
    solve_implied_volatility(
        market_price,
        spot,
        strike,
        time_years,
        rate,
        parse_opt_type(is_call),
    )
    .unwrap_or(f64::NAN)
}

/// High-throughput batch implied volatility solver across contiguous C arrays.
///
/// # Safety
/// All non-null pointers must be valid for `len` elements and `out_ivs` must not
/// alias any input array.
#[no_mangle]
pub unsafe extern "C" fn catalyst_solve_iv_batch(
    market_prices: *const f64,
    spots: *const f64,
    strikes: *const f64,
    times: *const f64,
    rates: *const f64,
    is_calls: *const i32,
    out_ivs: *mut f64,
    len: usize,
) -> usize {
    if len == 0
        || market_prices.is_null()
        || spots.is_null()
        || strikes.is_null()
        || times.is_null()
        || rates.is_null()
        || is_calls.is_null()
        || out_ivs.is_null()
    {
        return 0;
    }

    let prices_s = slice::from_raw_parts(market_prices, len);
    let spots_s = slice::from_raw_parts(spots, len);
    let strikes_s = slice::from_raw_parts(strikes, len);
    let times_s = slice::from_raw_parts(times, len);
    let rates_s = slice::from_raw_parts(rates, len);
    let calls_s = slice::from_raw_parts(is_calls, len);
    let out_s = slice::from_raw_parts_mut(out_ivs, len);

    let mut solved_count = 0usize;
    for i in 0..len {
        match solve_implied_volatility(
            prices_s[i],
            spots_s[i],
            strikes_s[i],
            times_s[i],
            rates_s[i],
            parse_opt_type(calls_s[i]),
        ) {
            Some(iv) => {
                out_s[i] = iv;
                solved_count += 1;
            }
            None => {
                out_s[i] = f64::NAN;
            }
        }
    }
    solved_count
}

#[no_mangle]
pub extern "C" fn catalyst_decompose_pure_move(
    is_earnings_expiry: i32,
    post_dte_days: i32,
    total_expiry_implied_move_pct: f64,
    pre_earnings_atm_iv: f64,
    post_earnings_atm_iv: f64,
) -> f64 {
    let pre = if pre_earnings_atm_iv.is_finite() && pre_earnings_atm_iv > 0.0 {
        Some(pre_earnings_atm_iv)
    } else {
        None
    };
    let post = if post_earnings_atm_iv.is_finite() && post_earnings_atm_iv > 0.0 {
        Some(post_earnings_atm_iv)
    } else {
        None
    };
    decompose_pure_earnings_move(
        is_earnings_expiry != 0,
        post_dte_days,
        total_expiry_implied_move_pct,
        pre,
        post,
    )
    .unwrap_or(f64::NAN)
}

/// Summarize an array of Day-1 event moves (%) in native Rust.
///
/// # Safety
/// `moves_ptr` must be valid for `len` `f64` elements when `len > 0`.
#[no_mangle]
pub unsafe extern "C" fn catalyst_summarize_moves(
    moves_ptr: *const f64,
    len: usize,
    implied_move_pct: f64,
) -> EventStudySummary {
    if len == 0 || moves_ptr.is_null() {
        return summarize_event_moves(&[], implied_move_pct);
    }
    let moves = slice::from_raw_parts(moves_ptr, len);
    summarize_event_moves(moves, implied_move_pct)
}
