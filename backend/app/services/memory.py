"""
Process memory trimming helpers for low-RAM containers (e.g., 512 MB Render Free Tier).

On Linux/glibc, Python's ``gc.collect()`` frees Python objects back to glibc's heap,
but glibc retains freed arenas in process RSS unless ``malloc_trim(0)`` is invoked.
On Windows/macOS this degrades safely to a standard ``gc.collect()``.
"""

from __future__ import annotations

import ctypes
import gc
import sys

_LIBC_MALLOC_TRIM = None
_LIBC_INIT_DONE = False


def _get_malloc_trim():
    global _LIBC_MALLOC_TRIM, _LIBC_INIT_DONE
    if _LIBC_INIT_DONE:
        return _LIBC_MALLOC_TRIM
    _LIBC_INIT_DONE = True
    if sys.platform.startswith("linux"):
        try:
            libc = ctypes.CDLL("libc.so.6")
            fn = getattr(libc, "malloc_trim", None)
            if fn is not None:
                fn.argtypes = [ctypes.c_size_t]
                fn.restype = ctypes.c_int
                _LIBC_MALLOC_TRIM = fn
        except Exception:
            _LIBC_MALLOC_TRIM = None
    return _LIBC_MALLOC_TRIM


def trim_process_memory() -> None:
    """Run cyclic GC and ask glibc (on Linux) to return freed heap pages to the OS."""
    gc.collect()
    fn = _get_malloc_trim()
    if fn is not None:
        try:
            fn(0)
        except Exception:
            pass
