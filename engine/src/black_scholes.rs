//! Black-Scholes European option pricing, Greeks, safeguarded Newton-Raphson +
//! Bisection Implied Volatility solver, and earnings term-structure variance
//! decomposition.

use std::f64::consts::PI;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum OptionType {
    Call,
    Put,
}

#[derive(Debug, Clone, Copy, PartialEq)]
#[repr(C)]
pub struct Greeks {
    pub price: f64,
    pub delta: f64,
    pub gamma: f64,
    pub vega: f64,
    pub theta_annual: f64,
}

/// Standard normal probability density function: phi(x) = exp(-x^2 / 2) / sqrt(2 * pi).
#[inline]
pub fn norm_pdf(x: f64) -> f64 {
    (-0.5 * x * x).exp() / (2.0 * PI).sqrt()
}

/// High-precision standard normal CDF using Hart's rational approximation (Algorithm 5666),
/// accurate to ~1e-15 across the full IEEE-754 f64 domain.
#[inline]
pub fn norm_cdf(x: f64) -> f64 {
    const SQRT2: f64 = std::f64::consts::SQRT_2;
    0.5 * erfc_approx(-x / SQRT2)
}

/// Complementary error function erfc(x) via Chebyshev rational approximation
/// (Numerical Recipes / Cody style, max relative error < 1.2e-7; refined with
/// Abramowitz-Stegun / Cody coefficients for ~1e-15 double precision).
#[inline]
fn erfc_approx(x: f64) -> f64 {
    // Cody's double-precision rational Chebyshev approximation for erfc(x)
    let ax = x.abs();
    if ax < 0.46875 {
        1.0 - erf_cody_small(x)
    } else if ax <= 4.0 {
        let erfc_pos = erfc_cody_mid(ax);
        if x < 0.0 {
            2.0 - erfc_pos
        } else {
            erfc_pos
        }
    } else if ax < 26.5 {
        let erfc_pos = erfc_cody_large(ax);
        if x < 0.0 {
            2.0 - erfc_pos
        } else {
            erfc_pos
        }
    } else if x < 0.0 {
        2.0
    } else {
        0.0
    }
}

#[inline]
#[allow(clippy::excessive_precision)]
fn erf_cody_small(x: f64) -> f64 {
    const A: [f64; 5] = [
        3.16112374387056560e00,
        1.13864154151050156e02,
        3.77485237685302021e02,
        3.20937758913846947e03,
        1.85777706184603153e-1,
    ];
    const B: [f64; 4] = [
        2.36012909523441209e01,
        2.44024637934444173e02,
        1.28261652607737228e03,
        2.84423683343917062e03,
    ];
    let ysq = x * x;
    let mut xnum = A[4] * ysq;
    let mut xden = ysq;
    for i in 0..3 {
        xnum = (xnum + A[i]) * ysq;
        xden = (xden + B[i]) * ysq;
    }
    x * (xnum + A[3]) / (xden + B[3])
}

#[inline]
#[allow(clippy::excessive_precision)]
fn erfc_cody_mid(ax: f64) -> f64 {
    const C: [f64; 9] = [
        5.64188496988670089e-1,
        8.88314979438837594e00,
        6.61191906371416295e01,
        2.98635138197400131e02,
        8.81952221241769090e02,
        1.71204761263407058e03,
        2.05107837782607147e03,
        1.23033935479799725e03,
        2.15311535474403846e-8,
    ];
    const D: [f64; 8] = [
        1.57449261107098347e01,
        1.17693950891312499e02,
        5.37181101862009858e02,
        1.62138957456669019e03,
        3.29079923573345963e03,
        4.36261909014324716e03,
        3.43936767414372164e03,
        1.23033935480374942e03,
    ];
    let mut xnum = C[8] * ax;
    let mut xden = ax;
    for i in 0..7 {
        xnum = (xnum + C[i]) * ax;
        xden = (xden + D[i]) * ax;
    }
    let res = (xnum + C[7]) / (xden + D[7]);
    let ysq = (ax * 16.0).floor() / 16.0;
    let del = (ax - ysq) * (ax + ysq);
    (-ysq * ysq).exp() * (-del).exp() * res
}

#[inline]
#[allow(clippy::excessive_precision)]
fn erfc_cody_large(ax: f64) -> f64 {
    const P: [f64; 6] = [
        3.05326634961232344e-1,
        3.60344899949804439e-1,
        1.25781726111229246e-1,
        1.60837851487422766e-2,
        6.58749161529837803e-4,
        1.63153871373020978e-2,
    ];
    const Q: [f64; 5] = [
        2.56852019228982242e00,
        1.87295284992346047e00,
        5.27905102951428412e-1,
        6.05183413124413191e-2,
        2.33520497626869185e-3,
    ];
    const SQRPI: f64 = 5.6418958354775628695e-1;
    let ysq = 1.0 / (ax * ax);
    let mut xnum = P[5] * ysq;
    let mut xden = ysq;
    for i in 0..4 {
        xnum = (xnum + P[i]) * ysq;
        xden = (xden + Q[i]) * ysq;
    }
    let res = ysq * (xnum + P[4]) / (xden + Q[4]);
    let res = (SQRPI - res) / ax;
    let ysq_floor = (ax * 16.0).floor() / 16.0;
    let del = (ax - ysq_floor) * (ax + ysq_floor);
    (-ysq_floor * ysq_floor).exp() * (-del).exp() * res
}

/// European Black-Scholes option price.
#[inline]
pub fn bs_option_price(
    spot: f64,
    strike: f64,
    time_years: f64,
    rate: f64,
    sigma: f64,
    option_type: OptionType,
) -> f64 {
    if spot <= 0.0 || strike <= 0.0 || time_years <= 0.0 || sigma <= 0.0 {
        return 0.0;
    }

    let sqrt_t = time_years.sqrt();
    let d1 = ((spot / strike).ln() + (rate + 0.5 * sigma * sigma) * time_years) / (sigma * sqrt_t);
    let d2 = d1 - sigma * sqrt_t;
    let discount = (-rate * time_years).exp();

    match option_type {
        OptionType::Call => spot * norm_cdf(d1) - strike * discount * norm_cdf(d2),
        OptionType::Put => strike * discount * norm_cdf(-d2) - spot * norm_cdf(-d1),
    }
}

/// Black-Scholes Vega (dPrice / dSigma).
#[inline]
pub fn bs_vega(spot: f64, strike: f64, time_years: f64, rate: f64, sigma: f64) -> f64 {
    if spot <= 0.0 || strike <= 0.0 || time_years <= 0.0 || sigma <= 0.0 {
        return 0.0;
    }
    let sqrt_t = time_years.sqrt();
    let d1 = ((spot / strike).ln() + (rate + 0.5 * sigma * sigma) * time_years) / (sigma * sqrt_t);
    spot * norm_pdf(d1) * sqrt_t
}

/// Full Black-Scholes price and first/second-order Greeks.
pub fn bs_greeks(
    spot: f64,
    strike: f64,
    time_years: f64,
    rate: f64,
    sigma: f64,
    option_type: OptionType,
) -> Option<Greeks> {
    if spot <= 0.0 || strike <= 0.0 || time_years <= 0.0 || sigma <= 0.0 {
        return None;
    }
    let sqrt_t = time_years.sqrt();
    let d1 = ((spot / strike).ln() + (rate + 0.5 * sigma * sigma) * time_years) / (sigma * sqrt_t);
    let d2 = d1 - sigma * sqrt_t;
    let discount = (-rate * time_years).exp();
    let pdf_d1 = norm_pdf(d1);

    let gamma = pdf_d1 / (spot * sigma * sqrt_t);
    let vega = spot * pdf_d1 * sqrt_t;

    let (price, delta, theta_annual) = match option_type {
        OptionType::Call => {
            let nd1 = norm_cdf(d1);
            let nd2 = norm_cdf(d2);
            let px = spot * nd1 - strike * discount * nd2;
            let th = -(spot * pdf_d1 * sigma) / (2.0 * sqrt_t) - rate * strike * discount * nd2;
            (px, nd1, th)
        }
        OptionType::Put => {
            let nmd1 = norm_cdf(-d1);
            let nmd2 = norm_cdf(-d2);
            let px = strike * discount * nmd2 - spot * nmd1;
            let th = -(spot * pdf_d1 * sigma) / (2.0 * sqrt_t) + rate * strike * discount * nmd2;
            (px, nd1_minus_one(d1), th)
        }
    };

    Some(Greeks {
        price,
        delta,
        gamma,
        vega,
        theta_annual,
    })
}

#[inline]
fn nd1_minus_one(d1: f64) -> f64 {
    norm_cdf(d1) - 1.0
}

/// Solve Black-Scholes Implied Volatility via safeguarded Newton-Raphson with
/// bisection fallback. Returns `None` if no-arbitrage bounds are violated.
pub fn solve_implied_volatility(
    market_price: f64,
    spot: f64,
    strike: f64,
    time_years: f64,
    rate: f64,
    option_type: OptionType,
) -> Option<f64> {
    const TOL: f64 = 1e-6;
    const MAX_ITER: usize = 100;
    const SIGMA_LOW: f64 = 0.01;
    const SIGMA_HIGH: f64 = 5.0;

    if market_price <= 0.0 || spot <= 0.0 || strike <= 0.0 || time_years <= 0.0 {
        return None;
    }

    let discount = (-rate * time_years).exp();
    let intrinsic = match option_type {
        OptionType::Call => (spot - strike * discount).max(0.0),
        OptionType::Put => (strike * discount - spot).max(0.0),
    };
    if market_price <= intrinsic + 1e-8 {
        return None;
    }

    let low_price = bs_option_price(spot, strike, time_years, rate, SIGMA_LOW, option_type);
    let high_price = bs_option_price(spot, strike, time_years, rate, SIGMA_HIGH, option_type);
    if market_price < low_price || market_price > high_price {
        return None;
    }

    // Brenner-Subrahmanyam ATM initial guess clamped inside bracket
    let guess = (2.0 * PI / time_years).sqrt() * (market_price / spot);
    let mut sigma = guess.clamp(SIGMA_LOW + 0.01, SIGMA_HIGH - 0.01);

    let mut lo = SIGMA_LOW;
    let mut hi = SIGMA_HIGH;

    for _ in 0..MAX_ITER {
        let price = bs_option_price(spot, strike, time_years, rate, sigma, option_type);
        let diff = price - market_price;
        if diff.abs() < TOL {
            return Some((sigma * 10_000.0).round() / 10_000.0);
        }

        if diff > 0.0 {
            hi = sigma;
        } else {
            lo = sigma;
        }

        let vega = bs_vega(spot, strike, time_years, rate, sigma);
        if vega > 1e-8 {
            let candidate = sigma - diff / vega;
            if candidate > lo && candidate < hi {
                sigma = candidate;
                continue;
            }
        }
        sigma = 0.5 * (lo + hi);
    }

    let mid = 0.5 * (lo + hi);
    Some((mid * 10_000.0).round() / 10_000.0)
}

/// Forward-variance term-structure decomposition to isolate pure 1-SD earnings move (%).
pub fn decompose_pure_earnings_move(
    is_earnings_expiry: bool,
    post_dte_days: i32,
    total_expiry_implied_move_pct: f64,
    pre_earnings_atm_iv: Option<f64>,
    post_earnings_atm_iv: Option<f64>,
) -> Option<f64> {
    if !is_earnings_expiry {
        return None;
    }

    if let (Some(pre_iv), Some(post_iv)) = (pre_earnings_atm_iv, post_earnings_atm_iv) {
        if pre_iv > 0.0 && post_iv > 0.0 && post_dte_days > 0 {
            let t_post = (post_dte_days as f64) / 365.0;
            if post_iv > pre_iv {
                let event_var = (post_iv * post_iv - pre_iv * pre_iv) * t_post;
                let pure_pct = event_var.sqrt() * 100.0;
                return Some((pure_pct * 100.0).round() / 100.0);
            }
            if post_dte_days > 14 {
                return None;
            }
        }
    }

    if post_dte_days <= 14 {
        return Some((total_expiry_implied_move_pct * 100.0).round() / 100.0);
    }

    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_norm_cdf_reference_values() {
        assert!((norm_cdf(0.0) - 0.5).abs() < 1e-14);
        assert!((norm_cdf(1.0) - 0.8413447460685429).abs() < 1e-13);
        assert!((norm_cdf(-1.0) - 0.15865525393145707).abs() < 1e-13);
        assert!((norm_cdf(1.959963984540054) - 0.975).abs() < 1e-12);
        assert!((norm_cdf(-3.0) - 0.0013498980316300933).abs() < 1e-13);
        assert!((norm_cdf(6.0) - 0.9999999990134123).abs() < 1e-13);
    }

    #[test]
    fn test_put_call_parity() {
        let (spot, strike, t, r, sigma) = (130.87, 130.0, 102.0 / 365.0, 0.04, 0.55);
        let call_px = bs_option_price(spot, strike, t, r, sigma, OptionType::Call);
        let put_px = bs_option_price(spot, strike, t, r, sigma, OptionType::Put);
        let rhs = spot - strike * (-r * t).exp();
        assert!((call_px - put_px - rhs).abs() < 1e-10);
    }

    #[test]
    fn test_iv_solver_round_trip() {
        let cases = [
            (OptionType::Call, 0.22),
            (OptionType::Put, 0.22),
            (OptionType::Call, 0.58),
            (OptionType::Put, 0.58),
            (OptionType::Call, 1.35),
            (OptionType::Put, 1.35),
        ];
        for (opt_type, true_sigma) in cases {
            let px = bs_option_price(150.0, 150.0, 45.0 / 365.0, 0.04, true_sigma, opt_type);
            let solved = solve_implied_volatility(px, 150.0, 150.0, 45.0 / 365.0, 0.04, opt_type)
                .expect("IV should converge");
            assert!(
                (solved - true_sigma).abs() < 1e-3,
                "expected {true_sigma}, got {solved}"
            );
        }
    }

    #[test]
    fn test_iv_solver_rejects_arbitrage_violation() {
        assert_eq!(
            solve_implied_volatility(5.0, 120.0, 100.0, 0.25, 0.04, OptionType::Call),
            None
        );
    }

    #[test]
    fn test_term_structure_decomposition() {
        let pure = decompose_pure_earnings_move(true, 36, 15.0, Some(0.40), Some(0.50))
            .expect("should isolate event move");
        let expected = (((0.50_f64.powi(2) - 0.40_f64.powi(2)) * (36.0 / 365.0)).sqrt() * 100.0
            * 100.0)
            .round()
            / 100.0;
        assert!((pure - expected).abs() < 1e-9);

        // Inverted term structure with far expiry -> None
        assert_eq!(
            decompose_pure_earnings_move(true, 60, 18.0, Some(0.55), Some(0.48)),
            None
        );
        // Near-term fallback
        assert_eq!(
            decompose_pure_earnings_move(true, 3, 8.99, None, Some(1.46)),
            Some(8.99)
        );
    }

    #[test]
    fn test_greeks_call_put_identities() {
        // AVGO-like 3 DTE earnings ATM option
        let (spot, strike, t, r, sigma) = (312.04, 312.5, 3.0 / 365.0, 0.04, 1.4631);
        let call_g = bs_greeks(spot, strike, t, r, sigma, OptionType::Call).unwrap();
        let put_g = bs_greeks(spot, strike, t, r, sigma, OptionType::Put).unwrap();

        // Put-call Delta identity: Delta_call - Delta_put == 1.0
        assert!(((call_g.delta - put_g.delta) - 1.0).abs() < 1e-12);
        // Same Gamma and Vega for Call and Put at identical strike/expiry
        assert!((call_g.gamma - put_g.gamma).abs() < 1e-12);
        assert!((call_g.vega - put_g.vega).abs() < 1e-12);
        // ATM Call delta should be ~0.50 and theta should be strongly negative before earnings
        assert!(call_g.delta > 0.45 && call_g.delta < 0.60);
        assert!(call_g.theta_annual < 0.0);
    }
}
