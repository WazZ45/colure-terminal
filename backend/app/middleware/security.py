"""
Production HTTP security headers and lightweight in-memory rate limiting middleware.

Implemented as pure ASGI middleware (zero BaseHTTPMiddleware body buffering) so
streaming/binary responses (PNG cards, static assets) incur minimal overhead and
memory footprint remains strictly bounded on Render's 512MB tier.
"""

from __future__ import annotations

from collections import OrderedDict, deque
import ipaddress
import json
import math
import os
import threading
import time
from typing import Any, Awaitable, Callable
from urllib.parse import parse_qsl
import weakref

ASGIApp = Callable[[dict[str, Any], Callable[..., Awaitable[Any]], Callable[..., Awaitable[Any]]], Awaitable[None]]
Message = dict[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]

# Pragmatic CSP compatible with self-hosted fonts, inline <svg>, blob:/data: PNG previews
# & client-side CSV downloads, inline style attributes (skeleton bars/tooltips),
# and same-origin /static/* scripts without requiring 'unsafe-inline' for scripts.
DEFAULT_CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "font-src 'self' data:; "
    "img-src 'self' data: blob:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'; "
    "form-action 'self'"
)

DEFAULT_PERMISSIONS_POLICY = "camera=(), microphone=(), geolocation=()"

_TRUTHY_VALUES = frozenset({"1", "true", "yes", "on"})
_MAX_CLIENT_IP_LEN = 64

# RFC1918 / loopback / link-local / CGNAT / ULA internal proxy hops (explicitly excludes RFC5737 test ranges)
_INTERNAL_PROXY_NETWORKS: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
)

# Track active limiters with weak references so tests can cleanly reset all instances.
_ACTIVE_LIMITERS_LOCK = threading.Lock()
_ACTIVE_LIMITERS: weakref.WeakSet[InMemorySlidingWindowLimiter] = weakref.WeakSet()


def _is_rate_limit_disabled_by_env() -> bool:
    return os.getenv("CATALYST_DISABLE_RATE_LIMIT", "").strip().lower() in _TRUTHY_VALUES


def _trust_cloudflare_header() -> bool:
    return os.getenv("TRUST_CLOUDFLARE_HEADER", "").strip().lower() in _TRUTHY_VALUES


def _get_trusted_proxy_hops() -> int:
    raw = os.getenv("TRUSTED_PROXY_HOPS", "").strip()
    if not raw:
        return 1
    try:
        return max(0, int(raw))
    except ValueError:
        return 1


def _is_internal_proxy_ip(candidate: str) -> bool:
    try:
        addr = ipaddress.ip_address(candidate)
    except ValueError:
        return False
    return any(addr in net for net in _INTERNAL_PROXY_NETWORKS)


def _extract_client_ip(scope: dict[str, Any]) -> str:
    """
    Extract real client IP hardened against X-Forwarded-For spoofing.

    Resolution order:
    1. `CF-Connecting-IP` when `TRUST_CLOUDFLARE_HEADER` is enabled (`1`/`true`).
    2. Rightmost untrusted entry in `X-Forwarded-For` using `TRUSTED_PROXY_HOPS`
       (default `1`; `0` ignores `X-Forwarded-For` completely). When `hops == 1`
       and the rightmost hop is an internal RFC1918/loopback proxy address, skips
       trailing internal proxy hops to find the rightmost external client IP.
    3. ASGI peer `scope["client"][0]`, falling back to `"unknown"`.
    """
    headers = scope.get("headers") or ()

    if _trust_cloudflare_header():
        for raw_name, raw_value in headers:
            if raw_name.lower() == b"cf-connecting-ip":
                try:
                    cf_ip = raw_value.decode("latin-1").strip()
                except Exception:
                    cf_ip = ""
                if cf_ip:
                    return cf_ip[:_MAX_CLIENT_IP_LEN]
                break

    trusted_hops = _get_trusted_proxy_hops()
    if trusted_hops > 0:
        xff_parts: list[str] = []
        for raw_name, raw_value in headers:
            if raw_name.lower() == b"x-forwarded-for":
                try:
                    decoded = raw_value.decode("latin-1")
                except Exception:
                    decoded = ""
                for part in decoded.split(","):
                    candidate = part.strip()
                    if candidate:
                        xff_parts.append(candidate)

        if xff_parts:
            idx = max(0, len(xff_parts) - trusted_hops)
            selected = xff_parts[idx]
            if trusted_hops == 1 and _is_internal_proxy_ip(selected):
                for prev in range(idx - 1, -1, -1):
                    if not _is_internal_proxy_ip(xff_parts[prev]):
                        selected = xff_parts[prev]
                        break
            return selected[:_MAX_CLIENT_IP_LEN]

    client = scope.get("client")
    if isinstance(client, (tuple, list)) and client and client[0]:
        return str(client[0]).strip()[:_MAX_CLIENT_IP_LEN]
    return "unknown"


def _is_https_request(scope: dict[str, Any]) -> bool:
    if scope.get("scheme") == "https":
        return True
    for raw_name, raw_value in scope.get("headers") or ():
        if raw_name.lower() == b"x-forwarded-proto":
            proto = raw_value.decode("latin-1", errors="ignore").split(",")[0].strip().lower()
            return proto == "https"
    return False


def _has_refresh_true(query_string: bytes) -> bool:
    if not query_string:
        return False
    try:
        qs_text = query_string.decode("latin-1")
    except Exception:
        return False
    for key, val in parse_qsl(qs_text, keep_blank_values=True):
        if key.lower() == "refresh" and val.strip().lower() in _TRUTHY_VALUES:
            return True
    return False


class SecurityHeadersMiddleware:
    """Pure ASGI middleware injecting hardened HTTP security headers on every response."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        csp_policy: str = DEFAULT_CSP_POLICY,
        permissions_policy: str = DEFAULT_PERMISSIONS_POLICY,
    ) -> None:
        self.app = app
        self._base_headers: tuple[tuple[bytes, bytes], ...] = (
            (b"x-content-type-options", b"nosniff"),
            (b"x-frame-options", b"DENY"),
            (b"referrer-policy", b"strict-origin-when-cross-origin"),
            (b"permissions-policy", permissions_policy.encode("latin-1")),
            (b"content-security-policy", csp_policy.encode("latin-1")),
        )

    async def __call__(self, scope: dict[str, Any], receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        is_https = _is_https_request(scope)

        async def send_with_security_headers(message: Message) -> None:
            if message.get("type") == "http.response.start":
                raw_headers: list[tuple[bytes, bytes]] = list(message.get("headers") or [])
                existing_names = {name.lower() for name, _ in raw_headers}

                for name, value in self._base_headers:
                    if name not in existing_names:
                        raw_headers.append((name, value))

                if is_https and b"strict-transport-security" not in existing_names:
                    raw_headers.append(
                        (b"strict-transport-security", b"max-age=31536000; includeSubDomains")
                    )

                message = {**message, "headers": raw_headers}
            await send(message)

        await self.app(scope, receive, send_with_security_headers)


class InMemorySlidingWindowLimiter:
    """
    Thread-safe, memory-bounded sliding-window rate limiter keyed by (bucket, client_ip).

    Evicts oldest entries when `max_entries` is reached so spoofed X-Forwarded-For
    bursts cannot exhaust container RAM.
    """

    def __init__(
        self,
        *,
        window_seconds: float = 60.0,
        max_entries: int = 4096,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.window_seconds = max(1.0, float(window_seconds))
        self.max_entries = max(16, int(max_entries))
        self._clock = clock
        self._lock = threading.Lock()
        self._hits: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()

        with _ACTIVE_LIMITERS_LOCK:
            _ACTIVE_LIMITERS.add(self)

    def reset(self) -> None:
        """Clear all tracked rate-limit windows (useful in tests)."""
        with self._lock:
            self._hits.clear()

    def _evict_if_needed_locked(self, now: float) -> None:
        if len(self._hits) < self.max_entries:
            return
        cutoff = now - self.window_seconds
        expired_keys = [
            key for key, dq in self._hits.items() if not dq or dq[-1] <= cutoff
        ]
        for key in expired_keys:
            self._hits.pop(key, None)
        while len(self._hits) >= self.max_entries:
            self._hits.popitem(last=False)

    def check_and_record(
        self,
        client_ip: str,
        buckets: list[tuple[str, int]],
    ) -> tuple[bool, int, int, int]:
        """
        Atomically check all requested `(bucket_name, limit)` rules for `client_ip`.

        Returns `(allowed, limit, remaining, retry_after_seconds)`.
        When rejected, no timestamp is recorded into any bucket.
        """
        now = self._clock()
        cutoff = now - self.window_seconds

        with self._lock:
            # 1. Prune and check all buckets first
            for bucket_name, limit in buckets:
                key = (bucket_name, client_ip)
                dq = self._hits.get(key)
                if dq is not None:
                    while dq and dq[0] <= cutoff:
                        dq.popleft()
                    if not dq:
                        self._hits.pop(key, None)
                    elif len(dq) >= limit:
                        self._hits.move_to_end(key)
                        retry_after = max(1, int(math.ceil((dq[0] + self.window_seconds) - now)))
                        return False, limit, 0, retry_after

            # 2. All buckets allow the request: record hit in each bucket
            min_remaining = math.inf
            effective_limit = buckets[0][1]
            for bucket_name, limit in buckets:
                key = (bucket_name, client_ip)
                dq = self._hits.get(key)
                if dq is None:
                    self._evict_if_needed_locked(now)
                    dq = deque()
                    self._hits[key] = dq
                else:
                    self._hits.move_to_end(key)
                dq.append(now)
                rem = max(0, limit - len(dq))
                if rem < min_remaining:
                    min_remaining = rem
                    effective_limit = limit

            return True, effective_limit, int(min_remaining), 0


def reset_rate_limits() -> None:
    """Reset all active in-memory rate limiters (primarily for deterministic pytest isolation)."""
    with _ACTIVE_LIMITERS_LOCK:
        limiters = list(_ACTIVE_LIMITERS)
    for limiter in limiters:
        limiter.reset()


class RateLimitMiddleware:
    """
    Pure ASGI sliding-window rate limiter protecting heavy endpoints:
    - PNG card rendering (`*/card.png`): default 20 req / 60s per client IP
    - Forced cache bypass (`?refresh=true`): default 20 req / 60s per client IP

    Normal cached API reads, `/`, `/health`, and `/static/*` bypass rate limiting.
    Set `CATALYST_DISABLE_RATE_LIMIT=1` to disable in environments where needed.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        card_limit: int = 20,
        refresh_limit: int = 20,
        auth_limit: int = 15,
        watchlist_write_limit: int = 60,
        earnings_limit: int = 60,
        fundamentals_limit: int = 40,
        macro_limit: int = 60,
        logo_limit: int = 90,
        window_seconds: float = 60.0,
        max_entries: int = 4096,
        limiter: InMemorySlidingWindowLimiter | None = None,
        enabled: bool | None = None,
    ) -> None:
        self.app = app
        self.card_limit = max(1, int(card_limit))
        self.refresh_limit = max(1, int(refresh_limit))
        self.auth_limit = max(1, int(auth_limit))
        self.watchlist_write_limit = max(1, int(watchlist_write_limit))
        self.earnings_limit = max(1, int(earnings_limit))
        self.fundamentals_limit = max(1, int(fundamentals_limit))
        self.macro_limit = max(1, int(macro_limit))
        self.logo_limit = max(1, int(logo_limit))
        self.enabled = enabled
        self.limiter = limiter or InMemorySlidingWindowLimiter(
            window_seconds=window_seconds,
            max_entries=max_entries,
        )

    def _is_active(self) -> bool:
        if self.enabled is not None:
            return self.enabled
        return not _is_rate_limit_disabled_by_env()

    async def __call__(self, scope: dict[str, Any], receive: Receive, send: Send) -> None:
        if scope.get("type") != "http" or not self._is_active():
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method") or "GET").upper()
        if method == "OPTIONS":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path") or "").rstrip("/")
        query_string: bytes = scope.get("query_string") or b""

        path_lower = path.lower()
        buckets: list[tuple[str, int]] = []
        if path_lower.endswith("/card.png"):
            buckets.append(("card_png", self.card_limit))
        if _has_refresh_true(query_string):
            buckets.append(("refresh", self.refresh_limit))
        if (
            method == "POST"
            and path_lower
            in (
                "/api/v1/auth/login",
                "/api/v1/auth/register",
                "/api/v1/auth/logout",
                "/api/v1/auth/delete-account",
                "/api/v1/auth/forgot-password",
                "/api/v1/auth/reset-password",
                "/api/v1/auth/change-password",
                "/api/v1/auth/logout-all",
                "/api/v1/auth/verify-email",
                "/api/v1/auth/resend-verification",
            )
        ) or (
            method == "GET"
            and path_lower
            in (
                "/api/v1/auth/export",
                "/api/v1/auth/google/start",
                "/api/v1/auth/google/callback",
            )
        ):
            buckets.append(("auth", self.auth_limit))
        if method in ("POST", "PUT", "PATCH", "DELETE") and (
            path_lower.startswith("/api/v1/watchlists")
            or path_lower in ("/api/v1/auth/watchlist", "/api/v1/auth/preferences")
        ):
            buckets.append(("watchlist_write", self.watchlist_write_limit))

        # Upstream-triggering GET endpoints (per-IP sliding-window buckets)
        if method == "GET":
            if path_lower.startswith("/api/v1/earnings/"):
                tail = path_lower[len("/api/v1/earnings/") :]
                if (
                    (tail and "/" not in tail and tail not in ("upcoming", "calendar", "screener", "search"))
                    or tail.endswith("/calendar.ics")
                ):
                    buckets.append(("earnings_read", self.earnings_limit))
            elif path_lower.startswith("/api/v1/fundamentals/"):
                tail = path_lower[len("/api/v1/fundamentals/") :]
                if tail and "/" not in tail:
                    buckets.append(("fundamentals_read", self.fundamentals_limit))
            elif path_lower.startswith("/api/v1/macro/"):
                tail = path_lower[len("/api/v1/macro/") :]
                if tail and "/" not in tail and tail != "upcoming":
                    buckets.append(("macro_read", self.macro_limit))
            elif path_lower.startswith("/api/v1/logo/"):
                tail = path_lower[len("/api/v1/logo/") :]
                if tail and "/" not in tail:
                    buckets.append(("logo_read", self.logo_limit))

        if not buckets:
            await self.app(scope, receive, send)
            return

        client_ip = _extract_client_ip(scope)
        allowed, limit, remaining, retry_after = self.limiter.check_and_record(client_ip, buckets)

        if not allowed:
            body = json.dumps(
                {
                    "detail": (
                        f"Rate limit exceeded. Maximum {limit} requests per "
                        f"{int(self.limiter.window_seconds)}s for this endpoint. "
                        f"Please retry after {retry_after}s."
                    )
                }
            ).encode("utf-8")
            headers = [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"retry-after", str(retry_after).encode("ascii")),
                (b"x-ratelimit-limit", str(limit).encode("ascii")),
                (b"x-ratelimit-remaining", b"0"),
                (b"cache-control", b"no-store"),
            ]
            await send({"type": "http.response.start", "status": 429, "headers": headers})
            await send({"type": "http.response.body", "body": body, "more_body": False})
            return

        async def send_with_ratelimit_headers(message: Message) -> None:
            if message.get("type") == "http.response.start":
                raw_headers: list[tuple[bytes, bytes]] = list(message.get("headers") or [])
                existing_names = {name.lower() for name, _ in raw_headers}
                if b"x-ratelimit-limit" not in existing_names:
                    raw_headers.append((b"x-ratelimit-limit", str(limit).encode("ascii")))
                if b"x-ratelimit-remaining" not in existing_names:
                    raw_headers.append((b"x-ratelimit-remaining", str(remaining).encode("ascii")))
                message = {**message, "headers": raw_headers}
            await send(message)

        await self.app(scope, receive, send_with_ratelimit_headers)
