"""
Reusable Institutional Earnings Memory Card renderer (v2 — Koyfin/Finviz + Chartr/Quartr).

Produces self-contained HTML (1200x675 widescreen social card with auto-generated
data hook headline, inline SVG bar chart, Finviz-style 2x2 metrics matrix, and
Rust ATM Greeks / Straddle Daily Theta Burn strip) and renders high-resolution
2x retina PNG bytes (2400x1350) via headless Microsoft Edge or Chrome/Chromium.
"""

from __future__ import annotations

import html
import logging
import os
import shutil
import subprocess
import tempfile
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

EDGE_CANDIDATES: tuple[Path, ...] = (
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
)

BROWSER_BINARIES: tuple[str, ...] = (
    "msedge",
    "microsoft-edge",
    "google-chrome",
    "chromium",
    "chromium-browser",
)


class CardRenderError(RuntimeError):
    """Raised when rendering an earnings card to PNG fails."""


class BrowserNotFoundError(CardRenderError):
    """Raised when no supported headless Chromium/Edge browser is installed."""


def _find_browser() -> Path:
    env_override = os.getenv("CATALYST_BROWSER_PATH", "").strip()
    if env_override:
        override_path = Path(env_override)
        if override_path.exists():
            return override_path
        raise BrowserNotFoundError(
            f"Configured CATALYST_BROWSER_PATH does not exist: {override_path}"
        )

    for candidate in EDGE_CANDIDATES:
        if candidate.exists():
            return candidate

    for binary in BROWSER_BINARIES:
        located = shutil.which(binary)
        if located:
            return Path(located)

    raise BrowserNotFoundError(
        "No supported headless browser (Microsoft Edge or Chrome/Chromium) found for PNG rendering."
    )


def _normalize_report(report: Mapping[str, Any] | Any) -> dict[str, Any]:
    if hasattr(report, "model_dump"):
        return dict(report.model_dump())
    if isinstance(report, Mapping):
        return dict(report)
    raise TypeError("report must be a mapping or Pydantic model")


def _short_quarter(date_str: str) -> str:
    try:
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        return dt.strftime("%b '%y")
    except (TypeError, ValueError):
        return str(date_str)


def _fmt_signed(val: float | None, suffix: str = "%", decimals: int = 1) -> str:
    if val is None:
        return "N/A"
    num = float(val)
    sign = "+" if num > 0 else ""
    return f"{sign}{num:.{decimals}f}{suffix}"


def _fmt_arrow_signed(val: float | None, suffix: str = "%", decimals: int = 1) -> str:
    if val is None:
        return "N/A"
    num = float(val)
    arrow = "▲ " if num > 0 else ("▼ " if num < 0 else "")
    sign = "+" if num > 0 else ""
    return f"{arrow}{sign}{num:.{decimals}f}{suffix}"


def _fmt_abs_pm(val: float | None, decimals: int = 2) -> str:
    if val is None:
        return "N/A"
    return f"±{abs(float(val)):.{decimals}f}%"


def _fmt_pct_int(val: float | None) -> str:
    if val is None:
        return "N/A"
    return f"{float(val):.0f}%"


def build_editorial_hook(
    *,
    ticker: str,
    summary: dict[str, Any],
    opt: dict[str, Any],
    events: list[dict[str, Any]],
    display_implied: float | None,
    up_days: int,
    exceed_count: int,
    ft_pct: int | None,
) -> str:
    """
    Generate a single scroll-stopping, data-backed headline (Chartr/Quartr style)
    highlighting the sharpest statistical contrast in the ticker's earnings history.
    """
    n = len(events)
    if n == 0:
        return f"{ticker} Earnings & Options Event Study"

    beat_rate = summary.get("eps_beat_rate_pct")
    avg_real = summary.get("avg_realized_move_pct")
    fade_rate = summary.get("gap_up_fade_rate_pct")
    gap_up_n = int(summary.get("gap_up_count") or 0)
    gap_dn_n = int(summary.get("gap_down_count") or 0)
    val_tag = opt.get("valuation_vs_history", "N/A")
    up_pct = round(up_days / n * 100)

    implied_clause = f" — options price ±{display_implied:.1f}%" if display_implied is not None else ""

    if val_tag == "Rich" and display_implied is not None and avg_real is not None:
        return f"Options priced Rich at ±{display_implied:.1f}% vs ±{float(avg_real):.1f}% historical avg move"

    if val_tag == "Cheap" and display_implied is not None and avg_real is not None:
        return f"Options priced Cheap at ±{display_implied:.1f}% vs ±{float(avg_real):.1f}% historical avg move"

    if beat_rate is not None and float(beat_rate) >= 85.0 and gap_dn_n >= max(5, int(n * 0.65)):
        return f"{float(beat_rate):.0f}% EPS beat rate, yet {gap_dn_n} of {n} gapped down{implied_clause}"

    if beat_rate is not None and float(beat_rate) >= 85.0 and up_pct <= 55:
        return f"{float(beat_rate):.0f}% EPS beat rate, yet only {up_pct}% closed green{implied_clause}"

    if fade_rate is not None and float(fade_rate) >= 65.0 and gap_up_n >= 4:
        return f"{float(fade_rate):.0f}% of earnings gap-ups faded intraday{implied_clause}"

    if ft_pct is not None and ft_pct >= 65:
        return f"Momentum earnings profile: {ft_pct}% intraday follow-through{implied_clause}"

    if display_implied is not None and avg_real is not None:
        return f"Moved beyond ±{display_implied:.1f}% implied in {exceed_count} of {n} quarters (avg ±{float(avg_real):.1f}%)"

    if avg_real is not None:
        return f"Averaged ±{float(avg_real):.1f}% Day-1 move across the last {n} quarters"

    return f"{ticker} Historical Earnings Reaction & Implied Volatility"


def _build_bar_chart_svg(
    events_chrono: list[dict[str, Any]],
    implied_move: float | None,
) -> str:
    width, height = 700, 326
    pad_l, pad_r, pad_t, pad_b = 48, 86, 30, 38
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    parts: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" xmlns="http://www.w3.org/2000/svg">'
    ]

    if not events_chrono:
        parts.append(
            f'<text x="{width / 2:.1f}" y="{height / 2:.1f}" text-anchor="middle" '
            'fill="#848D9C" font-size="14" font-family="IBM Plex Sans, Helvetica Neue, Arial, sans-serif">'
            "No historical earnings events available"
            "</text>"
        )
        parts.append("</svg>")
        return "\n".join(parts)

    values = [float(e.get("day1_move_pct", 0.0)) for e in events_chrono]
    max_abs = max(
        [abs(v) for v in values]
        + ([abs(implied_move)] if implied_move is not None else [0.0])
        + [8.0]
    )
    step = 10.0 if max_abs > 15.0 else 5.0
    y_lim = max(step * 2, ((int(max_abs) // int(step)) + 1) * step)

    def y_of(v: float) -> float:
        return pad_t + (y_lim - v) / (2.0 * y_lim) * plot_h

    zero_y = y_of(0.0)

    # Whisper-quiet horizontal gridlines centered on 0%
    tick = -y_lim
    while tick <= y_lim + 0.01:
        yy = y_of(tick)
        is_zero = abs(tick) < 0.01
        stroke = "#3B4252" if is_zero else "rgba(255,255,255,0.05)"
        sw = "1.5" if is_zero else "1"
        parts.append(
            f'<line x1="{pad_l}" y1="{yy:.1f}" x2="{width - pad_r}" y2="{yy:.1f}" '
            f'stroke="{stroke}" stroke-width="{sw}" />'
        )
        label = f"{int(tick):+d}%" if not is_zero else "0%"
        parts.append(
            f'<text x="{pad_l - 9}" y="{yy + 4:.1f}" text-anchor="end" fill="#6E7787" '
            f'font-size="11.5" font-family="IBM Plex Mono, Consolas, monospace">{label}</text>'
        )
        tick += step

    # Single amber implied move band
    if implied_move is not None and implied_move > 0:
        y_top = y_of(implied_move)
        y_bot = y_of(-implied_move)
        parts.append(
            f'<rect x="{pad_l}" y="{y_top:.1f}" width="{plot_w}" height="{y_bot - y_top:.1f}" '
            'fill="#E5A93B" fill-opacity="0.06" />'
        )
        parts.append(
            f'<line x1="{pad_l}" y1="{y_top:.1f}" x2="{width - pad_r}" y2="{y_top:.1f}" '
            'stroke="#E5A93B" stroke-width="1.5" stroke-dasharray="5,4" />'
        )
        parts.append(
            f'<line x1="{pad_l}" y1="{y_bot:.1f}" x2="{width - pad_r}" y2="{y_bot:.1f}" '
            'stroke="#E5A93B" stroke-width="1.5" stroke-dasharray="5,4" />'
        )
        lbl_x = width - pad_r + 8
        parts.append(
            f'<text x="{lbl_x}" y="{y_top + 4:.1f}" text-anchor="start" fill="#E5A93B" '
            f'font-size="11.5" font-weight="700" font-family="IBM Plex Mono, Consolas, monospace">+{implied_move:.1f}% IV</text>'
        )
        parts.append(
            f'<text x="{lbl_x}" y="{y_bot + 4:.1f}" text-anchor="start" fill="#E5A93B" '
            f'font-size="11.5" font-weight="700" font-family="IBM Plex Mono, Consolas, monospace">-{implied_move:.1f}% IV</text>'
        )

    # Identify peak absolute move bar for subtle focal emphasis
    peak_idx = max(range(len(values)), key=lambda idx: abs(values[idx])) if len(values) >= 4 else -1

    n = len(events_chrono)
    slot_w = plot_w / n
    bar_w = min(36.0, slot_w * 0.62)

    for i, ev in enumerate(events_chrono):
        v = float(ev.get("day1_move_pct", 0.0))
        cx = pad_l + (i + 0.5) * slot_w
        bx = cx - bar_w / 2.0
        yv = y_of(v)
        by = min(yv, zero_y)
        bh = max(2.5, abs(yv - zero_y))

        is_pos = v >= 0
        exceeds = implied_move is not None and abs(v) > implied_move
        fill = "#22C55E" if is_pos else "#EF4444"
        opacity = "0.96" if (exceeds or i == peak_idx) else "0.78"
        stroke_attr = ' stroke="#E6E8EC" stroke-opacity="0.35" stroke-width="1"' if i == peak_idx else ""

        parts.append(
            f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" '
            f'rx="2" fill="{fill}" fill-opacity="{opacity}"{stroke_attr} />'
        )

        # Crisp value label with charcoal stroke halo (zero collision over dashed IV band)
        ly = (by - 7.0) if is_pos else (by + bh + 14.0)
        v_color = "#4ADE80" if is_pos else "#F87171"
        parts.append(
            f'<text x="{cx:.1f}" y="{ly:.1f}" text-anchor="middle" fill="{v_color}" '
            'font-size="11.5" font-weight="700" font-family="IBM Plex Mono, Consolas, monospace" '
            'style="paint-order:stroke;stroke:#13161B;stroke-width:3.5px;stroke-linejoin:round;">'
            f"{v:+.1f}%</text>"
        )

        q_lbl = _short_quarter(str(ev.get("earnings_date", "")))
        parts.append(
            f'<text x="{cx:.1f}" y="{height - 11}" text-anchor="middle" fill="#848D9C" '
            f'font-size="11" font-family="IBM Plex Sans, Helvetica Neue, Arial, sans-serif">{html.escape(q_lbl)}</text>'
        )

    parts.append("</svg>")
    return "\n".join(parts)


def render_card_html(report: Mapping[str, Any] | Any) -> str:
    """Render an EarningsReportResponse (dict or Pydantic model) to self-contained v2 card HTML."""
    data = _normalize_report(report)
    raw_ticker = str(data.get("ticker", "N/A"))
    ticker = html.escape(raw_ticker)
    spot = data.get("spot_price")
    spot_str = f"${float(spot):.2f}" if spot is not None else "N/A"
    as_of = html.escape(str(data.get("as_of", "N/A")))

    s: dict[str, Any] = data.get("summary") or {}
    opt: dict[str, Any] = data.get("options_implied") or {}
    greeks: dict[str, Any] | None = opt.get("atm_greeks") if isinstance(opt, dict) else None
    events: list[dict[str, Any]] = list(data.get("events") or [])
    events_chrono = list(reversed(events))

    pure_iv_move = opt.get("pure_earnings_implied_move_pct")
    total_iv_move = opt.get("total_expiry_implied_move_pct")
    display_implied = pure_iv_move if pure_iv_move is not None else total_iv_move
    implied_label = "PURE IMPLIED MOVE" if pure_iv_move is not None else "EXPIRY IMPLIED MOVE"

    dte = opt.get("dte_days")
    exp_date = opt.get("selected_expiry")
    next_earn = opt.get("next_earnings_date") or "TBD"
    atm_strike = opt.get("atm_strike")
    straddle = opt.get("straddle_price")
    straddle_pct = opt.get("straddle_pct")
    post_iv = opt.get("post_earnings_atm_iv")
    val_tag = str(opt.get("valuation_vs_history") or "N/A")

    val_class = {
        "Rich": "tag-rich",
        "Cheap": "tag-cheap",
        "Fair": "tag-fair",
    }.get(val_tag, "tag-na")

    up_days = sum(1 for e in events if float(e.get("day1_move_pct", 0.0)) > 0)
    up_pct = round(up_days / len(events) * 100) if events else 0
    exceed_count = (
        sum(1 for e in events if abs(float(e.get("day1_move_pct", 0.0))) > float(display_implied))
        if display_implied is not None
        else 0
    )
    exceed_pct = round(exceed_count / len(events) * 100) if events else 0

    gap_events = [e for e in events if e.get("gap_behavior") != "Flat Open"]
    follow_through = sum(1 for e in gap_events if str(e.get("gap_behavior", "")).endswith("& Go"))
    ft_pct = round(follow_through / len(gap_events) * 100) if gap_events else None
    style_label = (
        "N/A"
        if ft_pct is None
        else ("Momentum" if ft_pct >= 55 else ("Mean-Rev" if ft_pct <= 45 else "Balanced"))
    )

    hook_text = build_editorial_hook(
        ticker=raw_ticker,
        summary=s,
        opt=opt,
        events=events,
        display_implied=float(display_implied) if display_implied is not None else None,
        up_days=up_days,
        exceed_count=exceed_count,
        ft_pct=ft_pct,
    )

    chart_svg = _build_bar_chart_svg(
        events_chrono,
        float(display_implied) if display_implied is not None else None,
    )

    # Compact 4-quarter recent strip below chart (mobile-legible, preserves exact dates)
    recent_cells: list[str] = []
    for ev in events[:4]:
        d1 = float(ev.get("day1_move_pct", 0.0))
        gap = float(ev.get("gap_pct", 0.0))
        d1_cls = "pos" if d1 >= 0 else "neg"
        beh = str(ev.get("gap_behavior", "Flat Open"))
        beh_short = (
            "Gap-Up Go"
            if beh == "Gap-Up & Go"
            else "Gap-Up Fade"
            if beh == "Gap-Up & Fade"
            else "Gap-Dn Go"
            if beh == "Gap-Down & Go"
            else "Gap-Dn Bnc"
            if beh == "Gap-Down & Bounce"
            else "Flat"
        )
        recent_cells.append(
            f"""
            <div class="recent-cell">
              <div class="rc-top">
                <span class="rc-date mono">{html.escape(str(ev.get("earnings_date", "")))}</span>
                <span class="rc-beh">{html.escape(beh_short)}</span>
              </div>
              <div class="rc-val mono {d1_cls}">{_fmt_arrow_signed(d1, "%", 1)}</div>
              <div class="rc-sub mono">Gap {_fmt_signed(gap, "%", 1)}</div>
            </div>
            """
        )

    if recent_cells:
        recent_strip_html = f'<div class="recent-strip">{"".join(recent_cells)}</div>'
    else:
        recent_strip_html = '<div class="recent-empty">No recent quarters available</div>'

    if opt and atm_strike is not None and straddle is not None:
        iv_txt = f" · IV {float(post_iv) * 100:.1f}%" if post_iv is not None else ""
        pct_txt = f" ({float(straddle_pct):.1f}%)" if straddle_pct is not None else ""
        iv_sub = f"ATM ${float(atm_strike):.1f} · Straddle ${float(straddle):.2f}{pct_txt}{iv_txt}"
    elif opt and exp_date:
        iv_sub = f"Expiry {exp_date} ({dte} DTE)"
    else:
        iv_sub = "Options chain unavailable"

    exp_meta = (
        f"Exp {html.escape(str(exp_date))} ({dte} DTE)"
        if exp_date is not None and dte is not None
        else "No active expiry"
    )

    implied_display_str = _fmt_abs_pm(display_implied)
    realized_avg_str = _fmt_abs_pm(s.get("avg_realized_move_pct"))
    realized_med_str = _fmt_abs_pm(s.get("median_realized_move_pct"))
    beat_rate_str = _fmt_pct_int(s.get("eps_beat_rate_pct"))
    ft_display_str = f"{ft_pct}%" if ft_pct is not None else "N/A"
    fade_str = _fmt_pct_int(s.get("gap_up_fade_rate_pct"))
    bounce_str = _fmt_pct_int(s.get("gap_down_bounce_rate_pct"))
    d5_val = s.get("avg_drift_5d_pct")
    d20_val = s.get("avg_drift_20d_pct")
    d5_cls = "pos" if (d5_val is not None and float(d5_val) > 0) else ("neg" if (d5_val is not None and float(d5_val) < 0) else "")
    d5_str = _fmt_arrow_signed(d5_val, "%", 1)
    d20_str = _fmt_signed(d20_val, "%", 1)

    # ATM Greeks & Theta Burn panel
    if greeks and isinstance(greeks.get("call"), dict) and isinstance(greeks.get("put"), dict):
        c_g = greeks["call"]
        p_g = greeks["put"]
        eng_badge = "RUST" if greeks.get("engine") == "rust" else "PY"
        burn = float(greeks.get("straddle_theta_daily", 0.0))
        burn_str = f"-${abs(burn):.2f}/day" if burn < 0 else f"${burn:.2f}/day"
        s_vega = float(greeks.get("straddle_vega_per_1pct", 0.0))
        greeks_block_html = f"""
        <div class="greeks-box">
          <div class="gb-head">
            <span>ATM OPTIONS GREEKS · {exp_meta}</span>
            <span class="eng-pill">{eng_badge}</span>
          </div>
          <div class="gb-grid mono">
            <div><span class="gb-lbl">Call / Put Δ</span><span class="gb-num">{float(c_g['delta']):+.2f} / {float(p_g['delta']):+.2f}</span></div>
            <div><span class="gb-lbl">Gamma / Vega</span><span class="gb-num">{float(c_g['gamma']):.4f} · ${float(c_g['vega_per_1pct']):.2f}</span></div>
          </div>
          <div class="gb-burn">
            <div>
              <div class="burn-title">STRADDLE DAILY THETA BURN</div>
              <div class="burn-sub mono">Straddle Vega: ${s_vega:.2f} / 1% IV</div>
            </div>
            <div class="burn-val mono neg">{burn_str}</div>
          </div>
        </div>
        """
    else:
        opt_note = html.escape(str(opt.get("note") or ("Options chain unavailable" if not opt else "ATM Greeks unavailable for this expiry")))
        greeks_block_html = f"""
        <div class="greeks-box greeks-empty">
          <div class="gb-head">
            <span>ATM OPTIONS GREEKS</span>
            <span class="eng-pill eng-muted">N/A</span>
          </div>
          <div class="gb-note">{opt_note}</div>
        </div>
        """

    chart_meta = (
        f"Dashed ±{float(display_implied):.1f}% Implied · Exceeded {exceed_count}/{len(events)} ({exceed_pct}%)"
        if display_implied is not None and events
        else f"Last {len(events)} Quarters · Close-to-Close"
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link
    href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=IBM+Plex+Sans:wght@400;500;600;700&display=swap"
    rel="stylesheet"
  />
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{
      width: 1200px;
      height: 675px;
      overflow: hidden;
      background: #0D0F12;
      color: #E6E8EC;
      font-family: "IBM Plex Sans", -apple-system, BlinkMacSystemFont, "Helvetica Neue", Arial, sans-serif;
      -webkit-font-smoothing: antialiased;
    }}
    .canvas {{
      width: 1200px;
      height: 675px;
      padding: 20px 24px 16px 24px;
      background: #0D0F12;
      display: flex;
      flex-direction: column;
      gap: 12px;
      border-top: 3px solid #E5A93B;
    }}
    .mono {{
      font-family: "IBM Plex Mono", "SFMono-Regular", Consolas, monospace;
      font-variant-numeric: tabular-nums;
      letter-spacing: -0.02em;
    }}
    .pos {{ color: #22C55E; }}
    .neg {{ color: #EF4444; }}
    .amber {{ color: #E5A93B; }}

    /* Editorial Top Header */
    .header {{
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      padding-bottom: 12px;
      border-bottom: 1px solid #252A34;
      gap: 16px;
    }}
    .header-left {{
      min-width: 0;
      flex: 1;
    }}
    .eyebrow {{
      display: flex;
      align-items: center;
      gap: 10px;
      margin-bottom: 6px;
    }}
    .ticker-tag {{
      background: #1A1E25;
      border: 1px solid #2F3643;
      color: #E6E8EC;
      font-size: 16px;
      font-weight: 600;
      letter-spacing: 0.04em;
      padding: 3px 10px;
      border-radius: 3px;
    }}
    .next-badge {{
      border: 1px solid rgba(229, 169, 59, 0.55);
      background: rgba(229, 169, 59, 0.10);
      color: #E5A93B;
      font-size: 11.5px;
      font-weight: 700;
      letter-spacing: 0.05em;
      padding: 3px 9px;
      border-radius: 3px;
      text-transform: uppercase;
    }}
    .meta-inline {{
      font-size: 12px;
      color: #848D9C;
      letter-spacing: 0.02em;
    }}
    .hook {{
      font-size: 22px;
      font-weight: 600;
      letter-spacing: -0.02em;
      color: #E6E8EC;
      line-height: 1.22;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }}
    .header-right {{
      text-align: right;
      flex-shrink: 0;
    }}
    .spot-val {{
      font-size: 28px;
      font-weight: 600;
      color: #E6E8EC;
      line-height: 1.05;
    }}
    .spot-sub {{
      font-size: 11.5px;
      color: #848D9C;
      margin-top: 3px;
    }}

    /* Main Split Grid */
    .body-grid {{
      display: grid;
      grid-template-columns: 718px 1fr;
      gap: 14px;
      flex: 1;
      min-height: 0;
    }}
    .panel {{
      background: #13161B;
      border: 1px solid #252A34;
      border-radius: 4px;
      display: flex;
      flex-direction: column;
      min-height: 0;
    }}
    .panel-head {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 9px 14px;
      background: #1A1E25;
      border-bottom: 1px solid #252A34;
    }}
    .panel-title {{
      font-size: 12px;
      font-weight: 700;
      letter-spacing: 0.06em;
      text-transform: uppercase;
      color: #E6E8EC;
    }}
    .panel-meta {{
      font-size: 11.5px;
      color: #848D9C;
    }}
    .chart-wrap {{
      flex: 1;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 6px 8px 2px 8px;
      min-height: 0;
    }}

    /* Recent 4-quarter strip */
    .recent-strip {{
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      border-top: 1px solid #252A34;
      background: #101318;
    }}
    .recent-cell {{
      padding: 8px 12px;
      border-right: 1px solid #252A34;
    }}
    .recent-cell:last-child {{ border-right: none; }}
    .rc-top {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 10.5px;
      color: #848D9C;
      margin-bottom: 3px;
    }}
    .rc-beh {{
      color: #9AA3B2;
      font-weight: 600;
    }}
    .rc-val {{
      font-size: 16px;
      font-weight: 600;
      line-height: 1.15;
    }}
    .rc-sub {{
      font-size: 10.5px;
      color: #6E7787;
      margin-top: 2px;
    }}
    .recent-empty {{
      padding: 14px;
      text-align: center;
      font-size: 12px;
      color: #848D9C;
      border-top: 1px solid #252A34;
    }}

    /* Right Column: Options Hero + 2x2 Matrix + Greeks */
    .right-col {{
      display: flex;
      flex-direction: column;
      gap: 12px;
      min-height: 0;
    }}
    .implied-hero {{
      background: #13161B;
      border: 1px solid #252A34;
      border-left: 3px solid #E5A93B;
      border-radius: 4px;
      padding: 13px 15px;
    }}
    .ih-top {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 4px;
    }}
    .ih-label {{
      font-size: 11px;
      font-weight: 700;
      letter-spacing: 0.08em;
      color: #848D9C;
    }}
    .ih-value {{
      font-size: 38px;
      font-weight: 600;
      line-height: 1.05;
      color: #E5A93B;
      margin: 2px 0 6px 0;
    }}
    .ih-sub {{
      font-size: 12px;
      color: #9AA3B2;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }}
    .tag {{
      font-size: 10.5px;
      font-weight: 600;
      letter-spacing: 0.06em;
      padding: 2px 8px;
      border-radius: 3px;
      text-transform: uppercase;
    }}
    .tag-fair {{ background: rgba(229, 169, 59, 0.14); color: #E5A93B; border: 1px solid rgba(229, 169, 59, 0.4); }}
    .tag-rich {{ background: rgba(239, 68, 68, 0.14); color: #EF4444; border: 1px solid rgba(239, 68, 68, 0.4); }}
    .tag-cheap {{ background: rgba(34, 197, 94, 0.14); color: #22C55E; border: 1px solid rgba(34, 197, 94, 0.4); }}
    .tag-na {{ background: #1A1E25; color: #848D9C; border: 1px solid #252A34; }}

    /* Finviz-style 2x2 Metrics Matrix */
    .matrix {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      flex: 1;
      background: #13161B;
      border: 1px solid #252A34;
      border-radius: 4px;
      overflow: hidden;
    }}
    .m-cell {{
      padding: 13px 14px;
      border-right: 1px solid #252A34;
      border-bottom: 1px solid #252A34;
      display: flex;
      flex-direction: column;
      justify-content: center;
    }}
    .m-cell:nth-child(2n) {{ border-right: none; }}
    .m-cell:nth-child(n+3) {{ border-bottom: none; }}
    .m-lbl {{
      font-size: 10px;
      font-weight: 700;
      letter-spacing: 0.06em;
      color: #848D9C;
      text-transform: uppercase;
      margin-bottom: 4px;
    }}
    .m-val {{
      font-size: 20px;
      font-weight: 600;
      color: #E6E8EC;
      line-height: 1.1;
    }}
    .m-sub {{
      font-size: 11px;
      color: #848D9C;
      margin-top: 3px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }}

    /* Rust ATM Greeks Box */
    .greeks-box {{
      background: #13161B;
      border: 1px solid #252A34;
      border-radius: 4px;
      overflow: hidden;
      margin-top: auto;
    }}
    .gb-head {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 7px 13px;
      background: #1A1E25;
      border-bottom: 1px solid #252A34;
      font-size: 10.5px;
      font-weight: 700;
      letter-spacing: 0.06em;
      color: #9AA3B2;
    }}
    .eng-pill {{
      font-size: 10px;
      font-weight: 600;
      letter-spacing: 0.06em;
      padding: 1px 6px;
      border-radius: 2px;
      border: 1px solid rgba(229, 169, 59, 0.5);
      color: #E5A93B;
      background: rgba(229, 169, 59, 0.10);
    }}
    .eng-muted {{
      border-color: #2F3643;
      color: #848D9C;
      background: #13161B;
    }}
    .gb-grid {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      padding: 9px 13px;
      gap: 10px;
      border-bottom: 1px solid #252A34;
      font-size: 12px;
    }}
    .gb-lbl {{
      display: block;
      font-family: "IBM Plex Sans", "Helvetica Neue", Arial, sans-serif;
      font-size: 10px;
      color: #848D9C;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      margin-bottom: 2px;
    }}
    .gb-num {{
      color: #E6E8EC;
      font-weight: 700;
    }}
    .gb-burn {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 9px 13px;
      background: rgba(239, 68, 68, 0.05);
      border-left: 3px solid #EF4444;
    }}
    .burn-title {{
      font-size: 10px;
      font-weight: 600;
      letter-spacing: 0.06em;
      color: #E5A93B;
    }}
    .burn-sub {{
      font-size: 11px;
      color: #848D9C;
      margin-top: 2px;
    }}
    .burn-val {{
      font-size: 19px;
      font-weight: 600;
    }}
    .gb-note {{
      padding: 14px 13px;
      font-size: 12px;
      color: #848D9C;
      line-height: 1.4;
    }}

    /* Footer */
    .footer {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding-top: 8px;
      border-top: 1px solid #1E232C;
      font-size: 11px;
      color: #6E7787;
    }}
    .brand {{
      display: flex;
      align-items: center;
      gap: 7px;
      font-weight: 600;
      color: #9AA3B2;
      letter-spacing: 0.08em;
    }}
    .brand-wordmark {{
      font-family: Georgia, "Times New Roman", serif;
      font-size: 16px;
      font-weight: 700;
      letter-spacing: -0.03em;
      color: #F8FAFC;
      text-transform: none;
    }}
  </style>
</head>
<body>
  <div class="canvas">
    <div class="header">
      <div class="header-left">
        <div class="eyebrow">
          <span class="ticker-tag mono">{ticker}</span>
          <span class="next-badge">NEXT EARNINGS: {html.escape(str(next_earn))}</span>
          <span class="meta-inline">Last {len(events)} Quarters Event Study · {exp_meta}</span>
        </div>
        <div class="hook">{html.escape(hook_text)}</div>
      </div>
      <div class="header-right">
        <div class="spot-val mono">{spot_str}</div>
        <div class="spot-sub">Close as of {as_of}</div>
      </div>
    </div>

    <div class="body-grid">
      <div class="panel">
        <div class="panel-head">
          <span class="panel-title">Historical Day-1 Earnings Move (%) vs Implied Band</span>
          <span class="panel-meta mono">{html.escape(chart_meta)}</span>
        </div>
        <div class="chart-wrap">
          {chart_svg}
        </div>
        {recent_strip_html}
      </div>

      <div class="right-col">
        <div class="implied-hero">
          <div class="ih-top">
            <span class="ih-label">{implied_label}</span>
            <span class="tag {val_class}">{html.escape(val_tag)}</span>
          </div>
          <div class="ih-value mono">{implied_display_str}</div>
          <div class="ih-sub mono">{html.escape(iv_sub)}</div>
        </div>

        <div class="matrix">
          <div class="m-cell">
            <div class="m-lbl">Avg / Med Realized</div>
            <div class="m-val mono">{realized_avg_str}</div>
            <div class="m-sub mono">Med {realized_med_str} · {exceed_count}/{len(events)} beat IV</div>
          </div>
          <div class="m-cell">
            <div class="m-lbl">EPS Beat vs Green</div>
            <div class="m-val mono">{beat_rate_str}</div>
            <div class="m-sub mono">{up_days}/{len(events)} green closes ({up_pct}%)</div>
          </div>
          <div class="m-cell">
            <div class="m-lbl">Intraday Profile</div>
            <div class="m-val mono">{ft_display_str} <span style="font-size:12px;color:#848D9C;font-weight:600;">{style_label}</span></div>
            <div class="m-sub mono">Fade {fade_str} · Bnc {bounce_str}</div>
          </div>
          <div class="m-cell">
            <div class="m-lbl">Post-Earnings Drift</div>
            <div class="m-val mono {d5_cls}">{d5_str}</div>
            <div class="m-sub mono">5D Avg · 20D: {d20_str}</div>
          </div>
        </div>

        {greeks_block_html}
      </div>
    </div>

    <div class="footer">
      <div>Source: Market OHLCV &amp; Options Chain · Black-Scholes IV &amp; Greeks · Not financial advice</div>
      <div class="brand"><span class="brand-wordmark">colure.</span></div>
    </div>
  </div>
</body>
</html>
"""


def _resolve_card_backend() -> str:
    """Return configured PNG card rendering backend: 'pillow', 'chromium', or 'auto'."""
    raw = os.getenv("CATALYST_CARD_BACKEND", "").strip().lower()
    if raw in ("pillow", "chromium", "auto"):
        return raw
    if raw:
        logger.warning("Unknown CATALYST_CARD_BACKEND=%r; defaulting to 'auto'", raw)
        return "auto"
    if os.getenv("CATALYST_CARD_FALLBACK_PILLOW", "").strip() == "1":
        return "auto"
    if os.getenv("PYTEST_CURRENT_TEST") is not None:
        return "chromium"
    return "pillow"


def _render_card_png_chromium(report: Mapping[str, Any] | Any, timeout_seconds: float = 30.0) -> bytes:
    """Render an earnings report to 2x retina PNG bytes via headless Edge/Chrome."""
    browser = _find_browser()
    html_content = render_card_html(report)

    with tempfile.TemporaryDirectory(prefix="catalyst_card_") as tmp_dir:
        tmp = Path(tmp_dir)
        html_file = tmp / "card.html"
        out_png = tmp / "card.png"
        profile_dir = tmp / "browser_profile"
        profile_dir.mkdir(parents=True, exist_ok=True)
        html_file.write_text(html_content, encoding="utf-8")

        cmd = [
            str(browser),
            "--headless=new",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--hide-scrollbars",
            "--virtual-time-budget=2500",
            "--force-device-scale-factor=2",
            "--window-size=1200,675",
            f"--user-data-dir={profile_dir}",
            f"--screenshot={out_png.resolve()}",
            html_file.resolve().as_uri(),
        ]

        try:
            completed = subprocess.run(
                cmd,
                capture_output=True,
                timeout=timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise CardRenderError(
                f"Headless browser timed out after {timeout_seconds:.0f}s while rendering card."
            ) from exc
        except OSError as exc:
            raise CardRenderError(f"Failed to launch headless browser: {exc}") from exc

        if completed.returncode != 0:
            stderr_preview = completed.stderr.decode("utf-8", errors="replace").strip()[:300]
            raise CardRenderError(
                f"Headless browser exited with code {completed.returncode}: {stderr_preview}"
            )

        if not out_png.exists() or out_png.stat().st_size == 0:
            raise CardRenderError("Headless browser completed but produced no PNG output.")

        return out_png.read_bytes()


def render_card_png_bytes(
    report: Mapping[str, Any] | Any,
    timeout_seconds: float = 30.0,
    *,
    theme: str = "light",
) -> bytes:
    """Render an earnings report to 2x retina PNG bytes (2400x1350).

    Backend selection via CATALYST_CARD_BACKEND:
    - 'pillow': direct pure-Python Pillow renderer (<12MB RAM, ~80ms)
    - 'auto': try headless Chromium first; fall back to Pillow on error unless
      CATALYST_CARD_FALLBACK_PILLOW=0
    - 'chromium' (or unset): headless Chromium/Edge when pytest runs, else Pillow
    """
    backend = _resolve_card_backend()
    if backend == "pillow":
        from app.services.pillow_card_renderer import render_earnings_card_png_pillow

        return render_earnings_card_png_pillow(report, theme=theme)

    try:
        return _render_card_png_chromium(report, timeout_seconds=timeout_seconds)
    except (BrowserNotFoundError, CardRenderError) as exc:
        if backend == "auto" and os.getenv("CATALYST_CARD_FALLBACK_PILLOW", "1").strip() != "0":
            logger.warning("Chromium earnings card render failed (%s); falling back to Pillow.", exc)
            from app.services.pillow_card_renderer import render_earnings_card_png_pillow

            return render_earnings_card_png_pillow(report, theme=theme)
        raise
