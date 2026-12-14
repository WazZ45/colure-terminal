"""
Pure-Python Pillow 2400x1350 (2x retina) institutional PNG card renderer.

BoardUI x Kobra dark institutional design system for Earnings Memory Cards and
Macro Catalyst Backtest Cards. Designed for Render Free Tier (512MB RAM / 0.1 CPU):
renders directly in-process in ~60-90ms using <12MB RAM with zero browser subprocesses.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from functools import lru_cache
from io import BytesIO
import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------------------
# Canvas & Institutional Color System (BoardUI x Kobra Dark)
# ---------------------------------------------------------------------------

CARD_WIDTH = 2400
CARD_HEIGHT = 1350

RGB = tuple[int, int, int]

BG_CANVAS: RGB = (13, 15, 18)        # #0D0F12
BG_CARD: RGB = (19, 22, 27)          # #13161B
BG_ELEVATED: RGB = (26, 30, 37)      # #1A1E25
BG_RECESSED: RGB = (16, 19, 24)      # #101318

BORDER: RGB = (37, 42, 52)           # #252A34
BORDER_STRONG: RGB = (50, 58, 72)    # #323A48
GRID_LINE: RGB = (30, 35, 44)        # #1E232C
ZERO_LINE: RGB = (74, 84, 102)       # #4A5466

TEXT_PRIMARY: RGB = (241, 243, 247)  # #F1F3F7
TEXT_SECONDARY: RGB = (182, 190, 204)  # #B6BECC
TEXT_MUTED: RGB = (138, 148, 166)    # #8A94A6
TEXT_DIM: RGB = (106, 116, 134)      # #6A7486

EMERALD: RGB = (30, 200, 123)        # #1EC87B
EMERALD_BRIGHT: RGB = (74, 222, 128)  # #4ADE80
ROSE: RGB = (240, 82, 82)            # #F05252
ROSE_BRIGHT: RGB = (248, 113, 113)   # #F87171
AMBER: RGB = (229, 169, 59)          # #E5A93B
BLUE_VIX: RGB = (147, 197, 253)      # #93C5FD


def _blend(fg: RGB, bg: RGB, alpha: float) -> RGB:
    """Alpha-blend foreground RGB onto background RGB without allocating RGBA layers."""
    a = max(0.0, min(1.0, alpha))
    inv = 1.0 - a
    return (
        int(round(fg[0] * a + bg[0] * inv)),
        int(round(fg[1] * a + bg[1] * inv)),
        int(round(fg[2] * a + bg[2] * inv)),
    )


# ---------------------------------------------------------------------------
# Cross-Platform TrueType Font Discovery (Linux Debian/Ubuntu + Windows)
# ---------------------------------------------------------------------------

_SANS_BOLD_CANDIDATES: tuple[str, ...] = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
)

_SANS_SEMIBOLD_CANDIDATES: tuple[str, ...] = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    r"C:\Windows\Fonts\seguisb.ttf",
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
)

_SANS_REGULAR_CANDIDATES: tuple[str, ...] = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
)

_MONO_BOLD_CANDIDATES: tuple[str, ...] = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
    r"C:\Windows\Fonts\consolab.ttf",
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
)

_MONO_REGULAR_CANDIDATES: tuple[str, ...] = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
    r"C:\Windows\Fonts\consola.ttf",
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
)


@lru_cache(maxsize=8)
def _resolve_font_path(style: str) -> str | None:
    mapping = {
        "sans_bold": _SANS_BOLD_CANDIDATES,
        "sans_semi": _SANS_SEMIBOLD_CANDIDATES,
        "sans_reg": _SANS_REGULAR_CANDIDATES,
        "mono_bold": _MONO_BOLD_CANDIDATES,
        "mono_reg": _MONO_REGULAR_CANDIDATES,
    }
    for candidate in mapping.get(style, _SANS_REGULAR_CANDIDATES):
        if Path(candidate).is_file():
            return candidate
    return None


@lru_cache(maxsize=128)
def _get_font(style: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = _resolve_font_path(style)
    if path is not None:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


# ---------------------------------------------------------------------------
# Formatting & Drawing Helpers
# ---------------------------------------------------------------------------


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
        return str(date_str)[:10]


def _fmt_signed(val: float | None, suffix: str = "%", decimals: int = 1) -> str:
    if val is None:
        return "N/A"
    num = float(val)
    sign = "+" if num > 0 else ""
    return f"{sign}{num:.{decimals}f}{suffix}"


def _fmt_abs_pm(val: float | None, suffix: str = "%", decimals: int = 2) -> str:
    if val is None:
        return "N/A"
    return f"±{abs(float(val)):.{decimals}f}{suffix}"


def _fmt_pct_int(val: float | None) -> str:
    if val is None:
        return "N/A"
    return f"{float(val):.0f}%"


def _truncate_to_width(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: float,
) -> str:
    if max_width <= 20:
        return ""
    if draw.textlength(text, font=font) <= max_width:
        return text
    ellipsis = "…"
    ell_w = draw.textlength(ellipsis, font=font)
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if draw.textlength(text[:mid], font=font) + ell_w <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + ellipsis


def _fit_font_and_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    style: str,
    max_size: int,
    min_size: int,
    max_width: float,
) -> tuple[ImageFont.FreeTypeFont | ImageFont.ImageFont, str]:
    for sz in range(max_size, min_size - 1, -2):
        f = _get_font(style, sz)
        if draw.textlength(text, font=f) <= max_width:
            return f, text
    f = _get_font(style, min_size)
    return f, _truncate_to_width(draw, text, f, max_width)


def _draw_text_vcenter(
    draw: ImageDraw.ImageDraw,
    x: float,
    cy: float,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: RGB,
    anchor_x: str = "l",
    stroke_width: int = 0,
    stroke_fill: RGB | None = None,
) -> None:
    if isinstance(font, ImageFont.FreeTypeFont):
        kwargs: dict[str, Any] = {"fill": fill, "font": font, "anchor": f"{anchor_x}m"}
        if stroke_width > 0 and stroke_fill is not None:
            kwargs["stroke_width"] = stroke_width
            kwargs["stroke_fill"] = stroke_fill
        draw.text((x, cy), text, **kwargs)
        return

    # Legacy bitmap font fallback (does not support vertical middle anchor)
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    tx = x - tw / 2.0 if anchor_x == "m" else (x - tw if anchor_x == "r" else x)
    ty = cy - th / 2.0 - bbox[1]
    draw.text((tx, ty), text, fill=fill, font=font)


def _draw_pill(
    draw: ImageDraw.ImageDraw,
    x: float,
    y: float,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    *,
    bg: RGB,
    border: RGB,
    fg: RGB,
    pad_x: int = 18,
    height: int = 44,
    radius: int = 8,
) -> float:
    """Draw a crisp rounded badge pill and return its right edge x-coordinate."""
    tw = draw.textlength(text, font=font)
    w = int(math.ceil(tw)) + pad_x * 2
    x2 = x + w
    y2 = y + height
    draw.rounded_rectangle([x, y, x2, y2], radius=radius, fill=bg, outline=border, width=2)
    _draw_text_vcenter(draw, (x + x2) / 2.0, (y + y2) / 2.0, text, font, fg, anchor_x="m")
    return x2


def _draw_dashed_hline(
    draw: ImageDraw.ImageDraw,
    x1: float,
    x2: float,
    y: float,
    color: RGB,
    *,
    width: int = 3,
    dash: int = 14,
    gap: int = 10,
) -> None:
    cur = x1
    step = dash + gap
    while cur < x2:
        seg_end = min(cur + dash, x2)
        draw.line([(cur, y), (seg_end, y)], fill=color, width=width)
        cur += step


def _draw_top_rounded_header(
    draw: ImageDraw.ImageDraw,
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    radius: int,
    fill: RGB,
    border: RGB,
) -> None:
    draw.rounded_rectangle(
        [x1, y1, x2, y2],
        radius=radius,
        fill=fill,
        corners=(True, True, False, False),
    )
    draw.line([(x1, y2), (x2, y2)], fill=border, width=2)


def _draw_brand_badge(
    draw: ImageDraw.ImageDraw,
    x: float,
    y: float,
    *,
    badge_w: int = 56,
    badge_h: int = 44,
    ct_size: int = 23,
    title_size: int = 22,
    title_color: RGB = TEXT_SECONDARY,
) -> float:
    """Draw [CT] amber badge + CATALYST TERMINAL label; returns right x."""
    font_ct = _get_font("mono_bold", ct_size)
    font_brand = _get_font("sans_bold", title_size)
    draw.rounded_rectangle(
        [x, y, x + badge_w, y + badge_h],
        radius=8,
        fill=_blend(AMBER, BG_ELEVATED, 0.14),
        outline=AMBER,
        width=2,
    )
    _draw_text_vcenter(
        draw,
        x + badge_w / 2.0,
        y + badge_h / 2.0,
        "CT",
        font_ct,
        AMBER,
        anchor_x="m",
    )
    label_x = x + badge_w + 14
    label_text = "CATALYST TERMINAL"
    _draw_text_vcenter(draw, label_x, y + badge_h / 2.0, label_text, font_brand, title_color, anchor_x="l")
    return label_x + draw.textlength(label_text, font=font_brand)


def _draw_footer(draw: ImageDraw.ImageDraw, left_note: str) -> None:
    pad_x = 56
    y_line = CARD_HEIGHT - 74
    cy = CARD_HEIGHT - 38
    draw.line([(pad_x, y_line), (CARD_WIDTH - pad_x, y_line)], fill=GRID_LINE, width=2)

    font_left = _get_font("sans_reg", 21)
    _draw_text_vcenter(draw, pad_x, cy, left_note, font_left, TEXT_DIM, anchor_x="l")

    # Right-aligned brand mark
    font_brand = _get_font("sans_bold", 21)
    brand_txt = "CATALYST TERMINAL"
    brand_w = draw.textlength(brand_txt, font=font_brand)
    badge_w, badge_h = 44, 32
    total_w = badge_w + 12 + brand_w
    bx = CARD_WIDTH - pad_x - total_w
    by = cy - badge_h / 2.0

    draw.rounded_rectangle(
        [bx, by, bx + badge_w, by + badge_h],
        radius=6,
        fill=BG_ELEVATED,
        outline=BORDER_STRONG,
        width=2,
    )
    _draw_text_vcenter(
        draw,
        bx + badge_w / 2.0,
        cy,
        "CT",
        _get_font("mono_bold", 18),
        AMBER,
        anchor_x="m",
    )
    _draw_text_vcenter(draw, bx + badge_w + 12, cy, brand_txt, font_brand, TEXT_MUTED, anchor_x="l")


def _encode_png(img: Image.Image) -> bytes:
    buf = BytesIO()
    img.save(buf, format="PNG", compress_level=3)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# 1. Earnings Memory Card Renderer (2400 x 1350)
# ---------------------------------------------------------------------------


def _draw_earnings_bar_chart(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    events_chrono: list[dict[str, Any]],
    implied_move: float | None,
) -> None:
    x1, y1, x2, y2 = box
    if not events_chrono:
        _draw_text_vcenter(
            draw,
            (x1 + x2) / 2.0,
            (y1 + y2) / 2.0,
            "No historical earnings events available",
            _get_font("sans_reg", 28),
            TEXT_MUTED,
            anchor_x="m",
        )
        return

    pad_l = 104
    pad_r = 166 if (implied_move is not None and implied_move > 0) else 34
    pad_t = 44
    pad_b = 64

    plot_l = x1 + pad_l
    plot_r = x2 - pad_r
    plot_t = y1 + pad_t
    plot_b = y2 - pad_b
    plot_w = plot_r - plot_l
    plot_h = plot_b - plot_t

    values = [float(e.get("day1_move_pct") or 0.0) for e in events_chrono]
    max_abs = max(
        [abs(v) for v in values]
        + ([abs(implied_move)] if implied_move is not None else [0.0])
        + [6.0]
    )
    if max_abs > 16.0:
        step = 10.0
    elif max_abs > 8.0:
        step = 5.0
    else:
        step = 2.0
    y_lim = max(step * 2.0, math.ceil((max_abs * 1.15) / step) * step)

    def y_of(v: float) -> float:
        return plot_t + (y_lim - v) / (2.0 * y_lim) * plot_h

    zero_y = y_of(0.0)

    # Amber IV implied move shaded band (drawn underneath gridlines and bars)
    if implied_move is not None and implied_move > 0:
        y_top = y_of(implied_move)
        y_bot = y_of(-implied_move)
        draw.rectangle(
            [plot_l, y_top, plot_r, y_bot],
            fill=_blend(AMBER, BG_CARD, 0.075),
        )

    # Horizontal gridlines + y-axis ticks
    font_y = _get_font("mono_reg", 20)
    tick_count = int(round(y_lim / step))
    for k in range(-tick_count, tick_count + 1):
        tick = k * step
        yy = y_of(tick)
        is_zero = k == 0
        draw.line(
            [(plot_l, yy), (plot_r, yy)],
            fill=ZERO_LINE if is_zero else GRID_LINE,
            width=3 if is_zero else 2,
        )
        lbl = "0%" if is_zero else f"{int(round(tick)):+d}%"
        _draw_text_vcenter(draw, plot_l - 16, yy, lbl, font_y, TEXT_DIM, anchor_x="r")

    # Dashed amber IV lines + right-edge labels
    if implied_move is not None and implied_move > 0:
        y_top = y_of(implied_move)
        y_bot = y_of(-implied_move)
        _draw_dashed_hline(draw, plot_l, plot_r, y_top, AMBER, width=3, dash=14, gap=10)
        _draw_dashed_hline(draw, plot_l, plot_r, y_bot, AMBER, width=3, dash=14, gap=10)

        font_iv = _get_font("mono_bold", 21)
        _draw_text_vcenter(draw, plot_r + 14, y_top, f"+{implied_move:.1f}% IV", font_iv, AMBER, anchor_x="l")
        _draw_text_vcenter(draw, plot_r + 14, y_bot, f"-{implied_move:.1f}% IV", font_iv, AMBER, anchor_x="l")

    n = len(events_chrono)
    slot_w = plot_w / n
    bar_w = min(72.0, max(20.0, slot_w * 0.62))
    peak_idx = max(range(n), key=lambda idx: abs(values[idx])) if n >= 4 else -1

    val_font_size = 18 if n >= 15 else (20 if n >= 11 else 22)
    font_val = _get_font("mono_bold", val_font_size)
    x_font_size = 17 if n >= 15 else (19 if n >= 11 else 21)
    font_x = _get_font("sans_reg", x_font_size)

    # Determine x-axis label indices without colliding last two labels
    if n <= 12:
        labeled_x = set(range(n))
    else:
        x_stride = 2 if n <= 18 else 3
        labeled_x = set(range(0, n, x_stride))
        if (n - 1) not in labeled_x:
            if (n - 2) in labeled_x:
                labeled_x.discard(n - 2)
            labeled_x.add(n - 1)

    for i, ev in enumerate(events_chrono):
        v = values[i]
        cx = plot_l + (i + 0.5) * slot_w
        bx1 = cx - bar_w / 2.0
        bx2 = cx + bar_w / 2.0
        yv = y_of(v)
        by1 = min(yv, zero_y)
        by2 = max(yv, zero_y)
        if by2 - by1 < 5.0:
            if v >= 0:
                by1 = zero_y - 5.0
                by2 = zero_y
            else:
                by1 = zero_y
                by2 = zero_y + 5.0

        is_pos = v >= 0
        exceeds = implied_move is not None and abs(v) > implied_move
        base_col = EMERALD if is_pos else ROSE
        fill_col = base_col if (exceeds or i == peak_idx) else _blend(base_col, BG_CARD, 0.82)

        corners = (True, True, False, False) if is_pos else (False, False, True, True)
        rad = min(7, int(bar_w / 4), max(2, int((by2 - by1) / 2)))
        draw.rounded_rectangle(
            [bx1, by1, bx2, by2],
            radius=rad,
            fill=fill_col,
            outline=_blend(TEXT_PRIMARY, fill_col, 0.35) if i == peak_idx else None,
            width=2 if i == peak_idx else 0,
            corners=corners,
        )

        # Crisp value label with charcoal stroke halo
        val_txt = f"{v:+.1f}%"
        ly = (by1 - 18.0) if is_pos else (by2 + 18.0)
        ly = max(y1 + 16.0, min(plot_b - 8.0, ly))
        v_color = EMERALD_BRIGHT if is_pos else ROSE_BRIGHT
        _draw_text_vcenter(
            draw,
            cx,
            ly,
            val_txt,
            font_val,
            v_color,
            anchor_x="m",
            stroke_width=4,
            stroke_fill=BG_CARD,
        )

        # Quarter label on x-axis
        if i in labeled_x:
            q_lbl = _short_date(str(ev.get("earnings_date") or ""))
            _draw_text_vcenter(draw, cx, plot_b + 30.0, q_lbl, font_x, TEXT_MUTED, anchor_x="m")


def render_earnings_card_png_pillow(report: Mapping[str, Any] | Any) -> bytes:
    """Render an EarningsReportResponse (dict or Pydantic model) to 2400x1350 retina PNG bytes."""
    from app.services.card_renderer import build_editorial_hook

    data = _normalize_report(report)
    raw_ticker = str(data.get("ticker") or "N/A").strip().upper()
    company_name = str(data.get("company_name") or "").strip()
    spot = data.get("spot_price")
    spot_str = f"${float(spot):,.2f}" if spot is not None else "N/A"
    as_of = str(data.get("as_of") or "N/A").strip()

    s: dict[str, Any] = dict(data.get("summary") or {})
    opt: dict[str, Any] = dict(data.get("options_implied") or {})
    greeks: dict[str, Any] | None = (
        dict(opt["atm_greeks"]) if isinstance(opt.get("atm_greeks"), Mapping) else None
    )
    events: list[dict[str, Any]] = list(data.get("events") or [])
    events_chrono = list(reversed(events))

    pure_iv_move = opt.get("pure_earnings_implied_move_pct")
    total_iv_move = opt.get("total_expiry_implied_move_pct")
    display_implied = pure_iv_move if pure_iv_move is not None else total_iv_move
    display_implied_f = float(display_implied) if display_implied is not None else None
    implied_title = "PURE IMPLIED MOVE" if pure_iv_move is not None else "IMPLIED MOVE"

    dte = opt.get("dte_days")
    exp_date = opt.get("selected_expiry")
    next_earn = str(opt.get("next_earnings_date") or "TBD")
    atm_strike = opt.get("atm_strike")
    straddle = opt.get("straddle_price")
    straddle_pct = opt.get("straddle_pct")
    post_iv = opt.get("post_earnings_atm_iv")
    val_tag = str(opt.get("valuation_vs_history") or "N/A")

    n = len(events)
    up_days = sum(1 for e in events if float(e.get("day1_move_pct") or 0.0) > 0)
    up_pct = round(up_days / n * 100) if n else 0
    exceed_count = (
        sum(1 for e in events if abs(float(e.get("day1_move_pct") or 0.0)) > display_implied_f)
        if display_implied_f is not None
        else 0
    )
    exceed_pct = round(exceed_count / n * 100) if n else 0

    gap_events = [e for e in events if e.get("gap_behavior") != "Flat Open"]
    follow_through = sum(1 for e in gap_events if str(e.get("gap_behavior", "")).endswith("& Go"))
    ft_pct = round(follow_through / len(gap_events) * 100) if gap_events else None

    hook_text = build_editorial_hook(
        ticker=raw_ticker,
        summary=s,
        opt=opt,
        events=events,
        display_implied=display_implied_f,
        up_days=up_days,
        exceed_count=exceed_count,
        ft_pct=ft_pct,
    )

    img = Image.new("RGB", (CARD_WIDTH, CARD_HEIGHT), BG_CANVAS)
    draw = ImageDraw.Draw(img)

    # Top institutional amber accent stripe
    draw.rectangle([0, 0, CARD_WIDTH, 6], fill=AMBER)

    pad_x = 56

    # --- Header (y = 30..202) ---
    right_x = CARD_WIDTH - pad_x
    font_spot = _get_font("mono_bold", 50)
    font_asof = _get_font("mono_reg", 20)
    spot_w = draw.textlength(spot_str, font=font_spot)
    asof_txt = f"As of {as_of}"
    asof_w = draw.textlength(asof_txt, font=font_asof)
    right_col_w = max(spot_w, asof_w) + 32

    _draw_text_vcenter(draw, right_x, 58, spot_str, font_spot, TEXT_PRIMARY, anchor_x="r")
    _draw_text_vcenter(draw, right_x, 104, asof_txt, font_asof, TEXT_MUTED, anchor_x="r")

    # Eyebrow row: CT badge + CATALYST TERMINAL | TICKER | Company Name | NEXT EARNINGS
    cur_x = _draw_brand_badge(draw, pad_x, 32, badge_w=54, badge_h=44, ct_size=22, title_size=20)
    cur_x += 22
    draw.line([(cur_x, 38), (cur_x, 70)], fill=BORDER_STRONG, width=2)
    cur_x += 22

    cur_x = _draw_pill(
        draw,
        cur_x,
        30,
        raw_ticker,
        _get_font("mono_bold", 28),
        bg=BG_ELEVATED,
        border=BORDER_STRONG,
        fg=TEXT_PRIMARY,
        pad_x=20,
        height=48,
        radius=8,
    )
    cur_x += 18

    next_pill_txt = f"NEXT EARNINGS: {next_earn}"
    next_pill_font = _get_font("mono_bold", 19)
    next_pill_w = int(math.ceil(draw.textlength(next_pill_txt, font=next_pill_font))) + 34

    max_eyebrow_x = right_x - right_col_w
    if company_name:
        avail_name_w = max_eyebrow_x - cur_x - next_pill_w - 28
        if avail_name_w > 120:
            name_font = _get_font("sans_reg", 24)
            trimmed_name = _truncate_to_width(draw, company_name, name_font, avail_name_w)
            _draw_text_vcenter(draw, cur_x, 54, trimmed_name, name_font, TEXT_SECONDARY, anchor_x="l")
            cur_x += draw.textlength(trimmed_name, font=name_font) + 20

    if cur_x + next_pill_w <= max_eyebrow_x + 40:
        _draw_pill(
            draw,
            cur_x,
            34,
            next_pill_txt,
            next_pill_font,
            bg=_blend(AMBER, BG_CANVAS, 0.12),
            border=_blend(AMBER, BG_CANVAS, 0.55),
            fg=AMBER,
            pad_x=16,
            height=40,
            radius=8,
        )

    # Editorial hook headline
    hook_max_w = CARD_WIDTH - pad_x * 2 - right_col_w
    hook_font, fitted_hook = _fit_font_and_text(draw, hook_text, "sans_bold", 38, 28, hook_max_w)
    _draw_text_vcenter(draw, pad_x, 152, fitted_hook, hook_font, TEXT_PRIMARY, anchor_x="l")

    draw.line([(pad_x, 200), (CARD_WIDTH - pad_x, 200)], fill=BORDER, width=2)

    # --- Main Body Split: Left 64% Chart Panel | Right 36% 2x2 KPIs + ATM Options & Greeks ---
    body_top = 224
    body_bot = 1248
    gap = 28
    left_x1 = pad_x
    left_x2 = 1516  # 1460px (~63.8%)
    right_x1 = left_x2 + gap
    right_x2 = CARD_WIDTH - pad_x  # 800px (~36.2%)

    # Left Card: Historical Day-1 Move (%) Chart + Recent 4-Quarter Strip
    draw.rounded_rectangle(
        [left_x1, body_top, left_x2, body_bot],
        radius=16,
        fill=BG_CARD,
        outline=BORDER,
        width=2,
    )
    _draw_top_rounded_header(draw, left_x1 + 1, body_top + 1, left_x2 - 1, body_top + 68, 15, BG_ELEVATED, BORDER)

    _draw_text_vcenter(
        draw,
        left_x1 + 26,
        body_top + 35,
        "HISTORICAL DAY-1 EARNINGS MOVE (%)",
        _get_font("sans_bold", 21),
        TEXT_PRIMARY,
        anchor_x="l",
    )
    chart_meta = (
        f"Dashed ±{display_implied_f:.1f}% Implied · Exceeded {exceed_count}/{n} ({exceed_pct}%)"
        if display_implied_f is not None and n
        else f"Last {n} Quarters · Close-to-Close"
    )
    _draw_text_vcenter(
        draw,
        left_x2 - 26,
        body_top + 35,
        chart_meta,
        _get_font("mono_reg", 19),
        TEXT_MUTED,
        anchor_x="r",
    )

    strip_top = 1104
    _draw_earnings_bar_chart(
        draw,
        (left_x1 + 12, body_top + 74, left_x2 - 12, strip_top - 6),
        events_chrono,
        display_implied_f,
    )

    # Recent 4-quarter strip at bottom of left panel
    draw.rounded_rectangle(
        [left_x1 + 1, strip_top, left_x2 - 1, body_bot - 1],
        radius=15,
        fill=BG_RECESSED,
        corners=(False, False, True, True),
    )
    draw.line([(left_x1, strip_top), (left_x2, strip_top)], fill=BORDER, width=2)
    draw.rounded_rectangle([left_x1, body_top, left_x2, body_bot], radius=16, outline=BORDER, width=2)

    recent_four = events[:4]
    if recent_four:
        cell_w = (left_x2 - left_x1) / 4.0
        for idx, ev in enumerate(recent_four):
            cx1 = left_x1 + idx * cell_w
            cx2 = cx1 + cell_w
            if idx > 0:
                draw.line([(cx1, strip_top), (cx1, body_bot)], fill=BORDER, width=2)

            d1 = float(ev.get("day1_move_pct") or 0.0)
            gap_v = float(ev.get("gap_pct") or 0.0)
            ev_date = str(ev.get("earnings_date") or "")
            beh = str(ev.get("gap_behavior") or "Flat Open")
            beh_short = {
                "Gap-Up & Go": "Gap-Up Go",
                "Gap-Up & Fade": "Gap-Up Fade",
                "Gap-Down & Go": "Gap-Dn Go",
                "Gap-Down & Bounce": "Gap-Dn Bnc",
            }.get(beh, "Flat")

            _draw_text_vcenter(draw, cx1 + 22, strip_top + 32, ev_date, _get_font("mono_reg", 18), TEXT_MUTED, anchor_x="l")
            _draw_text_vcenter(draw, cx2 - 22, strip_top + 32, beh_short, _get_font("sans_semi", 18), TEXT_SECONDARY, anchor_x="r")
            d1_col = EMERALD if d1 >= 0 else ROSE
            _draw_text_vcenter(draw, cx1 + 22, strip_top + 78, _fmt_signed(d1, "%", 1), _get_font("mono_bold", 30), d1_col, anchor_x="l")
            _draw_text_vcenter(draw, cx1 + 22, strip_top + 116, f"Gap {_fmt_signed(gap_v, '%', 1)}", _get_font("mono_reg", 18), TEXT_DIM, anchor_x="l")
    else:
        _draw_text_vcenter(
            draw,
            (left_x1 + left_x2) / 2.0,
            (strip_top + body_bot) / 2.0,
            "No recent quarters available",
            _get_font("sans_reg", 22),
            TEXT_MUTED,
            anchor_x="m",
        )

    # --- Right Column: 2x2 KPI Cards (y = 224..880) + ATM Options & Greeks Strip (y = 902..1248) ---
    kpi_gap = 20
    kpi_w = (right_x2 - right_x1 - kpi_gap) // 2  # 390px
    kpi_h = 318
    row1_y = body_top
    row2_y = body_top + kpi_h + kpi_gap  # 562

    def _kpi_shell(kx: int, ky: int, accent: RGB | None = None) -> tuple[int, int, int, int]:
        kx2 = kx + kpi_w
        ky2 = ky + kpi_h
        draw.rounded_rectangle([kx, ky, kx2, ky2], radius=16, fill=BG_CARD, outline=BORDER, width=2)
        if accent is not None:
            draw.rounded_rectangle(
                [kx + 2, ky + 18, kx + 8, ky2 - 18],
                radius=3,
                fill=accent,
            )
        return kx, ky, kx2, ky2

    # KPI 1 (Top-Left): Implied Move + Rich/Fair/Cheap Pill
    k1x1, k1y1, k1x2, _ = _kpi_shell(right_x1, row1_y, accent=AMBER)
    _draw_text_vcenter(draw, k1x1 + 26, k1y1 + 42, implied_title, _get_font("sans_bold", 18), TEXT_MUTED, anchor_x="l")

    tag_colors: dict[str, tuple[RGB, RGB, RGB]] = {
        "Rich": (_blend(ROSE, BG_CARD, 0.16), _blend(ROSE, BG_CARD, 0.55), ROSE),
        "Cheap": (_blend(EMERALD, BG_CARD, 0.16), _blend(EMERALD, BG_CARD, 0.55), EMERALD),
        "Fair": (_blend(AMBER, BG_CARD, 0.16), _blend(AMBER, BG_CARD, 0.55), AMBER),
    }
    t_bg, t_bd, t_fg = tag_colors.get(val_tag, (BG_ELEVATED, BORDER_STRONG, TEXT_MUTED))
    pill_font = _get_font("mono_bold", 18)
    pill_w = int(math.ceil(draw.textlength(val_tag.upper(), font=pill_font))) + 28
    _draw_pill(
        draw,
        k1x2 - 22 - pill_w,
        k1y1 + 22,
        val_tag.upper(),
        pill_font,
        bg=t_bg,
        border=t_bd,
        fg=t_fg,
        pad_x=14,
        height=38,
        radius=8,
    )

    implied_str = _fmt_abs_pm(display_implied_f, "%", 2)
    _draw_text_vcenter(draw, k1x1 + 26, k1y1 + 140, implied_str, _get_font("mono_bold", 54), AMBER, anchor_x="l")

    exp_line = f"Exp {exp_date} ({dte} DTE)" if (exp_date and dte is not None) else "No active expiry"
    strad_line = (
        f"Straddle ${float(straddle):.2f} ({float(straddle_pct):.1f}%)"
        if (straddle is not None and straddle_pct is not None)
        else "Options chain unavailable"
    )
    _draw_text_vcenter(
        draw,
        k1x1 + 26,
        k1y1 + 224,
        _truncate_to_width(draw, exp_line, _get_font("mono_reg", 19), kpi_w - 48),
        _get_font("mono_reg", 19),
        TEXT_SECONDARY,
        anchor_x="l",
    )
    _draw_text_vcenter(
        draw,
        k1x1 + 26,
        k1y1 + 266,
        _truncate_to_width(draw, strad_line, _get_font("mono_reg", 19), kpi_w - 48),
        _get_font("mono_reg", 19),
        TEXT_MUTED,
        anchor_x="l",
    )

    # KPI 2 (Top-Right): Avg / Med Realized
    k2x1, k2y1, _, _ = _kpi_shell(right_x1 + kpi_w + kpi_gap, row1_y)
    _draw_text_vcenter(draw, k2x1 + 24, k2y1 + 42, "AVG / MED REALIZED", _get_font("sans_bold", 18), TEXT_MUTED, anchor_x="l")
    avg_real_str = _fmt_abs_pm(s.get("avg_realized_move_pct"), "%", 2)
    med_real_str = _fmt_abs_pm(s.get("median_realized_move_pct"), "%", 2)
    _draw_text_vcenter(draw, k2x1 + 24, k2y1 + 140, avg_real_str, _get_font("mono_bold", 54), TEXT_PRIMARY, anchor_x="l")
    _draw_text_vcenter(draw, k2x1 + 24, k2y1 + 224, f"Median: {med_real_str}", _get_font("mono_reg", 20), TEXT_SECONDARY, anchor_x="l")
    peak_v = max((abs(float(e.get("day1_move_pct") or 0.0)) for e in events), default=None)
    peak_txt = f"Peak: ±{peak_v:.1f}% ({n} Qtrs)" if peak_v is not None else "0 Quarters Analyzed"
    _draw_text_vcenter(draw, k2x1 + 24, k2y1 + 266, peak_txt, _get_font("mono_reg", 19), TEXT_MUTED, anchor_x="l")

    # KPI 3 (Bottom-Left): Exceedance Rate / Beat vs Up
    k3x1, k3y1, _, _ = _kpi_shell(right_x1, row2_y)
    beat_rate_str = _fmt_pct_int(s.get("eps_beat_rate_pct"))
    if display_implied_f is not None and n > 0:
        _draw_text_vcenter(draw, k3x1 + 24, k3y1 + 42, "EXCEEDANCE RATE", _get_font("sans_bold", 18), TEXT_MUTED, anchor_x="l")
        _draw_text_vcenter(draw, k3x1 + 24, k3y1 + 140, f"{exceed_pct}%", _get_font("mono_bold", 54), TEXT_PRIMARY, anchor_x="l")
        _draw_text_vcenter(draw, k3x1 + 24, k3y1 + 224, f"Exceeded IV: {exceed_count}/{n} Qtrs", _get_font("mono_reg", 20), TEXT_SECONDARY, anchor_x="l")
        _draw_text_vcenter(draw, k3x1 + 24, k3y1 + 266, f"Beat {beat_rate_str} · Up {up_pct}% ({up_days}/{n})", _get_font("mono_reg", 19), TEXT_MUTED, anchor_x="l")
    else:
        _draw_text_vcenter(draw, k3x1 + 24, k3y1 + 42, "EPS BEAT VS UP", _get_font("sans_bold", 18), TEXT_MUTED, anchor_x="l")
        _draw_text_vcenter(draw, k3x1 + 24, k3y1 + 140, beat_rate_str, _get_font("mono_bold", 54), TEXT_PRIMARY, anchor_x="l")
        _draw_text_vcenter(draw, k3x1 + 24, k3y1 + 224, f"Green Closes: {up_days}/{n} ({up_pct}%)", _get_font("mono_reg", 20), TEXT_SECONDARY, anchor_x="l")
        fade_str = _fmt_pct_int(s.get("gap_up_fade_rate_pct"))
        bounce_str = _fmt_pct_int(s.get("gap_down_bounce_rate_pct"))
        _draw_text_vcenter(draw, k3x1 + 24, k3y1 + 266, f"Fade {fade_str} · Bounce {bounce_str}", _get_font("mono_reg", 19), TEXT_MUTED, anchor_x="l")

    # KPI 4 (Bottom-Right): 5D / 20D Drift
    k4x1, k4y1, _, _ = _kpi_shell(right_x1 + kpi_w + kpi_gap, row2_y)
    _draw_text_vcenter(draw, k4x1 + 24, k4y1 + 42, "5D / 20D DRIFT", _get_font("sans_bold", 18), TEXT_MUTED, anchor_x="l")
    d5_val = s.get("avg_drift_5d_pct")
    d20_val = s.get("avg_drift_20d_pct")
    d5_col = (
        EMERALD
        if (d5_val is not None and float(d5_val) > 0)
        else (ROSE if (d5_val is not None and float(d5_val) < 0) else TEXT_PRIMARY)
    )
    _draw_text_vcenter(draw, k4x1 + 24, k4y1 + 140, _fmt_signed(d5_val, "%", 1), _get_font("mono_bold", 54), d5_col, anchor_x="l")
    _draw_text_vcenter(draw, k4x1 + 24, k4y1 + 224, "5D Avg Drift (T0 → T+5)", _get_font("mono_reg", 19), TEXT_SECONDARY, anchor_x="l")
    _draw_text_vcenter(draw, k4x1 + 24, k4y1 + 266, f"20D Avg Drift: {_fmt_signed(d20_val, '%', 1)}", _get_font("mono_reg", 19), TEXT_MUTED, anchor_x="l")

    # --- ATM OPTIONS & GREEKS Strip (y = 902..1248) ---
    g_top = 902
    g_bot = body_bot
    draw.rounded_rectangle([right_x1, g_top, right_x2, g_bot], radius=16, fill=BG_CARD, outline=BORDER, width=2)
    _draw_top_rounded_header(draw, right_x1 + 1, g_top + 1, right_x2 - 1, g_top + 58, 15, BG_ELEVATED, BORDER)

    _draw_text_vcenter(draw, right_x1 + 24, g_top + 30, "ATM OPTIONS & GREEKS", _get_font("sans_bold", 19), TEXT_PRIMARY, anchor_x="l")
    g_exp_lbl = f"Exp {exp_date} · {dte} DTE" if (exp_date and dte is not None) else "Options Snapshot"
    _draw_text_vcenter(draw, right_x2 - 24, g_top + 30, g_exp_lbl, _get_font("mono_reg", 18), TEXT_MUTED, anchor_x="r")

    has_greeks = (
        greeks is not None
        and isinstance(greeks.get("call"), Mapping)
        and isinstance(greeks.get("put"), Mapping)
    )

    if opt:
        mid_top = g_top + 60
        burn_top = g_bot - 110
        mid_y = (mid_top + burn_top) // 2
        mid_x = (right_x1 + right_x2) // 2

        draw.line([(mid_x, mid_top), (mid_x, burn_top)], fill=BORDER, width=2)
        draw.line([(right_x1, mid_y), (right_x2, mid_y)], fill=BORDER, width=2)

        strike_txt = f"${float(atm_strike):.2f}" if atm_strike is not None else "N/A"
        strad_txt = (
            f"${float(straddle):.2f} ({float(straddle_pct):.1f}%)"
            if (straddle is not None and straddle_pct is not None)
            else (f"${float(straddle):.2f}" if straddle is not None else "N/A")
        )
        if has_greeks:
            c_g = greeks["call"]  # type: ignore[index]
            p_g = greeks["put"]   # type: ignore[index]
            delta_txt = f"{float(c_g['delta']):+.2f} / {float(p_g['delta']):+.2f}"
        else:
            delta_txt = "N/A"
        iv_txt = f"{float(post_iv) * 100.0:.1f}%" if post_iv is not None else "N/A"

        cells = [
            (right_x1, mid_top, "STRIKE", strike_txt),
            (mid_x, mid_top, "STRADDLE", strad_txt),
            (right_x1, mid_y, "CALL / PUT DELTA", delta_txt),
            (mid_x, mid_y, "ATM IV", iv_txt),
        ]
        for cx, cy, lbl, val in cells:
            _draw_text_vcenter(draw, cx + 22, cy + 28, lbl, _get_font("sans_bold", 16), TEXT_MUTED, anchor_x="l")
            _draw_text_vcenter(draw, cx + 22, cy + 62, val, _get_font("mono_bold", 24), TEXT_PRIMARY, anchor_x="l")

        # Bottom Straddle Daily Theta Burn strip
        draw.rounded_rectangle(
            [right_x1 + 1, burn_top, right_x2 - 1, g_bot - 1],
            radius=15,
            fill=_blend(ROSE, BG_CARD, 0.06),
            corners=(False, False, True, True),
        )
        draw.line([(right_x1, burn_top), (right_x2, burn_top)], fill=BORDER, width=2)
        draw.rounded_rectangle([right_x1 + 2, burn_top + 14, right_x1 + 8, g_bot - 14], radius=3, fill=ROSE)

        _draw_text_vcenter(draw, right_x1 + 24, burn_top + 36, "STRADDLE DAILY THETA BURN", _get_font("sans_bold", 17), AMBER, anchor_x="l")
        if has_greeks:
            burn = float(greeks.get("straddle_theta_daily") or 0.0)  # type: ignore[union-attr]
            s_vega = float(greeks.get("straddle_vega_per_1pct") or 0.0)  # type: ignore[union-attr]
            burn_str = f"-${abs(burn):.2f}/day" if burn < 0 else f"${burn:.2f}/day"
            _draw_text_vcenter(draw, right_x1 + 24, burn_top + 74, f"Straddle Vega: ${s_vega:.2f} / 1% IV", _get_font("mono_reg", 18), TEXT_MUTED, anchor_x="l")
            _draw_text_vcenter(draw, right_x2 - 24, burn_top + 55, burn_str, _get_font("mono_bold", 34), ROSE, anchor_x="r")
        else:
            _draw_text_vcenter(draw, right_x1 + 24, burn_top + 74, "Greeks unavailable for this expiry", _get_font("sans_reg", 19), TEXT_MUTED, anchor_x="l")
            _draw_text_vcenter(draw, right_x2 - 24, burn_top + 55, "N/A", _get_font("mono_bold", 30), TEXT_MUTED, anchor_x="r")
        draw.rounded_rectangle([right_x1, g_top, right_x2, g_bot], radius=16, outline=BORDER, width=2)
    else:
        _draw_text_vcenter(
            draw,
            (right_x1 + right_x2) / 2.0,
            (g_top + 58 + g_bot) / 2.0,
            "Options chain & ATM Greeks unavailable",
            _get_font("sans_reg", 24),
            TEXT_MUTED,
            anchor_x="m",
        )
        draw.rounded_rectangle([right_x1, g_top, right_x2, g_bot], radius=16, outline=BORDER, width=2)

    _draw_footer(draw, "Market data & options analytics · Not financial advice")
    return _encode_png(img)


# ---------------------------------------------------------------------------
# 2. Macro Catalyst Backtest Card Renderer (2400 x 1350)
# ---------------------------------------------------------------------------


def _draw_macro_bar_chart(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    events_chrono: list[dict[str, Any]],
    *,
    is_bps: bool,
) -> None:
    x1, y1, x2, y2 = box
    if not events_chrono:
        _draw_text_vcenter(
            draw,
            (x1 + x2) / 2.0,
            (y1 + y2) / 2.0,
            "No historical macro events match the selected filter",
            _get_font("sans_reg", 30),
            TEXT_MUTED,
            anchor_x="m",
        )
        return

    pad_l = 128 if is_bps else 104
    pad_r = 40
    pad_t = 48
    pad_b = 70

    plot_l = x1 + pad_l
    plot_r = x2 - pad_r
    plot_t = y1 + pad_t
    plot_b = y2 - pad_b
    plot_w = plot_r - plot_l
    plot_h = plot_b - plot_t

    values = [float(e.get("day1_move_pct") or 0.0) for e in events_chrono]
    max_abs = max([abs(v) for v in values] + ([4.0] if is_bps else [1.0]))

    if is_bps:
        if max_abs <= 6.0:
            step = 2.0
        elif max_abs <= 14.0:
            step = 5.0
        elif max_abs <= 28.0:
            step = 10.0
        else:
            step = 20.0
    else:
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

    y_lim = max(step * 2.0, math.ceil((max_abs * 1.18) / step) * step)

    def y_of(v: float) -> float:
        return plot_t + (y_lim - v) / (2.0 * y_lim) * plot_h

    zero_y = y_of(0.0)

    # Horizontal gridlines & y-axis labels
    font_y = _get_font("mono_reg", 20)
    tick_count = int(round(y_lim / step))
    for k in range(-tick_count, tick_count + 1):
        tick = k * step
        yy = y_of(tick)
        is_zero = k == 0
        draw.line(
            [(plot_l, yy), (plot_r, yy)],
            fill=ZERO_LINE if is_zero else GRID_LINE,
            width=3 if is_zero else 2,
        )
        if is_bps:
            lbl = "0 bps" if is_zero else f"{int(round(tick)):+d} bps"
        elif is_zero:
            lbl = "0%"
        elif step < 1.0:
            lbl = f"{tick:+.1f}%"
        else:
            lbl = f"{int(round(tick)):+d}%"
        _draw_text_vcenter(draw, plot_l - 16, yy, lbl, font_y, TEXT_DIM, anchor_x="r")

    n = len(events_chrono)
    slot_w = plot_w / n
    bar_w = min(84.0, max(28.0, slot_w * 0.58))
    peak_idx = max(range(n), key=lambda idx: abs(values[idx])) if n >= 4 else -1

    # Choose value font size guaranteed to fit cleanly inside each bar slot
    sample_lbl = f"{max_abs:+.1f} bps" if is_bps else f"{max_abs:+.1f}%"
    val_size = 22
    while val_size > 15 and draw.textlength(sample_lbl, font=_get_font("mono_bold", val_size)) > slot_w - 10:
        val_size -= 1
    font_val = _get_font("mono_bold", val_size)
    font_date = _get_font("sans_reg", 19 if n <= 16 else 17)

    for i, ev in enumerate(events_chrono):
        v = values[i]
        cx = plot_l + (i + 0.5) * slot_w
        bx1 = cx - bar_w / 2.0
        bx2 = cx + bar_w / 2.0
        yv = y_of(v)
        by1 = min(yv, zero_y)
        by2 = max(yv, zero_y)
        if by2 - by1 < 5.0:
            if v >= 0:
                by1 = zero_y - 5.0
                by2 = zero_y
            else:
                by1 = zero_y
                by2 = zero_y + 5.0

        is_pos = v >= 0
        base_col = EMERALD if is_pos else ROSE
        fill_col = base_col if (i == peak_idx or i == n - 1) else _blend(base_col, BG_CARD, 0.84)
        corners = (True, True, False, False) if is_pos else (False, False, True, True)
        rad = min(7, int(bar_w / 4), max(2, int((by2 - by1) / 2)))

        draw.rounded_rectangle(
            [bx1, by1, bx2, by2],
            radius=rad,
            fill=fill_col,
            outline=_blend(TEXT_PRIMARY, fill_col, 0.35) if i == peak_idx else None,
            width=2 if i == peak_idx else 0,
            corners=corners,
        )

        val_txt = f"{v:+.1f} bps" if is_bps else f"{v:+.1f}%"
        ly = (by1 - 20.0) if is_pos else (by2 + 20.0)
        ly = max(y1 + 18.0, min(plot_b - 8.0, ly))
        v_color = EMERALD_BRIGHT if is_pos else ROSE_BRIGHT
        _draw_text_vcenter(
            draw,
            cx,
            ly,
            val_txt,
            font_val,
            v_color,
            anchor_x="m",
            stroke_width=4,
            stroke_fill=BG_CARD,
        )

        d_lbl = _short_date(str(ev.get("event_date") or ""))
        _draw_text_vcenter(draw, cx, plot_b + 34.0, d_lbl, font_date, TEXT_MUTED, anchor_x="m")


def render_macro_card_png_pillow(report: Mapping[str, Any] | Any) -> bytes:
    """Render a MacroReportResponse (dict or Pydantic model) to 2400x1350 retina PNG bytes."""
    from app.services.macro_card_renderer import _format_vix_regime, build_macro_editorial_hook

    data = _normalize_report(report)
    raw_event_type = str(data.get("event_type") or "MACRO").strip().upper()
    raw_event_name = str(data.get("event_name") or raw_event_type).strip()
    raw_asset = str(data.get("asset") or "SPY").strip().upper()
    raw_as_of = str(data.get("as_of") or "N/A").strip()

    is_bps = str(data.get("unit") or "").lower() == "bps" or raw_asset == "US10Y"
    u_suf = " bps" if is_bps else "%"
    u_dec = 1 if is_bps else 2

    vix_min_raw = data.get("vix_min")
    vix_max_raw = data.get("vix_max")
    vix_min = float(vix_min_raw) if vix_min_raw is not None else None
    vix_max = float(vix_max_raw) if vix_max_raw is not None else None
    vix_pill_text, _ = _format_vix_regime(vix_min, vix_max)

    summary: dict[str, Any] = dict(data.get("summary") or {})
    events: list[dict[str, Any]] = list(data.get("events") or [])
    total_events = int(
        summary.get("events_analyzed") if summary.get("events_analyzed") is not None else len(events)
    )

    chart_events_recent = events[:16]
    chart_events_chrono = list(reversed(chart_events_recent))

    up_count = sum(1 for e in events if float(e.get("day1_move_pct") or 0.0) > 0)
    up_rate_val = summary.get("up_rate_pct")
    if up_rate_val is None and events:
        up_rate_val = round(up_count / len(events) * 100.0, 1)

    avg_abs_val = summary.get("avg_abs_move_pct")
    avg_move_val = summary.get("avg_move_pct")
    med_move_val = summary.get("median_move_pct")
    drift_5d_val = summary.get("avg_drift_5d_pct")

    vix_samples = [float(e["vix_prior_close"]) for e in events if e.get("vix_prior_close") is not None]
    avg_vix_str = f"Avg T-1 VIX: {sum(vix_samples) / len(vix_samples):.1f}" if vix_samples else "T-1 VIX: N/A"

    hook_text = build_macro_editorial_hook(data)

    img = Image.new("RGB", (CARD_WIDTH, CARD_HEIGHT), BG_CANVAS)
    draw = ImageDraw.Draw(img)

    # Top institutional amber accent stripe
    draw.rectangle([0, 0, CARD_WIDTH, 6], fill=AMBER)

    pad_x = 56
    right_x = CARD_WIDTH - pad_x

    # --- Header (y = 30..202) ---
    asof_txt = f"As of {raw_as_of}"
    regime_note = vix_pill_text if vix_pill_text is not None else "T-1 VIX: All Regimes"
    font_asof = _get_font("mono_bold", 24)
    font_regime = _get_font("mono_reg", 20)
    right_col_w = max(draw.textlength(asof_txt, font=font_asof), draw.textlength(regime_note, font=font_regime)) + 36

    _draw_text_vcenter(draw, right_x, 50, asof_txt, font_asof, TEXT_PRIMARY, anchor_x="r")
    _draw_text_vcenter(
        draw,
        right_x,
        88,
        regime_note,
        font_regime,
        BLUE_VIX if vix_pill_text is not None else TEXT_MUTED,
        anchor_x="r",
    )

    # Eyebrow row: CT CATALYST TERMINAL | FOMC × SPY | Event Name | optional VIX filter pill
    cur_x = _draw_brand_badge(draw, pad_x, 32, badge_w=54, badge_h=44, ct_size=22, title_size=20)
    cur_x += 22
    draw.line([(cur_x, 38), (cur_x, 70)], fill=BORDER_STRONG, width=2)
    cur_x += 22

    pair_badge = f"{raw_event_type} × {raw_asset}"
    cur_x = _draw_pill(
        draw,
        cur_x,
        30,
        pair_badge,
        _get_font("mono_bold", 26),
        bg=_blend(AMBER, BG_CANVAS, 0.14),
        border=_blend(AMBER, BG_CANVAS, 0.60),
        fg=AMBER,
        pad_x=20,
        height=48,
        radius=8,
    )
    cur_x += 20

    max_eyebrow_x = right_x - right_col_w
    if raw_event_name and raw_event_name.upper() != raw_event_type:
        ev_font = _get_font("sans_reg", 23)
        avail_w = max_eyebrow_x - cur_x - 20
        if avail_w > 120:
            trimmed = _truncate_to_width(draw, raw_event_name, ev_font, avail_w)
            _draw_text_vcenter(draw, cur_x, 54, trimmed, ev_font, TEXT_SECONDARY, anchor_x="l")

    # Editorial summary headline
    hook_max_w = CARD_WIDTH - pad_x * 2 - 40
    hook_font, fitted_hook = _fit_font_and_text(draw, hook_text, "sans_bold", 38, 28, hook_max_w)
    _draw_text_vcenter(draw, pad_x, 152, fitted_hook, hook_font, TEXT_PRIMARY, anchor_x="l")

    draw.line([(pad_x, 200), (CARD_WIDTH - pad_x, 200)], fill=BORDER, width=2)

    # --- 4 KPI Cards Row (y = 224..432) ---
    kpi_top = 224
    kpi_h = 208
    kpi_gap = 24
    kpi_w = (CARD_WIDTH - pad_x * 2 - kpi_gap * 3) // 4  # 554px

    def _macro_kpi_card(
        idx: int,
        title: str,
        value: str,
        val_color: RGB,
        sub: str,
        *,
        accent: RGB | None = None,
        badge: tuple[str, RGB, RGB, RGB] | None = None,
    ) -> None:
        kx1 = pad_x + idx * (kpi_w + kpi_gap)
        kx2 = kx1 + kpi_w
        ky1 = kpi_top
        ky2 = kpi_top + kpi_h
        draw.rounded_rectangle([kx1, ky1, kx2, ky2], radius=16, fill=BG_CARD, outline=BORDER, width=2)
        if accent is not None:
            draw.rounded_rectangle([kx1 + 2, ky1 + 16, kx1 + 8, ky2 - 16], radius=3, fill=accent)

        tx = kx1 + 26
        _draw_text_vcenter(draw, tx, ky1 + 38, title, _get_font("sans_bold", 18), TEXT_MUTED, anchor_x="l")
        if badge is not None:
            b_txt, b_bg, b_bd, b_fg = badge
            b_font = _get_font("mono_bold", 17)
            bw = int(math.ceil(draw.textlength(b_txt, font=b_font))) + 24
            _draw_pill(draw, kx2 - 20 - bw, ky1 + 20, b_txt, b_font, bg=b_bg, border=b_bd, fg=b_fg, pad_x=12, height=34, radius=7)

        v_font, v_fitted = _fit_font_and_text(draw, value, "mono_bold", 48, 34, kpi_w - 50)
        _draw_text_vcenter(draw, tx, ky1 + 108, v_fitted, v_font, val_color, anchor_x="l")
        s_font = _get_font("mono_reg", 19)
        _draw_text_vcenter(draw, tx, ky1 + 168, _truncate_to_width(draw, sub, s_font, kpi_w - 50), s_font, TEXT_MUTED, anchor_x="l")

    # KPI 1: Events Analyzed
    _macro_kpi_card(
        0,
        "EVENTS ANALYZED",
        str(total_events),
        TEXT_PRIMARY,
        f"{avg_vix_str} · {raw_event_type}",
    )

    # KPI 2: Avg Abs Move (% or bps)
    avg_abs_str = _fmt_abs_pm(avg_abs_val, u_suf, u_dec)
    med_str = _fmt_signed(med_move_val, u_suf, u_dec)
    _macro_kpi_card(
        1,
        "AVG ABS MOVE (BPS)" if is_bps else "AVG ABS MOVE",
        avg_abs_str,
        AMBER,
        f"Median Day-1: {med_str}",
        accent=AMBER,
    )

    # KPI 3: Avg Day-1 Move + Up % badge
    avg_move_str = _fmt_signed(avg_move_val, u_suf, u_dec)
    avg_move_col = (
        EMERALD
        if (avg_move_val is not None and float(avg_move_val) > 0)
        else (ROSE if (avg_move_val is not None and float(avg_move_val) < 0) else TEXT_PRIMARY)
    )
    if up_rate_val is not None:
        up_f = float(up_rate_val)
        up_badge_col = EMERALD if up_f >= 55.0 else (ROSE if up_f <= 45.0 else AMBER)
        up_badge: tuple[str, RGB, RGB, RGB] | None = (
            f"UP {up_f:.0f}%",
            _blend(up_badge_col, BG_CARD, 0.16),
            _blend(up_badge_col, BG_CARD, 0.55),
            up_badge_col,
        )
    else:
        up_badge = None
    up_sub = (
        f"{up_count}/{len(events)} {'yields up' if is_bps else 'green closes'}"
        if events
        else "0 events matched"
    )
    _macro_kpi_card(
        2,
        "AVG DAY-1 MOVE",
        avg_move_str,
        avg_move_col,
        up_sub,
        badge=up_badge,
    )

    # KPI 4: Avg 5D Drift
    drift_str = _fmt_signed(drift_5d_val, u_suf, u_dec)
    drift_col = (
        EMERALD
        if (drift_5d_val is not None and float(drift_5d_val) > 0)
        else (ROSE if (drift_5d_val is not None and float(drift_5d_val) < 0) else TEXT_PRIMARY)
    )
    _macro_kpi_card(
        3,
        "AVG 5D DRIFT",
        drift_str,
        drift_col,
        "Post-Release T0 → T+5 Close",
    )

    # --- Full-Width Historical Release Day-1 Reaction Bar Chart (y = 456..1248) ---
    chart_top = 456
    chart_bot = 1248
    chart_x1 = pad_x
    chart_x2 = CARD_WIDTH - pad_x

    draw.rounded_rectangle(
        [chart_x1, chart_top, chart_x2, chart_bot],
        radius=16,
        fill=BG_CARD,
        outline=BORDER,
        width=2,
    )
    _draw_top_rounded_header(draw, chart_x1 + 1, chart_top + 1, chart_x2 - 1, chart_top + 68, 15, BG_ELEVATED, BORDER)

    unit_hdr = "(bps)" if is_bps else "(%)"
    _draw_text_vcenter(
        draw,
        chart_x1 + 26,
        chart_top + 35,
        f"HISTORICAL RELEASE DAY-1 REACTION · {raw_event_type} × {raw_asset} {unit_hdr}",
        _get_font("sans_bold", 21),
        TEXT_PRIMARY,
        anchor_x="l",
    )
    if total_events > len(chart_events_recent):
        chart_meta = f"Latest {len(chart_events_recent)} of {total_events} Releases · Close-to-Close"
    else:
        chart_meta = f"Last {len(chart_events_recent)} Releases · Close-to-Close"
    _draw_text_vcenter(
        draw,
        chart_x2 - 26,
        chart_top + 35,
        chart_meta,
        _get_font("mono_reg", 19),
        TEXT_MUTED,
        anchor_x="r",
    )

    _draw_macro_bar_chart(
        draw,
        (chart_x1 + 16, chart_top + 78, chart_x2 - 16, chart_bot - 14),
        chart_events_chrono,
        is_bps=is_bps,
    )
    draw.rounded_rectangle([chart_x1, chart_top, chart_x2, chart_bot], radius=16, outline=BORDER, width=2)

    _draw_footer(draw, "Macro calendar & market reaction analytics · Not financial advice")
    return _encode_png(img)
