"""
Dual-backend relational store for user accounts, sessions, preferences, and watchlists.

Uses PostgreSQL (e.g. Neon) via lazy-imported `psycopg` when `database_url` starts
with `postgres://` or `postgresql://`, and automatically falls back to a local
SQLite WAL database otherwise.
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import sqlite3
from typing import Any, Iterator, Literal
import uuid


class DuplicateEmailError(Exception):
    """Raised when attempting to register an email address that already exists."""


_SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        email TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        display_name TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        last_login_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sessions (
        token_hash TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        user_agent TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_sessions_user_id ON sessions(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_sessions_expires_at ON sessions(expires_at)",
    """
    CREATE TABLE IF NOT EXISTS user_preferences (
        user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        theme TEXT NOT NULL DEFAULT 'light',
        lang TEXT NOT NULL DEFAULT 'en',
        default_quarters INTEGER NOT NULL DEFAULT 12,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS watchlists (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        is_default INTEGER NOT NULL DEFAULT 0,
        position INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_watchlists_user_id ON watchlists(user_id)",
    """
    CREATE TABLE IF NOT EXISTS watchlist_items (
        id TEXT PRIMARY KEY,
        watchlist_id TEXT NOT NULL REFERENCES watchlists(id) ON DELETE CASCADE,
        ticker TEXT NOT NULL,
        note TEXT NOT NULL DEFAULT '',
        position INTEGER NOT NULL DEFAULT 0,
        added_at TEXT NOT NULL,
        UNIQUE(watchlist_id, ticker)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_watchlist_items_wl ON watchlist_items(watchlist_id)",
)


class UserStore:
    """Portable SQLite / PostgreSQL store using short-lived connections."""

    def __init__(
        self,
        database_url: str = "",
        sqlite_path: Path | str | None = None,
    ) -> None:
        cleaned_url = (database_url or "").strip()
        self.database_url = cleaned_url
        self._is_postgres = cleaned_url.lower().startswith(("postgres://", "postgresql://"))
        self.sqlite_path = Path(sqlite_path) if sqlite_path is not None else Path("data/users.sqlite3")
        self.init_schema()

    @property
    def backend_name(self) -> Literal["postgres", "sqlite"]:
        return "postgres" if self._is_postgres else "sqlite"

    def _adapt_sql(self, sql: str) -> str:
        """Convert positional `?` placeholders to `%s` when running on PostgreSQL."""
        if self._is_postgres:
            return sql.replace("?", "%s")
        return sql

    @staticmethod
    def _row_to_dict(row: Any) -> dict[str, Any] | None:
        if row is None:
            return None
        if isinstance(row, dict):
            return dict(row)
        return dict(row)

    @contextmanager
    def _connect(self) -> Iterator[Any]:
        if self._is_postgres:
            import psycopg  # Lazy import so local SQLite deployments do not need psycopg installed
            from psycopg.rows import dict_row

            conn = psycopg.connect(
                self.database_url,
                connect_timeout=10,
                row_factory=dict_row,
            )
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
        else:
            self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(self.sqlite_path), timeout=15.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA busy_timeout = 5000;")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _exec(self, conn: Any, sql: str, params: tuple[Any, ...] = ()) -> Any:
        return conn.execute(self._adapt_sql(sql), params)

    def _is_unique_violation(self, exc: Exception) -> bool:
        if isinstance(exc, sqlite3.IntegrityError):
            msg = str(exc).lower()
            return "unique" in msg or "primary key" in msg
        if self._is_postgres:
            cls_name = exc.__class__.__name__.lower()
            if "uniqueviolation" in cls_name:
                return True
            sqlstate = getattr(exc, "sqlstate", None)
            if sqlstate == "23505":
                return True
        return False

    def init_schema(self) -> None:
        with self._connect() as conn:
            for stmt in _SCHEMA_STATEMENTS:
                self._exec(conn, stmt)

    def create_user(
        self,
        *,
        user_id: str,
        email: str,
        password_hash: str,
        display_name: str,
        now_iso: str,
        lang: str = "en",
        theme: str = "light",
        default_quarters: int = 12,
    ) -> dict[str, Any]:
        default_wl_id = str(uuid.uuid4())
        try:
            with self._connect() as conn:
                self._exec(
                    conn,
                    """
                    INSERT INTO users (id, email, password_hash, display_name, created_at, updated_at, last_login_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (user_id, email, password_hash, display_name, now_iso, now_iso, now_iso),
                )
                self._exec(
                    conn,
                    """
                    INSERT INTO user_preferences (user_id, theme, lang, default_quarters, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (user_id, theme, lang, default_quarters, now_iso),
                )
                self._exec(
                    conn,
                    """
                    INSERT INTO watchlists (id, user_id, name, is_default, position, created_at, updated_at)
                    VALUES (?, ?, ?, 1, 0, ?, ?)
                    """,
                    (default_wl_id, user_id, "My Watchlist", now_iso, now_iso),
                )
        except Exception as exc:
            if self._is_unique_violation(exc):
                raise DuplicateEmailError("Email already registered") from exc
            raise

        return {
            "id": user_id,
            "email": email,
            "display_name": display_name,
            "created_at": now_iso,
            "updated_at": now_iso,
            "last_login_at": now_iso,
        }

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            cur = self._exec(
                conn,
                """
                SELECT id, email, password_hash, display_name, created_at, updated_at, last_login_at
                FROM users
                WHERE email = ?
                """,
                (email,),
            )
            return self._row_to_dict(cur.fetchone())

    def get_user_by_id(self, user_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            cur = self._exec(
                conn,
                """
                SELECT id, email, password_hash, display_name, created_at, updated_at, last_login_at
                FROM users
                WHERE id = ?
                """,
                (user_id,),
            )
            return self._row_to_dict(cur.fetchone())

    def update_last_login(self, user_id: str, now_iso: str) -> None:
        with self._connect() as conn:
            self._exec(
                conn,
                "UPDATE users SET last_login_at = ?, updated_at = ? WHERE id = ?",
                (now_iso, now_iso, user_id),
            )

    def create_session(
        self,
        *,
        token_hash: str,
        user_id: str,
        created_at: str,
        expires_at: str,
        user_agent: str = "",
    ) -> None:
        ua = (user_agent or "")[:255]
        with self._connect() as conn:
            self._exec(
                conn,
                """
                INSERT INTO sessions (token_hash, user_id, created_at, expires_at, user_agent)
                VALUES (?, ?, ?, ?, ?)
                """,
                (token_hash, user_id, created_at, expires_at, ua),
            )

    def get_session_with_user(self, token_hash: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            cur = self._exec(
                conn,
                """
                SELECT
                    s.token_hash,
                    s.expires_at,
                    s.user_id,
                    u.email,
                    u.display_name,
                    u.created_at
                FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token_hash = ?
                """,
                (token_hash,),
            )
            return self._row_to_dict(cur.fetchone())

    def delete_session(self, token_hash: str) -> None:
        with self._connect() as conn:
            self._exec(conn, "DELETE FROM sessions WHERE token_hash = ?", (token_hash,))

    def purge_expired_sessions(self, now_iso: str) -> int:
        with self._connect() as conn:
            cur = self._exec(conn, "DELETE FROM sessions WHERE expires_at <= ?", (now_iso,))
            return max(0, int(cur.rowcount or 0))

    def get_preferences(self, user_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            cur = self._exec(
                conn,
                """
                SELECT theme, lang, default_quarters
                FROM user_preferences
                WHERE user_id = ?
                """,
                (user_id,),
            )
            row = self._row_to_dict(cur.fetchone())
        if not row:
            return {"theme": "light", "lang": "en", "default_quarters": 12}
        return {
            "theme": row["theme"] if row.get("theme") in ("light", "dark") else "light",
            "lang": row["lang"] if row.get("lang") in ("en", "tr") else "en",
            "default_quarters": int(row.get("default_quarters") or 12),
        }

    def upsert_preferences(
        self,
        user_id: str,
        *,
        theme: str | None = None,
        lang: str | None = None,
        default_quarters: int | None = None,
        now_iso: str,
    ) -> dict[str, Any]:
        with self._connect() as conn:
            cur = self._exec(
                conn,
                "SELECT theme, lang, default_quarters FROM user_preferences WHERE user_id = ?",
                (user_id,),
            )
            existing = self._row_to_dict(cur.fetchone())

            next_theme = theme if theme in ("light", "dark") else (
                existing["theme"] if existing and existing.get("theme") in ("light", "dark") else "light"
            )
            next_lang = lang if lang in ("en", "tr") else (
                existing["lang"] if existing and existing.get("lang") in ("en", "tr") else "en"
            )
            next_quarters = (
                int(default_quarters)
                if default_quarters is not None
                else (int(existing["default_quarters"]) if existing and existing.get("default_quarters") else 12)
            )

            if existing is None:
                self._exec(
                    conn,
                    """
                    INSERT INTO user_preferences (user_id, theme, lang, default_quarters, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (user_id, next_theme, next_lang, next_quarters, now_iso),
                )
            else:
                self._exec(
                    conn,
                    """
                    UPDATE user_preferences
                    SET theme = ?, lang = ?, default_quarters = ?, updated_at = ?
                    WHERE user_id = ?
                    """,
                    (next_theme, next_lang, next_quarters, now_iso, user_id),
                )

        return {
            "theme": next_theme,
            "lang": next_lang,
            "default_quarters": next_quarters,
        }

    def _ensure_default_watchlist_in_tx(self, conn: Any, user_id: str, now_iso: str) -> str:
        cur = self._exec(
            conn,
            """
            SELECT id FROM watchlists
            WHERE user_id = ? AND is_default = 1
            ORDER BY position ASC, created_at ASC
            LIMIT 1
            """,
            (user_id,),
        )
        row = self._row_to_dict(cur.fetchone())
        if row and row.get("id"):
            return str(row["id"])

        cur_any = self._exec(
            conn,
            """
            SELECT id FROM watchlists
            WHERE user_id = ?
            ORDER BY position ASC, created_at ASC
            LIMIT 1
            """,
            (user_id,),
        )
        row_any = self._row_to_dict(cur_any.fetchone())
        if row_any and row_any.get("id"):
            wl_id = str(row_any["id"])
            self._exec(
                conn,
                "UPDATE watchlists SET is_default = 1, updated_at = ? WHERE id = ?",
                (now_iso, wl_id),
            )
            return wl_id

        new_id = str(uuid.uuid4())
        self._exec(
            conn,
            """
            INSERT INTO watchlists (id, user_id, name, is_default, position, created_at, updated_at)
            VALUES (?, ?, ?, 1, 0, ?, ?)
            """,
            (new_id, user_id, "My Watchlist", now_iso, now_iso),
        )
        return new_id

    def ensure_default_watchlist(self, user_id: str, now_iso: str) -> str:
        with self._connect() as conn:
            return self._ensure_default_watchlist_in_tx(conn, user_id, now_iso)

    def _get_watchlist_tickers_in_tx(self, conn: Any, watchlist_id: str) -> list[str]:
        cur = self._exec(
            conn,
            """
            SELECT ticker FROM watchlist_items
            WHERE watchlist_id = ?
            ORDER BY position ASC, added_at ASC
            """,
            (watchlist_id,),
        )
        rows = cur.fetchall()
        out: list[str] = []
        for row in rows:
            d = self._row_to_dict(row)
            if d and d.get("ticker"):
                out.append(str(d["ticker"]))
        return out

    def get_default_watchlist_tickers(self, user_id: str) -> list[str]:
        with self._connect() as conn:
            cur = self._exec(
                conn,
                """
                SELECT id FROM watchlists
                WHERE user_id = ?
                ORDER BY is_default DESC, position ASC, created_at ASC
                LIMIT 1
                """,
                (user_id,),
            )
            row = self._row_to_dict(cur.fetchone())
            if not row or not row.get("id"):
                return []
            return self._get_watchlist_tickers_in_tx(conn, str(row["id"]))

    def replace_default_watchlist_tickers(
        self,
        user_id: str,
        tickers: list[str],
        now_iso: str,
    ) -> list[str]:
        with self._connect() as conn:
            wl_id = self._ensure_default_watchlist_in_tx(conn, user_id, now_iso)
            cur = self._exec(
                conn,
                "SELECT id, ticker, note, added_at FROM watchlist_items WHERE watchlist_id = ?",
                (wl_id,),
            )
            existing_map: dict[str, dict[str, Any]] = {}
            for row in cur.fetchall():
                d = self._row_to_dict(row)
                if d and d.get("ticker"):
                    existing_map[str(d["ticker"])] = d

            desired_set = set(tickers)
            for sym in existing_map:
                if sym not in desired_set:
                    self._exec(
                        conn,
                        "DELETE FROM watchlist_items WHERE watchlist_id = ? AND ticker = ?",
                        (wl_id, sym),
                    )

            for pos, sym in enumerate(tickers):
                if sym in existing_map:
                    self._exec(
                        conn,
                        "UPDATE watchlist_items SET position = ? WHERE watchlist_id = ? AND ticker = ?",
                        (pos, wl_id, sym),
                    )
                else:
                    self._exec(
                        conn,
                        """
                        INSERT INTO watchlist_items (id, watchlist_id, ticker, note, position, added_at)
                        VALUES (?, ?, ?, '', ?, ?)
                        """,
                        (str(uuid.uuid4()), wl_id, sym, pos, now_iso),
                    )

            self._exec(
                conn,
                "UPDATE watchlists SET updated_at = ? WHERE id = ?",
                (now_iso, wl_id),
            )
        return list(tickers)

    def merge_default_watchlist_tickers(
        self,
        user_id: str,
        extra_tickers: list[str],
        now_iso: str,
        max_items: int = 50,
    ) -> list[str]:
        with self._connect() as conn:
            wl_id = self._ensure_default_watchlist_in_tx(conn, user_id, now_iso)
            current = self._get_watchlist_tickers_in_tx(conn, wl_id)
            seen = set(current)
            added: list[str] = []
            for sym in extra_tickers:
                if sym not in seen and len(current) + len(added) < max_items:
                    seen.add(sym)
                    added.append(sym)
            if added:
                base_pos = len(current)
                for offset, sym in enumerate(added):
                    self._exec(
                        conn,
                        """
                        INSERT INTO watchlist_items (id, watchlist_id, ticker, note, position, added_at)
                        VALUES (?, ?, ?, '', ?, ?)
                        """,
                        (str(uuid.uuid4()), wl_id, sym, base_pos + offset, now_iso),
                    )
                self._exec(
                    conn,
                    "UPDATE watchlists SET updated_at = ? WHERE id = ?",
                    (now_iso, wl_id),
                )
            return current + added

    def list_watchlists(self, user_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            cur = self._exec(
                conn,
                """
                SELECT
                    w.id,
                    w.name,
                    w.is_default,
                    w.position,
                    w.created_at,
                    w.updated_at,
                    COUNT(i.id) AS item_count
                FROM watchlists w
                LEFT JOIN watchlist_items i ON i.watchlist_id = w.id
                WHERE w.user_id = ?
                GROUP BY w.id, w.name, w.is_default, w.position, w.created_at, w.updated_at
                ORDER BY w.is_default DESC, w.position ASC, w.created_at ASC
                """,
                (user_id,),
            )
            results: list[dict[str, Any]] = []
            for row in cur.fetchall():
                d = self._row_to_dict(row)
                if d:
                    results.append(
                        {
                            "id": str(d["id"]),
                            "name": str(d["name"]),
                            "is_default": bool(d["is_default"]),
                            "position": int(d["position"]),
                            "item_count": int(d["item_count"]),
                            "created_at": str(d["created_at"]),
                            "updated_at": str(d["updated_at"]),
                        }
                    )
            return results
