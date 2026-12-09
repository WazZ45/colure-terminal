"""
Generate a high-resolution (2400x1350 retina) Earnings Memory Card PNG
from live/cached Catalyst Terminal backend data using headless Microsoft Edge.

Usage:
    $env:PYTHONPATH="backend"
    python scripts/generate_card.py AVGO
    python scripts/generate_card.py --from-json path/to/report.json
"""

from __future__ import annotations

import argparse
import html
import json
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT_DIR / "backend"))

EDGE_CANDIDATES = [
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
]


def _find_browser() -> Path:
    for p in EDGE_CANDIDATES:
        if p.exists():
            return p
    raise FileNotFoundError("Could not find Edge or Chrome executable for PNG rendering.")


def _short_quarter(date_str: str) -> str:
    dt = datetime.strptime(date_str, "%Y-%m-%d")
    return dt.strftime("%b '%y")


def _fmt_signed(val: float | None, suffix: str = "%") -> str:
    if val is None:
        return "N/A"
    sign = "+" if val > 0 else ""
    return f"{sign}{val:.1f}{suffix}"


def _build_bar_chart_svg(events_chrono: list[dict[str, Any]], implied_move: float | None) -> str:
    width, height = 700, 310
    pad_l, pad_r, pad_t, pad_b = 46, 86, 26, 40
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    values = [float(e["day1_move_pct"]) for e in events_chrono]
    max_abs = max([abs(v) for v in values] + ([implied_move] if implied_move else [0.0]) + [8.0])
    step = 10.0 if max_abs > 15.0 else 5.0
    y_lim = max(step * 2, ((int(max_abs) // int(step)) + 1) * step)

    def y_of(v: float) -> float:
        return pad_t + (y_lim - v) / (2.0 * y_lim) * plot_h

    zero_y = y_of(0.0)

    parts: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" xmlns="http://www.w3.org/2000/svg">'
    ]

    # Symmetric grid lines centered on 0%
    tick = -y_lim
    while tick <= y_lim + 0.01:
        yy = y_of(tick)
        is_zero = abs(tick) < 0.01
        stroke = "#475569" if is_zero else "#1e293b"
        sw = "1.5" if is_zero else "1"
        parts.append(f'<line x1="{pad_l}" y1="{yy:.1f}" x2="{width - pad_r}" y2="{yy:.1f}" stroke="{stroke}" stroke-width="{sw}" />')
        label = f"{int(tick):+d}%" if not is_zero else "0%"
        parts.append(
            f'<text x="{pad_l - 8}" y="{yy + 4:.1f}" text-anchor="end" fill="#64748b" font-size="11" font-family="Segoe UI, sans-serif">{label}</text>'
        )
        tick += step

    # Implied move shaded band + dashed reference lines (labels placed outside plot area)
    if implied_move is not None and implied_move > 0:
        y_top = y_of(implied_move)
        y_bot = y_of(-implied_move)
        parts.append(
            f'<rect x="{pad_l}" y="{y_top:.1f}" width="{plot_w}" height="{y_bot - y_top:.1f}" fill="#f59e0b" fill-opacity="0.07" />'
        )
        parts.append(
            f'<line x1="{pad_l}" y1="{y_top:.1f}" x2="{width - pad_r}" y2="{y_top:.1f}" stroke="#f59e0b" stroke-width="1.5" stroke-dasharray="5,4" />'
        )
        parts.append(
            f'<line x1="{pad_l}" y1="{y_bot:.1f}" x2="{width - pad_r}" y2="{y_bot:.1f}" stroke="#f59e0b" stroke-width="1.5" stroke-dasharray="5,4" />'
        )
        lbl_x = width - pad_r + 6
        parts.append(
            f'<text x="{lbl_x}" y="{y_top + 4:.1f}" text-anchor="start" fill="#fbbf24" font-size="10.5" font-weight="700" font-family="Segoe UI, sans-serif">+{implied_move:.1f}% IV</text>'
        )
        parts.append(
            f'<text x="{lbl_x}" y="{y_bot + 4:.1f}" text-anchor="start" fill="#fbbf24" font-size="10.5" font-weight="700" font-family="Segoe UI, sans-serif">-{implied_move:.1f}% IV</text>'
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
            f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" rx="3" fill="{fill}" fill-opacity="{opacity}" />'
        )

        # Value label
        ly = (by - 6.0) if is_pos else (by + bh + 13.0)
        v_color = "#34d399" if is_pos else "#f87171"
        parts.append(
            f'<text x="{cx:.1f}" y="{ly:.1f}" text-anchor="middle" fill="{v_color}" font-size="10.5" font-weight="700" font-family="Segoe UI, sans-serif">{v:+.1f}%</text>'
        )

        # Quarter label
        q_lbl = _short_quarter(ev["earnings_date"])
        parts.append(
            f'<text x="{cx:.1f}" y="{height - 12}" text-anchor="middle" fill="#94a3b8" font-size="10.5" font-family="Segoe UI, sans-serif">{html.escape(q_lbl)}</text>'
        )

    parts.append("</svg>")
    return "\n".join(parts)


def render_card_html(report: dict[str, Any]) -> str:
    ticker = html.escape(report["ticker"])
    spot = report["spot_price"]
    as_of = html.escape(report["as_of"])
    s = report["summary"]
    opt = report.get("options_implied") or {}
    events = report.get("events") or []
    events_chrono = list(reversed(events))

    pure_iv_move = opt.get("pure_earnings_implied_move_pct")
    total_iv_move = opt.get("total_expiry_implied_move_pct")
    display_implied = pure_iv_move if pure_iv_move is not None else total_iv_move
    implied_label = "Pure Implied Move" if pure_iv_move is not None else "Expiry Implied Move"

    dte = opt.get("dte_days")
    exp_date = opt.get("selected_expiry") or "N/A"
    next_earn = opt.get("next_earnings_date") or "TBD"
    atm_strike = opt.get("atm_strike")
    straddle = opt.get("straddle_price")
    post_iv = opt.get("post_earnings_atm_iv")
    val_tag = opt.get("valuation_vs_history", "N/A")

    val_class = {
        "Rich": "tag-rich",
        "Cheap": "tag-cheap",
        "Fair": "tag-fair",
    }.get(val_tag, "tag-na")

    up_days = sum(1 for e in events if float(e["day1_move_pct"]) > 0)
    exceed_count = (
        sum(1 for e in events if abs(float(e["day1_move_pct"])) > float(display_implied))
        if display_implied
        else 0
    )
    exceed_pct = round(exceed_count / len(events) * 100) if events else 0

    # Follow-through (Gap & Go) rate across all non-flat gaps
    gap_events = [e for e in events if e["gap_behavior"] != "Flat Open"]
    follow_through = sum(1 for e in gap_events if e["gap_behavior"].endswith("& Go"))
    ft_pct = round(follow_through / len(gap_events) * 100) if gap_events else 0
    style_label = "Momentum" if ft_pct >= 55 else ("Mean-Reverting" if ft_pct <= 45 else "Balanced")

    chart_svg = _build_bar_chart_svg(events_chrono, float(display_implied) if display_implied else None)

    # Recent 6 quarters rows
    rows_html = []
    for ev in events[:6]:
        d1 = float(ev["day1_move_pct"])
        gap = float(ev["gap_pct"])
        d5 = ev.get("drift_5d_pct")
        d1_cls = "pos" if d1 >= 0 else "neg"
        gap_cls = "pos" if gap >= 0 else "neg"
        d5_cls = "pos" if (d5 is not None and d5 >= 0) else "neg"
        beh = ev["gap_behavior"]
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
        beh_cls = "beh-go" if beh.endswith("& Go") else "beh-fade"
        rows_html.append(
            f"""
            <tr>
              <td class="mono">{html.escape(ev['earnings_date'])}</td>
              <td class="mono {gap_cls}">{gap:+.1f}%</td>
              <td class="mono {d1_cls}" style="font-weight:700;">{d1:+.1f}%</td>
              <td class="mono {d5_cls}">{_fmt_signed(d5)}</td>
              <td><span class="beh {beh_cls}">{beh_short}</span></td>
            </tr>
            """
        )

    iv_sub = (
        f"ATM ${atm_strike:.1f} Straddle ${straddle:.2f} · IV {post_iv * 100:.1f}%"
        if (atm_strike is not None and straddle is not None and post_iv is not None)
        else f"Exp {exp_date}"
    )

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

    /* Top bar */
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
    .spot-group {{
      text-align: right;
    }}
    .spot-val {{
      font-size: 24px;
      font-weight: 700;
      color: #f8fafc;
    }}
    .spot-meta {{
      font-size: 11.5px;
      color: #64748b;
      margin-top: 2px;
    }}

    /* KPI row */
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

    /* Main split */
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
    .panel-title {{
      font-size: 13px;
      font-weight: 700;
      color: #f1f5f9;
      letter-spacing: 0.02em;
    }}
    .panel-meta {{
      font-size: 11px;
      color: #94a3b8;
    }}

    /* Table */
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 11.5px;
    }}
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
    td {{
      padding: 6.5px 4px;
      border-bottom: 1px solid rgba(30, 41, 59, 0.7);
    }}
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

    /* Footer */
    .footer {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding-top: 10px;
      font-size: 11px;
      color: #64748b;
    }}
    .brand {{
      font-weight: 700;
      color: #94a3b8;
      letter-spacing: 0.04em;
    }}
  </style>
</head>
<body>
  <div class="canvas">
    <div class="topbar">
      <div class="title-group">
        <div class="ticker-pill">{ticker}</div>
        <div>
          <div class="subtitle">Earnings Memory &amp; Options Pricing</div>
          <div style="font-size:12px; color:#64748b; margin-top:2px;">Last {len(events)} Quarters Event Study · Exp {html.escape(exp_date)} ({dte} DTE)</div>
        </div>
        <div class="event-badge">NEXT EARNINGS: {html.escape(next_earn)} (AMC)</div>
      </div>
      <div class="spot-group">
        <div class="spot-val mono">${spot:.2f}</div>
        <div class="spot-meta">Close as of {as_of}</div>
      </div>
    </div>

    <div class="kpi-grid">
      <div class="kpi kpi-highlight">
        <div class="kpi-label">
          <span>{implied_label}</span>
          <span class="tag {val_class}">{val_tag}</span>
        </div>
        <div class="kpi-value mono" style="color:#fbbf24;">±{display_implied:.2f}%</div>
        <div class="kpi-sub">{html.escape(iv_sub)}</div>
      </div>

      <div class="kpi">
        <div class="kpi-label"><span>Avg Realized Move</span></div>
        <div class="kpi-value mono">±{s['avg_realized_move_pct']:.2f}%</div>
        <div class="kpi-sub">Median ±{s['median_realized_move_pct']:.2f}% · Exceeded implied {exceed_count}/{len(events)} ({exceed_pct}%)</div>
      </div>

      <div class="kpi">
        <div class="kpi-label"><span>EPS Beat vs Reaction</span></div>
        <div class="kpi-value mono">{s['eps_beat_rate_pct']:.0f}% <span style="font-size:15px; color:#94a3b8; font-weight:600;">Beat</span></div>
        <div class="kpi-sub">{up_days}/{len(events)} positive Day-1 closes ({round(up_days/len(events)*100) if events else 0}% Up)</div>
      </div>

      <div class="kpi">
        <div class="kpi-label"><span>Intraday Profile</span><span class="tag tag-fair">{style_label}</span></div>
        <div class="kpi-value mono">{ft_pct}% <span style="font-size:15px; color:#94a3b8; font-weight:600;">Follow-Thru</span></div>
        <div class="kpi-sub">Gap-Up Fade {s['gap_up_fade_rate_pct']:.0f}% · Gap-Dn Bounce {s['gap_down_bounce_rate_pct']:.0f}%</div>
      </div>
    </div>

    <div class="main-grid">
      <div class="panel">
        <div class="panel-header">
          <div class="panel-title">Historical Day-1 Earnings Move (%) vs Current Implied Band</div>
          <div class="panel-meta">Close-to-Close Reaction · Dashed = ±{display_implied:.1f}% Implied</div>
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
          <div>• <b>Implied Exceedance:</b> {exceed_count} of {len(events)} quarters moved beyond ±{display_implied:.1f}%</div>
          <div>• <b>Post-Earnings Drift:</b> Avg <b>{_fmt_signed(s['avg_drift_5d_pct'])}</b> (5D) · <b>{_fmt_signed(s['avg_drift_20d_pct'])}</b> (20D)</div>
          <div>• <b>Options Signal:</b> Priced <b>{val_tag}</b> (Implied ±{display_implied:.2f}% vs Med ±{s['median_realized_move_pct']:.2f}%)</div>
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


def render_png(report: dict[str, Any], output_path: Path) -> Path:
    browser = _find_browser()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    html_content = render_card_html(report)

    with tempfile.TemporaryDirectory(prefix="catalyst_card_") as tmp_dir:
        tmp = Path(tmp_dir)
        html_file = tmp / "card.html"
        profile_dir = tmp / "edge_profile"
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
            f"--screenshot={output_path.resolve()}",
            html_file.resolve().as_uri(),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Earnings Memory PNG card.")
    parser.add_argument("ticker", nargs="?", help="Ticker symbol (e.g. AVGO)")
    parser.add_argument("--from-json", type=Path, help="Render directly from an existing report JSON file")
    parser.add_argument("--quarters", type=int, default=12)
    parser.add_argument("--out", type=Path, help="Output PNG path")
    args = parser.parse_args()

    if args.from_json:
        report = json.loads(args.from_json.read_text(encoding="utf-8"))
    elif args.ticker:
        from app.services.earnings_service import EarningsService

        report = EarningsService().get_earnings_report(args.ticker, quarters=args.quarters).model_dump()
    else:
        parser.error("Provide either a ticker or --from-json")

    out_path = args.out or (ROOT_DIR / "cards" / f"{report['ticker']}_earnings_card.png")
    result = render_png(report, out_path)
    print(f"Saved card: {result} ({result.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
