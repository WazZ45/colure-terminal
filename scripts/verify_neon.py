"""Verify database connectivity (Neon PostgreSQL or local SQLite fallback) and schema tables."""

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
from app.db.user_store import UserStore  # noqa: E402


def _mask_database_url(url: str) -> str:
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if parsed.port:
        host = f"{host}:{parsed.port}"
    netloc = f"***@{host}" if parsed.username else host
    return urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, ""))


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify Catalyst Terminal user database connectivity.")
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

    if is_pg:
        print(f"Target: {_mask_database_url(db_url)}")
    else:
        print(f"Target: local SQLite fallback ({settings.user_db_path})")

    try:
        store = UserStore(database_url=db_url, sqlite_path=settings.user_db_path)
        result = store.ping()
    except Exception as exc:
        print(f"FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    tables = ", ".join(result["tables"])
    print(f"OK: backend={result['backend']} tables=[{tables}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
