"""Application configuration loaded from environment variables with safe local defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    app_name: str = "Catalyst & Earnings Backtest Terminal API"
    app_version: str = "0.1.0"
    cache_db_path: Path = Path(os.getenv("CACHE_DB_PATH", str(BASE_DIR / "data" / "cache.sqlite3")))
    earnings_cache_ttl_seconds: int = int(os.getenv("EARNINGS_CACHE_TTL_SECONDS", "14400"))
    cors_origins: tuple[str, ...] = tuple(
        origin.strip()
        for origin in os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",")
        if origin.strip()
    )


settings = Settings()
