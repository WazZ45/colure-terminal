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
import hashlib
from io import BytesIO
import math
from pathlib import Path
import re
from typing import Any, Literal

from PIL import Image, ImageDraw, ImageFont

from app.api.v1.logos import _FALLBACK_PALETTE, get_cached_logo_png_bytes, prefetch_logo_pngs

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


_TR_MONTHS: tuple[str, ...] = (
    "",
    "Oca",
    "Şub",
    "Mar",
    "Nis",
    "May",
    "Haz",
    "Tem",
    "Ağu",
    "Eyl",
    "Eki",
    "Kas",
    "Ara",
)

_TR_MACRO_NAMES: dict[str, str] = {
    "FOMC": "Fed Faiz Kararı (FOMC)",
    "CPI": "ABD Tüketici Enflasyonu (TÜFE)",
    "NFP": "ABD Tarım Dışı İstihdam (NFP)",
    "PCE": "ABD PCE Fiyat Endeksi",
}

_TR_VIX_REGIMES: dict[str, str] = {
    "low": "Düşük",
    "normal": "Normal",
    "elevated": "Yüksekçe",
    "high": "Yüksek",
}


def _normalize_card_lang(lang: str | None) -> Literal["en", "tr"]:
    return "tr" if str(lang or "").strip().lower() == "tr" else "en"


def _na_str(lang: str) -> str:
    return "—" if _normalize_card_lang(lang) == "tr" else "N/A"


def _short_date(date_str: str, lang: str = "en") -> str:
    try:
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        if _normalize_card_lang(lang) == "tr":
            return f"{_TR_MONTHS[dt.month]} '{dt.strftime('%y')}"
        return dt.strftime("%b '%y")
    except (TypeError, ValueError):
        return str(date_str)[:10]


def _fmt_signed(val: float | None, suffix: str = "%", decimals: int = 1, *, na: str = "N/A") -> str:
    if val is None:
        return na
    num = float(val)
    sign = "+" if num > 0 else ""
    return f"{sign}{num:.{decimals}f}{suffix}"


def _fmt_abs_pm(val: float | None, suffix: str = "%", decimals: int = 2, *, na: str = "N/A") -> str:
    if val is None:
        return na
    return f"±{abs(float(val)):.{decimals}f}{suffix}"


def _fmt_pct_int(val: float | None, *, na: str = "N/A") -> str:
    if val is None:
        return na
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
    title_color: RGB = TEXT_PRIMARY,
) -> float:
    """Draw clean typographic 'colure.' wordmark; returns right x."""
    _ = (badge_w, ct_size)
    font_brand = _get_font("sans_bold", max(title_size + 10, 30))
    label_text = "colure."
    _draw_text_vcenter(draw, x, y + badge_h / 2.0, label_text, font_brand, title_color, anchor_x="l")
    return x + draw.textlength(label_text, font=font_brand)


def _draw_footer(draw: ImageDraw.ImageDraw, left_note: str) -> None:
    pad_x = 56
    y_line = CARD_HEIGHT - 74
    cy = CARD_HEIGHT - 38
    draw.line([(pad_x, y_line), (CARD_WIDTH - pad_x, y_line)], fill=GRID_LINE, width=2)

    font_left = _get_font("sans_reg", 21)
    _draw_text_vcenter(draw, pad_x, cy, left_note, font_left, TEXT_DIM, anchor_x="l")

    # Right-aligned clean typographic wordmark
    font_brand = _get_font("sans_bold", 26)
    brand_txt = "colure."
    _draw_text_vcenter(draw, CARD_WIDTH - pad_x, cy, brand_txt, font_brand, TEXT_MUTED, anchor_x="r")


def _encode_png(img: Image.Image) -> bytes:
    buf = BytesIO()
    img.save(buf, format="PNG", compress_level=3)
    return buf.getvalue()


def _hex_to_rgb(hex_str: str) -> RGB:
    cleaned = hex_str.strip().lstrip("#")
    if len(cleaned) != 6:
        return TEXT_SECONDARY
    try:
        return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))
    except ValueError:
        return TEXT_SECONDARY


def _get_card_palette(theme: str = "light") -> dict[str, RGB]:
    is_dark = str(theme or "light").strip().lower() == "dark"
    if is_dark:
        return {
            "is_dark": (1, 1, 1),
            "bg": (11, 16, 27),
            "surface": (17, 24, 39),
            "plot_bg": (14, 20, 34),
            "divider": (35, 48, 70),
            "grid": (26, 36, 54),
            "zero": (74, 92, 122),
            "ink": (241, 245, 249),
            "secondary": (148, 163, 184),
            "muted": (110, 128, 155),
            "dim": (86, 102, 128),
            "pos": (38, 184, 130),
            "neg": (224, 82, 104),
            "amber": (245, 158, 11),
            "iv_band": _blend((245, 158, 11), (11, 16, 27), 0.09),
            "logo_tile": (246, 248, 251),
            "logo_border": (45, 58, 82),
        }
    return {
        "is_dark": (0, 0, 0),
        "bg": (255, 255, 255),
        "surface": (248, 250, 252),
        "plot_bg": (250, 251, 253),
        "divider": (226, 232, 240),
        "grid": (237, 242, 247),
        "zero": (148, 163, 184),
        "ink": (15, 23, 42),
        "secondary": (71, 85, 105),
        "muted": (100, 116, 139),
        "dim": (148, 163, 184),
        "pos": (5, 150, 105),
        "neg": (225, 29, 72),
        "amber": (217, 119, 6),
        "iv_band": _blend((245, 158, 11), (255, 255, 255), 0.10),
        "logo_tile": (248, 250, 252),
        "logo_border": (226, 232, 240),
    }


def _draw_editorial_footer(
    draw: ImageDraw.ImageDraw,
    left_note: str,
    pal: dict[str, RGB],
    *,
    show_brand: bool = True,
) -> None:
    pad_x = 96
    y_line = 1234
    cy = 1274
    draw.line([(pad_x, y_line), (CARD_WIDTH - pad_x, y_line)], fill=pal["divider"], width=2)
    _draw_text_vcenter(draw, pad_x, cy, left_note, _get_font("sans_reg", 21), pal["muted"], anchor_x="l")
    if show_brand:
        _draw_text_vcenter(draw, CARD_WIDTH - pad_x, cy, "colure.", _get_font("sans_bold", 32), pal["ink"], anchor_x="r")


def _draw_company_logo(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    ticker: str,
    x: int,
    y: int,
    size: int,
    radius: int,
    *,
    logo_png: bytes | None = None,
    palette: dict[str, RGB] | None = None,
) -> None:
    """Composite a crisp anti-aliased rounded company logo PNG onto `img`, or a monogram fallback."""
    pal = palette or _get_card_palette("dark")
    is_dark = pal["is_dark"][0] == 1
    sym = str(ticker or "?").strip().upper() or "?"
    tile_rgb = pal["logo_tile"]
    border_rgb = pal["logo_border"]

    if logo_png:
        try:
            with Image.open(BytesIO(logo_png)) as raw_logo:
                logo_rgba = raw_logo.convert("RGBA")
                tile = Image.new("RGBA", (size, size), (tile_rgb[0], tile_rgb[1], tile_rgb[2], 255))
                pad = max(5, size // 9)
                max_inner = max(8, size - pad * 2)
                logo_rgba.thumbnail((max_inner, max_inner), Image.Resampling.LANCZOS)
                paste_x = (size - logo_rgba.width) // 2
                paste_y = (size - logo_rgba.height) // 2
                tile.paste(logo_rgba, (paste_x, paste_y), logo_rgba)

                mask_hi = Image.new("L", (size * 2, size * 2), 0)
                ImageDraw.Draw(mask_hi).rounded_rectangle(
                    [0, 0, size * 2 - 1, size * 2 - 1],
                    radius=radius * 2,
                    fill=255,
                )
                mask = mask_hi.resize((size, size), Image.Resampling.LANCZOS)
                img.paste(tile.convert("RGB"), (x, y), mask)
                draw.rounded_rectangle(
                    [x, y, x + size - 1, y + size - 1],
                    radius=radius,
                    outline=border_rgb,
                    width=2,
                )
                return
        except Exception:
            pass

    digest = hashlib.sha256(sym.encode("ascii", errors="ignore")).digest()
    fg_hex, bg_hex = _FALLBACK_PALETTE[digest[0] % len(_FALLBACK_PALETTE)]
    fg_rgb = _hex_to_rgb(fg_hex)
    bg_rgb = _blend(fg_rgb, pal["surface"], 0.22) if is_dark else _hex_to_rgb(bg_hex)
    bd_rgb = _blend(fg_rgb, pal["divider"], 0.45) if is_dark else _blend(fg_rgb, bg_rgb, 0.18)
    draw.rounded_rectangle(
        [x, y, x + size - 1, y + size - 1],
        radius=radius,
        fill=bg_rgb,
        outline=bd_rgb,
        width=2,
    )
    label = sym[:4]
    if len(label) <= 2:
        f_sz = max(16, int(size * 0.36))
    elif len(label) == 3:
        f_sz = max(14, int(size * 0.29))
    else:
        f_sz = max(12, int(size * 0.23))
    _draw_text_vcenter(
        draw,
        x + size / 2.0,
        y + size / 2.0,
        label,
        _get_font("mono_bold", f_sz),
        fg_rgb,
        anchor_x="m",
    )


def _fmt_editorial_date(iso: str | None, lang: str = "en") -> str:
    if not iso or iso == "TBD":
        return ""
    try:
        dt = datetime.strptime(str(iso), "%Y-%m-%d")
        if _normalize_card_lang(lang) == "tr":
            return f"{dt.day} {_TR_MONTHS[dt.month]} {dt.year}"
        return dt.strftime("%b %d, %Y")
    except ValueError:
        return str(iso)


# ---------------------------------------------------------------------------
# 1. Earnings Memory Card Renderer (2400 x 1350 · Clean Editorial Print)
# ---------------------------------------------------------------------------


def _draw_earnings_bar_chart(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    events_chrono: list[dict[str, Any]],
    implied_move: float | None,
    *,
    palette: dict[str, RGB] | None = None,
    lang: str = "en",
) -> None:
    clean_lang = _normalize_card_lang(lang)
    is_tr = clean_lang == "tr"
    pal = palette or _get_card_palette("light")
    x1, y1, x2, y2 = box
    if not events_chrono:
        empty_txt = "Geçmiş bilanço verisi bulunamadı" if is_tr else "No historical earnings events available"
        _draw_text_vcenter(
            draw,
            (x1 + x2) / 2.0,
            (y1 + y2) / 2.0,
            empty_txt,
            _get_font("sans_reg", 30),
            pal["muted"],
            anchor_x="m",
        )
        return

    pad_l = 96
    pad_r = 166 if (implied_move is not None and implied_move > 0) else 24
    pad_t = 44
    pad_b = 62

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
    y_lim = max(step * 2.0, math.ceil((max_abs * 1.16) / step) * step)

    def y_of(v: float) -> float:
        return plot_t + (y_lim - v) / (2.0 * y_lim) * plot_h

    zero_y = y_of(0.0)

    # Soft implied-move expected band underneath gridlines and bars
    if implied_move is not None and implied_move > 0:
        draw.rectangle(
            [plot_l, y_of(implied_move), plot_r, y_of(-implied_move)],
            fill=pal["iv_band"],
        )

    # Clean horizontal gridlines + crisp zero axis
    font_y = _get_font("mono_reg", 21)
    tick_count = int(round(y_lim / step))
    for k in range(-tick_count, tick_count + 1):
        tick = k * step
        yy = y_of(tick)
        is_zero = k == 0
        draw.line(
            [(plot_l, yy), (plot_r, yy)],
            fill=pal["zero"] if is_zero else pal["grid"],
            width=3 if is_zero else 2,
        )
        lbl = "0%" if is_zero else f"{int(round(tick)):+d}%"
        _draw_text_vcenter(draw, plot_l - 20, yy, lbl, font_y, pal["muted"], anchor_x="r")

    # Dashed implied move bounds + right-edge labels
    if implied_move is not None and implied_move > 0:
        y_top = y_of(implied_move)
        y_bot = y_of(-implied_move)
        _draw_dashed_hline(draw, plot_l, plot_r, y_top, pal["amber"], width=3, dash=14, gap=10)
        _draw_dashed_hline(draw, plot_l, plot_r, y_bot, pal["amber"], width=3, dash=14, gap=10)
        font_iv = _get_font("mono_bold", 22)
        _draw_text_vcenter(draw, plot_r + 18, y_top, f"+{implied_move:.1f}% IV", font_iv, pal["amber"], anchor_x="l")
        _draw_text_vcenter(draw, plot_r + 18, y_bot, f"-{implied_move:.1f}% IV", font_iv, pal["amber"], anchor_x="l")

    n = len(events_chrono)
    slot_w = plot_w / n
    bar_w = min(104.0, max(28.0, slot_w * 0.60))
    peak_idx = max(range(n), key=lambda idx: abs(values[idx])) if n >= 4 else -1

    val_font_size = 20 if n >= 15 else (23 if n >= 11 else 25)
    font_val = _get_font("mono_bold", val_font_size)
    x_font_size = 18 if n >= 15 else (21 if n >= 11 else 22)
    font_x = _get_font("sans_reg", x_font_size)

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
        if by2 - by1 < 6.0:
            if v >= 0:
                by1 = zero_y - 6.0
                by2 = zero_y
            else:
                by1 = zero_y
                by2 = zero_y + 6.0

        is_pos = v >= 0
        exceeds = implied_move is not None and abs(v) > implied_move
        base_col = pal["pos"] if is_pos else pal["neg"]
        fill_col = base_col if (exceeds or i == peak_idx or implied_move is None) else _blend(base_col, pal["bg"], 0.78)

        corners = (True, True, False, False) if is_pos else (False, False, True, True)
        rad = min(8, int(bar_w / 4), max(2, int((by2 - by1) / 2)))
        draw.rounded_rectangle(
            [bx1, by1, bx2, by2],
            radius=rad,
            fill=fill_col,
            corners=corners,
        )

        # Clean tabular value label above/below bar
        val_disp = 0.0 if abs(round(v, 1)) == 0.0 else v
        val_txt = "0.0%" if val_disp == 0.0 else f"{val_disp:+.1f}%"
        ly = (by1 - 24.0) if is_pos else (by2 + 24.0)
        ly = max(y1 + 18.0, min(plot_b - 10.0, ly))
        _draw_text_vcenter(
            draw,
            cx,
            ly,
            val_txt,
            font_val,
            pal["muted"] if val_disp == 0.0 else base_col,
            anchor_x="m",
            stroke_width=4,
            stroke_fill=pal["bg"],
        )

        if i in labeled_x:
            q_lbl = _short_date(str(ev.get("earnings_date") or ""), lang=clean_lang)
            _draw_text_vcenter(draw, cx, plot_b + 34.0, q_lbl, font_x, pal["secondary"], anchor_x="m")


_SEC_COMPANY_SUFFIX_RE = re.compile(
    r"(?:\s*[/\\](?:AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|"
    r"MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|PR|RI|SC|SD|TN|TX|UT|VT|VA|WA|"
    r"WV|WI|WY|FI|CN|UK|BM|IE|CH|NL|LU|SG|HK|JP|AU|MX|BR|CL|ON|BC|QC|AB|NS|NB|NEW|OLD)"
    r"[/\\]?)+\s*$",
    re.IGNORECASE,
)


def _clean_company_name(raw: object) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    cleaned = _SEC_COMPANY_SUFFIX_RE.sub("", text).rstrip(", ").strip()
    return cleaned or text


def render_earnings_card_png_pillow(
    report: Mapping[str, Any] | Any,
    *,
    theme: str = "light",
    lang: str = "en",
) -> bytes:
    """Render a calm, Swiss-editorial 2400x1350 Earnings Memory PNG card (light/dark, EN/TR)."""
    clean_lang = _normalize_card_lang(lang)
    is_tr = clean_lang == "tr"
    na = _na_str(clean_lang)
    pal = _get_card_palette(theme)
    data = _normalize_report(report)
    raw_ticker = str(data.get("ticker") or na).strip().upper()
    company_name = _clean_company_name(data.get("company_name"))
    spot = data.get("spot_price")
    spot_f = float(spot) if spot is not None else None
    spot_str = f"${spot_f:,.2f}" if spot_f is not None else na
    as_of = str(data.get("as_of") or na).strip()

    s: dict[str, Any] = dict(data.get("summary") or {})
    opt: dict[str, Any] = dict(data.get("options_implied") or {})
    events: list[dict[str, Any]] = list(data.get("events") or [])
    events_chrono = list(reversed(events))

    pure_iv_move = opt.get("pure_earnings_implied_move_pct")
    total_iv_move = opt.get("total_expiry_implied_move_pct")
    display_implied = pure_iv_move if pure_iv_move is not None else total_iv_move
    display_implied_f = float(display_implied) if display_implied is not None else None
    if is_tr:
        implied_title = "SAF BEKLENEN HAREKET" if pure_iv_move is not None else "BEKLENEN HAREKET"
    else:
        implied_title = "PURE IMPLIED MOVE" if pure_iv_move is not None else "IMPLIED MOVE"

    next_earn_raw = str(opt.get("next_earnings_date") or "").strip()
    next_earn_fmt = _fmt_editorial_date(next_earn_raw, lang=clean_lang)
    val_tag = str(opt.get("valuation_vs_history") or "N/A")

    avg_real = s.get("avg_realized_move_pct")
    avg_real_f = float(avg_real) if avg_real is not None else None
    med_real = s.get("median_realized_move_pct")
    peak_v = max((abs(float(e.get("day1_move_pct") or 0.0)) for e in events), default=None)

    n = len(events)
    up_days = sum(1 for e in events if float(e.get("day1_move_pct") or 0.0) > 0)
    up_pct = round(up_days / n * 100) if n else 0
    exceed_count = (
        sum(1 for e in events if abs(float(e.get("day1_move_pct") or 0.0)) > display_implied_f)
        if display_implied_f is not None
        else 0
    )
    exceed_pct = round(exceed_count / n * 100) if n else 0

    logo_png = get_cached_logo_png_bytes(raw_ticker)

    img = Image.new("RGB", (CARD_WIDTH, CARD_HEIGHT), pal["bg"])
    draw = ImageDraw.Draw(img)

    pad_x = 96
    content_right = CARD_WIDTH - pad_x

    # --- 1. Flat Masthead (y = 68..218) ---
    as_of_lbl = f"Veri: {as_of}" if is_tr else f"As of {as_of}"
    _draw_company_logo(img, draw, raw_ticker, pad_x, 76, 84, 20, logo_png=logo_png, palette=pal)

    f_spot = _get_font("mono_bold", 58)
    f_asof = _get_font("mono_reg", 21)
    right_col_w = max(draw.textlength(spot_str, font=f_spot), draw.textlength(as_of_lbl, font=f_asof)) + 40
    _draw_text_vcenter(draw, content_right, 98, spot_str, f_spot, pal["ink"], anchor_x="r")
    _draw_text_vcenter(draw, content_right, 148, as_of_lbl, f_asof, pal["muted"], anchor_x="r")

    tx = pad_x + 108
    f_sym = _get_font("sans_bold", 62)
    _draw_text_vcenter(draw, tx, 98, raw_ticker, f_sym, pal["ink"], anchor_x="l")
    sym_w = draw.textlength(raw_ticker, font=f_sym)

    if company_name:
        avail_name_w = content_right - right_col_w - (tx + sym_w + 26)
        if avail_name_w > 140:
            f_comp = _get_font("sans_reg", 29)
            _draw_text_vcenter(
                draw,
                tx + sym_w + 26,
                104,
                _truncate_to_width(draw, company_name, f_comp, avail_name_w),
                f_comp,
                pal["secondary"],
                anchor_x="l",
            )

    sub_parts: list[str] = []
    if next_earn_fmt:
        sub_parts.append(f"Sonraki bilanço {next_earn_fmt}" if is_tr else f"Next earnings {next_earn_fmt}")
    if is_tr:
        sub_parts.append(f"{n} çeyrek analizi" if n else "Geçmiş bilanço tepkileri")
    else:
        sub_parts.append(f"{n} quarters analyzed" if n else "Earnings reaction history")
    _draw_text_vcenter(
        draw,
        tx,
        150,
        "  ·  ".join(sub_parts),
        _get_font("sans_reg", 22),
        pal["muted"],
        anchor_x="l",
    )

    draw.line([(pad_x, 218), (content_right, 218)], fill=pal["divider"], width=2)

    # --- 2. Four Flat Headline Metrics Directly on Canvas (y = 248..396) ---
    col_w = (CARD_WIDTH - 2 * pad_x) / 4.0

    # Col 1: Implied Move
    if display_implied_f is not None:
        m1_val = f"±{display_implied_f:.1f}%"
        m1_col = pal["amber"]
        if avg_real_f is not None and avg_real_f > 0:
            prem = ((display_implied_f - avg_real_f) / avg_real_f) * 100.0
            if val_tag == "Rich":
                m1_sub = f"Geçmiş ort. üstü ({prem:+.0f}%)" if is_tr else f"Above hist. avg ({prem:+.0f}%)"
                m1_sub_col = pal["neg"]
            elif val_tag == "Cheap":
                m1_sub = f"Geçmiş ort. altı ({prem:+.0f}%)" if is_tr else f"Below hist. avg ({prem:+.0f}%)"
                m1_sub_col = pal["pos"]
            else:
                m1_sub = f"Geçmişle uyumlu ({prem:+.0f}%)" if is_tr else f"In line w/ history ({prem:+.0f}%)"
                m1_sub_col = pal["muted"]
        else:
            m1_sub = "Opsiyon kaynaklı beklenen hareket" if is_tr else "Options-implied earnings move"
            m1_sub_col = pal["muted"]
    else:
        m1_val = na
        m1_col = pal["dim"]
        m1_sub = "Opsiyon zinciri bulunamadı" if is_tr else "Options chain unavailable"
        m1_sub_col = pal["muted"]

    # Col 2: Avg Realized Move
    m2_val = f"±{avg_real_f:.1f}%" if avg_real_f is not None else na
    m2_sub_parts: list[str] = []
    if med_real is not None:
        m2_sub_parts.append(f"Medyan ±{float(med_real):.1f}%" if is_tr else f"Median ±{float(med_real):.1f}%")
    if peak_v is not None:
        m2_sub_parts.append(f"Zirve ±{peak_v:.1f}%" if is_tr else f"Peak ±{peak_v:.1f}%")
    m2_sub = "  ·  ".join(m2_sub_parts) if m2_sub_parts else ("Gerçekleşen hareket yok" if is_tr else "No realized moves")

    # Col 3: Exceeded Implied (or EPS Beat Rate)
    beat_val = s.get("eps_beat_rate_pct")
    if is_tr:
        beat_txt = f"%{float(beat_val):.0f} EPS üstü" if beat_val is not None else ""
    else:
        beat_txt = f"{float(beat_val):.0f}% EPS beat" if beat_val is not None else ""
    if display_implied_f is not None and n > 0:
        m3_lbl = "BEKLENTİYİ AŞMA" if is_tr else "EXCEEDED IMPLIED"
        m3_val = f"%{exceed_pct}" if is_tr else f"{exceed_pct}%"
        if is_tr:
            m3_sub = f"{exceed_count}/{n} çeyrek" + (f"  ·  {beat_txt}" if beat_txt else "")
        else:
            m3_sub = f"{exceed_count} of {n} quarters" + (f"  ·  {beat_txt}" if beat_txt else "")
    else:
        m3_lbl = "EPS BAŞARI ORANI" if is_tr else "EPS BEAT RATE"
        if beat_val is not None:
            m3_val = f"%{float(beat_val):.0f}" if is_tr else f"{float(beat_val):.0f}%"
        else:
            m3_val = na
        if n:
            m3_sub = f"Pozitif %{up_pct} ({up_days}/{n})" if is_tr else f"Up rate {up_pct}% ({up_days}/{n})"
        else:
            m3_sub = "Çeyreklik veri yok" if is_tr else "No quarterly history"

    # Col 4: Avg 5D Drift
    d5_val = s.get("avg_drift_5d_pct")
    d20_val = s.get("avg_drift_20d_pct")
    m4_val = _fmt_signed(d5_val, "%", 1, na=na)
    m4_col = (
        pal["pos"]
        if (d5_val is not None and float(d5_val) > 0)
        else (pal["neg"] if (d5_val is not None and float(d5_val) < 0) else pal["ink"])
    )
    m4_sub_parts: list[str] = []
    if d20_val is not None:
        m4_sub_parts.append(f"20G {_fmt_signed(d20_val, '%', 1, na=na)}" if is_tr else f"20D {_fmt_signed(d20_val, '%', 1, na=na)}")
    if n:
        m4_sub_parts.append(f"Pozitif %{up_pct}" if is_tr else f"Up {up_pct}%")
    m4_sub = "  ·  ".join(m4_sub_parts) if m4_sub_parts else ("Bilanço sonrası seyir" if is_tr else "Post-earnings drift")

    metrics = [
        (implied_title, m1_val, m1_col, m1_sub, m1_sub_col),
        ("ORT. GERÇEKLEŞEN" if is_tr else "AVG REALIZED MOVE", m2_val, pal["ink"], m2_sub, pal["muted"]),
        (m3_lbl, m3_val, pal["ink"], m3_sub, pal["muted"]),
        ("ORT. 5G SEYİR" if is_tr else "AVG 5D DRIFT", m4_val, m4_col, m4_sub, pal["muted"]),
    ]
    for i, (lbl, val, vcol, sub, scol) in enumerate(metrics):
        mx = pad_x + i * col_w + (36 if i > 0 else 0)
        if i > 0:
            vx = pad_x + i * col_w
            draw.line([(vx, 260), (vx, 384)], fill=pal["divider"], width=2)
        _draw_text_vcenter(draw, mx, 270, lbl, _get_font("sans_bold", 18), pal["muted"], anchor_x="l")
        _draw_text_vcenter(draw, mx, 326, val, _get_font("mono_bold", 58), vcol, anchor_x="l")
        _draw_text_vcenter(
            draw,
            mx,
            378,
            _truncate_to_width(draw, sub, _get_font("sans_reg", 20), col_w - 48),
            _get_font("sans_reg", 20),
            scol,
            anchor_x="l",
        )

    draw.line([(pad_x, 414), (content_right, 414)], fill=pal["divider"], width=2)

    # --- 3. Full-Width Hero Historical Day-1 Earnings Bar Chart (y = 446..1208) ---
    _draw_text_vcenter(
        draw,
        pad_x,
        470,
        "Geçmiş 1. Gün Bilanço Tepkileri" if is_tr else "Historical Day-1 Earnings Moves",
        _get_font("sans_bold", 29),
        pal["ink"],
        anchor_x="l",
    )

    f_leg = _get_font("sans_reg", 20)
    lx = content_right
    if display_implied_f is not None and display_implied_f > 0:
        leg_iv = f"±{display_implied_f:.1f}% Beklenen" if is_tr else f"±{display_implied_f:.1f}% Implied Move"
        _draw_text_vcenter(draw, lx, 470, leg_iv, f_leg, pal["secondary"], anchor_x="r")
        lx -= draw.textlength(leg_iv, font=f_leg) + 12
        draw.line([(lx - 26, 470), (lx, 470)], fill=pal["amber"], width=4)
        lx -= 54
    neg_lbl = "Negatif" if is_tr else "Negative"
    pos_lbl = "Pozitif" if is_tr else "Positive"
    _draw_text_vcenter(draw, lx, 470, neg_lbl, f_leg, pal["secondary"], anchor_x="r")
    lx -= draw.textlength(neg_lbl, font=f_leg) + 10
    draw.ellipse([lx - 14, 463, lx, 477], fill=pal["neg"])
    lx -= 40
    _draw_text_vcenter(draw, lx, 470, pos_lbl, f_leg, pal["secondary"], anchor_x="r")
    lx -= draw.textlength(pos_lbl, font=f_leg) + 10
    draw.ellipse([lx - 14, 463, lx, 477], fill=pal["pos"])

    _draw_earnings_bar_chart(
        draw,
        (pad_x, 512, content_right, 1204),
        events_chrono,
        display_implied_f,
        palette=pal,
        lang=clean_lang,
    )

    # --- 4. Quiet Editorial Footer ---
    footer_note = (
        f"colureterminal.com/earnings/{raw_ticker}  ·  Geçmiş bilanço tepkisi ve opsiyon beklentisi  ·  Yatırım tavsiyesi değildir"
        if is_tr
        else f"colureterminal.com/earnings/{raw_ticker}  ·  Historical earnings reaction & Black-Scholes implied move  ·  Not investment advice"
    )
    _draw_editorial_footer(draw, footer_note, pal)
    return _encode_png(img)


# ---------------------------------------------------------------------------
# 2. Macro Catalyst Backtest Card Renderer (2400 x 1350 · Clean Editorial Print)
# ---------------------------------------------------------------------------


def _draw_macro_bar_chart(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    events_chrono: list[dict[str, Any]],
    *,
    is_bps: bool,
    palette: dict[str, RGB] | None = None,
    lang: str = "en",
) -> None:
    clean_lang = _normalize_card_lang(lang)
    is_tr = clean_lang == "tr"
    pal = palette or _get_card_palette("light")
    x1, y1, x2, y2 = box
    if not events_chrono:
        empty_txt = (
            "Seçilen filtreyle eşleşen makro veri bulunamadı"
            if is_tr
            else "No historical macro events match the selected filter"
        )
        _draw_text_vcenter(
            draw,
            (x1 + x2) / 2.0,
            (y1 + y2) / 2.0,
            empty_txt,
            _get_font("sans_reg", 30),
            pal["muted"],
            anchor_x="m",
        )
        return

    pad_l = 128 if is_bps else 96
    pad_r = 28
    pad_t = 44
    pad_b = 62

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

    # Clean horizontal gridlines & crisp zero axis
    font_y = _get_font("mono_reg", 21)
    tick_count = int(round(y_lim / step))
    for k in range(-tick_count, tick_count + 1):
        tick = k * step
        yy = y_of(tick)
        is_zero = k == 0
        draw.line(
            [(plot_l, yy), (plot_r, yy)],
            fill=pal["zero"] if is_zero else pal["grid"],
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
        _draw_text_vcenter(draw, plot_l - 20, yy, lbl, font_y, pal["muted"], anchor_x="r")

    n = len(events_chrono)
    slot_w = plot_w / n
    bar_w = min(92.0, max(28.0, slot_w * 0.60))
    peak_idx = max(range(n), key=lambda idx: abs(values[idx])) if n >= 4 else -1

    # Fit value labels cleanly inside each bar slot without collisions
    sample_lbl = f"{max_abs:+.1f} bps" if is_bps else f"{max_abs:+.1f}%"
    val_size = 23 if n <= 12 else 21
    while val_size > 15 and draw.textlength(sample_lbl, font=_get_font("mono_bold", val_size)) > slot_w - 8:
        val_size -= 1
    font_val = _get_font("mono_bold", val_size)
    font_date = _get_font("sans_reg", 21 if n <= 12 else 18)

    for i, ev in enumerate(events_chrono):
        v = values[i]
        cx = plot_l + (i + 0.5) * slot_w
        bx1 = cx - bar_w / 2.0
        bx2 = cx + bar_w / 2.0
        yv = y_of(v)
        by1 = min(yv, zero_y)
        by2 = max(yv, zero_y)
        if by2 - by1 < 6.0:
            if v >= 0:
                by1 = zero_y - 6.0
                by2 = zero_y
            else:
                by1 = zero_y
                by2 = zero_y + 6.0

        is_pos = v >= 0
        base_col = pal["pos"] if is_pos else pal["neg"]
        fill_col = base_col if (i == peak_idx or i == n - 1) else _blend(base_col, pal["bg"], 0.80)
        corners = (True, True, False, False) if is_pos else (False, False, True, True)
        rad = min(8, int(bar_w / 4), max(2, int((by2 - by1) / 2)))

        draw.rounded_rectangle(
            [bx1, by1, bx2, by2],
            radius=rad,
            fill=fill_col,
            corners=corners,
        )

        val_disp = 0.0 if abs(round(v, 1)) == 0.0 else v
        if is_bps:
            val_txt = "0.0 bps" if val_disp == 0.0 else f"{val_disp:+.1f} bps"
        else:
            val_txt = "0.0%" if val_disp == 0.0 else f"{val_disp:+.1f}%"
        ly = (by1 - 24.0) if is_pos else (by2 + 24.0)
        ly = max(y1 + 18.0, min(plot_b - 10.0, ly))
        _draw_text_vcenter(
            draw,
            cx,
            ly,
            val_txt,
            font_val,
            pal["muted"] if val_disp == 0.0 else base_col,
            anchor_x="m",
            stroke_width=4,
            stroke_fill=pal["bg"],
        )

        d_lbl = _short_date(str(ev.get("event_date") or ""), lang=clean_lang)
        _draw_text_vcenter(draw, cx, plot_b + 34.0, d_lbl, font_date, pal["secondary"], anchor_x="m")


def render_macro_card_png_pillow(
    report: Mapping[str, Any] | Any,
    *,
    theme: str = "light",
    lang: str = "en",
) -> bytes:
    """Render a calm, Swiss-editorial 2400x1350 Macro Catalyst PNG card (light/dark, EN/TR)."""
    from app.services.macro_card_renderer import _format_vix_regime

    clean_lang = _normalize_card_lang(lang)
    is_tr = clean_lang == "tr"
    na = _na_str(clean_lang)
    pal = _get_card_palette(theme)
    data = _normalize_report(report)
    raw_event_type = str(data.get("event_type") or "MACRO").strip().upper()
    raw_event_name = (
        _TR_MACRO_NAMES.get(raw_event_type, str(data.get("event_name") or raw_event_type).strip())
        if is_tr
        else str(data.get("event_name") or raw_event_type).strip()
    )
    raw_asset = str(data.get("asset") or "SPY").strip().upper()
    raw_as_of = str(data.get("as_of") or na).strip()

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
    if is_tr:
        avg_vix_str = f"Ort. T-1 VIX {sum(vix_samples) / len(vix_samples):.1f}" if vix_samples else "T-1 VIX —"
        regime_note = vix_pill_text if vix_pill_text is not None else "Tüm VIX rejimleri"
    else:
        avg_vix_str = f"Avg T-1 VIX {sum(vix_samples) / len(vix_samples):.1f}" if vix_samples else "T-1 VIX N/A"
        regime_note = vix_pill_text if vix_pill_text is not None else "All VIX regimes"

    img = Image.new("RGB", (CARD_WIDTH, CARD_HEIGHT), pal["bg"])
    draw = ImageDraw.Draw(img)

    pad_x = 96
    content_right = CARD_WIDTH - pad_x

    # --- 1. Flat Masthead (y = 68..218) ---
    f_asof = _get_font("mono_reg", 21)
    f_brand = _get_font("sans_bold", 38)
    asof_txt = f"Veri: {raw_as_of}" if is_tr else f"As of {raw_as_of}"
    right_col_w = max(draw.textlength("colure.", font=f_brand), draw.textlength(asof_txt, font=f_asof)) + 40
    _draw_text_vcenter(draw, content_right, 96, "colure.", f_brand, pal["ink"], anchor_x="r")
    _draw_text_vcenter(draw, content_right, 150, asof_txt, f_asof, pal["muted"], anchor_x="r")

    pair_title = f"{raw_event_type} × {raw_asset}"
    f_title = _get_font("sans_bold", 62)
    _draw_text_vcenter(draw, pad_x, 96, pair_title, f_title, pal["ink"], anchor_x="l")
    title_w = draw.textlength(pair_title, font=f_title)

    if raw_event_name and raw_event_name.upper() != raw_event_type:
        avail_name_w = content_right - right_col_w - (pad_x + title_w + 28)
        if avail_name_w > 140:
            f_ev = _get_font("sans_reg", 28)
            _draw_text_vcenter(
                draw,
                pad_x + title_w + 28,
                104,
                _truncate_to_width(draw, raw_event_name, f_ev, avail_name_w),
                f_ev,
                pal["secondary"],
                anchor_x="l",
            )

    rel_unit = f"{total_events} açıklama" if is_tr else f"{total_events} releases"
    sub_line = f"{regime_note}  ·  {avg_vix_str}  ·  {rel_unit}"
    _draw_text_vcenter(draw, pad_x, 150, sub_line, _get_font("sans_reg", 22), pal["muted"], anchor_x="l")

    draw.line([(pad_x, 218), (content_right, 218)], fill=pal["divider"], width=2)

    # --- 2. Four Flat Headline Metrics Directly on Canvas (y = 248..396) ---
    col_w = (CARD_WIDTH - 2 * pad_x) / 4.0

    if is_tr:
        m1_lbl = "ORT. MUTLAK HAREKET (BPS)" if is_bps else "ORT. MUTLAK HAREKET"
        m1_sub = f"Medyan {_fmt_signed(med_move_val, u_suf, u_dec, na=na)}  ·  {total_events} açıklama"
        m2_lbl = "ORT. 1. GÜN HAREKETİ"
        m2_sub = "Kapanıştan kapanışa tepki"
        m3_lbl = "FAİZ ARTIŞ ORANI" if is_bps else "POZİTİF ORAN"
        m3_val = f"%{float(up_rate_val):.0f}" if up_rate_val is not None else na
        if events:
            m3_sub = f"{up_count}/{len(events)} faiz artışı" if is_bps else f"{up_count}/{len(events)} pozitif kapanış"
        else:
            m3_sub = "Filtrede açıklama yok"
        m4_lbl = "ORT. 5G SEYİR"
        m4_sub = "Açıklama sonrası T0 → T+5 kapanış"
    else:
        m1_lbl = "AVG ABS MOVE (BPS)" if is_bps else "AVG ABS MOVE"
        m1_sub = f"Median {_fmt_signed(med_move_val, u_suf, u_dec, na=na)}  ·  {total_events} releases"
        m2_lbl = "AVG DAY-1 MOVE"
        m2_sub = "Close-to-close reaction"
        m3_lbl = "UP RATE"
        m3_val = _fmt_pct_int(up_rate_val, na=na)
        m3_sub = f"{up_count} of {len(events)} positive" if events else "No releases in filter"
        m4_lbl = "AVG 5D DRIFT"
        m4_sub = "Post-release T0 → T+5 close"

    m1_val = _fmt_abs_pm(avg_abs_val, u_suf, u_dec, na=na)
    m2_val = _fmt_signed(avg_move_val, u_suf, u_dec, na=na)
    m2_col = (
        pal["pos"]
        if (avg_move_val is not None and float(avg_move_val) > 0)
        else (pal["neg"] if (avg_move_val is not None and float(avg_move_val) < 0) else pal["ink"])
    )
    m4_val = _fmt_signed(drift_5d_val, u_suf, u_dec, na=na)
    m4_col = (
        pal["pos"]
        if (drift_5d_val is not None and float(drift_5d_val) > 0)
        else (pal["neg"] if (drift_5d_val is not None and float(drift_5d_val) < 0) else pal["ink"])
    )

    metrics = [
        (m1_lbl, m1_val, pal["amber"], m1_sub, pal["muted"]),
        (m2_lbl, m2_val, m2_col, m2_sub, pal["muted"]),
        (m3_lbl, m3_val, pal["ink"], m3_sub, pal["muted"]),
        (m4_lbl, m4_val, m4_col, m4_sub, pal["muted"]),
    ]
    for i, (lbl, val, vcol, sub, scol) in enumerate(metrics):
        mx = pad_x + i * col_w + (36 if i > 0 else 0)
        if i > 0:
            vx = pad_x + i * col_w
            draw.line([(vx, 260), (vx, 384)], fill=pal["divider"], width=2)
        _draw_text_vcenter(draw, mx, 270, lbl, _get_font("sans_bold", 18), pal["muted"], anchor_x="l")
        v_font, v_fitted = _fit_font_and_text(draw, val, "mono_bold", 58, 38, col_w - 48)
        _draw_text_vcenter(draw, mx, 326, v_fitted, v_font, vcol, anchor_x="l")
        _draw_text_vcenter(
            draw,
            mx,
            378,
            _truncate_to_width(draw, sub, _get_font("sans_reg", 20), col_w - 48),
            _get_font("sans_reg", 20),
            scol,
            anchor_x="l",
        )

    draw.line([(pad_x, 414), (content_right, 414)], fill=pal["divider"], width=2)

    # --- 3. Full-Width Hero Historical Macro Reaction Bar Chart (y = 446..1208) ---
    unit_hdr = "bps" if is_bps else "%"
    chart_title = (
        f"Geçmiş {raw_event_type} 1. Gün Tepkileri ({unit_hdr})"
        if is_tr
        else f"Historical {raw_event_type} Day-1 Reactions ({unit_hdr})"
    )
    _draw_text_vcenter(
        draw,
        pad_x,
        470,
        chart_title,
        _get_font("sans_bold", 29),
        pal["ink"],
        anchor_x="l",
    )

    f_leg = _get_font("sans_reg", 20)
    lx = content_right
    if total_events > len(chart_events_recent):
        span_txt = (
            f"Son {len(chart_events_recent)} / {total_events} açıklama"
            if is_tr
            else f"Latest {len(chart_events_recent)} of {total_events}"
        )
        _draw_text_vcenter(draw, lx, 470, span_txt, f_leg, pal["muted"], anchor_x="r")
        lx -= draw.textlength(span_txt, font=f_leg) + 38
    neg_lbl = "Negatif" if is_tr else "Negative"
    pos_lbl = "Pozitif" if is_tr else "Positive"
    _draw_text_vcenter(draw, lx, 470, neg_lbl, f_leg, pal["secondary"], anchor_x="r")
    lx -= draw.textlength(neg_lbl, font=f_leg) + 10
    draw.ellipse([lx - 14, 463, lx, 477], fill=pal["neg"])
    lx -= 40
    _draw_text_vcenter(draw, lx, 470, pos_lbl, f_leg, pal["secondary"], anchor_x="r")
    lx -= draw.textlength(pos_lbl, font=f_leg) + 10
    draw.ellipse([lx - 14, 463, lx, 477], fill=pal["pos"])

    _draw_macro_bar_chart(
        draw,
        (pad_x, 512, content_right, 1204),
        chart_events_chrono,
        is_bps=is_bps,
        palette=pal,
        lang=clean_lang,
    )

    # --- 4. Quiet Editorial Footer ---
    footer_note = (
        f"colureterminal.com/macro/{raw_event_type}  ·  {raw_asset} geçmiş makro katalizör tepkileri  ·  Yatırım tavsiyesi değildir"
        if is_tr
        else f"colureterminal.com/macro/{raw_event_type}  ·  {raw_asset} historical macro catalyst reactions  ·  Not investment advice"
    )
    _draw_editorial_footer(draw, footer_note, pal, show_brand=False)
    return _encode_png(img)


# ---------------------------------------------------------------------------
# 3. Catalyst Radar Snapshot Card Renderer (2400 x 1350)
# ---------------------------------------------------------------------------


def _fmt_radar_short_date(iso: str | None, lang: str = "en") -> str:
    if not iso or not isinstance(iso, str):
        return "—"
    parts = iso.split("-")
    if len(parts) != 3:
        return iso[:10]
    if _normalize_card_lang(lang) == "tr":
        return f"{parts[2]}.{parts[1]}"
    return f"{parts[1]}/{parts[2]}"


def _fmt_radar_days(days_until: Any, lang: str = "en") -> str:
    if days_until is None:
        return "—"
    try:
        d = int(round(float(days_until)))
    except (TypeError, ValueError):
        return "—"
    if _normalize_card_lang(lang) == "tr":
        if d == 0:
            return "Bugün"
        if d < 0:
            return f"{abs(d)}G önce"
        return f"{d}G kaldı"
    if d == 0:
        return "TODAY"
    if d < 0:
        return f"{abs(d)}D AGO"
    return f"IN {d}D"


def render_radar_card_png_pillow(
    radar: Mapping[str, Any] | Any,
    *,
    theme: str = "light",
    lang: str = "en",
) -> bytes:
    """Render a calm, Swiss-editorial 2400x1350 Catalyst Radar PNG card (light/dark, EN/TR)."""
    clean_lang = _normalize_card_lang(lang)
    is_tr = clean_lang == "tr"
    pal = _get_card_palette(theme)
    data = _normalize_report(radar)
    as_of = str(data.get("as_of") or "—")
    window_days = int(data.get("window_days") or 0)
    summary = data.get("summary") if isinstance(data.get("summary"), Mapping) else {}
    studied_tickers = int(summary.get("studied_tickers") or 0)
    rich_count = int(summary.get("rich_count") or 0)
    cheap_count = int(summary.get("cheap_count") or 0)
    avg_move_ratio = summary.get("avg_move_ratio")

    macro_pulse = data.get("macro_pulse") if isinstance(data.get("macro_pulse"), Mapping) else None
    rich_items = [it for it in (data.get("rich_options") or []) if isinstance(it, Mapping)][:6]
    cheap_items = [it for it in (data.get("cheap_options") or []) if isinstance(it, Mapping)][:6]

    logo_map = prefetch_logo_pngs([str(it.get("ticker") or "") for it in (rich_items + cheap_items)])

    img = Image.new("RGB", (CARD_WIDTH, CARD_HEIGHT), pal["bg"])
    draw = ImageDraw.Draw(img)

    pad_x = 96
    content_right = CARD_WIDTH - pad_x

    # --- 1. Flat Masthead (y = 66..196) ---
    radar_title = "Katalizör Radarı" if is_tr else "Catalyst Radar"
    radar_subtitle = (
        "Opsiyon beklenen hareketi ve geçmiş gerçekleşen volatilite"
        if is_tr
        else "Options implied move vs. historical realized volatility"
    )
    _draw_text_vcenter(draw, pad_x, 96, radar_title, _get_font("sans_bold", 58), pal["ink"], anchor_x="l")
    _draw_text_vcenter(draw, pad_x, 150, radar_subtitle, _get_font("sans_reg", 24), pal["secondary"], anchor_x="l")

    if is_tr:
        win_lbl = "Tüm yaklaşanlar" if window_days == 0 else f"{window_days}G penceresi"
        meta_right = f"{win_lbl}  ·  {studied_tickers} hisse  ·  {as_of}"
    else:
        win_lbl = "All upcoming" if window_days == 0 else f"{window_days}D window"
        meta_right = f"{win_lbl}  ·  {studied_tickers} stocks  ·  {as_of}"
    _draw_text_vcenter(draw, content_right, 96, "colure.", _get_font("sans_bold", 38), pal["ink"], anchor_x="r")
    _draw_text_vcenter(draw, content_right, 150, meta_right, _get_font("mono_reg", 21), pal["muted"], anchor_x="r")

    # --- 2. Quiet Inline Summary Strip (hairlines only, y = 200..268) ---
    draw.line([(pad_x, 200), (content_right, 200)], fill=pal["divider"], width=2)
    if macro_pulse is not None:
        ev_type_upper = str(macro_pulse.get("event_type") or "").strip().upper()
        ev_name_raw = str(macro_pulse.get("event_name") or ev_type_upper or "Macro")
        ev_name = _TR_MACRO_NAMES.get(ev_type_upper, ev_name_raw) if is_tr else ev_name_raw
        cd_raw = _fmt_radar_days(macro_pulse.get("days_until"), lang=clean_lang)
        cd_txt = cd_raw if is_tr else cd_raw.capitalize()
        rel_time = str(macro_pulse.get("release_time_et") or "").strip()
        kicker = f"Sıradaki Makro: {ev_name}" if is_tr else f"Next Macro: {ev_name}"
        parts = [kicker, f"{cd_txt} {rel_time}".strip()]
        cur_vix = macro_pulse.get("current_vix")
        if cur_vix is not None:
            reg_raw = str(macro_pulse.get("vix_regime") or "").strip().lower()
            if is_tr:
                reg_lbl = _TR_VIX_REGIMES.get(reg_raw, "")
            else:
                reg_lbl = reg_raw.capitalize() if reg_raw and reg_raw != "unknown" else ""
            parts.append(f"VIX {float(cur_vix):.1f}" + (f" ({reg_lbl})" if reg_lbl else ""))
        if macro_pulse.get("has_cached_study"):
            reg_avg = macro_pulse.get("regime_avg_abs_pct") or macro_pulse.get("overall_avg_abs_pct")
            reg_up = macro_pulse.get("regime_up_rate_pct") or macro_pulse.get("overall_up_rate_pct")
            if reg_avg is not None:
                if is_tr:
                    stat_txt = f"SPY ort. ±{float(reg_avg):.2f}%"
                    if reg_up is not None:
                        stat_txt += f" (%{float(reg_up):.0f} pozitif)"
                else:
                    stat_txt = f"SPY ±{float(reg_avg):.2f}% avg"
                    if reg_up is not None:
                        stat_txt += f" ({float(reg_up):.0f}% up)"
                parts.append(stat_txt)
        macro_line = "  ·  ".join(parts)
    else:
        macro_line = (
            "Bu aralıkta yaklaşan büyük makro veri yok"
            if is_tr
            else "No upcoming major macro releases in current window"
        )

    if is_tr:
        right_summary_parts = [f"Ort. Üstü {rich_count}", f"Ort. Altı {cheap_count}"]
        if avg_move_ratio is not None:
            right_summary_parts.append(f"Karne {float(avg_move_ratio):.2f}×")
    else:
        right_summary_parts = [f"Above Avg {rich_count}", f"Below Avg {cheap_count}"]
        if avg_move_ratio is not None:
            right_summary_parts.append(f"Scorecard {float(avg_move_ratio):.2f}×")
    right_summary = "  ·  ".join(right_summary_parts)
    f_rs = _get_font("mono_bold", 21)
    rs_w = draw.textlength(right_summary, font=f_rs)
    _draw_text_vcenter(draw, content_right, 234, right_summary, f_rs, pal["ink"], anchor_x="r")
    _draw_text_vcenter(
        draw,
        pad_x,
        234,
        _truncate_to_width(draw, macro_line, _get_font("sans_reg", 21), content_right - pad_x - rs_w - 48),
        _get_font("sans_reg", 21),
        pal["secondary"],
        anchor_x="l",
    )
    draw.line([(pad_x, 268), (content_right, 268)], fill=pal["divider"], width=2)

    # --- 3. Clean Two-Column Editorial Table Directly on Canvas (y = 304..1204) ---
    mid_x = CARD_WIDTH // 2
    draw.line([(mid_x, 304), (mid_x, 1200)], fill=pal["divider"], width=2)

    def _draw_editorial_col(
        x1: int,
        x2: int,
        title: str,
        count: int,
        items: list[Mapping[str, Any]],
        *,
        is_rich: bool,
    ) -> None:
        accent = pal["neg"] if is_rich else pal["pos"]
        draw.ellipse([x1, 324, x1 + 14, 338], fill=accent)
        _draw_text_vcenter(draw, x1 + 28, 331, title, _get_font("sans_bold", 28), pal["ink"], anchor_x="l")
        cnt_txt = f"{count} hisse" if is_tr else f"{count} total"
        _draw_text_vcenter(draw, x2, 331, cnt_txt, _get_font("mono_reg", 20), pal["muted"], anchor_x="r")

        hdr_y = 388
        f_col = _get_font("sans_bold", 16)
        _draw_text_vcenter(draw, x1, hdr_y, "ŞİRKET" if is_tr else "COMPANY", f_col, pal["muted"], anchor_x="l")
        _draw_text_vcenter(draw, x1 + 430, hdr_y, "BİLANÇO" if is_tr else "EARNINGS", f_col, pal["muted"], anchor_x="l")
        _draw_text_vcenter(
            draw,
            x1 + 610,
            hdr_y,
            "BEKLENEN / GEÇMİŞ" if is_tr else "IMPLIED / PAST",
            f_col,
            pal["muted"],
            anchor_x="l",
        )
        _draw_text_vcenter(draw, x2, hdr_y, "ORT. GÖRE" if is_tr else "VS PAST", f_col, pal["muted"], anchor_x="r")
        draw.line([(x1, 412), (x2, 412)], fill=pal["divider"], width=2)

        if not items:
            if is_tr:
                empty_msg = (
                    "Bu aralıkta ortalamanın üstünde beklenen hareket yok"
                    if is_rich
                    else "Bu aralıkta ortalamanın altında beklenen hareket yok"
                )
            else:
                empty_msg = (
                    "No above-average implied moves in current window"
                    if is_rich
                    else "No below-average implied moves in current window"
                )
            _draw_text_vcenter(draw, (x1 + x2) / 2.0, 760, empty_msg, _get_font("sans_reg", 24), pal["muted"], anchor_x="m")
            return

        row_h = 128
        for idx, it in enumerate(items):
            ry_top = 418 + idx * row_h
            ry_mid = ry_top + row_h / 2.0
            if idx > 0:
                draw.line([(x1, ry_top), (x2, ry_top)], fill=pal["grid"], width=2)

            sym = str(it.get("ticker") or "—").upper()
            comp = _clean_company_name(it.get("company_name") or it.get("sector"))
            _draw_company_logo(
                img,
                draw,
                sym,
                x1,
                int(ry_mid - 30),
                60,
                15,
                logo_png=logo_map.get(sym),
                palette=pal,
            )
            _draw_text_vcenter(draw, x1 + 80, ry_mid - 16, sym, _get_font("sans_bold", 30), pal["ink"], anchor_x="l")
            _draw_text_vcenter(
                draw,
                x1 + 80,
                ry_mid + 20,
                _truncate_to_width(draw, comp, _get_font("sans_reg", 21), 320),
                _get_font("sans_reg", 21),
                pal["muted"],
                anchor_x="l",
            )

            earn_dt = _fmt_radar_short_date(it.get("next_earnings_date"), lang=clean_lang)
            days_raw = _fmt_radar_days(it.get("days_until_earnings"), lang=clean_lang)
            days_txt = days_raw if is_tr else days_raw.capitalize()
            _draw_text_vcenter(draw, x1 + 430, ry_mid - 15, earn_dt, _get_font("mono_bold", 23), pal["ink"], anchor_x="l")
            _draw_text_vcenter(draw, x1 + 430, ry_mid + 20, days_txt, _get_font("sans_reg", 20), pal["muted"], anchor_x="l")

            imp = float(it.get("implied_move_pct") or 0.0)
            real = float(it.get("avg_realized_move_pct") or 0.0)
            past_sub = f"geçmiş ort. ±{real:.1f}%" if is_tr else f"past avg ±{real:.1f}%"
            _draw_text_vcenter(draw, x1 + 610, ry_mid - 15, f"±{imp:.1f}%", _get_font("mono_bold", 25), pal["ink"], anchor_x="l")
            _draw_text_vcenter(draw, x1 + 610, ry_mid + 20, past_sub, _get_font("sans_reg", 20), pal["muted"], anchor_x="l")

            prem = float(it.get("premium_pct") or 0.0)
            _draw_text_vcenter(draw, x2, ry_mid, f"{prem:+.0f}%", _get_font("mono_bold", 32), accent, anchor_x="r")

    left_col_title = "Geçmiş Ort. Üstünde" if is_tr else "Implied Above Hist. Avg"
    right_col_title = "Geçmiş Ort. Altında" if is_tr else "Implied Below Hist. Avg"
    _draw_editorial_col(pad_x, mid_x - 48, left_col_title, rich_count, rich_items, is_rich=True)
    _draw_editorial_col(mid_x + 48, content_right, right_col_title, cheap_count, cheap_items, is_rich=False)

    # --- 4. Quiet Editorial Footer ---
    radar_footer = (
        "colureterminal.com/radar  ·  Opsiyon beklenen hareketi ve geçmiş ortalama  ·  Yatırım tavsiyesi değildir"
        if is_tr
        else "colureterminal.com/radar  ·  Options implied move vs. historical average  ·  Not investment advice"
    )
    _draw_editorial_footer(draw, radar_footer, pal, show_brand=False)
    return _encode_png(img)
