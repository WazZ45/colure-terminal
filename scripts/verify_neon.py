"""Verify Neon PostgreSQL L2 market cache connectivity and the `api_cache` table."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from urllib.parse import urlsplit, urlunsplit

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import settings  # noqa: E402
from app.db.cache import _normalize_postgres_url  # noqa: E402


def _mask_database_url(url: str) -> str:
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if parsed.port:
        host = f"{host}:{parsed.port}"
    netloc = f"***@{host}" if parsed.username else host
    return urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, ""))


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify Colure L2 market cache database connectivity.")
    parser.add_argument(
        "--require-postgres",
        action="store_true",
        help="Fail with exit code 1 if DATABASE_URL is not configured for PostgreSQL.",
    )
    args = parser.parse_args()

    db_url = settings.database_url.strip()
    is_pg = db_url.lower().startswith(("postgres://", "postgresql://"))

    if args.require_postgres and not is_pg:
        print("ERROR: DATABASE_URL is not set to a PostgreSQL (Neon) connection string.", file=sys.stderr)
        return 1

    if not is_pg:
        print(f"OK: local SQLite cache mode ({settings.cache_db_path})")
        return 0

    normalized = _normalize_postgres_url(db_url)
    print(f"Target: {_mask_database_url(normalized)}")

    try:
        import psycopg

        with psycopg.connect(normalized, connect_timeout=15) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.execute(
                    """
                    SELECT COUNT(*)
                    FROM information_schema.tables
                    WHERE table_schema = 'public' AND table_name = 'api_cache'
                    """
                )
                has_table = bool(cur.fetchone()[0])
                row_count = 0
                if has_table:
                    cur.execute("SELECT COUNT(*) FROM api_cache")
                    row_count = int(cur.fetchone()[0])
    except Exception as exc:
        print(f"FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print(f"OK: backend=postgres api_cache_table={has_table} cached_rows={row_count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
