"""
Server-side 5,000+ US equity screener filtering, sorting, and pagination engine.

Operates strictly in memory over assembled `ScreenerRow` records so multi-facet
filtering, preset strategy screening, sorting across 25+ numeric/categorical
metrics, and pagination complete in <15ms with zero external network calls.
"""

from __future__ import annotations

import math
from typing import Any

from app.models.earnings import ScreenerRow

_VALUATION_RANK: dict[str, int] = {"rich": 3, "fair": 2, "cheap": 1}
_TREND_RANK: dict[str, int] = {"expanding": 3, "stable": 2, "contracting": 1}
_DEFAULT_ASC_KEYS: frozenset[str] = frozenset(
    {"ticker", "days_until_earnings", "straddle_theta_daily", "pe_ratio", "ps_ratio"}
)

VALID_SORT_KEYS: frozenset[str] = frozenset(
    {
        "ticker",
        "market_cap_musd",
        "spot_price",
        "change_pct",
        "volume",
        "pe_ratio",
        "ps_ratio",
        "days_until_earnings",
        "implied_move_pct",
        "avg_realized_move_pct",
        "valuation_vs_history",
        "eps_beat_rate_pct",
        "up_rate_pct",
        "exceed_rate_pct",
        "atm_iv_pct",
        "follow_through_pct",
        "gap_up_fade_rate_pct",
        "avg_drift_5d_pct",
        "avg_drift_20d_pct",
        "straddle_theta_daily",
        "latest_revenue_musd",
        "net_income_musd",
        "cash_musd",
        "revenue_yoy_pct",
        "net_margin_pct",
        "gross_margin_pct",
        "operating_margin_pct",
        "revenue_trend",
    }
)


def _match_mcap(val: float | None, rule: str) -> bool:
    if not rule:
        return True
    if val is None:
        return False
    if rule == "mega":
        return val >= 200_000.0
    if rule == "large":
        return 10_000.0 <= val < 200_000.0
    if rule == "mid":
        return 2_000.0 <= val < 10_000.0
    if rule == "small":
        return val < 2_000.0
    if rule == "gt50":
        return val >= 50_000.0
    if rule == "gt100":
        return val >= 100_000.0
    return True


def _match_price(val: float | None, rule: str) -> bool:
    if not rule:
        return True
    if val is None:
        return False
    if rule == "u20":
        return val < 20.0
    if rule == "u50":
        return val < 50.0
    if rule == "50_200":
        return 50.0 <= val <= 200.0
    if rule == "o100":
        return val > 100.0
    if rule == "o200":
        return val > 200.0
    if rule == "o500":
        return val > 500.0
    return True


def _match_chg(val: float | None, rule: str) -> bool:
    if not rule:
        return True
    if val is None:
        return False
    if rule == "up":
        return val > 0.0
    if rule == "up3":
        return val >= 3.0
    if rule == "up5":
        return val >= 5.0
    if rule == "dn":
        return val < 0.0
    if rule == "dn3":
        return val <= -3.0
    if rule == "dn5":
        return val <= -5.0
    return True


def _match_vol(val: int | None, rule: str) -> bool:
    if not rule:
        return True
    if val is None:
        return False
    if rule == "500k":
        return val >= 500_000
    if rule == "1m":
        return val >= 1_000_000
    if rule == "5m":
        return val >= 5_000_000
    if rule == "10m":
        return val >= 10_000_000
    return True


def _match_pe(val: float | None, rule: str) -> bool:
    if not rule:
        return True
    if val is None or val <= 0:
        return False
    if rule == "u15":
        return val < 15.0
    if rule == "u20":
        return val <= 20.0
    if rule == "u25":
        return val < 25.0
    if rule == "15_30":
        return 15.0 <= val <= 30.0
    if rule == "o30":
        return val > 30.0
    if rule == "o50":
        return val > 50.0
    return True


def _match_ps(val: float | None, rule: str) -> bool:
    if not rule:
        return True
    if val is None or val <= 0:
        return False
    if rule == "u2":
        return val < 2.0
    if rule == "u5":
        return val < 5.0
    if rule == "u10":
        return val < 10.0
    if rule == "o10":
        return val > 10.0
    return True


def _match_signed_threshold(val: float | None, rule: str) -> bool:
    if not rule:
        return True
    if val is None:
        return False
    if rule == "pos":
        return val > 0.0
    if rule == "neg":
        return val < 0.0
    if rule == "strong":
        return val >= 2.0
    if rule == "lt30":
        return val < 30.0
    try:
        thresh = float(rule)
        return val >= thresh
    except ValueError:
        return True


def _match_iv(val: float | None, rule: str) -> bool:
    if not rule:
        return True
    if val is None:
        return False
    if rule == "low":
        return val < 35.0
    if rule == "mid":
        return 35.0 <= val < 60.0
    if rule == "high":
        return val >= 60.0
    if rule == "extreme":
        return val >= 80.0
    return True


def _match_country(val: str | None, rule: str) -> bool:
    if not rule:
        return True
    norm = (val or "").strip().lower()
    if rule == "us":
        return norm == "united states"
    if rule == "non_us":
        return bool(norm) and norm != "united states"
    return norm == rule.lower()


def _match_preset(row: ScreenerRow, preset: str) -> bool:
    if not preset or preset == "all":
        return True
    p = preset.lower()
    if p in ("rich", "fair", "cheap"):
        return row.valuation_vs_history.lower() == p
    if p in ("momentum", "mean-rev"):
        return row.intraday_style.lower() == p
    if p == "mega_cap":
        return row.market_cap_musd is not None and row.market_cap_musd >= 200_000.0
    if p == "high_growth":
        return row.revenue_yoy_pct is not None and row.revenue_yoy_pct >= 20.0
    if p == "value_pe":
        return row.pe_ratio is not None and 0.0 < row.pe_ratio <= 20.0
    if p == "high_margin":
        return row.net_margin_pct is not None and row.net_margin_pct >= 20.0
    if p == "upcoming_14d":
        return row.days_until_earnings is not None and 0 <= row.days_until_earnings <= 14
    return True


def filter_sort_paginate_screener(
    rows: list[ScreenerRow],
    *,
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
    page: int | None = None,
    page_size: int | None = None,
) -> tuple[list[ScreenerRow], int, int, int, int]:
    """
    Filter, sort, and optionally paginate `ScreenerRow` items.

    Returns `(page_items, filtered_count, resolved_page, resolved_page_size, total_pages)`.
    """
    q = search.strip().upper()
    max_window = int(window) if window.isdigit() else None
    min_imp_val = float(min_implied) if min_implied.replace(".", "", 1).isdigit() else None
    min_beat_val = float(min_beat) if min_beat.replace(".", "", 1).isdigit() else None
    trend_lower = trend.strip().lower()

    filtered: list[ScreenerRow] = []
    for row in rows:
        if tickers is not None and row.ticker not in tickers:
            continue
        if q:
            hay_sym = row.ticker.upper()
            hay_name = (row.company_name or "").upper()
            hay_sec = row.sector.upper()
            hay_ind = (row.industry or "").upper()
            if q not in hay_sym and q not in hay_name and q not in hay_sec and q not in hay_ind:
                continue
        if not _match_preset(row, preset):
            continue
        if sector and row.sector != sector:
            continue
        if not _match_country(row.country, country):
            continue
        if not _match_mcap(row.market_cap_musd, mcap):
            continue
        if not _match_price(row.spot_price, price):
            continue
        if not _match_chg(row.change_pct, chg):
            continue
        if not _match_vol(row.volume, vol):
            continue
        if not _match_pe(row.pe_ratio, pe):
            continue
        if not _match_ps(row.ps_ratio, ps):
            continue
        if not _match_signed_threshold(row.revenue_yoy_pct, yoy):
            continue
        if not _match_signed_threshold(row.net_margin_pct, nm):
            continue
        if not _match_signed_threshold(row.gross_margin_pct, gm):
            continue
        if not _match_signed_threshold(row.operating_margin_pct, om):
            continue
        if trend_lower and (row.revenue_trend or "").lower() != trend_lower:
            continue
        if max_window is not None:
            if row.days_until_earnings is None or not (0 <= row.days_until_earnings <= max_window):
                continue
        if min_imp_val is not None:
            if row.implied_move_pct is None or abs(row.implied_move_pct) < min_imp_val:
                continue
        if not _match_iv(row.atm_iv_pct, iv):
            continue
        if min_beat_val is not None:
            if row.eps_beat_rate_pct is None or row.eps_beat_rate_pct < min_beat_val:
                continue
        if not _match_signed_threshold(row.avg_drift_5d_pct, drift):
            continue
        filtered.append(row)

    # Sort
    sort_key = sort if sort in VALID_SORT_KEYS else ""
    if sort_key:
        direction = sort_dir.lower() if sort_dir.lower() in ("asc", "desc") else (
            "asc" if sort_key in _DEFAULT_ASC_KEYS else "desc"
        )
        sign = -1 if direction == "desc" else 1

        if sort_key == "ticker":
            filtered.sort(key=lambda r: r.ticker, reverse=(direction == "desc"))
        elif sort_key == "days_until_earnings":
            def _days_key(r: ScreenerRow) -> tuple[int, float, str]:
                d = r.days_until_earnings
                if d is None:
                    return (2, 0.0, r.ticker)
                if d >= 0:
                    return (0, d * sign, r.ticker)
                return (1, d * sign, r.ticker)
            filtered.sort(key=_days_key)
        elif sort_key == "valuation_vs_history":
            def _val_key(r: ScreenerRow) -> tuple[int, int, str]:
                rk = _VALUATION_RANK.get(r.valuation_vs_history.lower())
                return (1, 0, r.ticker) if rk is None else (0, rk * sign, r.ticker)
            filtered.sort(key=_val_key)
        elif sort_key == "revenue_trend":
            def _tr_key(r: ScreenerRow) -> tuple[int, int, str]:
                rk = _TREND_RANK.get((r.revenue_trend or "").lower())
                return (1, 0, r.ticker) if rk is None else (0, rk * sign, r.ticker)
            filtered.sort(key=_tr_key)
        else:
            def _num_key(r: ScreenerRow) -> tuple[int, float, str]:
                v: Any = getattr(r, sort_key, None)
                if v is None:
                    return (1, 0.0, r.ticker)
                return (0, float(v) * sign, r.ticker)
            filtered.sort(key=_num_key)

    total_filtered = len(filtered)
    if page is None and page_size is None:
        return filtered, total_filtered, 1, max(total_filtered, 1), 1

    eff_size = max(1, min(int(page_size or 50), 250))
    total_pages = max(1, math.ceil(total_filtered / eff_size))
    eff_page = max(1, min(int(page or 1), total_pages))
    start = (eff_page - 1) * eff_size
    end = start + eff_size
    return filtered[start:end], total_filtered, eff_page, eff_size, total_pages
