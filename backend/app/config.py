"""Application configuration loaded from environment variables with safe local defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]


def _load_dotenv(path: Path) -> None:
    """Load simple KEY=VALUE pairs from a local .env file without overriding OS env vars."""
    if not path.is_file():
        return
    try:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if not key or not key.replace("_", "").isalnum():
                continue
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
                val = val[1:-1]
            os.environ.setdefault(key, val)
    except OSError:
        return


_load_dotenv(BASE_DIR / ".env")


_TRUTHY_ENV = frozenset({"1", "true", "yes", "on"})


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in _TRUTHY_ENV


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


_DEFAULT_CONTACT_EMAIL = os.getenv("CONTACT_EMAIL", "contact@colureterminal.com").strip() or "contact@colureterminal.com"


@dataclass(frozen=True)
class Settings:
    app_name: str = "Colure — Earnings & Macro Analytics API"
    app_version: str = "3.2.1"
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
    disable_docs: bool = _bool_env("DISABLE_DOCS", False)
    enable_accounts: bool = _bool_env("ENABLE_ACCOUNTS", True)
    require_persistent_db: bool = _bool_env("REQUIRE_PERSISTENT_DB", False)
    trusted_proxy_hops: int = _int_env("TRUSTED_PROXY_HOPS", 1)
    trust_cloudflare_header: bool = _bool_env("TRUST_CLOUDFLARE_HEADER", False)
    public_base_url: str = (
        os.getenv("PUBLIC_BASE_URL", "https://colureterminal.com").strip().rstrip("/") or "https://colureterminal.com"
    )
    contact_email: str = _DEFAULT_CONTACT_EMAIL
    sec_user_agent: str = (
        os.getenv("SEC_USER_AGENT", "").strip() or f"Colure/1.0 ({_DEFAULT_CONTACT_EMAIL})"
    )


settings = Settings()


def is_accounts_enabled() -> bool:
    """Dynamically check whether user accounts & cookie sessions are enabled."""
    raw = os.getenv("ENABLE_ACCOUNTS")
    if raw is None:
        return settings.enable_accounts
    return raw.strip().lower() in _TRUTHY_ENV
