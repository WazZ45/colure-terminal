//! High-speed event-study summary statistics in Rust.

#[derive(Debug, Clone, Copy, PartialEq)]
#[repr(C)]
pub struct EventStudySummary {
    pub count: usize,
    pub avg_move_pct: f64,
    pub median_move_pct: f64,
    pub avg_abs_move_pct: f64,
    pub median_abs_move_pct: f64,
    pub up_rate_pct: f64,
    pub exceed_rate_pct: f64,
}

fn median_sorted(sorted: &[f64]) -> f64 {
    let n = sorted.len();
    if n == 0 {
        return f64::NAN;
    }
    if n % 2 == 1 {
        sorted[n / 2]
    } else {
        0.5 * (sorted[n / 2 - 1] + sorted[n / 2])
    }
}

#[inline]
fn round2(x: f64) -> f64 {
    if x.is_nan() {
        f64::NAN
    } else {
        (x * 100.0).round() / 100.0
    }
}

/// Compute summary statistics over Day-1 reaction moves (%) and an optional
/// implied-move threshold (pass `<= 0.0` or `NaN` if unavailable).
pub fn summarize_event_moves(day1_moves: &[f64], implied_move_pct: f64) -> EventStudySummary {
    let valid: Vec<f64> = day1_moves.iter().copied().filter(|v| v.is_finite()).collect();
    let n = valid.len();
    if n == 0 {
        return EventStudySummary {
            count: 0,
            avg_move_pct: f64::NAN,
            median_move_pct: f64::NAN,
            avg_abs_move_pct: f64::NAN,
            median_abs_move_pct: f64::NAN,
            up_rate_pct: f64::NAN,
            exceed_rate_pct: f64::NAN,
        };
    }

    let nf = n as f64;
    let sum: f64 = valid.iter().sum();
    let abs_vals: Vec<f64> = valid.iter().map(|v| v.abs()).collect();
    let abs_sum: f64 = abs_vals.iter().sum();

    let mut sorted_signed = valid.clone();
    sorted_signed.sort_by(|a, b| a.total_cmp(b));

    let mut sorted_abs = abs_vals;
    sorted_abs.sort_by(|a, b| a.total_cmp(b));

    let up_count = valid.iter().filter(|&&v| v > 0.0).count();
    let exceed_rate = if implied_move_pct.is_finite() && implied_move_pct > 0.0 {
        let ex = valid.iter().filter(|&&v| v.abs() > implied_move_pct).count();
        round2((ex as f64 / nf) * 100.0)
    } else {
        f64::NAN
    };

    EventStudySummary {
        count: n,
        avg_move_pct: round2(sum / nf),
        median_move_pct: round2(median_sorted(&sorted_signed)),
        avg_abs_move_pct: round2(abs_sum / nf),
        median_abs_move_pct: round2(median_sorted(&sorted_abs)),
        up_rate_pct: round2((up_count as f64 / nf) * 100.0),
        exceed_rate_pct: exceed_rate,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_summarize_event_moves_avgo_like() {
        let moves = [-2.74, -12.59, 4.8, -11.43, 9.41, -5.0, 8.64, 24.43, -10.35, 12.27, -6.99, 2.39];
        let s = summarize_event_moves(&moves, 8.99);
        assert_eq!(s.count, 12);
        assert!((s.avg_abs_move_pct - 9.25).abs() < 0.02);
        assert!((s.median_abs_move_pct - 9.03).abs() < 0.02);
        assert!((s.up_rate_pct - 50.0).abs() < 0.01);
        assert!((s.exceed_rate_pct - 50.0).abs() < 0.01);
    }
}
