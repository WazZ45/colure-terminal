"""Same-origin cached company logo proxy with deterministic SVG monogram fallback."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
import hashlib
import html
import os
import re
import threading
import time
import urllib.error
from urllib.parse import urlsplit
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


_ALLOWED_LOGO_HOSTS = frozenset(
    {
        "assets.parqet.com",
        "cdn.parqet.com",
        "financialmodelingprep.com",
    }
)


class _SafeLogoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Only allow HTTPS redirects to explicitly allowlisted upstream logo hosts."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        parsed = urlsplit(str(newurl or ""))
        host = (parsed.hostname or "").lower()
        if parsed.scheme.lower() != "https" or host not in _ALLOWED_LOGO_HOSTS:
            raise urllib.error.URLError("Blocked logo redirect to disallowed host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch_upstream_logo_png(ticker: str, *, timeout: float = 3.5) -> bytes | None:
    candidates = (
        f"https://assets.parqet.com/logos/symbol/{ticker}?format=png",
        f"https://financialmodelingprep.com/image-stock/{ticker}.png",
    )
    headers = {"User-Agent": "Mozilla/5.0 (compatible; Colure/1.0)"}
    opener = urllib.request.build_opener(_SafeLogoRedirectHandler)
    for url in candidates:
        req = urllib.request.Request(url, headers=headers)
        try:
            with opener.open(req, timeout=timeout) as resp:
                if getattr(resp, "status", 200) != 200:
                    continue
                data = resp.read(_MAX_LOGO_BYTES + 1)
                if len(data) <= _MAX_LOGO_BYTES and data.startswith(_PNG_MAGIC):
                    return data
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            continue
    return None


def get_cached_logo_png_bytes(
    ticker: str,
    *,
    allow_network: bool = True,
    timeout: float = 2.5,
) -> bytes | None:
    """Return cached PNG logo bytes for `ticker` (optionally fetching upstream once), or None."""
    sym = str(ticker or "").strip().upper()
    if not sym or ".." in sym or not _VALID_TICKER_RE.match(sym):
        return None

    now = time.time()
    with _CACHE_LOCK:
        cached = _LOGO_CACHE.get(sym)
        if cached is not None and cached[2] > now:
            _LOGO_CACHE.move_to_end(sym)
            payload, media_type, _ = cached
            return payload if media_type == "image/png" else None

    if not allow_network or os.getenv("PYTEST_CURRENT_TEST") is not None:
        return None

    png_bytes = _fetch_upstream_logo_png(sym, timeout=timeout)
    if png_bytes is not None:
        payload, media_type = png_bytes, "image/png"
    else:
        payload, media_type = _render_monogram_svg(sym), "image/svg+xml"

    with _CACHE_LOCK:
        _LOGO_CACHE[sym] = (payload, media_type, now + _CACHE_TTL_SECONDS)
        _LOGO_CACHE.move_to_end(sym)
        while len(_LOGO_CACHE) > _CACHE_MAX_ENTRIES:
            _LOGO_CACHE.popitem(last=False)

    return png_bytes


def prefetch_logo_pngs(
    tickers: Sequence[str],
    *,
    allow_network: bool = True,
    max_workers: int = 6,
) -> dict[str, bytes | None]:
    """Resolve PNG logo bytes for multiple tickers, fetching cache misses in parallel."""
    unique_syms: list[str] = []
    seen: set[str] = set()
    for raw in tickers:
        sym = str(raw or "").strip().upper()
        if sym and ".." not in sym and _VALID_TICKER_RE.match(sym) and sym not in seen:
            seen.add(sym)
            unique_syms.append(sym)

    results: dict[str, bytes | None] = {}
    missing: list[str] = []
    now = time.time()

    with _CACHE_LOCK:
        for sym in unique_syms:
            cached = _LOGO_CACHE.get(sym)
            if cached is not None and cached[2] > now:
                _LOGO_CACHE.move_to_end(sym)
                payload, media_type, _ = cached
                results[sym] = payload if media_type == "image/png" else None
            else:
                missing.append(sym)

    if not missing or not allow_network or os.getenv("PYTEST_CURRENT_TEST") is not None:
        for sym in missing:
            results[sym] = None
        return results

    workers = max(1, min(int(max_workers), len(missing)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            sym: pool.submit(get_cached_logo_png_bytes, sym, allow_network=True, timeout=2.5)
            for sym in missing
        }
        for sym, fut in futures.items():
            try:
                results[sym] = fut.result()
            except Exception:
                results[sym] = None

    return results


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
