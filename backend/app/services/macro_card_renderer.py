"""
Reusable Institutional Macro Catalysts Card renderer (v2 — Koyfin/Finviz + Chartr/Quartr).

Produces self-contained HTML (1200x675 widescreen social card with auto-generated
Chartr-style editorial hook headline, inline SVG bar chart of up to 20 chronological
macro release reactions, Finviz-style 2x2 metrics matrix, and FRED Macro Snapshot)
and renders high-resolution 2x retina PNG bytes (2400x1350) via headless Microsoft
Edge or Chrome/Chromium.
"""

from __future__ import annotations

import html
import logging
import math
import os
import subprocess
import tempfile
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from app.services.card_renderer import (
    BrowserNotFoundError,
    CardRenderError,
    _find_browser,
    _resolve_card_backend,
)

logger = logging.getLogger(__name__)


def _normalize_report(report: Mapping[str, Any] | Any) -> dict[str, Any]:
    if hasattr(report, "model_dump"):
        return dict(report.model_dump())
    if isinstance(report, Mapping):
        return dict(report)
    raise TypeError("report must be a mapping or Pydantic model")


def _short_date(date_str: str) -> str:
    try:
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        return dt.strftime("%b '%y")
    except (TypeError, ValueError):
        return str(date_str)


def _fmt_vix_num(val: float) -> str:
    num = float(val)
    if abs(num - round(num)) < 1e-6:
        return f"{int(round(num))}"
    return f"{num:.1f}"


def _format_vix_regime(
    vix_min: float | None,
    vix_max: float | None,
) -> tuple[str | None, str | None]:
    """
    Return (pill_text, short_regime_text) for active VIX bounds, or (None, None) when unfiltered.
    """
    if vix_min is not None and vix_max is not None:
        lo, hi = _fmt_vix_num(vix_min), _fmt_vix_num(vix_max)
        return f"T-1 VIX {lo}–{hi}", f"{lo}–{hi}"
    if vix_max is not None:
        hi = _fmt_vix_num(vix_max)
        return f"T-1 VIX ≤ {hi}", f"≤ {hi}"
    if vix_min is not None:
        lo = _fmt_vix_num(vix_min)
        return f"T-1 VIX ≥ {lo}", f"≥ {lo}"
    return None, None


def _fmt_signed(val: float | None, suffix: str = "%", decimals: int = 2) -> str:
    if val is None:
        return "N/A"
    num = float(val)
    sign = "+" if num > 0 else ""
    return f"{sign}{num:.{decimals}f}{suffix}"


def _fmt_arrow_signed(val: float | None, suffix: str = "%", decimals: int = 2) -> str:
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


def _fmt_fred_value(series_id: str, val: float | None) -> str:
    if val is None:
        return "N/A"
    num = float(val)
    if series_id in ("DFF", "DGS10"):
        return f"{num:.2f}%"
    return f"{num:.2f}"


def build_macro_editorial_hook(data: Mapping[str, Any] | Any) -> str:
    """
    Generate a crisp, scroll-stopping 1-line Chartr-style headline summarizing
    the macro event backtest and optional T-1 VIX regime filter.
    """
    report = _normalize_report(data)
    event_type = str(report.get("event_type") or "MACRO").strip().upper()
    asset = str(report.get("asset") or "SPY").strip().upper()
    is_bps = str(report.get("unit") or "").lower() == "bps" or asset == "US10Y"
    u_suf = " bps" if is_bps else "%"
    u_dec = 1 if is_bps else 2
    summary: dict[str, Any] = dict(report.get("summary") or {})
    events: list[dict[str, Any]] = list(report.get("events") or [])

    raw_n = summary.get("events_analyzed")
    n = int(raw_n) if raw_n is not None else len(events)
    avg_abs = summary.get("avg_abs_move_pct")
    avg_move = summary.get("avg_move_pct")
    up_rate = summary.get("up_rate_pct")

    vix_min = report.get("vix_min")
    vix_max = report.get("vix_max")
    vix_pill, _ = _format_vix_regime(
        float(vix_min) if vix_min is not None else None,
        float(vix_max) if vix_max is not None else None,
    )

    if n == 0:
        if vix_pill is not None:
            return f"No {event_type} releases matched {vix_pill} for {asset}"
        return f"{asset} {event_type} Macro Catalyst Event Study"

    if vix_pill is not None:
        if up_rate is not None and avg_move is not None:
            up_f = float(up_rate)
            avg_f = float(avg_move)
            if up_f >= 50.0:
                return f"When {vix_pill}, {asset} rose {up_f:.0f}% of {event_type} days ({avg_f:+.1f}{u_suf} avg)"
            return f"When {vix_pill}, {asset} fell {100.0 - up_f:.0f}% of {event_type} days ({avg_f:+.1f}{u_suf} avg)"
        if avg_abs is not None:
            return f"When {vix_pill}, {asset} averaged ±{abs(float(avg_abs)):.{u_dec}f}{u_suf} across {n} {event_type} days"
        return f"When {vix_pill}, {n} {event_type} releases analyzed for {asset}"

    if up_rate is not None and avg_move is not None and n >= 5:
        up_f = float(up_rate)
        avg_f = float(avg_move)
        if up_f >= 65.0:
            return f"{asset} rose {up_f:.0f}% of {event_type} days ({avg_f:+.{u_dec}f}{u_suf} avg across {n} releases)"
        if up_f <= 35.0:
            return f"{asset} fell {100.0 - up_f:.0f}% of {event_type} days ({avg_f:+.{u_dec}f}{u_suf} avg across {n} releases)"

    if avg_abs is not None and up_rate is not None:
        up_word = "yields up" if is_bps else "green"
        return f"{asset} averaged ±{abs(float(avg_abs)):.{u_dec}f}{u_suf} across {n} {event_type} days ({float(up_rate):.0f}% {up_word})"

    if avg_abs is not None:
        return f"{asset} averaged ±{abs(float(avg_abs)):.{u_dec}f}{u_suf} across {n} {event_type} days"

    return f"{asset} {event_type} Historical Reaction Study ({n} events)"


def _select_value_label_indices(values: list[float], centers_x: list[float]) -> set[int]:
    """
    Return the set of bar indices that should display inline `%` value labels.

    When fewer than 16 bars are rendered, every bar receives a label.
    When 16+ bars are rendered, smart thinning guarantees zero horizontal collisions
    on the same side of the 0% axis while always preserving the peak move and most recent bar.
    """
    n = len(values)
    if n < 16:
        return set(range(n))

    peak_abs_idx = max(range(n), key=lambda idx: abs(values[idx]))
    pos_indices = [idx for idx, v in enumerate(values) if v >= 0]
    neg_indices = [idx for idx, v in enumerate(values) if v < 0]

    priority: list[int] = [peak_abs_idx, n - 1]
    if pos_indices:
        priority.append(max(pos_indices, key=lambda idx: values[idx]))
    if neg_indices:
        priority.append(min(neg_indices, key=lambda idx: values[idx]))

    # Add remaining bars sorted by descending absolute magnitude so standout moves win
    remaining = sorted(range(n), key=lambda idx: abs(values[idx]), reverse=True)
    ordered_candidates: list[int] = []
    seen: set[int] = set()
    for idx in priority + remaining:
        if idx not in seen:
            seen.add(idx)
            ordered_candidates.append(idx)

    selected: set[int] = set()
    min_same_side_px = 58.0
    max_labels = 12 if n >= 18 else 13

    for idx in ordered_candidates:
        if len(selected) >= max_labels:
            break
        is_pos = values[idx] >= 0
        cx = centers_x[idx]
        collides = any(
            ((values[other] >= 0) == is_pos) and abs(cx - centers_x[other]) < min_same_side_px
            for other in selected
        )
        if not collides:
            selected.add(idx)

    return selected


def _select_axis_date_indices(n: int) -> set[int]:
    """Choose non-overlapping x-axis date label indices based on bar count."""
    if n <= 10:
        return set(range(n))
    step = 2 if n <= 15 else 3
    chosen = set(range(0, n, step))
    # Always include the latest bar, removing its immediate predecessor if too close
    if (n - 1) not in chosen:
        if (n - 2) in chosen and n >= 16:
            chosen.discard(n - 2)
        chosen.add(n - 1)
    return chosen


def _build_macro_bar_chart_svg(events_chrono: list[dict[str, Any]]) -> str:
    width, height = 708, 326
    pad_l, pad_r, pad_t, pad_b = 52, 20, 28, 38
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    parts: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" xmlns="http://www.w3.org/2000/svg">'
    ]

    if not events_chrono:
        parts.append(
            f'<text x="{width / 2:.1f}" y="{height / 2:.1f}" text-anchor="middle" '
            'fill="#848D9C" font-size="14" font-family="IBM Plex Sans, Helvetica Neue, Arial, sans-serif">'
            "No historical macro events match the selected filter"
            "</text>"
        )
        parts.append("</svg>")
        return "\n".join(parts)

    values = [float(e.get("day1_move_pct") or 0.0) for e in events_chrono]
    max_abs = max([abs(v) for v in values] + [1.0])

    if max_abs <= 1.2:
        step = 0.5
    elif max_abs <= 2.6:
        step = 1.0
    elif max_abs <= 5.5:
        step = 2.0
    elif max_abs <= 12.0:
        step = 4.0
    else:
        step = 5.0

    y_lim = max(step * 2.0, math.ceil((max_abs * 1.15) / step) * step)

    def y_of(v: float) -> float:
        return pad_t + (y_lim - v) / (2.0 * y_lim) * plot_h

    zero_y = y_of(0.0)

    # Whisper-quiet horizontal gridlines centered on 0%
    tick_count = int(round(y_lim / step))
    for k in range(-tick_count, tick_count + 1):
        tick = k * step
        yy = y_of(tick)
        is_zero = k == 0
        stroke = "#3B4252" if is_zero else "rgba(255,255,255,0.05)"
        sw = "1.5" if is_zero else "1"
        parts.append(
            f'<line x1="{pad_l}" y1="{yy:.1f}" x2="{width - pad_r}" y2="{yy:.1f}" '
            f'stroke="{stroke}" stroke-width="{sw}" />'
        )
        if is_zero:
            label = "0%"
        elif step < 1.0:
            label = f"{tick:+.1f}%"
        else:
            label = f"{int(round(tick)):+d}%"
        parts.append(
            f'<text x="{pad_l - 9}" y="{yy + 4:.1f}" text-anchor="end" fill="#6E7787" '
            f'font-size="11" font-family="IBM Plex Mono, Consolas, monospace">{label}</text>'
        )

    n = len(events_chrono)
    slot_w = plot_w / n
    bar_w = min(36.0, max(10.0, slot_w * 0.64))
    centers_x = [pad_l + (i + 0.5) * slot_w for i in range(n)]

    peak_idx = max(range(n), key=lambda idx: abs(values[idx])) if n >= 4 else -1
    labeled_vals = _select_value_label_indices(values, centers_x)
    labeled_dates = _select_axis_date_indices(n)
    val_font_size = "10" if n >= 16 else ("10.5" if n >= 12 else "11.5")

    for i, ev in enumerate(events_chrono):
        v = values[i]
        cx = centers_x[i]
        bx = cx - bar_w / 2.0
        yv = y_of(v)
        by = min(yv, zero_y)
        bh = max(2.5, abs(yv - zero_y))

        is_pos = v >= 0
        fill = "#22C55E" if is_pos else "#EF4444"
        opacity = "0.96" if (i == peak_idx or i == n - 1) else "0.80"
        stroke_attr = ' stroke="#E6E8EC" stroke-opacity="0.35" stroke-width="1"' if i == peak_idx else ""

        parts.append(
            f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" '
            f'rx="2" fill="{fill}" fill-opacity="{opacity}"{stroke_attr} />'
        )

        if i in labeled_vals:
            ly = (by - 6.0) if is_pos else (by + bh + 13.0)
            v_color = "#4ADE80" if is_pos else "#F87171"
            parts.append(
                f'<text x="{cx:.1f}" y="{ly:.1f}" text-anchor="middle" fill="{v_color}" '
                f'font-size="{val_font_size}" font-weight="600" font-family="IBM Plex Mono, Consolas, monospace" '
                'style="paint-order:stroke;stroke:#13161B;stroke-width:3.5px;stroke-linejoin:round;">'
                f"{v:+.1f}%</text>"
            )

        if i in labeled_dates:
            d_lbl = _short_date(str(ev.get("event_date") or ""))
            parts.append(
                f'<text x="{cx:.1f}" y="{height - 11}" text-anchor="middle" fill="#848D9C" '
                f'font-size="10.5" font-family="IBM Plex Sans, Helvetica Neue, Arial, sans-serif">'
                f"{html.escape(d_lbl)}</text>"
            )

    parts.append("</svg>")
    return "\n".join(parts)


def render_macro_card_html(report: Mapping[str, Any] | Any) -> str:
    """Render a MacroReportResponse (dict or Pydantic model) to self-contained v2 card HTML."""
    data = _normalize_report(report)

    raw_event_type = str(data.get("event_type") or "MACRO").strip().upper()
    raw_event_name = str(data.get("event_name") or raw_event_type).strip()
    raw_asset = str(data.get("asset") or "SPY").strip().upper()
    raw_as_of = str(data.get("as_of") or "N/A").strip()
    raw_fred_series = data.get("fred_series")

    event_type = html.escape(raw_event_type)
    event_name = html.escape(raw_event_name)
    asset = html.escape(raw_asset)
    as_of = html.escape(raw_as_of)

    vix_min_raw = data.get("vix_min")
    vix_max_raw = data.get("vix_max")
    vix_min = float(vix_min_raw) if vix_min_raw is not None else None
    vix_max = float(vix_max_raw) if vix_max_raw is not None else None
    vix_pill_text, vix_short_text = _format_vix_regime(vix_min, vix_max)

    summary: dict[str, Any] = dict(data.get("summary") or {})
    latest_fred: dict[str, Any] = dict(data.get("latest_fred_values") or {})
    events: list[dict[str, Any]] = list(data.get("events") or [])

    total_events = int(
        summary.get("events_analyzed") if summary.get("events_analyzed") is not None else len(events)
    )
    chart_events_recent = events[:20]
    chart_events_chrono = list(reversed(chart_events_recent))

    up_count = sum(1 for e in events if float(e.get("day1_move_pct") or 0.0) > 0)
    up_rate_val = summary.get("up_rate_pct")
    if up_rate_val is None and events:
        up_rate_val = round(up_count / len(events) * 100.0, 1)

    avg_abs_val = summary.get("avg_abs_move_pct")
    avg_move_val = summary.get("avg_move_pct")
    med_move_val = summary.get("median_move_pct")
    drift_5d_val = summary.get("avg_drift_5d_pct")

    hook_text = build_macro_editorial_hook(data)
    chart_svg = _build_macro_bar_chart_svg(chart_events_chrono)

    # Compact 4-event strip below chart
    recent_cells: list[str] = []
    for ev in events[:4]:
        d1 = float(ev.get("day1_move_pct") or 0.0)
        d1_cls = "pos" if d1 >= 0 else "neg"
        ev_date = html.escape(str(ev.get("event_date") or "N/A"))
        vix_prior = ev.get("vix_prior_close")
        vix_str = f"{float(vix_prior):.1f}" if vix_prior is not None else "N/A"
        d5_ev = ev.get("drift_5d_pct")
        d5_ev_str = f"5D {_fmt_signed(float(d5_ev), '%', 1)}" if d5_ev is not None else "5D N/A"
        recent_cells.append(
            f"""
            <div class="recent-cell">
              <div class="rc-top">
                <span class="rc-date mono">{ev_date}</span>
                <span class="rc-beh mono">{d5_ev_str}</span>
              </div>
              <div class="rc-val mono {d1_cls}">{_fmt_arrow_signed(d1, "%", 2)}</div>
              <div class="rc-sub mono">T-1 VIX {vix_str}</div>
            </div>
            """
        )

    if recent_cells:
        recent_strip_html = f'<div class="recent-strip">{"".join(recent_cells)}</div>'
    else:
        recent_strip_html = '<div class="recent-empty">No recent macro events available</div>'

    # Up-rate badge styling
    if up_rate_val is None:
        up_badge_cls = "tag-na"
        up_badge_text = "UP RATE N/A"
    else:
        up_f = float(up_rate_val)
        up_badge_text = f"UP RATE {up_f:.0f}%"
        if up_f >= 55.0:
            up_badge_cls = "tag-pos"
        elif up_f <= 45.0:
            up_badge_cls = "tag-neg"
        else:
            up_badge_cls = "tag-neutral"

    is_bps = str(data.get("unit") or "").lower() == "bps" or raw_asset == "US10Y"
    u_suf = " bps" if is_bps else "%"
    u_dec = 1 if is_bps else 2

    avg_abs_str = f"±{abs(float(avg_abs_val)):.{u_dec}f}{u_suf}" if avg_abs_val is not None else "N/A"
    avg_move_str = _fmt_signed(avg_move_val, u_suf, u_dec)
    avg_move_cls = (
        "pos"
        if (avg_move_val is not None and float(avg_move_val) > 0)
        else ("neg" if (avg_move_val is not None and float(avg_move_val) < 0) else "")
    )
    med_move_str = _fmt_signed(med_move_val, u_suf, u_dec)
    win_rate_str = _fmt_pct_int(up_rate_val)
    win_rate_sub = (
        f"{up_count}/{len(events)} {'yields up' if is_bps else 'green closes'}"
        if events
        else "0 events"
    )

    drift_5d_str = _fmt_arrow_signed(drift_5d_val, u_suf, u_dec)
    drift_5d_cls = (
        "pos"
        if (drift_5d_val is not None and float(drift_5d_val) > 0)
        else ("neg" if (drift_5d_val is not None and float(drift_5d_val) < 0) else "")
    )

    # T-1 VIX Regime matrix cell
    vix_samples = [
        float(e["vix_prior_close"])
        for e in events
        if e.get("vix_prior_close") is not None
    ]
    avg_vix_str = f"Avg T-1 VIX {sum(vix_samples) / len(vix_samples):.1f}" if vix_samples else "T-1 VIX N/A"
    vix_regime_val = html.escape(vix_short_text) if vix_short_text is not None else "All VIX"

    # Hero subtitle
    if vix_pill_text is not None:
        hero_sub = f"{total_events} matched {raw_event_type} days · {vix_pill_text}"
    else:
        hero_sub = f"Across {total_events} {raw_event_type} releases · {raw_asset} Close-to-Close"

    # Chart header metadata
    if total_events > len(chart_events_recent):
        chart_meta = f"Latest {len(chart_events_recent)} of {total_events} Releases · Close-to-Close"
    else:
        chart_meta = f"Last {len(chart_events_recent)} Releases · Close-to-Close"

    # Optional VIX filter pill in header eyebrow
    vix_pill_html = (
        f'<span class="vix-pill mono">{html.escape(vix_pill_text)}</span>'
        if vix_pill_text is not None
        else ""
    )

    # FRED Macro Snapshot values
    cpi_val = _fmt_fred_value("CPIAUCSL", latest_fred.get("CPIAUCSL"))
    dff_val = _fmt_fred_value("DFF", latest_fred.get("DFF"))
    dgs10_val = _fmt_fred_value("DGS10", latest_fred.get("DGS10"))
    fred_badge = (
        f"PAIR: {html.escape(str(raw_fred_series).upper())}"
        if raw_fred_series
        else "FRED"
    )

    events_label = "EVENT" if total_events == 1 else "EVENTS"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link
    href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=IBM+Plex+Sans:wght@400;500;600&display=swap"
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
      gap: 9px;
      margin-bottom: 6px;
      flex-wrap: nowrap;
      overflow: hidden;
    }}
    .event-badge {{
      border: 1px solid rgba(229, 169, 59, 0.55);
      background: rgba(229, 169, 59, 0.12);
      color: #E5A93B;
      font-size: 13px;
      font-weight: 600;
      letter-spacing: 0.06em;
      padding: 3px 10px;
      border-radius: 3px;
      text-transform: uppercase;
      flex-shrink: 0;
    }}
    .asset-tag {{
      background: #1A1E25;
      border: 1px solid #2F3643;
      color: #E6E8EC;
      font-size: 14px;
      font-weight: 600;
      letter-spacing: 0.04em;
      padding: 2px 10px;
      border-radius: 3px;
      flex-shrink: 0;
    }}
    .vix-pill {{
      border: 1px solid rgba(96, 165, 250, 0.45);
      background: rgba(96, 165, 250, 0.10);
      color: #93C5FD;
      font-size: 11.5px;
      font-weight: 500;
      letter-spacing: 0.03em;
      padding: 3px 9px;
      border-radius: 3px;
      flex-shrink: 0;
    }}
    .meta-inline {{
      font-size: 12px;
      font-weight: 500;
      color: #848D9C;
      letter-spacing: 0.01em;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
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
    .count-val {{
      font-size: 24px;
      font-weight: 600;
      color: #E6E8EC;
      line-height: 1.1;
    }}
    .count-unit {{
      font-size: 12px;
      font-weight: 500;
      color: #848D9C;
      letter-spacing: 0.06em;
      margin-left: 4px;
    }}
    .asof-sub {{
      font-size: 11.5px;
      color: #848D9C;
      margin-top: 4px;
    }}

    /* Main Split Grid (63% Left / 37% Right) */
    .body-grid {{
      display: grid;
      grid-template-columns: 724px 1fr;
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
      font-size: 11.5px;
      font-weight: 600;
      letter-spacing: 0.06em;
      text-transform: uppercase;
      color: #E6E8EC;
    }}
    .panel-meta {{
      font-size: 11px;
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

    /* Recent 4-event strip */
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
      font-weight: 500;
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

    /* Right Column: Hero + 2x2 Matrix + FRED Snapshot */
    .right-col {{
      display: flex;
      flex-direction: column;
      gap: 12px;
      min-height: 0;
    }}
    .macro-hero {{
      background: #13161B;
      border: 1px solid #252A34;
      border-left: 3px solid #E5A93B;
      border-radius: 4px;
      padding: 13px 15px;
    }}
    .mh-top {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 4px;
    }}
    .mh-label {{
      font-size: 11px;
      font-weight: 600;
      letter-spacing: 0.08em;
      color: #848D9C;
      text-transform: uppercase;
    }}
    .mh-value {{
      font-size: 38px;
      font-weight: 600;
      line-height: 1.05;
      color: #E5A93B;
      margin: 2px 0 6px 0;
    }}
    .mh-sub {{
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
    .tag-neutral {{ background: rgba(229, 169, 59, 0.14); color: #E5A93B; border: 1px solid rgba(229, 169, 59, 0.4); }}
    .tag-neg {{ background: rgba(239, 68, 68, 0.14); color: #EF4444; border: 1px solid rgba(239, 68, 68, 0.4); }}
    .tag-pos {{ background: rgba(34, 197, 94, 0.14); color: #22C55E; border: 1px solid rgba(34, 197, 94, 0.4); }}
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
      font-weight: 600;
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
    .m-val.pos {{ color: #22C55E; }}
    .m-val.neg {{ color: #EF4444; }}
    .m-sub {{
      font-size: 11px;
      color: #848D9C;
      margin-top: 3px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }}

    /* FRED Macro Snapshot Box */
    .fred-box {{
      background: #13161B;
      border: 1px solid #252A34;
      border-radius: 4px;
      overflow: hidden;
      margin-top: auto;
    }}
    .fb-head {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 7px 13px;
      background: #1A1E25;
      border-bottom: 1px solid #252A34;
      font-size: 10.5px;
      font-weight: 600;
      letter-spacing: 0.06em;
      color: #9AA3B2;
      text-transform: uppercase;
    }}
    .fred-pill {{
      font-size: 10px;
      font-weight: 600;
      letter-spacing: 0.06em;
      padding: 1px 6px;
      border-radius: 2px;
      border: 1px solid rgba(229, 169, 59, 0.45);
      color: #E5A93B;
      background: rgba(229, 169, 59, 0.10);
    }}
    .fb-grid {{
      display: grid;
      grid-template-columns: repeat(3, 1fr);
    }}
    .fb-item {{
      padding: 11px 12px;
      border-right: 1px solid #252A34;
    }}
    .fb-item:last-child {{ border-right: none; }}
    .fb-series {{
      font-size: 10px;
      font-weight: 600;
      letter-spacing: 0.05em;
      color: #848D9C;
      text-transform: uppercase;
      margin-bottom: 4px;
    }}
    .fb-val {{
      font-size: 17px;
      font-weight: 600;
      color: #E6E8EC;
      line-height: 1.1;
    }}
    .fb-desc {{
      font-size: 10px;
      color: #6E7787;
      margin-top: 3px;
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
          <span class="event-badge mono">{event_type}</span>
          <span class="asset-tag mono">{asset}</span>
          {vix_pill_html}
          <span class="meta-inline">{event_name}</span>
        </div>
        <div class="hook">{html.escape(hook_text)}</div>
      </div>
      <div class="header-right">
        <div class="count-val mono">{total_events}<span class="count-unit">{events_label}</span></div>
        <div class="asof-sub mono">As of {as_of}</div>
      </div>
    </div>

    <div class="body-grid">
      <div class="panel">
        <div class="panel-head">
          <span class="panel-title">Historical Day-1 {event_type} Move (%) · {asset}</span>
          <span class="panel-meta mono">{html.escape(chart_meta)}</span>
        </div>
        <div class="chart-wrap">
          {chart_svg}
        </div>
        {recent_strip_html}
      </div>

      <div class="right-col">
        <div class="macro-hero">
          <div class="mh-top">
            <span class="mh-label">AVG ABS DAY-1 MOVE</span>
            <span class="tag {up_badge_cls} mono">{up_badge_text}</span>
          </div>
          <div class="mh-value mono">{avg_abs_str}</div>
          <div class="mh-sub mono">{html.escape(hero_sub)}</div>
        </div>

        <div class="matrix">
          <div class="m-cell">
            <div class="m-lbl">AVG / MED DAY-1</div>
            <div class="m-val mono {avg_move_cls}">{avg_move_str}</div>
            <div class="m-sub mono">Med {med_move_str}</div>
          </div>
          <div class="m-cell">
            <div class="m-lbl">WIN RATE (GREEN)</div>
            <div class="m-val mono">{win_rate_str}</div>
            <div class="m-sub mono">{win_rate_sub}</div>
          </div>
          <div class="m-cell">
            <div class="m-lbl">AVG 5D DRIFT</div>
            <div class="m-val mono {drift_5d_cls}">{drift_5d_str}</div>
            <div class="m-sub mono">T0 close → T+5 close</div>
          </div>
          <div class="m-cell">
            <div class="m-lbl">T-1 VIX REGIME</div>
            <div class="m-val mono">{vix_regime_val}</div>
            <div class="m-sub mono">{avg_vix_str}</div>
          </div>
        </div>

        <div class="fred-box">
          <div class="fb-head">
            <span>FRED MACRO SNAPSHOT</span>
            <span class="fred-pill mono">{fred_badge}</span>
          </div>
          <div class="fb-grid">
            <div class="fb-item">
              <div class="fb-series mono">CPIAUCSL</div>
              <div class="fb-val mono">{cpi_val}</div>
              <div class="fb-desc">US CPI Index</div>
            </div>
            <div class="fb-item">
              <div class="fb-series mono">DFF</div>
              <div class="fb-val mono">{dff_val}</div>
              <div class="fb-desc">Fed Funds Rate</div>
            </div>
            <div class="fb-item">
              <div class="fb-series mono">DGS10</div>
              <div class="fb-val mono">{dgs10_val}</div>
              <div class="fb-desc">10Y Treasury</div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div class="footer">
      <div>Source: Official Fed/BLS Calendar · Market OHLCV &amp; FRED Public Data · Not financial advice</div>
      <div class="brand"><span class="brand-wordmark">colure.</span></div>
    </div>
  </div>
</body>
</html>
"""


def _render_macro_card_png_chromium(
    report: Mapping[str, Any] | Any,
    timeout_seconds: float = 30.0,
) -> bytes:
    """Render a macro catalyst report to 2x retina PNG bytes via headless Edge/Chrome."""
    browser = _find_browser()
    html_content = render_macro_card_html(report)

    with tempfile.TemporaryDirectory(prefix="catalyst_macro_card_") as tmp_dir:
        tmp = Path(tmp_dir)
        html_file = tmp / "macro_card.html"
        out_png = tmp / "macro_card.png"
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
                f"Headless browser timed out after {timeout_seconds:.0f}s while rendering macro card."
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


def render_macro_card_png_bytes(
    report: Mapping[str, Any] | Any,
    timeout_seconds: float = 30.0,
    *,
    theme: str = "light",
) -> bytes:
    """Render a macro catalyst report to 2x retina PNG bytes (2400x1350).

    Backend selection via CATALYST_CARD_BACKEND:
    - 'pillow': direct pure-Python Pillow renderer (<12MB RAM, ~80ms)
    - 'auto': try headless Chromium first; fall back to Pillow on error unless
      CATALYST_CARD_FALLBACK_PILLOW=0
    - 'chromium' (or unset): headless Chromium/Edge when pytest runs, else Pillow
    """
    backend = _resolve_card_backend()
    if backend == "pillow":
        from app.services.pillow_card_renderer import render_macro_card_png_pillow

        return render_macro_card_png_pillow(report, theme=theme)

    try:
        return _render_macro_card_png_chromium(report, timeout_seconds=timeout_seconds)
    except (BrowserNotFoundError, CardRenderError) as exc:
        if backend == "auto" and os.getenv("CATALYST_CARD_FALLBACK_PILLOW", "1").strip() != "0":
            logger.warning("Chromium macro card render failed (%s); falling back to Pillow.", exc)
            from app.services.pillow_card_renderer import render_macro_card_png_pillow

            return render_macro_card_png_pillow(report, theme=theme)
        raise
