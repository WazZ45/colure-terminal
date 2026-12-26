"""
Dual-backend relational store for user accounts, sessions, preferences, and watchlists.

Uses PostgreSQL (e.g. Neon) via lazy-imported `psycopg` when `database_url` starts
with `postgres://` or `postgresql://`, and automatically falls back to a local
SQLite WAL database otherwise.
"""

from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import time
from typing import Any, Iterator, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
import uuid

_TRUTHY_ENV = frozenset({"1", "true", "yes", "on"})


_EXPECTED_TABLES: tuple[str, ...] = (
    "users",
    "sessions",
    "user_preferences",
    "watchlists",
    "watchlist_items",
    "password_reset_tokens",
    "email_verification_tokens",
)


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


class DuplicateEmailError(Exception):
    """Raised when attempting to register an email address that already exists."""


class WatchlistLimitError(Exception):
    """Raised when a user exceeds the maximum allowed watchlists or watchlist items."""


class DefaultWatchlistDeleteError(Exception):
    """Raised when attempting to delete the user's default watchlist."""


_USER_MIGRATION_COLUMNS: tuple[tuple[str, str], ...] = (
    ("auth_provider", "TEXT NOT NULL DEFAULT 'password'"),
    ("has_password", "INTEGER NOT NULL DEFAULT 1"),
    ("email_verified", "INTEGER NOT NULL DEFAULT 0"),
    ("email_verified_at", "TEXT"),
    ("terms_accepted_at", "TEXT"),
    ("legal_version", "TEXT"),
)


_SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        email TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        display_name TEXT NOT NULL,
        auth_provider TEXT NOT NULL DEFAULT 'password',
        has_password INTEGER NOT NULL DEFAULT 1,
        email_verified INTEGER NOT NULL DEFAULT 0,
        email_verified_at TEXT,
        terms_accepted_at TEXT,
        legal_version TEXT,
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
    """
    CREATE TABLE IF NOT EXISTS password_reset_tokens (
        token_hash TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        used_at TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_pwd_reset_user_id ON password_reset_tokens(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_pwd_reset_expires_at ON password_reset_tokens(expires_at)",
    """
    CREATE TABLE IF NOT EXISTS email_verification_tokens (
        token_hash TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        used_at TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_email_verify_user_id ON email_verification_tokens(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_email_verify_expires_at ON email_verification_tokens(expires_at)",
)


class UserStore:
    """Portable SQLite / PostgreSQL store using short-lived connections."""

    def __init__(
        self,
        database_url: str = "",
        sqlite_path: Path | str | None = None,
        *,
        require_persistent_db: bool | None = None,
    ) -> None:
        cleaned_url = (database_url or "").strip()
        self._is_postgres = cleaned_url.lower().startswith(("postgres://", "postgresql://"))
        if require_persistent_db is None:
            require_persistent = os.getenv("REQUIRE_PERSISTENT_DB", "").strip().lower() in _TRUTHY_ENV
        else:
            require_persistent = bool(require_persistent_db)
        if require_persistent and not self._is_postgres:
            raise RuntimeError(
                "REQUIRE_PERSISTENT_DB is enabled, but DATABASE_URL is not a PostgreSQL URL. "
                "Refusing to fall back to ephemeral SQLite."
            )
        self.database_url = _normalize_postgres_url(cleaned_url) if self._is_postgres else cleaned_url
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

            try:
                conn = psycopg.connect(
                    self.database_url,
                    connect_timeout=15,
                    row_factory=dict_row,
                )
            except psycopg.OperationalError:
                # Single retry for transient Neon free-tier compute wake-up from auto-suspend
                time.sleep(0.6)
                conn = psycopg.connect(
                    self.database_url,
                    connect_timeout=15,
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
            if self._is_postgres:
                for col_name, col_def in _USER_MIGRATION_COLUMNS:
                    self._exec(conn, f"ALTER TABLE users ADD COLUMN IF NOT EXISTS {col_name} {col_def}")
            else:
                cur = self._exec(conn, "PRAGMA table_info(users)")
                existing_cols = {
                    str(d["name"])
                    for row in cur.fetchall()
                    if (d := self._row_to_dict(row)) and d.get("name")
                }
                for col_name, col_def in _USER_MIGRATION_COLUMNS:
                    if col_name not in existing_cols:
                        self._exec(conn, f"ALTER TABLE users ADD COLUMN {col_name} {col_def}")

    def ping(self) -> dict[str, Any]:
        """Verify live connectivity and presence of all expected user/watchlist tables."""
        with self._connect() as conn:
            self._exec(conn, "SELECT 1")
            if self._is_postgres:
                cur = self._exec(
                    conn,
                    """
                    SELECT table_name AS name
                    FROM information_schema.tables
                    WHERE table_schema = 'public'
                    """,
                )
            else:
                cur = self._exec(
                    conn,
                    "SELECT name FROM sqlite_master WHERE type = 'table'",
                )
            found = {
                str(d["name"])
                for row in cur.fetchall()
                if (d := self._row_to_dict(row)) and d.get("name")
            }
        present = [t for t in _EXPECTED_TABLES if t in found]
        missing = [t for t in _EXPECTED_TABLES if t not in found]
        if missing:
            raise RuntimeError(f"Missing required tables: {', '.join(missing)}")
        return {
            "backend": self.backend_name,
            "ok": True,
            "tables": present,
        }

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
        auth_provider: str = "password",
        has_password: bool = True,
        email_verified: bool = False,
        email_verified_at: str | None = None,
        terms_accepted_at: str | None = None,
        legal_version: str | None = None,
    ) -> dict[str, Any]:
        default_wl_id = str(uuid.uuid4())
        has_pwd_int = 1 if has_password else 0
        verified_int = 1 if email_verified else 0
        try:
            with self._connect() as conn:
                self._exec(
                    conn,
                    """
                    INSERT INTO users (
                        id, email, password_hash, display_name,
                        auth_provider, has_password, email_verified, email_verified_at,
                        terms_accepted_at, legal_version,
                        created_at, updated_at, last_login_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        email,
                        password_hash,
                        display_name,
                        auth_provider,
                        has_pwd_int,
                        verified_int,
                        email_verified_at,
                        terms_accepted_at,
                        legal_version,
                        now_iso,
                        now_iso,
                        now_iso,
                    ),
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
            "auth_provider": auth_provider,
            "has_password": bool(has_password),
            "email_verified": bool(email_verified),
            "email_verified_at": email_verified_at,
            "terms_accepted_at": terms_accepted_at,
            "legal_version": legal_version,
            "created_at": now_iso,
            "updated_at": now_iso,
            "last_login_at": now_iso,
        }

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            cur = self._exec(
                conn,
                """
                SELECT
                    id, email, password_hash, display_name,
                    auth_provider, has_password, email_verified, email_verified_at,
                    terms_accepted_at, legal_version,
                    created_at, updated_at, last_login_at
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
                SELECT
                    id, email, password_hash, display_name,
                    auth_provider, has_password, email_verified, email_verified_at,
                    terms_accepted_at, legal_version,
                    created_at, updated_at, last_login_at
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

    def update_password_hash(self, user_id: str, password_hash: str, now_iso: str) -> bool:
        with self._connect() as conn:
            cur = self._exec(
                conn,
                "UPDATE users SET password_hash = ?, has_password = 1, updated_at = ? WHERE id = ?",
                (password_hash, now_iso, user_id),
            )
            return bool(cur.rowcount and cur.rowcount > 0)

    def mark_email_verified(self, user_id: str, now_iso: str) -> bool:
        with self._connect() as conn:
            cur = self._exec(
                conn,
                """
                UPDATE users
                SET email_verified = 1,
                    email_verified_at = COALESCE(email_verified_at, ?),
                    updated_at = ?
                WHERE id = ?
                """,
                (now_iso, now_iso, user_id),
            )
            return bool(cur.rowcount and cur.rowcount > 0)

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
                    u.auth_provider,
                    u.has_password,
                    u.email_verified,
                    u.email_verified_at,
                    u.terms_accepted_at,
                    u.legal_version,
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

    def delete_all_user_sessions(
        self,
        user_id: str,
        *,
        except_token_hash: str | None = None,
    ) -> int:
        with self._connect() as conn:
            if except_token_hash:
                cur = self._exec(
                    conn,
                    "DELETE FROM sessions WHERE user_id = ? AND token_hash != ?",
                    (user_id, except_token_hash),
                )
            else:
                cur = self._exec(conn, "DELETE FROM sessions WHERE user_id = ?", (user_id,))
            return max(0, int(cur.rowcount or 0))

    def purge_expired_sessions(self, now_iso: str) -> int:
        with self._connect() as conn:
            cur = self._exec(conn, "DELETE FROM sessions WHERE expires_at <= ?", (now_iso,))
            return max(0, int(cur.rowcount or 0))

    def create_password_reset_token(
        self,
        *,
        token_hash: str,
        user_id: str,
        created_at: str,
        expires_at: str,
    ) -> None:
        with self._connect() as conn:
            self._exec(
                conn,
                "DELETE FROM password_reset_tokens WHERE user_id = ? AND used_at IS NULL",
                (user_id,),
            )
            self._exec(
                conn,
                """
                INSERT INTO password_reset_tokens (token_hash, user_id, created_at, expires_at, used_at)
                VALUES (?, ?, ?, ?, NULL)
                """,
                (token_hash, user_id, created_at, expires_at),
            )

    def get_password_reset_token(self, token_hash: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            cur = self._exec(
                conn,
                """
                SELECT token_hash, user_id, created_at, expires_at, used_at
                FROM password_reset_tokens
                WHERE token_hash = ?
                """,
                (token_hash,),
            )
            return self._row_to_dict(cur.fetchone())

    def consume_password_reset_token(self, token_hash: str, now_iso: str) -> bool:
        with self._connect() as conn:
            cur = self._exec(
                conn,
                """
                UPDATE password_reset_tokens
                SET used_at = ?
                WHERE token_hash = ? AND used_at IS NULL AND expires_at > ?
                """,
                (now_iso, token_hash, now_iso),
            )
            return bool(cur.rowcount and cur.rowcount > 0)

    def purge_expired_password_reset_tokens(self, now_iso: str) -> int:
        with self._connect() as conn:
            cur = self._exec(
                conn,
                "DELETE FROM password_reset_tokens WHERE expires_at <= ?",
                (now_iso,),
            )
            return max(0, int(cur.rowcount or 0))

    def create_email_verification_token(
        self,
        *,
        token_hash: str,
        user_id: str,
        created_at: str,
        expires_at: str,
    ) -> None:
        with self._connect() as conn:
            self._exec(
                conn,
                "DELETE FROM email_verification_tokens WHERE user_id = ? AND used_at IS NULL",
                (user_id,),
            )
            self._exec(
                conn,
                """
                INSERT INTO email_verification_tokens (token_hash, user_id, created_at, expires_at, used_at)
                VALUES (?, ?, ?, ?, NULL)
                """,
                (token_hash, user_id, created_at, expires_at),
            )

    def get_email_verification_token(self, token_hash: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            cur = self._exec(
                conn,
                """
                SELECT token_hash, user_id, created_at, expires_at, used_at
                FROM email_verification_tokens
                WHERE token_hash = ?
                """,
                (token_hash,),
            )
            return self._row_to_dict(cur.fetchone())

    def consume_email_verification_token(self, token_hash: str, now_iso: str) -> bool:
        with self._connect() as conn:
            cur = self._exec(
                conn,
                """
                UPDATE email_verification_tokens
                SET used_at = ?
                WHERE token_hash = ? AND used_at IS NULL AND expires_at > ?
                """,
                (now_iso, token_hash, now_iso),
            )
            return bool(cur.rowcount and cur.rowcount > 0)

    def purge_expired_email_verification_tokens(self, now_iso: str) -> int:
        with self._connect() as conn:
            cur = self._exec(
                conn,
                "DELETE FROM email_verification_tokens WHERE expires_at <= ?",
                (now_iso,),
            )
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

    def _get_watchlist_items_in_tx(self, conn: Any, watchlist_id: str) -> list[dict[str, Any]]:
        cur = self._exec(
            conn,
            """
            SELECT id, ticker, note, position, added_at
            FROM watchlist_items
            WHERE watchlist_id = ?
            ORDER BY position ASC, added_at ASC
            """,
            (watchlist_id,),
        )
        items: list[dict[str, Any]] = []
        for row in cur.fetchall():
            d = self._row_to_dict(row)
            if d and d.get("ticker"):
                items.append(
                    {
                        "id": str(d["id"]),
                        "ticker": str(d["ticker"]),
                        "note": str(d.get("note") or ""),
                        "position": int(d["position"]),
                        "added_at": str(d["added_at"]),
                    }
                )
        return items

    def list_watchlists_with_tickers(self, user_id: str, now_iso: str) -> list[dict[str, Any]]:
        """List all watchlists for a user including ordered tickers, auto-ensuring a default list."""
        with self._connect() as conn:
            self._ensure_default_watchlist_in_tx(conn, user_id, now_iso)
            wl_cur = self._exec(
                conn,
                """
                SELECT id, name, is_default, position, created_at, updated_at
                FROM watchlists
                WHERE user_id = ?
                ORDER BY is_default DESC, position ASC, created_at ASC
                """,
                (user_id,),
            )
            wl_rows = [d for row in wl_cur.fetchall() if (d := self._row_to_dict(row))]

            items_cur = self._exec(
                conn,
                """
                SELECT i.watchlist_id, i.ticker
                FROM watchlist_items i
                JOIN watchlists w ON w.id = i.watchlist_id
                WHERE w.user_id = ?
                ORDER BY i.position ASC, i.added_at ASC
                """,
                (user_id,),
            )
            tickers_by_wl: dict[str, list[str]] = {}
            for row in items_cur.fetchall():
                d = self._row_to_dict(row)
                if d and d.get("watchlist_id") and d.get("ticker"):
                    tickers_by_wl.setdefault(str(d["watchlist_id"]), []).append(str(d["ticker"]))

            results: list[dict[str, Any]] = []
            for d in wl_rows:
                wl_id = str(d["id"])
                tickers = tickers_by_wl.get(wl_id, [])
                results.append(
                    {
                        "id": wl_id,
                        "name": str(d["name"]),
                        "is_default": bool(d["is_default"]),
                        "position": int(d["position"]),
                        "item_count": len(tickers),
                        "created_at": str(d["created_at"]),
                        "updated_at": str(d["updated_at"]),
                        "tickers": tickers,
                    }
                )
            return results

    def get_watchlist(self, user_id: str, watchlist_id: str) -> dict[str, Any] | None:
        """Fetch a single owned watchlist with its ordered items and ticker list."""
        with self._connect() as conn:
            cur = self._exec(
                conn,
                """
                SELECT id, name, is_default, position, created_at, updated_at
                FROM watchlists
                WHERE id = ? AND user_id = ?
                """,
                (watchlist_id, user_id),
            )
            d = self._row_to_dict(cur.fetchone())
            if not d:
                return None
            items = self._get_watchlist_items_in_tx(conn, watchlist_id)
            tickers = [it["ticker"] for it in items]
            return {
                "id": str(d["id"]),
                "name": str(d["name"]),
                "is_default": bool(d["is_default"]),
                "position": int(d["position"]),
                "item_count": len(items),
                "created_at": str(d["created_at"]),
                "updated_at": str(d["updated_at"]),
                "tickers": tickers,
                "items": items,
            }

    def create_watchlist(
        self,
        *,
        user_id: str,
        name: str,
        now_iso: str,
        max_watchlists: int = 10,
    ) -> dict[str, Any]:
        """Create a new custom watchlist for a user (enforcing max_watchlists limit)."""
        with self._connect() as conn:
            self._ensure_default_watchlist_in_tx(conn, user_id, now_iso)
            cur = self._exec(
                conn,
                """
                SELECT COUNT(*) AS cnt, MAX(position) AS max_pos
                FROM watchlists
                WHERE user_id = ?
                """,
                (user_id,),
            )
            stats = self._row_to_dict(cur.fetchone()) or {}
            cnt = int(stats.get("cnt") or 0)
            if cnt >= max_watchlists:
                raise WatchlistLimitError(f"Maximum of {max_watchlists} watchlists allowed per account.")
            max_pos = stats.get("max_pos")
            next_pos = (int(max_pos) + 1) if max_pos is not None else 0

            wl_id = str(uuid.uuid4())
            self._exec(
                conn,
                """
                INSERT INTO watchlists (id, user_id, name, is_default, position, created_at, updated_at)
                VALUES (?, ?, ?, 0, ?, ?, ?)
                """,
                (wl_id, user_id, name, next_pos, now_iso, now_iso),
            )
        return {
            "id": wl_id,
            "name": name,
            "is_default": False,
            "position": next_pos,
            "item_count": 0,
            "created_at": now_iso,
            "updated_at": now_iso,
            "tickers": [],
        }

    def rename_watchlist(
        self,
        *,
        user_id: str,
        watchlist_id: str,
        name: str,
        now_iso: str,
    ) -> dict[str, Any] | None:
        """Rename an owned watchlist; returns None if not found or not owned."""
        with self._connect() as conn:
            cur = self._exec(
                conn,
                """
                SELECT id, is_default, position, created_at
                FROM watchlists
                WHERE id = ? AND user_id = ?
                """,
                (watchlist_id, user_id),
            )
            existing = self._row_to_dict(cur.fetchone())
            if not existing:
                return None
            self._exec(
                conn,
                "UPDATE watchlists SET name = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                (name, now_iso, watchlist_id, user_id),
            )
            tickers = self._get_watchlist_tickers_in_tx(conn, watchlist_id)
        return {
            "id": str(existing["id"]),
            "name": name,
            "is_default": bool(existing["is_default"]),
            "position": int(existing["position"]),
            "item_count": len(tickers),
            "created_at": str(existing["created_at"]),
            "updated_at": now_iso,
            "tickers": tickers,
        }

    def delete_watchlist(self, *, user_id: str, watchlist_id: str) -> bool:
        """Delete a non-default owned watchlist; returns False if not found/owned."""
        with self._connect() as conn:
            cur = self._exec(
                conn,
                "SELECT id, is_default FROM watchlists WHERE id = ? AND user_id = ?",
                (watchlist_id, user_id),
            )
            existing = self._row_to_dict(cur.fetchone())
            if not existing:
                return False
            if bool(existing["is_default"]):
                raise DefaultWatchlistDeleteError("Default watchlist cannot be deleted.")
            self._exec(
                conn,
                "DELETE FROM watchlists WHERE id = ? AND user_id = ?",
                (watchlist_id, user_id),
            )
            return True

    def add_watchlist_item(
        self,
        *,
        user_id: str,
        watchlist_id: str,
        ticker: str,
        note: str,
        now_iso: str,
        update_note_if_exists: bool = False,
        max_items: int = 50,
    ) -> tuple[dict[str, Any], list[str]] | None:
        """Add a ticker to an owned watchlist (or update note idempotently if already present)."""
        with self._connect() as conn:
            wl_cur = self._exec(
                conn,
                "SELECT id FROM watchlists WHERE id = ? AND user_id = ?",
                (watchlist_id, user_id),
            )
            if self._row_to_dict(wl_cur.fetchone()) is None:
                return None

            existing_cur = self._exec(
                conn,
                """
                SELECT id, ticker, note, position, added_at
                FROM watchlist_items
                WHERE watchlist_id = ? AND ticker = ?
                """,
                (watchlist_id, ticker),
            )
            existing = self._row_to_dict(existing_cur.fetchone())
            if existing is not None:
                final_note = note if update_note_if_exists else str(existing.get("note") or "")
                if update_note_if_exists and final_note != str(existing.get("note") or ""):
                    self._exec(
                        conn,
                        "UPDATE watchlist_items SET note = ? WHERE id = ?",
                        (final_note, str(existing["id"])),
                    )
                    self._exec(
                        conn,
                        "UPDATE watchlists SET updated_at = ? WHERE id = ?",
                        (now_iso, watchlist_id),
                    )
                tickers = self._get_watchlist_tickers_in_tx(conn, watchlist_id)
                return (
                    {
                        "id": str(existing["id"]),
                        "ticker": str(existing["ticker"]),
                        "note": final_note,
                        "position": int(existing["position"]),
                        "added_at": str(existing["added_at"]),
                    },
                    tickers,
                )

            stats_cur = self._exec(
                conn,
                """
                SELECT COUNT(*) AS cnt, MAX(position) AS max_pos
                FROM watchlist_items
                WHERE watchlist_id = ?
                """,
                (watchlist_id,),
            )
            stats = self._row_to_dict(stats_cur.fetchone()) or {}
            cnt = int(stats.get("cnt") or 0)
            if cnt >= max_items:
                raise WatchlistLimitError(f"Watchlist cannot exceed {max_items} tickers.")
            max_pos = stats.get("max_pos")
            next_pos = (int(max_pos) + 1) if max_pos is not None else 0

            item_id = str(uuid.uuid4())
            self._exec(
                conn,
                """
                INSERT INTO watchlist_items (id, watchlist_id, ticker, note, position, added_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (item_id, watchlist_id, ticker, note, next_pos, now_iso),
            )
            self._exec(
                conn,
                "UPDATE watchlists SET updated_at = ? WHERE id = ?",
                (now_iso, watchlist_id),
            )
            tickers = self._get_watchlist_tickers_in_tx(conn, watchlist_id)
            return (
                {
                    "id": item_id,
                    "ticker": ticker,
                    "note": note,
                    "position": next_pos,
                    "added_at": now_iso,
                },
                tickers,
            )

    def update_watchlist_item(
        self,
        *,
        user_id: str,
        watchlist_id: str,
        ticker: str,
        note: str | None,
        position: int | None,
        now_iso: str,
    ) -> dict[str, Any] | None:
        """Update note and/or position of a ticker in an owned watchlist."""
        with self._connect() as conn:
            wl_cur = self._exec(
                conn,
                "SELECT id FROM watchlists WHERE id = ? AND user_id = ?",
                (watchlist_id, user_id),
            )
            if self._row_to_dict(wl_cur.fetchone()) is None:
                return None

            items = self._get_watchlist_items_in_tx(conn, watchlist_id)
            target_idx = next((idx for idx, it in enumerate(items) if it["ticker"] == ticker), None)
            if target_idx is None:
                return None

            target = dict(items[target_idx])
            if note is not None:
                target["note"] = note
                self._exec(
                    conn,
                    "UPDATE watchlist_items SET note = ? WHERE id = ?",
                    (note, target["id"]),
                )

            if position is not None:
                reordered = [it for idx, it in enumerate(items) if idx != target_idx]
                clamped_pos = max(0, min(int(position), len(reordered)))
                reordered.insert(clamped_pos, target)
                for idx, it in enumerate(reordered):
                    self._exec(
                        conn,
                        "UPDATE watchlist_items SET position = ? WHERE id = ?",
                        (idx, it["id"]),
                    )
                target["position"] = clamped_pos

            self._exec(
                conn,
                "UPDATE watchlists SET updated_at = ? WHERE id = ?",
                (now_iso, watchlist_id),
            )
            return target

    def delete_watchlist_item(
        self,
        *,
        user_id: str,
        watchlist_id: str,
        ticker: str,
        now_iso: str,
    ) -> list[str] | None:
        """Remove a ticker from an owned watchlist and compact item positions."""
        with self._connect() as conn:
            wl_cur = self._exec(
                conn,
                "SELECT id FROM watchlists WHERE id = ? AND user_id = ?",
                (watchlist_id, user_id),
            )
            if self._row_to_dict(wl_cur.fetchone()) is None:
                return None

            item_cur = self._exec(
                conn,
                "SELECT id FROM watchlist_items WHERE watchlist_id = ? AND ticker = ?",
                (watchlist_id, ticker),
            )
            if self._row_to_dict(item_cur.fetchone()) is None:
                return None

            self._exec(
                conn,
                "DELETE FROM watchlist_items WHERE watchlist_id = ? AND ticker = ?",
                (watchlist_id, ticker),
            )

            remaining = self._get_watchlist_items_in_tx(conn, watchlist_id)
            for idx, it in enumerate(remaining):
                if it["position"] != idx:
                    self._exec(
                        conn,
                        "UPDATE watchlist_items SET position = ? WHERE id = ?",
                        (idx, it["id"]),
                    )

            self._exec(
                conn,
                "UPDATE watchlists SET updated_at = ? WHERE id = ?",
                (now_iso, watchlist_id),
            )
            return [it["ticker"] for it in remaining]

    def reorder_watchlist_items(
        self,
        *,
        user_id: str,
        watchlist_id: str,
        ordered_tickers: list[str],
        now_iso: str,
    ) -> list[str] | None:
        """Reorder existing items in an owned watchlist, preserving unlisted items at the end."""
        with self._connect() as conn:
            wl_cur = self._exec(
                conn,
                "SELECT id FROM watchlists WHERE id = ? AND user_id = ?",
                (watchlist_id, user_id),
            )
            if self._row_to_dict(wl_cur.fetchone()) is None:
                return None

            current = self._get_watchlist_tickers_in_tx(conn, watchlist_id)
            current_set = set(current)

            final_order: list[str] = []
            seen: set[str] = set()
            for raw in ordered_tickers:
                sym = str(raw or "").strip().upper()
                if sym in current_set and sym not in seen:
                    seen.add(sym)
                    final_order.append(sym)
            for sym in current:
                if sym not in seen:
                    seen.add(sym)
                    final_order.append(sym)

            for idx, sym in enumerate(final_order):
                self._exec(
                    conn,
                    "UPDATE watchlist_items SET position = ? WHERE watchlist_id = ? AND ticker = ?",
                    (idx, watchlist_id, sym),
                )

            self._exec(
                conn,
                "UPDATE watchlists SET updated_at = ? WHERE id = ?",
                (now_iso, watchlist_id),
            )
            return final_order

    def delete_user(self, user_id: str) -> bool:
        """Permanently delete a user and all associated sessions, tokens, preferences, and watchlists."""
        with self._connect() as conn:
            self._exec(conn, "DELETE FROM password_reset_tokens WHERE user_id = ?", (user_id,))
            self._exec(conn, "DELETE FROM email_verification_tokens WHERE user_id = ?", (user_id,))
            self._exec(conn, "DELETE FROM sessions WHERE user_id = ?", (user_id,))
            self._exec(conn, "DELETE FROM user_preferences WHERE user_id = ?", (user_id,))
            wl_cur = self._exec(
                conn,
                "SELECT id FROM watchlists WHERE user_id = ?",
                (user_id,),
            )
            for wl_row in wl_cur.fetchall():
                wl_dict = self._row_to_dict(wl_row)
                if wl_dict:
                    self._exec(
                        conn,
                        "DELETE FROM watchlist_items WHERE watchlist_id = ?",
                        (wl_dict["id"],),
                    )
            self._exec(conn, "DELETE FROM watchlists WHERE user_id = ?", (user_id,))
            cur = self._exec(conn, "DELETE FROM users WHERE id = ?", (user_id,))
            return bool(cur.rowcount and cur.rowcount > 0)

    def export_user_data(self, user_id: str) -> dict[str, Any] | None:
        """Return portable account data (excluding password hash) for KVKK/GDPR export."""
        with self._connect() as conn:
            u_cur = self._exec(
                conn,
                """
                SELECT
                    id, email, display_name,
                    auth_provider, has_password, email_verified, email_verified_at,
                    terms_accepted_at, legal_version,
                    created_at, updated_at, last_login_at
                FROM users
                WHERE id = ?
                """,
                (user_id,),
            )
            user_row = self._row_to_dict(u_cur.fetchone())
            if user_row is None:
                return None

            p_cur = self._exec(
                conn,
                """
                SELECT theme, lang, default_quarters, updated_at
                FROM user_preferences
                WHERE user_id = ?
                """,
                (user_id,),
            )
            prefs_row = self._row_to_dict(p_cur.fetchone()) or {
                "theme": "light",
                "lang": "en",
                "default_quarters": 12,
                "updated_at": user_row["updated_at"],
            }

            wl_cur = self._exec(
                conn,
                """
                SELECT id, name, is_default, position, created_at, updated_at
                FROM watchlists
                WHERE user_id = ?
                ORDER BY is_default DESC, position ASC, created_at ASC
                """,
                (user_id,),
            )
            watchlists_out: list[dict[str, Any]] = []
            for raw_wl in wl_cur.fetchall():
                wl = self._row_to_dict(raw_wl)
                if not wl:
                    continue
                it_cur = self._exec(
                    conn,
                    """
                    SELECT ticker, note, position, added_at
                    FROM watchlist_items
                    WHERE watchlist_id = ?
                    ORDER BY position ASC, added_at ASC
                    """,
                    (wl["id"],),
                )
                items_out: list[dict[str, Any]] = []
                for raw_it in it_cur.fetchall():
                    it = self._row_to_dict(raw_it)
                    if it:
                        items_out.append(
                            {
                                "ticker": str(it["ticker"]),
                                "note": str(it.get("note") or ""),
                                "position": int(it.get("position") or 0),
                                "added_at": str(it.get("added_at") or ""),
                            }
                        )
                watchlists_out.append(
                    {
                        "id": str(wl["id"]),
                        "name": str(wl["name"]),
                        "is_default": bool(wl.get("is_default")),
                        "position": int(wl.get("position") or 0),
                        "created_at": str(wl.get("created_at") or ""),
                        "updated_at": str(wl.get("updated_at") or ""),
                        "items": items_out,
                    }
                )

            s_cur = self._exec(
                conn,
                """
                SELECT created_at, expires_at, user_agent
                FROM sessions
                WHERE user_id = ?
                ORDER BY created_at DESC
                """,
                (user_id,),
            )
            sessions_out: list[dict[str, Any]] = []
            for raw_sess in s_cur.fetchall():
                sess = self._row_to_dict(raw_sess)
                if sess:
                    sessions_out.append(
                        {
                            "created_at": str(sess.get("created_at") or ""),
                            "expires_at": str(sess.get("expires_at") or ""),
                            "user_agent": str(sess.get("user_agent") or ""),
                        }
                    )

            return {
                "profile": {
                    "id": str(user_row["id"]),
                    "email": str(user_row["email"]),
                    "display_name": str(user_row["display_name"]),
                    "auth_provider": str(user_row.get("auth_provider") or "password"),
                    "has_password": bool(user_row.get("has_password", 1)),
                    "email_verified": bool(user_row.get("email_verified", 0)),
                    "email_verified_at": user_row.get("email_verified_at"),
                    "terms_accepted_at": user_row.get("terms_accepted_at"),
                    "legal_version": user_row.get("legal_version"),
                    "created_at": str(user_row["created_at"]),
                    "updated_at": str(user_row["updated_at"]),
                    "last_login_at": user_row.get("last_login_at"),
                },
                "preferences": {
                    "theme": str(prefs_row["theme"]),
                    "lang": str(prefs_row["lang"]),
                    "default_quarters": int(prefs_row["default_quarters"]),
                    "updated_at": str(prefs_row["updated_at"]),
                },
                "sessions": sessions_out,
                "watchlists": watchlists_out,
            }
