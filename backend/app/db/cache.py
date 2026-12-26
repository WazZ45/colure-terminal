"""
Hybrid L1 (local SQLite WAL) + optional L2 (PostgreSQL / Neon) JSON cache with TTL support.

All runtime reads hit local SQLite (<5ms) so Radar/Screener stay zero-latency and
never burn PostgreSQL compute quota per request. When ``DATABASE_URL`` is configured,
boot hydration pulls recent cache rows once in a single streaming query, and writes
coalesce asynchronously in a background daemon thread.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

logger = logging.getLogger(__name__)

_PG_INIT_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS api_cache (
        cache_key TEXT PRIMARY KEY,
        payload TEXT NOT NULL,
        expires_at DOUBLE PRECISION NOT NULL,
        updated_at DOUBLE PRECISION NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_api_cache_updated_at ON api_cache(updated_at)",
)

_SYNCER_REGISTRY_LOCK = threading.Lock()
_SYNCER_REGISTRY: dict[tuple[str, str], _PostgresCacheSyncer] = {}


def _normalize_postgres_url(url: str) -> str:
    """Normalize `postgres://` scheme and ensure `sslmode=require` for non-local hosts (e.g. Neon)."""
    cleaned = (url or "").strip()
    if not cleaned:
        return ""
    parsed = urlsplit(cleaned)
    scheme = parsed.scheme.lower()
    if scheme == "postgres":
        scheme = "postgresql"
    if scheme != "postgresql":
        return cleaned

    host = (parsed.hostname or "").lower()
    query_pairs = parse_qsl(parsed.query, keep_blank_values=True)
    has_sslmode = any(k.lower() == "sslmode" for k, _ in query_pairs)
    if not has_sslmode and host and host not in ("localhost", "127.0.0.1", "::1"):
        query_pairs.append(("sslmode", "require"))
    return urlunsplit((scheme, parsed.netloc, parsed.path, urlencode(query_pairs), parsed.fragment))


def _is_postgres_url(url: str) -> bool:
    return url.strip().lower().startswith(("postgres://", "postgresql://"))


class _PostgresCacheSyncer:
    """Coalescing background daemon worker that mirrors SQLite cache writes to PostgreSQL."""

    _DEBOUNCE_SECONDS = 0.4
    _HYDRATE_BATCH_SIZE = 50

    def __init__(
        self,
        database_url: str,
        connect_fn: Callable[[], Any] | None = None,
    ) -> None:
        self.database_url = database_url
        self._connect_fn = connect_fn
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._wake = threading.Event()
        # key -> ("set", payload_str, expires_at, updated_at) | ("delete",)
        self._pending: dict[str, tuple[Any, ...]] = {}
        self._flush_requested = False
        self._flushing = False
        self._schema_ensured = False
        self._worker: threading.Thread | None = None

    @property
    def pending_count(self) -> int:
        with self._lock:
            return len(self._pending)

    def _connect(self) -> Any:
        if self._connect_fn is not None:
            return self._connect_fn()
        import psycopg  # Lazy import so local SQLite deployments do not need psycopg installed

        try:
            return psycopg.connect(self.database_url, connect_timeout=8)
        except psycopg.OperationalError:
            # Single retry for transient Neon free-tier compute wake-up from auto-suspend
            time.sleep(0.6)
            return psycopg.connect(self.database_url, connect_timeout=8)

    def _ensure_schema(self, conn: Any) -> None:
        if self._schema_ensured:
            return
        with conn.cursor() as cur:
            for stmt in _PG_INIT_STATEMENTS:
                cur.execute(stmt)
        conn.commit()
        self._schema_ensured = True

    def _ensure_worker_locked(self) -> None:
        if self._worker is None or not self._worker.is_alive():
            self._worker = threading.Thread(
                target=self._run_loop,
                name="pg-cache-sync",
                daemon=True,
            )
            self._worker.start()

    def enqueue_set(self, key: str, payload_str: str, expires_at: float, updated_at: float) -> None:
        with self._lock:
            self._pending[key] = ("set", payload_str, float(expires_at), float(updated_at))
            self._ensure_worker_locked()
        self._wake.set()

    def enqueue_delete(self, key: str) -> None:
        with self._lock:
            self._pending[key] = ("delete",)
            self._ensure_worker_locked()
        self._wake.set()

    def flush(self, timeout: float = 15.0) -> bool:
        """Request immediate flush and wait until pending writes finish (or timeout)."""
        deadline = time.monotonic() + max(0.0, timeout)
        with self._cond:
            if not self._pending and not self._flushing:
                return True
            self._flush_requested = True
            self._ensure_worker_locked()
            self._wake.set()
            while self._pending or self._flushing:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._cond.wait(timeout=remaining)
            return True

    def _run_loop(self) -> None:
        while True:
            self._wake.wait()
            with self._lock:
                skip_debounce = self._flush_requested
            if not skip_debounce:
                time.sleep(self._DEBOUNCE_SECONDS)
            with self._cond:
                self._wake.clear()
                if not self._pending:
                    self._flush_requested = False
                    self._cond.notify_all()
                    continue
                batch = self._pending
                self._pending = {}
                self._flush_requested = False
                self._flushing = True

            try:
                self._flush_batch(batch)
            except Exception as exc:
                logger.warning("Background PostgreSQL cache sync failed (%d ops dropped): %s", len(batch), exc)
            finally:
                with self._cond:
                    self._flushing = False
                    self._cond.notify_all()

    def _flush_batch(self, batch: dict[str, tuple[Any, ...]]) -> None:
        if not batch:
            return
        set_rows: list[tuple[str, str, float, float]] = []
        delete_keys: list[str] = []
        for key, op in batch.items():
            if op[0] == "set":
                _, payload_str, expires_at, updated_at = op
                set_rows.append((key, payload_str, expires_at, updated_at))
            elif op[0] == "delete":
                delete_keys.append(key)

        upsert_sql = """
            INSERT INTO api_cache (cache_key, payload, expires_at, updated_at)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT(cache_key) DO UPDATE SET
                payload = EXCLUDED.payload,
                expires_at = EXCLUDED.expires_at,
                updated_at = EXCLUDED.updated_at
            WHERE EXCLUDED.updated_at >= api_cache.updated_at
        """
        delete_sql = "DELETE FROM api_cache WHERE cache_key = %s"

        conn = self._connect()
        try:
            self._ensure_schema(conn)
            with conn.cursor() as cur:
                has_executemany = callable(getattr(cur, "executemany", None))
                if set_rows:
                    if has_executemany:
                        cur.executemany(upsert_sql, set_rows)
                    else:
                        for row in set_rows:
                            cur.execute(upsert_sql, row)
                if delete_keys:
                    if has_executemany:
                        cur.executemany(delete_sql, [(k,) for k in delete_keys])
                    else:
                        for key in delete_keys:
                            cur.execute(delete_sql, (key,))
            conn.commit()
        except Exception:
            self._schema_ensured = False
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def hydrate_into_sqlite(
        self,
        sqlite_connect_fn: Callable[[], sqlite3.Connection],
        *,
        max_age_days: int = 30,
    ) -> int:
        """Stream recent L2 cache entries from PostgreSQL into local SQLite L1 cache."""
        cutoff = time.time() - max(1, max_age_days) * 86400.0
        total_loaded = 0
        conn = None
        try:
            conn = self._connect()
            self._ensure_schema(conn)
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT cache_key, payload, expires_at, updated_at
                    FROM api_cache
                    WHERE updated_at >= %s
                    """,
                    (cutoff,),
                )
                with sqlite_connect_fn() as sq_conn:
                    while True:
                        rows = cur.fetchmany(self._HYDRATE_BATCH_SIZE)
                        if not rows:
                            break
                        sq_rows: list[tuple[str, str, float, float]] = []
                        for row in rows:
                            if isinstance(row, dict):
                                sq_rows.append(
                                    (
                                        str(row["cache_key"]),
                                        str(row["payload"]),
                                        float(row["expires_at"]),
                                        float(row["updated_at"]),
                                    )
                                )
                            else:
                                sq_rows.append(
                                    (str(row[0]), str(row[1]), float(row[2]), float(row[3]))
                                )
                        sq_conn.executemany(
                            """
                            INSERT INTO api_cache (cache_key, payload, expires_at, updated_at)
                            VALUES (?, ?, ?, ?)
                            ON CONFLICT(cache_key) DO UPDATE SET
                                payload = excluded.payload,
                                expires_at = excluded.expires_at,
                                updated_at = excluded.updated_at
                            WHERE excluded.updated_at > api_cache.updated_at
                            """,
                            sq_rows,
                        )
                        total_loaded += len(sq_rows)
                    sq_conn.commit()
            return total_loaded
        except Exception as exc:
            logger.warning("Remote PostgreSQL cache hydration failed; continuing with local SQLite: %s", exc)
            return 0
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass


def _get_or_create_syncer(
    db_path: Path,
    database_url: str,
    connect_fn: Callable[[], Any] | None = None,
) -> _PostgresCacheSyncer:
    norm_url = _normalize_postgres_url(database_url)
    if connect_fn is not None:
        # Tests supplying an explicit mock connector get an isolated syncer instance.
        return _PostgresCacheSyncer(norm_url, connect_fn=connect_fn)
    key = (str(db_path.resolve()), norm_url)
    with _SYNCER_REGISTRY_LOCK:
        existing = _SYNCER_REGISTRY.get(key)
        if existing is None:
            existing = _PostgresCacheSyncer(norm_url)
            _SYNCER_REGISTRY[key] = existing
        return existing


class SQLiteCache:
    def __init__(
        self,
        db_path: Path,
        *,
        database_url: str | None = None,
        enable_remote_sync: bool = True,
        remote_connect_fn: Callable[[], Any] | None = None,
    ) -> None:
        self.db_path = db_path
        self._stats_lock = threading.Lock()
        self._hits = 0
        self._stale_hits = 0
        self._misses = 0
        self._writes = 0
        self._mutation_version = 0
        self._local = threading.local()
        self._conns_lock = threading.Lock()
        self._open_conns: list[sqlite3.Connection] = []
        self._dir_ensured = False
        self._init_db()

        if database_url is None:
            if os.getenv("PYTEST_CURRENT_TEST") is not None:
                raw_url = ""
            else:
                raw_url = os.getenv("DATABASE_URL", "").strip()
        else:
            raw_url = database_url.strip()

        self._remote_syncer: _PostgresCacheSyncer | None = None
        if enable_remote_sync and raw_url and _is_postgres_url(raw_url):
            self._remote_syncer = _get_or_create_syncer(
                self.db_path,
                raw_url,
                connect_fn=remote_connect_fn,
            )

    @property
    def remote_enabled(self) -> bool:
        """Return True when L2 PostgreSQL sync/hydration is active."""
        return self._remote_syncer is not None

    @property
    def mutation_version(self) -> int:
        """Monotonic counter incremented whenever local cache contents are mutated."""
        with self._stats_lock:
            return self._mutation_version

    def get_stats(self) -> dict[str, Any]:
        """Return thread-safe cache operation counters and remote sync queue depth."""
        with self._stats_lock:
            hits = self._hits
            stale_hits = self._stale_hits
            misses = self._misses
            writes = self._writes
        total = hits + stale_hits + misses
        hit_rate_pct = round((hits + stale_hits) / total * 100, 1) if total > 0 else None
        pending_remote_ops = self._remote_syncer.pending_count if self._remote_syncer is not None else 0
        return {
            "hits": hits,
            "stale_hits": stale_hits,
            "misses": misses,
            "writes": writes,
            "hit_rate_pct": hit_rate_pct,
            "remote_enabled": self.remote_enabled,
            "pending_remote_ops": pending_remote_ops,
        }

    def hydrate_from_remote(self, max_age_days: int = 30) -> int:
        """Pull recent cache rows from PostgreSQL L2 into local SQLite L1 cache."""
        if self._remote_syncer is None:
            return 0
        loaded = self._remote_syncer.hydrate_into_sqlite(self._connect, max_age_days=max_age_days)
        if loaded > 0:
            with self._stats_lock:
                self._mutation_version += 1
        return loaded

    def flush_remote(self, timeout: float = 15.0) -> bool:
        """Flush any queued background writes to PostgreSQL L2 cache."""
        if self._remote_syncer is None:
            return True
        return self._remote_syncer.flush(timeout=timeout)

    def _connect(self) -> sqlite3.Connection:
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is not None:
            try:
                _ = conn.in_transaction
                return conn
            except sqlite3.ProgrammingError:
                self._local.conn = None

        if not self._dir_ensured:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self._dir_ensured = True

        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout = 5000;")
        conn.execute("PRAGMA temp_store=MEMORY;")
        conn.execute("PRAGMA cache_size=-8000;")
        self._local.conn = conn
        with self._conns_lock:
            self._open_conns.append(conn)
        return conn

    def close(self) -> None:
        """Close all tracked thread-local SQLite connections."""
        with self._conns_lock:
            conns = self._open_conns
            self._open_conns = []
        for conn in conns:
            try:
                conn.close()
            except Exception:
                pass
        self._local.conn = None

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
                with self._stats_lock:
                    self._misses += 1
                return None, False
            payload_str, expires_at = row
            try:
                payload = json.loads(payload_str)
            except json.JSONDecodeError:
                logger.warning("Corrupt JSON payload in cache for key '%s'; ignoring", key)
                with self._stats_lock:
                    self._misses += 1
                return None, False
            is_stale = float(expires_at) < now
            with self._stats_lock:
                if is_stale:
                    self._stale_hits += 1
                else:
                    self._hits += 1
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

    def get_many(
        self,
        keys: Sequence[str],
        *,
        allow_stale: bool = False,
    ) -> dict[str, tuple[dict[str, Any], bool]]:
        """Batch-fetch multiple cache entries in chunked SQL queries."""
        unique_keys: list[str] = []
        seen: set[str] = set()
        for raw_key in keys:
            k = str(raw_key or "")
            if k and k not in seen:
                seen.add(k)
                unique_keys.append(k)
        if not unique_keys:
            return {}

        now = time.time()
        found_keys: set[str] = set()
        result: dict[str, tuple[dict[str, Any], bool]] = {}
        hits = 0
        stale_hits = 0
        misses = 0

        with self._connect() as conn:
            chunk_size = 500
            for idx in range(0, len(unique_keys), chunk_size):
                chunk = unique_keys[idx : idx + chunk_size]
                placeholders = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"SELECT cache_key, payload, expires_at FROM api_cache WHERE cache_key IN ({placeholders})",
                    chunk,
                ).fetchall()
                for cache_key, payload_str, expires_at in rows:
                    key_str = str(cache_key)
                    found_keys.add(key_str)
                    try:
                        payload = json.loads(payload_str)
                    except json.JSONDecodeError:
                        logger.warning("Corrupt JSON payload in cache for key '%s'; ignoring", key_str)
                        misses += 1
                        continue
                    is_stale = float(expires_at) < now
                    if is_stale:
                        stale_hits += 1
                        if not allow_stale:
                            continue
                    else:
                        hits += 1
                    result[key_str] = (payload, is_stale)

        misses += len(unique_keys) - len(found_keys)
        with self._stats_lock:
            self._hits += hits
            self._stale_hits += stale_hits
            self._misses += misses
        return result

    def get_by_prefix(
        self,
        prefix: str,
        suffix: str = "",
        *,
        allow_stale: bool = True,
    ) -> dict[str, tuple[dict[str, Any], bool]]:
        """Batch-fetch all cache entries matching ``prefix%suffix`` in a single SQL query."""
        pattern = f"{prefix}%{suffix}"
        now = time.time()
        result: dict[str, tuple[dict[str, Any], bool]] = {}
        hits = 0
        stale_hits = 0
        misses = 0

        with self._connect() as conn:
            rows = conn.execute(
                "SELECT cache_key, payload, expires_at FROM api_cache WHERE cache_key LIKE ?",
                (pattern,),
            ).fetchall()

        for cache_key, payload_str, expires_at in rows:
            key_str = str(cache_key)
            try:
                payload = json.loads(payload_str)
            except json.JSONDecodeError:
                logger.warning("Corrupt JSON payload in cache for key '%s'; ignoring", key_str)
                misses += 1
                continue
            if not isinstance(payload, dict):
                continue
            is_stale = float(expires_at) < now
            if is_stale:
                stale_hits += 1
                if not allow_stale:
                    continue
            else:
                hits += 1
            result[key_str] = (payload, is_stale)

        if hits or stale_hits or misses:
            with self._stats_lock:
                self._hits += hits
                self._stale_hits += stale_hits
                self._misses += misses
        return result

    def set(self, key: str, value: dict[str, Any], ttl_seconds: int) -> None:
        now = time.time()
        expires_at = now + max(1, ttl_seconds)
        payload_str = json.dumps(value, separators=(",", ":"))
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
        with self._stats_lock:
            self._writes += 1
            self._mutation_version += 1
        if self._remote_syncer is not None:
            self._remote_syncer.enqueue_set(key, payload_str, expires_at, now)

    def delete(self, key: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM api_cache WHERE cache_key = ?", (key,))
            conn.commit()
        with self._stats_lock:
            self._mutation_version += 1
        if self._remote_syncer is not None:
            self._remote_syncer.enqueue_delete(key)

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
            removed = cursor.rowcount
        if removed > 0:
            with self._stats_lock:
                self._mutation_version += 1
        return removed
