"""Same-origin cached company logo proxy with deterministic SVG monogram fallback."""

from __future__ import annotations

from collections import OrderedDict
import hashlib
import html
import re
import threading
import time
import urllib.error
import urllib.request

from fastapi import APIRouter, HTTPException, Response

router = APIRouter(tags=["Logos"])

_VALID_TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,9}$")
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_MAX_LOGO_BYTES = 131_072  # 128 KB hard cap per logo
_CACHE_MAX_ENTRIES = 256
_CACHE_TTL_SECONDS = 7 * 86400
_CACHE_LOCK = threading.Lock()
_LOGO_CACHE: OrderedDict[str, tuple[bytes, str, float]] = OrderedDict()

_FALLBACK_PALETTE: tuple[tuple[str, str], ...] = (
    ("#0EA5E9", "#E0F2FE"),
    ("#10B981", "#D1FAE5"),
    ("#6366F1", "#E0E7FF"),
    ("#F59E0B", "#FEF3C7"),
    ("#EC4899", "#FCE7F3"),
    ("#14B8A6", "#CCFBF1"),
    ("#8B5CF6", "#EDE9FE"),
    ("#F97316", "#FFEDD5"),
)


def _clear_logo_cache() -> None:
    with _CACHE_LOCK:
        _LOGO_CACHE.clear()


def _render_monogram_svg(ticker: str) -> bytes:
    """Deterministic crisp rounded SVG monogram when no upstream PNG logo is found."""
    digest = hashlib.sha256(ticker.encode("ascii", errors="ignore")).digest()
    fg, bg = _FALLBACK_PALETTE[digest[0] % len(_FALLBACK_PALETTE)]
    label = html.escape(ticker[:4])
    font_size = 24 if len(ticker) <= 2 else 19 if len(ticker) == 3 else 15
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        f'<rect width="64" height="64" rx="14" fill="{bg}"/>'
        f'<text x="32" y="38" text-anchor="middle" font-family="system-ui,-apple-system,sans-serif" '
        f'font-size="{font_size}" font-weight="800" fill="{fg}">{label}</text>'
        "</svg>"
    )
    return svg.encode("utf-8")


def _fetch_upstream_logo_png(ticker: str) -> bytes | None:
    candidates = (
        f"https://assets.parqet.com/logos/symbol/{ticker}?format=png",
        f"https://financialmodelingprep.com/image-stock/{ticker}.png",
    )
    headers = {"User-Agent": "Mozilla/5.0 (compatible; Colure/1.0)"}
    for url in candidates:
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=3.5) as resp:
                if getattr(resp, "status", 200) != 200:
                    continue
                data = resp.read(_MAX_LOGO_BYTES + 1)
                if len(data) <= _MAX_LOGO_BYTES and data.startswith(_PNG_MAGIC):
                    return data
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            continue
    return None


@router.get(
    "/logo/{ticker}",
    summary="Fetch cached official company logo PNG (with SVG monogram fallback)",
    include_in_schema=False,
)
def get_company_logo(ticker: str) -> Response:
    sym = ticker.strip().upper()
    if not sym or ".." in sym or not _VALID_TICKER_RE.match(sym):
        raise HTTPException(status_code=400, detail="Invalid ticker symbol")

    now = time.time()
    with _CACHE_LOCK:
        cached = _LOGO_CACHE.get(sym)
        if cached is not None and cached[2] > now:
            _LOGO_CACHE.move_to_end(sym)
            payload, media_type, _ = cached
            resp_headers = {"Cache-Control": "public, max-age=604800"}
            if media_type == "image/svg+xml":
                resp_headers["Content-Security-Policy"] = "default-src 'none'; style-src 'none'; sandbox"
            return Response(
                content=payload,
                media_type=media_type,
                headers=resp_headers,
            )

    png_bytes = _fetch_upstream_logo_png(sym)
    if png_bytes is not None:
        payload, media_type = png_bytes, "image/png"
    else:
        payload, media_type = _render_monogram_svg(sym), "image/svg+xml"

    with _CACHE_LOCK:
        _LOGO_CACHE[sym] = (payload, media_type, now + _CACHE_TTL_SECONDS)
        _LOGO_CACHE.move_to_end(sym)
        while len(_LOGO_CACHE) > _CACHE_MAX_ENTRIES:
            _LOGO_CACHE.popitem(last=False)

    resp_headers = {"Cache-Control": "public, max-age=604800"}
    if media_type == "image/svg+xml":
        resp_headers["Content-Security-Policy"] = "default-src 'none'; style-src 'none'; sandbox"

    return Response(
        content=payload,
        media_type=media_type,
        headers=resp_headers,
    )
