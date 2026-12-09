"""
Reusable Earnings Memory Card renderer.

Produces self-contained HTML (1200x675 widescreen card with inline SVG bar chart)
and renders high-resolution 2x retina PNG bytes (2400x1350) via headless Microsoft Edge
or Chrome/Chromium, with clean error handling when no browser is available.
"""

from __future__ import annotations

import html
import os
import shutil
import subprocess
import tempfile
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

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
    sign = "+" if val > 0 else ""
    return f"{sign}{val:.{decimals}f}{suffix}"


def _fmt_abs_pm(val: float | None, decimals: int = 2) -> str:
    if val is None:
        return "N/A"
    return f"±{abs(float(val)):.{decimals}f}%"


def _fmt_pct_int(val: float | None) -> str:
    if val is None:
        return "N/A"
    return f"{float(val):.0f}%"


def _build_bar_chart_svg(
    events_chrono: list[dict[str, Any]],
    implied_move: float | None,
) -> str:
    width, height = 700, 310
    pad_l, pad_r, pad_t, pad_b = 46, 86, 26, 40
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    parts: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" xmlns="http://www.w3.org/2000/svg">'
    ]

    if not events_chrono:
        parts.append(
            f'<text x="{width / 2:.1f}" y="{height / 2:.1f}" text-anchor="middle" '
            'fill="#64748b" font-size="14" font-family="Segoe UI, sans-serif">'
            "No historical earnings events available"
            "</text>"
        )
        parts.append("</svg>")
        return "\n".join(parts)

    values = [float(e["day1_move_pct"]) for e in events_chrono]
    max_abs = max(
        [abs(v) for v in values] + ([abs(implied_move)] if implied_move else [0.0]) + [8.0]
    )
    step = 10.0 if max_abs > 15.0 else 5.0
    y_lim = max(step * 2, ((int(max_abs) // int(step)) + 1) * step)

    def y_of(v: float) -> float:
        return pad_t + (y_lim - v) / (2.0 * y_lim) * plot_h

    zero_y = y_of(0.0)

    # Symmetric grid lines centered on 0%
    tick = -y_lim
    while tick <= y_lim + 0.01:
        yy = y_of(tick)
        is_zero = abs(tick) < 0.01
        stroke = "#475569" if is_zero else "#1e293b"
        sw = "1.5" if is_zero else "1"
        parts.append(
            f'<line x1="{pad_l}" y1="{yy:.1f}" x2="{width - pad_r}" y2="{yy:.1f}" '
            f'stroke="{stroke}" stroke-width="{sw}" />'
        )
        label = f"{int(tick):+d}%" if not is_zero else "0%"
        parts.append(
            f'<text x="{pad_l - 8}" y="{yy + 4:.1f}" text-anchor="end" '
            f'fill="#64748b" font-size="11" font-family="Segoe UI, sans-serif">{label}</text>'
        )
        tick += step

    # Implied move shaded band + dashed reference lines (labels outside plot area)
    if implied_move is not None and implied_move > 0:
        y_top = y_of(implied_move)
        y_bot = y_of(-implied_move)
        parts.append(
            f'<rect x="{pad_l}" y="{y_top:.1f}" width="{plot_w}" height="{y_bot - y_top:.1f}" '
            'fill="#f59e0b" fill-opacity="0.07" />'
        )
        parts.append(
            f'<line x1="{pad_l}" y1="{y_top:.1f}" x2="{width - pad_r}" y2="{y_top:.1f}" '
            'stroke="#f59e0b" stroke-width="1.5" stroke-dasharray="5,4" />'
        )
        parts.append(
            f'<line x1="{pad_l}" y1="{y_bot:.1f}" x2="{width - pad_r}" y2="{y_bot:.1f}" '
            'stroke="#f59e0b" stroke-width="1.5" stroke-dasharray="5,4" />'
        )
        lbl_x = width - pad_r + 6
        parts.append(
            f'<text x="{lbl_x}" y="{y_top + 4:.1f}" text-anchor="start" fill="#fbbf24" '
            f'font-size="10.5" font-weight="700" font-family="Segoe UI, sans-serif">+{implied_move:.1f}% IV</text>'
        )
        parts.append(
            f'<text x="{lbl_x}" y="{y_bot + 4:.1f}" text-anchor="start" fill="#fbbf24" '
            f'font-size="10.5" font-weight="700" font-family="Segoe UI, sans-serif">-{implied_move:.1f}% IV</text>'
        )

    # Bars
    n = max(1, len(events_chrono))
    slot_w = plot_w / n
    bar_w = min(34.0, slot_w * 0.62)

    for i, ev in enumerate(events_chrono):
        v = float(ev["day1_move_pct"])
        cx = pad_l + (i + 0.5) * slot_w
        bx = cx - bar_w / 2.0
        yv = y_of(v)
        by = min(yv, zero_y)
        bh = max(2.0, abs(yv - zero_y))

        is_pos = v >= 0
        exceeds = implied_move is not None and abs(v) > implied_move
        fill = "#10b981" if is_pos else "#ef4444"
        opacity = "0.95" if exceeds else "0.75"

        parts.append(
            f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" '
            f'rx="3" fill="{fill}" fill-opacity="{opacity}" />'
        )

        # Value label
        ly = (by - 6.0) if is_pos else (by + bh + 13.0)
        v_color = "#34d399" if is_pos else "#f87171"
        parts.append(
            f'<text x="{cx:.1f}" y="{ly:.1f}" text-anchor="middle" fill="{v_color}" '
            f'font-size="10.5" font-weight="700" font-family="Segoe UI, sans-serif">{v:+.1f}%</text>'
        )

        # Quarter label
        q_lbl = _short_quarter(str(ev.get("earnings_date", "")))
        parts.append(
            f'<text x="{cx:.1f}" y="{height - 12}" text-anchor="middle" fill="#94a3b8" '
            f'font-size="10.5" font-family="Segoe UI, sans-serif">{html.escape(q_lbl)}</text>'
        )

    parts.append("</svg>")
    return "\n".join(parts)


def render_card_html(report: dict[str, Any]) -> str:
    """Render a self-contained 1200x675 HTML Earnings Memory Card for a report dict."""
    data = _normalize_report(report)

    ticker = html.escape(str(data.get("ticker", "N/A")))
    spot = float(data.get("spot_price", 0.0))
    as_of = html.escape(str(data.get("as_of", "N/A")))
    s = data.get("summary") or {}
    opt = data.get("options_implied") or {}
    events = list(data.get("events") or [])
    events_chrono = list(reversed(events))

    pure_iv_move = opt.get("pure_earnings_implied_move_pct")
    total_iv_move = opt.get("total_expiry_implied_move_pct")
    display_implied_raw = pure_iv_move if pure_iv_move is not None else total_iv_move
    display_implied = float(display_implied_raw) if display_implied_raw is not None else None
    implied_label = "Pure Implied Move" if pure_iv_move is not None else "Expiry Implied Move"

    dte = opt.get("dte_days")
    exp_date = str(opt.get("selected_expiry") or "N/A")
    next_earn = str(opt.get("next_earnings_date") or "TBD")
    atm_strike = opt.get("atm_strike")
    straddle = opt.get("straddle_price")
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
        sum(1 for e in events if abs(float(e.get("day1_move_pct", 0.0))) > display_implied)
        if display_implied is not None
        else 0
    )
    exceed_pct = round(exceed_count / len(events) * 100) if events else 0

    # Follow-through (Gap & Go) rate across all non-flat gaps
    gap_events = [e for e in events if e.get("gap_behavior") != "Flat Open"]
    follow_through = sum(
        1 for e in gap_events if str(e.get("gap_behavior", "")).endswith("& Go")
    )
    ft_pct = round(follow_through / len(gap_events) * 100) if gap_events else 0
    if not gap_events:
        style_label = "N/A"
    elif ft_pct >= 55:
        style_label = "Momentum"
    elif ft_pct <= 45:
        style_label = "Mean-Reverting"
    else:
        style_label = "Balanced"

    chart_svg = _build_bar_chart_svg(events_chrono, display_implied)

    # Recent 6 quarters rows
    rows_html: list[str] = []
    for ev in events[:6]:
        d1 = float(ev.get("day1_move_pct", 0.0))
        gap = float(ev.get("gap_pct", 0.0))
        d5 = ev.get("drift_5d_pct")
        d1_cls = "pos" if d1 >= 0 else "neg"
        gap_cls = "pos" if gap >= 0 else "neg"
        d5_cls = "pos" if (d5 is not None and float(d5) >= 0) else ("neg" if d5 is not None else "")
        beh = str(ev.get("gap_behavior", "Flat Open"))
        beh_short = {
            "Gap-Up & Go": "Gap-Up Go",
            "Gap-Up & Fade": "Gap-Up Fade",
            "Gap-Down & Go": "Gap-Dn Go",
            "Gap-Down & Bounce": "Gap-Dn Bnc",
        }.get(beh, "Flat")
        beh_cls = "beh-go" if beh.endswith("& Go") else "beh-fade"
        rows_html.append(
            f"""
            <tr>
              <td class="mono">{html.escape(str(ev.get('earnings_date', 'N/A')))}</td>
              <td class="mono {gap_cls}">{gap:+.1f}%</td>
              <td class="mono {d1_cls}" style="font-weight:700;">{d1:+.1f}%</td>
              <td class="mono {d5_cls}">{_fmt_signed(float(d5) if d5 is not None else None)}</td>
              <td><span class="beh {beh_cls}">{html.escape(beh_short)}</span></td>
            </tr>
            """
        )

    if not rows_html:
        rows_html.append(
            '<tr><td colspan="5" style="text-align:center;color:#64748b;padding:18px 0;">No recent quarters available</td></tr>'
        )

    if atm_strike is not None and straddle is not None and post_iv is not None:
        iv_sub = f"ATM ${float(atm_strike):.1f} Straddle ${float(straddle):.2f} · IV {float(post_iv) * 100:.1f}%"
    elif exp_date != "N/A":
        iv_sub = f"Exp {exp_date}"
    else:
        iv_sub = "Options chain unavailable"

    exp_meta = f" · Exp {html.escape(exp_date)}" if exp_date != "N/A" else ""
    dte_meta = f" ({dte} DTE)" if dte is not None else ""

    avg_realized_str = _fmt_abs_pm(s.get("avg_realized_move_pct"), decimals=2)
    med_realized_str = _fmt_abs_pm(s.get("median_realized_move_pct"), decimals=2)
    eps_beat_str = _fmt_pct_int(s.get("eps_beat_rate_pct"))
    gap_fade_str = _fmt_pct_int(s.get("gap_up_fade_rate_pct"))
    gap_bounce_str = _fmt_pct_int(s.get("gap_down_bounce_rate_pct"))
    implied_kpi_str = _fmt_abs_pm(display_implied, decimals=2)

    if display_implied is not None:
        exceed_sub = f"Median {med_realized_str} · Exceeded implied {exceed_count}/{len(events)} ({exceed_pct}%)"
        chart_meta = f"Close-to-Close Reaction · Dashed = ±{display_implied:.1f}% Implied"
        exceed_takeaway = f"{exceed_count} of {len(events)} quarters moved beyond ±{display_implied:.1f}%"
        signal_takeaway = f"Priced <b>{html.escape(val_tag)}</b> (Implied ±{display_implied:.2f}% vs Med {med_realized_str})"
    else:
        exceed_sub = f"Median {med_realized_str} · {len(events)} quarters analyzed"
        chart_meta = "Close-to-Close Reaction · Options IV unavailable"
        exceed_takeaway = f"Implied move unavailable · Median realized move {med_realized_str}"
        signal_takeaway = f"Options signal <b>N/A</b> (Historical Med {med_realized_str})"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{
      width: 1200px;
      height: 675px;
      overflow: hidden;
      background: #070b14;
      color: #e2e8f0;
      font-family: "Segoe UI", -apple-system, BlinkMacSystemFont, Roboto, sans-serif;
    }}
    .canvas {{
      width: 1200px;
      height: 675px;
      padding: 24px 28px 20px 28px;
      background:
        radial-gradient(circle at 88% 10%, rgba(37, 99, 235, 0.16), transparent 36%),
        radial-gradient(circle at 12% 92%, rgba(16, 185, 129, 0.09), transparent 38%),
        linear-gradient(180deg, #0b1120 0%, #070b14 100%);
      display: flex;
      flex-direction: column;
      justify-content: space-between;
    }}
    .mono {{ font-family: "Cascadia Code", Consolas, monospace; font-variant-numeric: tabular-nums; }}
    .pos {{ color: #34d399; }}
    .neg {{ color: #f87171; }}

    .topbar {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding-bottom: 14px;
      border-bottom: 1px solid #1e293b;
    }}
    .title-group {{
      display: flex;
      align-items: center;
      gap: 14px;
    }}
    .ticker-pill {{
      font-size: 32px;
      font-weight: 800;
      letter-spacing: -0.02em;
      color: #f8fafc;
      line-height: 1;
    }}
    .subtitle {{
      font-size: 13px;
      font-weight: 600;
      color: #94a3b8;
      letter-spacing: 0.08em;
      text-transform: uppercase;
    }}
    .event-badge {{
      background: rgba(245, 158, 11, 0.14);
      border: 1px solid rgba(245, 158, 11, 0.45);
      color: #fbbf24;
      padding: 5px 11px;
      border-radius: 999px;
      font-size: 12px;
      font-weight: 700;
      letter-spacing: 0.03em;
    }}
    .spot-group {{ text-align: right; }}
    .spot-val {{ font-size: 24px; font-weight: 700; color: #f8fafc; }}
    .spot-meta {{ font-size: 11.5px; color: #64748b; margin-top: 2px; }}

    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 12px;
      margin-top: 14px;
    }}
    .kpi {{
      background: rgba(15, 23, 42, 0.85);
      border: 1px solid #1e293b;
      border-radius: 10px;
      padding: 12px 14px;
    }}
    .kpi-highlight {{
      border-color: rgba(245, 158, 11, 0.4);
      background: linear-gradient(180deg, rgba(245, 158, 11, 0.08), rgba(15, 23, 42, 0.9));
    }}
    .kpi-label {{
      font-size: 11px;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: #94a3b8;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }}
    .kpi-value {{
      font-size: 26px;
      font-weight: 800;
      color: #f8fafc;
      margin: 4px 0 3px 0;
      line-height: 1.1;
    }}
    .kpi-sub {{
      font-size: 11.5px;
      color: #94a3b8;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }}
    .tag {{
      font-size: 10px;
      font-weight: 700;
      padding: 2px 7px;
      border-radius: 999px;
      text-transform: uppercase;
    }}
    .tag-fair {{ background: rgba(56, 189, 248, 0.16); color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.35); }}
    .tag-rich {{ background: rgba(239, 68, 68, 0.16); color: #f87171; border: 1px solid rgba(239, 68, 68, 0.35); }}
    .tag-cheap {{ background: rgba(16, 185, 129, 0.16); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.35); }}
    .tag-na {{ background: rgba(100, 116, 139, 0.2); color: #94a3b8; }}

    .main-grid {{
      display: grid;
      grid-template-columns: 730px 1fr;
      gap: 14px;
      margin-top: 14px;
      flex: 1;
      min-height: 0;
    }}
    .panel {{
      background: rgba(15, 23, 42, 0.78);
      border: 1px solid #1e293b;
      border-radius: 10px;
      padding: 13px 15px;
      display: flex;
      flex-direction: column;
    }}
    .panel-header {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 8px;
    }}
    .panel-title {{ font-size: 13px; font-weight: 700; color: #f1f5f9; letter-spacing: 0.02em; }}
    .panel-meta {{ font-size: 11px; color: #94a3b8; }}

    table {{ width: 100%; border-collapse: collapse; font-size: 11.5px; }}
    th {{
      text-align: left;
      color: #64748b;
      font-weight: 600;
      font-size: 10.5px;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      padding: 4px 4px 7px 4px;
      border-bottom: 1px solid #1e293b;
    }}
    td {{ padding: 6.5px 4px; border-bottom: 1px solid rgba(30, 41, 59, 0.7); }}
    .beh {{
      display: inline-block;
      font-size: 10px;
      font-weight: 700;
      padding: 2px 6px;
      border-radius: 4px;
    }}
    .beh-go {{ background: rgba(59, 130, 246, 0.18); color: #60a5fa; }}
    .beh-fade {{ background: rgba(168, 85, 247, 0.18); color: #c084fc; }}

    .takeaways {{
      margin-top: auto;
      padding-top: 10px;
      border-top: 1px solid #1e293b;
      display: flex;
      flex-direction: column;
      gap: 5px;
      font-size: 11.5px;
      color: #cbd5e1;
    }}
    .takeaways b {{ color: #f8fafc; }}

    .footer {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding-top: 10px;
      font-size: 11px;
      color: #64748b;
    }}
    .brand {{ font-weight: 700; color: #94a3b8; letter-spacing: 0.04em; }}
  </style>
</head>
<body>
  <div class="canvas">
    <div class="topbar">
      <div class="title-group">
        <div class="ticker-pill">{ticker}</div>
        <div>
          <div class="subtitle">Earnings Memory &amp; Options Pricing</div>
          <div style="font-size:12px; color:#64748b; margin-top:2px;">Last {len(events)} Quarters Event Study{exp_meta}{dte_meta}</div>
        </div>
        <div class="event-badge">NEXT EARNINGS: {html.escape(next_earn)}</div>
      </div>
      <div class="spot-group">
        <div class="spot-val mono">${spot:.2f}</div>
        <div class="spot-meta">Close as of {as_of}</div>
      </div>
    </div>

    <div class="kpi-grid">
      <div class="kpi kpi-highlight">
        <div class="kpi-label">
          <span>{html.escape(implied_label)}</span>
          <span class="tag {val_class}">{html.escape(val_tag)}</span>
        </div>
        <div class="kpi-value mono" style="color:#fbbf24;">{implied_kpi_str}</div>
        <div class="kpi-sub">{html.escape(iv_sub)}</div>
      </div>

      <div class="kpi">
        <div class="kpi-label"><span>Avg Realized Move</span></div>
        <div class="kpi-value mono">{avg_realized_str}</div>
        <div class="kpi-sub">{html.escape(exceed_sub)}</div>
      </div>

      <div class="kpi">
        <div class="kpi-label"><span>EPS Beat vs Reaction</span></div>
        <div class="kpi-value mono">{eps_beat_str} <span style="font-size:15px; color:#94a3b8; font-weight:600;">Beat</span></div>
        <div class="kpi-sub">{up_days}/{len(events)} positive Day-1 closes ({up_pct}% Up)</div>
      </div>

      <div class="kpi">
        <div class="kpi-label"><span>Intraday Profile</span><span class="tag tag-fair">{html.escape(style_label)}</span></div>
        <div class="kpi-value mono">{ft_pct}% <span style="font-size:15px; color:#94a3b8; font-weight:600;">Follow-Thru</span></div>
        <div class="kpi-sub">Gap-Up Fade {gap_fade_str} · Gap-Dn Bounce {gap_bounce_str}</div>
      </div>
    </div>

    <div class="main-grid">
      <div class="panel">
        <div class="panel-header">
          <div class="panel-title">Historical Day-1 Earnings Move (%) vs Current Implied Band</div>
          <div class="panel-meta">{html.escape(chart_meta)}</div>
        </div>
        <div style="flex:1; display:flex; align-items:center; justify-content:center;">
          {chart_svg}
        </div>
      </div>

      <div class="panel">
        <div class="panel-header">
          <div class="panel-title">Recent 6 Quarters Breakdown</div>
          <div class="panel-meta">BMO/AMC Aligned</div>
        </div>
        <table>
          <thead>
            <tr>
              <th>Date</th>
              <th>Gap</th>
              <th>Day-1</th>
              <th>5D Drift</th>
              <th>Type</th>
            </tr>
          </thead>
          <tbody>
            {''.join(rows_html)}
          </tbody>
        </table>
        <div class="takeaways">
          <div>• <b>Implied Exceedance:</b> {html.escape(exceed_takeaway)}</div>
          <div>• <b>Post-Earnings Drift:</b> Avg <b>{_fmt_signed(s.get('avg_drift_5d_pct'))}</b> (5D) · <b>{_fmt_signed(s.get('avg_drift_20d_pct'))}</b> (20D)</div>
          <div>• <b>Options Signal:</b> {signal_takeaway}</div>
        </div>
      </div>
    </div>

    <div class="footer">
      <div>Black-Scholes Newton-Raphson ATM IV · Historical OHLCV &amp; Options Chain · Not financial advice</div>
      <div class="brand">CATALYST TERMINAL</div>
    </div>
  </div>
</body>
</html>
"""


def render_card_png_bytes(report: dict[str, Any], timeout_seconds: int = 30) -> bytes:
    """Render an Earnings Memory Card to PNG bytes using headless Edge/Chrome."""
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
            "--disable-gpu",
            "--hide-scrollbars",
            "--force-device-scale-factor=2",
            "--window-size=1200,675",
            f"--user-data-dir={profile_dir}",
            f"--screenshot={out_png.resolve()}",
            html_file.resolve().as_uri(),
        ]

        try:
            proc = subprocess.run(
                cmd,
                check=False,
                timeout=timeout_seconds,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
        except subprocess.TimeoutExpired as exc:
            raise CardRenderError(
                f"Headless browser timed out after {timeout_seconds}s while rendering PNG card."
            ) from exc
        except OSError as exc:
            raise CardRenderError(f"Failed to launch headless browser: {exc}") from exc

        if proc.returncode != 0:
            err_msg = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
            raise CardRenderError(
                f"Headless browser exited with code {proc.returncode}"
                + (f": {err_msg[:240]}" if err_msg else "")
            )

        if not out_png.exists() or out_png.stat().st_size == 0:
            raise CardRenderError("Headless browser completed but produced no PNG output.")

        return out_png.read_bytes()
