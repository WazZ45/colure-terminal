"""Application configuration loaded from environment variables with safe local defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    return int(raw) if raw else default


def _parse_cors_origins() -> tuple[str, ...]:
    raw = os.getenv("CORS_ORIGINS", "").strip()
    if raw:
        return tuple(origin.strip() for origin in raw.split(",") if origin.strip())

    defaults = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ]
    render_url = os.getenv("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    if render_url and render_url not in defaults:
        defaults.append(render_url)
    return tuple(defaults)


@dataclass(frozen=True)
class Settings:
    app_name: str = "Catalyst & Earnings Backtest Terminal API"
    app_version: str = "0.1.0"
    host: str = os.getenv("HOST", "0.0.0.0").strip() or "0.0.0.0"
    port: int = _int_env("PORT", 8000)
    cache_db_path: Path = Path(
        os.getenv("CACHE_DB_PATH", "").strip() or str(BASE_DIR / "data" / "cache.sqlite3")
    )
    database_url: str = os.getenv("DATABASE_URL", "").strip()
    user_db_path: Path = Path(
        os.getenv("USER_DB_PATH", "").strip() or str(BASE_DIR / "data" / "users.sqlite3")
    )
    session_ttl_days: int = _int_env("SESSION_TTL_DAYS", 30)
    session_cookie_name: str = (
        os.getenv("SESSION_COOKIE_NAME", "catalyst_session").strip() or "catalyst_session"
    )
    earnings_cache_ttl_seconds: int = _int_env("EARNINGS_CACHE_TTL_SECONDS", 14400)
    cors_origins: tuple[str, ...] = _parse_cors_origins()


settings = Settings()
