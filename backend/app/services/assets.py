"""Static asset caching, CSS bundling, HTML link rewriting, and selective GZip ASGI middleware."""

from __future__ import annotations

import gzip
import hashlib
from pathlib import Path
import re
import threading
from typing import Any, Awaitable, Callable

from fastapi.middleware.gzip import GZipMiddleware

ASGIApp = Callable[
    [dict[str, Any], Callable[..., Awaitable[Any]], Callable[..., Awaitable[Any]]],
    Awaitable[None],
]
Message = dict[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]

_CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_CSS_IMPORT_RE = re.compile(
    r"""@import\s+url\(\s*['"]?(\./css/[^'")\s]+)['"]?\s*\)\s*;"""
)

_GZIP_BYPASS_SUFFIXES: tuple[str, ...] = (
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".ico",
    ".woff2",
    "/card.png",
)
_GZIP_BYPASS_PREFIXES: tuple[str, ...] = ("/api/v1/logo/",)

_INDEX_CACHE_LOCK = threading.Lock()
# resolved_index_path -> ((mtime_ns, size), html_text)
_INDEX_CACHE: dict[str, tuple[tuple[int, int], str]] = {}

_CSS_CACHE_LOCK = threading.Lock()
# resolved_static_dir -> (signature_tuple, rel_paths_tuple, bundle_css, css_hash)
_CSS_CACHE: dict[str, tuple[tuple[tuple[str, int, int], ...], tuple[str, ...], str, str]] = {}
# (resolved_static_dir, css_hash) -> gzipped bytes
_CSS_GZIP_CACHE: dict[tuple[str, str], bytes] = {}


def get_index_html_template(static_dir: Path) -> str:
    """Return ``static_dir / 'index.html'`` cached in memory by ``(mtime_ns, size)``."""
    index_path = (static_dir / "index.html").resolve()
    key = str(index_path)
    st = index_path.stat()
    sig = (st.st_mtime_ns, st.st_size)

    with _INDEX_CACHE_LOCK:
        cached = _INDEX_CACHE.get(key)
        if cached is not None and cached[0] == sig:
            return cached[1]

    html_text = index_path.read_text(encoding="utf-8")
    with _INDEX_CACHE_LOCK:
        _INDEX_CACHE[key] = (sig, html_text)
    return html_text


def _parse_css_imports(styles_css: str) -> tuple[str, ...]:
    """Extract ordered ``./css/...`` relative import paths from ``styles.css``."""
    stripped = _CSS_COMMENT_RE.sub("", styles_css)
    return tuple(_CSS_IMPORT_RE.findall(stripped))


def _resolve_css_module(resolved_static_dir: Path, rel_path: str) -> Path:
    """Resolve an imported CSS path and ensure it remains strictly inside ``static_dir``."""
    candidate = (resolved_static_dir / rel_path).resolve()
    try:
        candidate.relative_to(resolved_static_dir)
    except ValueError as exc:
        raise ValueError(f"CSS import escapes static directory: {rel_path}") from exc
    return candidate


def get_bundled_css(static_dir: Path) -> tuple[str, str]:
    """
    Concatenate CSS modules imported by ``styles.css`` in order and return ``(bundle_css, css_hash)``.

    The bundle and its 12-character SHA-256 hex digest are cached in memory keyed by
    ``(rel_path, mtime_ns, size)`` for ``styles.css`` and every imported CSS module.
    """
    resolved_static_dir = static_dir.resolve()
    cache_key = str(resolved_static_dir)
    styles_path = resolved_static_dir / "styles.css"
    styles_st = styles_path.stat()
    styles_sig = ("styles.css", styles_st.st_mtime_ns, styles_st.st_size)

    with _CSS_CACHE_LOCK:
        cached = _CSS_CACHE.get(cache_key)

    if cached is not None and cached[0][0] == styles_sig:
        cached_sig, cached_rel_paths, cached_bundle, cached_hash = cached
        current_mod_sigs: list[tuple[str, int, int]] = [styles_sig]
        matches = True
        for idx, rel_path in enumerate(cached_rel_paths, start=1):
            mod_path = _resolve_css_module(resolved_static_dir, rel_path)
            try:
                mod_st = mod_path.stat()
            except FileNotFoundError:
                matches = False
                break
            mod_sig = (rel_path, mod_st.st_mtime_ns, mod_st.st_size)
            current_mod_sigs.append(mod_sig)
            if idx >= len(cached_sig) or cached_sig[idx] != mod_sig:
                matches = False
                break
        if matches and len(current_mod_sigs) == len(cached_sig):
            return cached_bundle, cached_hash

    styles_text = styles_path.read_text(encoding="utf-8")
    rel_paths = _parse_css_imports(styles_text)

    parts: list[str] = []
    signatures: list[tuple[str, int, int]] = [styles_sig]
    for rel_path in rel_paths:
        mod_path = _resolve_css_module(resolved_static_dir, rel_path)
        mod_st = mod_path.stat()
        signatures.append((rel_path, mod_st.st_mtime_ns, mod_st.st_size))
        css_content = mod_path.read_text(encoding="utf-8")
        parts.append(f"/* {rel_path} */\n{css_content}")

    bundle_css = "\n".join(parts)
    if bundle_css and not bundle_css.endswith("\n"):
        bundle_css += "\n"
    css_hash = hashlib.sha256(bundle_css.encode("utf-8")).hexdigest()[:12]
    sig_tuple = tuple(signatures)

    with _CSS_CACHE_LOCK:
        _CSS_CACHE[cache_key] = (sig_tuple, rel_paths, bundle_css, css_hash)
    return bundle_css, css_hash


def get_bundled_css_gzip(static_dir: Path) -> tuple[bytes, str]:
    """Return pre-compressed GZip bytes for the bundled CSS and its content hash."""
    bundle_css, css_hash = get_bundled_css(static_dir)
    cache_key = (str(static_dir.resolve()), css_hash)
    with _CSS_CACHE_LOCK:
        cached = _CSS_GZIP_CACHE.get(cache_key)
        if cached is not None:
            return cached, css_hash

    compressed = gzip.compress(bundle_css.encode("utf-8"), compresslevel=6)
    with _CSS_CACHE_LOCK:
        # Keep only the latest compressed copy per static directory
        stale_keys = [k for k in _CSS_GZIP_CACHE if k[0] == cache_key[0] and k != cache_key]
        for k in stale_keys:
            _CSS_GZIP_CACHE.pop(k, None)
        _CSS_GZIP_CACHE[cache_key] = compressed
    return compressed, css_hash


def rewrite_asset_links(html_text: str, *, css_hash: str) -> str:
    """Rewrite the main stylesheet link to point to the content-hashed CSS bundle."""
    return html_text.replace(
        'href="/static/styles.css"',
        f'href="/static/bundle.css?v={css_hash}"',
        1,
    )


def _should_bypass_gzip(path: str) -> bool:
    low = path.lower()
    if any(low.startswith(prefix) for prefix in _GZIP_BYPASS_PREFIXES):
        return True
    if any(low.endswith(suffix) for suffix in _GZIP_BYPASS_SUFFIXES):
        return True
    return False


class SelectiveGZipMiddleware:
    """Pure ASGI GZip wrapper that skips already-compressed binary asset and image paths."""

    def __init__(self, app: ASGIApp, *, minimum_size: int = 512) -> None:
        self.app = app
        self._gzip_app = GZipMiddleware(app, minimum_size=minimum_size)

    async def __call__(self, scope: dict[str, Any], receive: Receive, send: Send) -> None:
        if scope.get("type") != "http" or _should_bypass_gzip(str(scope.get("path") or "")):
            await self.app(scope, receive, send)
            return
        await self._gzip_app(scope, receive, send)
