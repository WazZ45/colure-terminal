"""Thread-safe process warmup status tracker for cold-start coordination."""

from __future__ import annotations

import threading
from typing import Any

_WARMUP_LOCK = threading.Lock()
_WARMUP_STATE: dict[str, Any] = {
    "in_progress": False,
    "completed": False,
    "phase": "idle",
    "hydrated_rows": 0,
}


def is_warmup_in_progress() -> bool:
    """Return True while startup hydration/pre-warming is actively running."""
    with _WARMUP_LOCK:
        return bool(_WARMUP_STATE["in_progress"])


def get_warmup_status() -> dict[str, Any]:
    """Return a shallow snapshot of the current process warmup state."""
    with _WARMUP_LOCK:
        return dict(_WARMUP_STATE)


def mark_warmup_started(phase: str = "starting") -> None:
    """Mark process warmup as actively in progress."""
    with _WARMUP_LOCK:
        _WARMUP_STATE["in_progress"] = True
        _WARMUP_STATE["completed"] = False
        _WARMUP_STATE["phase"] = phase
        _WARMUP_STATE["hydrated_rows"] = 0


def set_warmup_phase(phase: str, *, hydrated_rows: int | None = None) -> None:
    """Update the current warmup phase (and optionally the L2 hydrated row count)."""
    with _WARMUP_LOCK:
        _WARMUP_STATE["phase"] = phase
        if hydrated_rows is not None:
            _WARMUP_STATE["hydrated_rows"] = int(hydrated_rows)


def mark_warmup_finished() -> None:
    """Mark process warmup as completed."""
    with _WARMUP_LOCK:
        _WARMUP_STATE["in_progress"] = False
        _WARMUP_STATE["completed"] = True
        _WARMUP_STATE["phase"] = "ready"


def reset_warmup_state() -> None:
    """Reset warmup state to initial idle defaults (primarily for test isolation)."""
    with _WARMUP_LOCK:
        _WARMUP_STATE["in_progress"] = False
        _WARMUP_STATE["completed"] = False
        _WARMUP_STATE["phase"] = "idle"
        _WARMUP_STATE["hydrated_rows"] = 0
