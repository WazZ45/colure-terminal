"""Structured logging, optional Sentry initialization, request ID propagation, and process metrics."""

from __future__ import annotations

from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
import os
import re
import sys
import threading
import time
from typing import Any, Awaitable, Callable
from uuid import uuid4

ASGIApp = Callable[
    [dict[str, Any], Callable[..., Awaitable[Any]], Callable[..., Awaitable[Any]]],
    Awaitable[None],
]
Message = dict[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

PROCESS_START_MONOTONIC = time.monotonic()

_metrics_lock = threading.Lock()
_total_requests = 0
_errors_5xx = 0

_MANAGED_HANDLER_ATTR = "_colure_managed_handler"
_VALID_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_MAX_REQUEST_ID_LEN = 64


class _RequestIdFilter(logging.Filter):
    """Attach the current request_id ContextVar to log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not getattr(record, "request_id", None):
            record.request_id = request_id_var.get()
        return True


class _JsonLogFormatter(logging.Formatter):
    """Format log records as compact single-line JSON."""

    def format(self, record: logging.LogRecord) -> str:
        ts = (
            datetime.fromtimestamp(record.created, tz=timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
        payload: dict[str, Any] = {
            "ts": ts,
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", None) or request_id_var.get(),
        }
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def configure_logging() -> str:
    """Idempotently configure root logging based on ``LOG_FORMAT`` and ``LOG_LEVEL``."""
    raw_format = os.getenv("LOG_FORMAT", "text").strip().lower()
    active_format = "json" if raw_format == "json" else "text"

    raw_level = os.getenv("LOG_LEVEL", "INFO").strip().upper()
    resolved_level = getattr(logging, raw_level, None)
    level = resolved_level if isinstance(resolved_level, int) else logging.INFO

    if active_format == "json":
        formatter: logging.Formatter = _JsonLogFormatter()
    else:
        formatter = logging.Formatter(
            "%(asctime)s %(levelname)s [%(name)s] [req=%(request_id)s] %(message)s"
        )

    root = logging.getLogger()
    root.setLevel(level)

    managed_handler: logging.Handler | None = None
    for handler in root.handlers:
        if getattr(handler, _MANAGED_HANDLER_ATTR, False):
            managed_handler = handler
            break

    req_filter = _RequestIdFilter()
    if managed_handler is not None:
        managed_handler.setLevel(level)
        managed_handler.setFormatter(formatter)
        if not any(isinstance(f, _RequestIdFilter) for f in managed_handler.filters):
            managed_handler.addFilter(req_filter)
    else:
        # Update exact StreamHandlers (e.g. default stderr) without touching FileHandler or pytest caplog.
        updated_existing = False
        for handler in root.handlers:
            if type(handler) is logging.StreamHandler:
                handler.setLevel(level)
                handler.setFormatter(formatter)
                if not any(isinstance(f, _RequestIdFilter) for f in handler.filters):
                    handler.addFilter(req_filter)
                setattr(handler, _MANAGED_HANDLER_ATTR, True)
                updated_existing = True
                break
        if not updated_existing:
            handler = logging.StreamHandler(sys.stderr)
            handler.setLevel(level)
            handler.setFormatter(formatter)
            handler.addFilter(req_filter)
            setattr(handler, _MANAGED_HANDLER_ATTR, True)
            root.addHandler(handler)

    return active_format


def init_sentry_if_configured() -> bool:
    """Lazily initialize Sentry when ``SENTRY_DSN`` is set and ``sentry_sdk`` is installed."""
    dsn = os.getenv("SENTRY_DSN", "").strip()
    if not dsn:
        return False

    raw_rate = os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.05").strip()
    try:
        traces_sample_rate = float(raw_rate)
    except ValueError:
        traces_sample_rate = 0.05
    traces_sample_rate = max(0.0, min(1.0, traces_sample_rate))

    try:
        import sentry_sdk  # Lazy optional dependency
    except ImportError:
        logging.getLogger(__name__).warning(
            "SENTRY_DSN is set but sentry_sdk is not installed; continuing without Sentry"
        )
        return False

    try:
        sentry_sdk.init(
            dsn=dsn,
            traces_sample_rate=traces_sample_rate,
            send_default_pii=False,
        )
    except Exception as exc:
        logging.getLogger(__name__).warning("Sentry initialization failed: %s", exc)
        return False
    return True


def get_uptime_seconds() -> int:
    """Return non-negative integer process uptime in seconds."""
    return max(0, int(time.monotonic() - PROCESS_START_MONOTONIC))


def record_request(status_code: int) -> None:
    """Increment total request count and 5xx error count when applicable."""
    global _total_requests, _errors_5xx
    with _metrics_lock:
        _total_requests += 1
        if status_code >= 500:
            _errors_5xx += 1


def get_request_metrics() -> dict[str, int]:
    """Return a snapshot of process-level HTTP request counters."""
    with _metrics_lock:
        return {
            "total_requests": _total_requests,
            "errors_5xx": _errors_5xx,
        }


def _sanitize_request_id(headers: list[tuple[bytes, bytes]] | tuple[tuple[bytes, bytes], ...]) -> str:
    for raw_name, raw_value in headers:
        if raw_name.lower() == b"x-request-id":
            try:
                candidate = raw_value.decode("latin-1").strip()
            except Exception:
                candidate = ""
            if candidate and _VALID_REQUEST_ID_RE.fullmatch(candidate):
                return candidate[:_MAX_REQUEST_ID_LEN]
            break
    return uuid4().hex[:12]


class RequestIdMiddleware:
    """Pure ASGI middleware that propagates sanitized X-Request-ID and records HTTP request metrics."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        req_id = _sanitize_request_id(scope.get("headers") or ())
        token = request_id_var.set(req_id)
        recorded_status: int | None = None

        async def send_wrapper(message: Message) -> None:
            nonlocal recorded_status
            if message.get("type") == "http.response.start":
                recorded_status = int(message.get("status", 200))
                headers = list(message.get("headers") or [])
                has_header = any(name.lower() == b"x-request-id" for name, _ in headers)
                if not has_header:
                    headers.append((b"x-request-id", req_id.encode("ascii")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            if recorded_status is None:
                recorded_status = 500
            raise
        finally:
            if recorded_status is not None:
                record_request(recorded_status)
            request_id_var.reset(token)
