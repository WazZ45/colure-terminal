"""
Lightweight SQLite JSON cache with TTL support.

Designed with a minimal key-value interface (get / set / clear) so swapping to
PostgreSQL or Redis in production requires changing only this adapter.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class SQLiteCache:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS api_cache (
                    cache_key TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.commit()

    def get_with_meta(self, key: str) -> tuple[dict[str, Any] | None, bool]:
        """
        Return ``(payload, is_stale)`` for ``key``.

        Expired entries are retained on disk (not deleted on read) so callers
        can serve them as a stale fallback when an upstream provider fails.
        Returns ``(None, False)`` when no entry exists or payload is unreadable.
        """
        now = time.time()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload, expires_at FROM api_cache WHERE cache_key = ?",
                (key,),
            ).fetchone()
            if row is None:
                return None, False
            payload_str, expires_at = row
            try:
                payload = json.loads(payload_str)
            except json.JSONDecodeError:
                logger.warning("Corrupt JSON payload in cache for key '%s'; ignoring", key)
                return None, False
            is_stale = float(expires_at) < now
            return payload, is_stale

    def get(self, key: str, *, allow_stale: bool = False) -> dict[str, Any] | None:
        payload, is_stale = self.get_with_meta(key)
        if payload is None:
            return None
        if is_stale and not allow_stale:
            return None
        return payload

    def get_updated_at(self, key: str) -> float | None:
        """Return the ``updated_at`` timestamp for ``key`` without reading or parsing its JSON payload."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT updated_at FROM api_cache WHERE cache_key = ?",
                (key,),
            ).fetchone()
            if row is None or row[0] is None:
                return None
            return float(row[0])

    def get_json_field(
        self,
        key: str,
        field: str,
        *,
        allow_stale: bool = True,
    ) -> dict[str, Any] | None:
        """
        Read a single top-level dict entry from a large cached JSON object using SQLite
        ``json_extract`` so callers allocate only ~150 bytes instead of parsing megabytes.
        """
        clean_field = str(field or "").strip()
        if not clean_field or any(ch in clean_field for ch in ('"', "\\", "\x00")):
            return None
        json_path = f'$."{clean_field}"'
        now = time.time()
        try:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT json_extract(payload, ?), expires_at FROM api_cache WHERE cache_key = ?",
                    (json_path, key),
                ).fetchone()
        except sqlite3.OperationalError:
            payload, is_stale = self.get_with_meta(key)
            if not isinstance(payload, dict) or (is_stale and not allow_stale):
                return None
            entry = payload.get(clean_field)
            return entry if isinstance(entry, dict) else None

        if row is None or row[0] is None:
            return None
        raw_entry, expires_at = row
        if not allow_stale and float(expires_at) < now:
            return None
        if isinstance(raw_entry, dict):
            return raw_entry
        if not isinstance(raw_entry, str):
            return None
        try:
            parsed = json.loads(raw_entry)
        except json.JSONDecodeError:
            return None
        return parsed if isinstance(parsed, dict) else None

    def set(self, key: str, value: dict[str, Any], ttl_seconds: int) -> None:
        now = time.time()
        expires_at = now + max(1, ttl_seconds)
        payload_str = json.dumps(value)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO api_cache (cache_key, payload, expires_at, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    payload = excluded.payload,
                    expires_at = excluded.expires_at,
                    updated_at = excluded.updated_at
                """,
                (key, payload_str, expires_at, now),
            )
            conn.commit()

    def delete(self, key: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM api_cache WHERE cache_key = ?", (key,))
            conn.commit()

    def list_keys_by_prefix(self, prefix: str, suffix: str = "") -> list[str]:
        """Return cached keys starting with ``prefix`` (and optionally ending with ``suffix``)."""
        pattern = f"{prefix}%{suffix}"
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT cache_key FROM api_cache WHERE cache_key LIKE ?",
                (pattern,),
            ).fetchall()
        return [str(r[0]) for r in rows if r and isinstance(r[0], str)]

    def purge_expired(self, older_than_seconds: int = 0) -> int:
        """Delete entries whose expiration is older than ``now - older_than_seconds``."""
        cutoff = time.time() - max(0, older_than_seconds)
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM api_cache WHERE expires_at < ?",
                (cutoff,),
            )
            conn.commit()
            return cursor.rowcount
