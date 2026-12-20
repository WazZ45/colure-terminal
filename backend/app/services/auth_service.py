"""Account registration, cookie-session auth, preferences, and watchlist sync service."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import re
import secrets
import uuid

from app.db.user_store import DuplicateEmailError, UserStore
from app.models.auth import (
    AuthSessionResponse,
    AuthUserPublic,
    LoginRequest,
    RegisterRequest,
    UpdatePreferencesRequest,
    UserPreferencesPublic,
)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,9}$")

SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
_MAX_TICKERS = 50


class AuthServiceError(Exception):
    """Domain exception carrying an HTTP status code and safe user-facing message."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _to_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _parse_iso(raw: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


def hash_password(password: str) -> str:
    """Hash a password using stdlib scrypt (~16 MB peak, Render 512 MB safe)."""
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_DKLEN,
    )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against a stored scrypt hash in constant time."""
    if not isinstance(stored_hash, str) or not stored_hash:
        return False
    try:
        parts = stored_hash.split("$")
        if len(parts) != 6 or parts[0] != "scrypt":
            return False
        n = int(parts[1])
        r = int(parts[2])
        p = int(parts[3])
        salt = bytes.fromhex(parts[4])
        expected = bytes.fromhex(parts[5])
        if n <= 0 or r <= 0 or p <= 0 or not salt or not expected:
            return False
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            dklen=len(expected),
        )
        return hmac.compare_digest(derived, expected)
    except (ValueError, TypeError):
        return False


def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_session_token() -> tuple[str, str]:
    raw_token = secrets.token_urlsafe(32)
    return raw_token, hash_session_token(raw_token)


def normalize_email(raw_email: str) -> str:
    email = str(raw_email or "").strip().lower()
    if not email or len(email) > 254 or not EMAIL_RE.fullmatch(email):
        raise AuthServiceError(400, "Please enter a valid email address.")
    return email


def validate_password(raw_password: str) -> str:
    pwd = str(raw_password or "")
    if len(pwd) < 8:
        raise AuthServiceError(400, "Password must be at least 8 characters long.")
    if len(pwd) > 128:
        raise AuthServiceError(400, "Password must be 128 characters or fewer.")
    return pwd


def normalize_display_name(raw_name: str, email: str) -> str:
    cleaned = " ".join(str(raw_name or "").strip().split())
    if cleaned:
        return cleaned[:48]
    local_part = email.split("@", 1)[0].strip()
    return (local_part or "Investor")[:48]


def sanitize_tickers(raw_tickers: list[str] | None, *, max_items: int = _MAX_TICKERS) -> list[str]:
    if not raw_tickers:
        return []
    seen: set[str] = set()
    cleaned: list[str] = []
    for item in raw_tickers:
        sym = str(item or "").strip().upper()
        if not sym or ".." in sym or not TICKER_RE.fullmatch(sym):
            continue
        if sym in seen:
            continue
        seen.add(sym)
        cleaned.append(sym)
        if len(cleaned) >= max_items:
            break
    return cleaned


_DUMMY_HASH = hash_password("catalyst-dummy-timing-guard")


class AuthService:
    """Orchestrates account lifecycle, hashed cookie sessions, and user data sync."""

    def __init__(self, store: UserStore, session_ttl_days: int = 30) -> None:
        self.store = store
        self.session_ttl_days = max(1, int(session_ttl_days))

    def _build_session_response(self, user_row: dict) -> AuthSessionResponse:
        user_id = str(user_row.get("user_id") or user_row["id"])
        prefs_row = self.store.get_preferences(user_id)
        pinned = self.store.get_default_watchlist_tickers(user_id)
        return AuthSessionResponse(
            authenticated=True,
            user=AuthUserPublic(
                id=user_id,
                email=str(user_row["email"]),
                display_name=str(user_row["display_name"]),
                created_at=str(user_row["created_at"]),
            ),
            preferences=UserPreferencesPublic(
                theme=prefs_row["theme"],
                lang=prefs_row["lang"],
                default_quarters=prefs_row["default_quarters"],
            ),
            pinned_tickers=pinned,
        )

    def _issue_session(self, user_id: str, user_agent: str = "") -> str:
        now = _utc_now()
        expires = now + timedelta(days=self.session_ttl_days)
        raw_token, token_hash = generate_session_token()
        self.store.create_session(
            token_hash=token_hash,
            user_id=user_id,
            created_at=_to_iso(now),
            expires_at=_to_iso(expires),
            user_agent=user_agent,
        )
        return raw_token

    def register(self, req: RegisterRequest, user_agent: str = "") -> tuple[AuthSessionResponse, str]:
        email = normalize_email(req.email)
        password = validate_password(req.password)
        display_name = normalize_display_name(req.display_name, email)
        guest_tickers = sanitize_tickers(req.guest_tickers)
        now_iso = _to_iso(_utc_now())

        user_id = str(uuid.uuid4())
        pw_hash = hash_password(password)
        try:
            user_row = self.store.create_user(
                user_id=user_id,
                email=email,
                password_hash=pw_hash,
                display_name=display_name,
                now_iso=now_iso,
                lang=req.lang,
                theme=req.theme,
                default_quarters=12,
            )
        except DuplicateEmailError as exc:
            raise AuthServiceError(409, "An account with this email already exists.") from exc

        if guest_tickers:
            self.store.replace_default_watchlist_tickers(user_id, guest_tickers, now_iso)

        raw_token = self._issue_session(user_id, user_agent=user_agent)
        return self._build_session_response(user_row), raw_token

    def login(self, req: LoginRequest, user_agent: str = "") -> tuple[AuthSessionResponse, str]:
        email = normalize_email(req.email)
        password = str(req.password or "")
        if not password or len(password) > 128:
            raise AuthServiceError(401, "Invalid email or password.")

        user_row = self.store.get_user_by_email(email)
        if user_row is None:
            # Equalize timing to avoid simple user-enumeration side channels
            verify_password(password, _DUMMY_HASH)
            raise AuthServiceError(401, "Invalid email or password.")

        if not verify_password(password, str(user_row.get("password_hash") or "")):
            raise AuthServiceError(401, "Invalid email or password.")

        now_iso = _to_iso(_utc_now())
        user_id = str(user_row["id"])
        self.store.update_last_login(user_id, now_iso)
        self.store.purge_expired_sessions(now_iso)

        guest_tickers = sanitize_tickers(req.guest_tickers)
        if guest_tickers:
            self.store.merge_default_watchlist_tickers(user_id, guest_tickers, now_iso, max_items=_MAX_TICKERS)

        raw_token = self._issue_session(user_id, user_agent=user_agent)
        return self._build_session_response(user_row), raw_token

    def get_session(self, raw_token: str | None) -> tuple[AuthSessionResponse, bool]:
        if not raw_token or not raw_token.strip():
            return AuthSessionResponse(authenticated=False), False

        token_hash = hash_session_token(raw_token.strip())
        session_row = self.store.get_session_with_user(token_hash)
        if session_row is None:
            return AuthSessionResponse(authenticated=False), True

        expires_at = _parse_iso(str(session_row.get("expires_at") or ""))
        if expires_at is None or expires_at <= _utc_now():
            self.store.delete_session(token_hash)
            return AuthSessionResponse(authenticated=False), True

        return self._build_session_response(session_row), False

    def require_user_id(self, raw_token: str | None) -> str:
        if not raw_token or not raw_token.strip():
            raise AuthServiceError(401, "Authentication required.")
        token_hash = hash_session_token(raw_token.strip())
        session_row = self.store.get_session_with_user(token_hash)
        if session_row is None:
            raise AuthServiceError(401, "Authentication required.")
        expires_at = _parse_iso(str(session_row.get("expires_at") or ""))
        if expires_at is None or expires_at <= _utc_now():
            self.store.delete_session(token_hash)
            raise AuthServiceError(401, "Authentication required.")
        return str(session_row["user_id"])

    def logout(self, raw_token: str | None) -> None:
        if not raw_token or not raw_token.strip():
            return
        self.store.delete_session(hash_session_token(raw_token.strip()))

    def update_preferences(
        self,
        user_id: str,
        req: UpdatePreferencesRequest,
    ) -> UserPreferencesPublic:
        now_iso = _to_iso(_utc_now())
        updated = self.store.upsert_preferences(
            user_id,
            theme=req.theme,
            lang=req.lang,
            default_quarters=req.default_quarters,
            now_iso=now_iso,
        )
        return UserPreferencesPublic(
            theme=updated["theme"],
            lang=updated["lang"],
            default_quarters=updated["default_quarters"],
        )

    def update_watchlist(self, user_id: str, tickers: list[str]) -> list[str]:
        cleaned = sanitize_tickers(tickers, max_items=_MAX_TICKERS)
        now_iso = _to_iso(_utc_now())
        return self.store.replace_default_watchlist_tickers(user_id, cleaned, now_iso)

    def delete_account(self, user_id: str, password: str) -> None:
        user_row = self.store.get_user_by_id(user_id)
        if user_row is None:
            raise AuthServiceError(401, "Authentication required.")
        raw_pwd = str(password or "")
        if not raw_pwd or len(raw_pwd) > 128:
            raise AuthServiceError(401, "Invalid password.")
        if not verify_password(raw_pwd, str(user_row.get("password_hash") or "")):
            raise AuthServiceError(401, "Invalid password.")
        self.store.delete_user(user_id)

    def export_account_data(self, user_id: str) -> dict:
        data = self.store.export_user_data(user_id)
        if data is None:
            raise AuthServiceError(401, "Authentication required.")
        return {
            "service": "Colure",
            "exported_at": _to_iso(_utc_now()),
            **data,
        }
