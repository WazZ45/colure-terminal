"""Account registration, cookie-session auth, preferences, and watchlist sync service."""

from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import logging
import math
import re
import secrets
import threading
import time
from typing import Callable
import uuid
import weakref

from app.api.v1.legal_pages import CURRENT_LEGAL_VERSION
from app.db.user_store import DuplicateEmailError, UserStore
from app.models.auth import (
    AuthSessionResponse,
    AuthUserPublic,
    LoginRequest,
    RegisterRequest,
    UpdatePreferencesRequest,
    UserPreferencesPublic,
)
from app.services.mailer import Mailer, MailerError

logger = logging.getLogger(__name__)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,9}$")

SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
_MAX_TICKERS = 50


class AuthServiceError(Exception):
    """Domain exception carrying an HTTP status code and safe user-facing message."""

    def __init__(
        self,
        status_code: int,
        detail: str,
        *,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.retry_after = retry_after


_ACTIVE_LOCKOUTS_LOCK = threading.Lock()
_ACTIVE_LOCKOUTS: weakref.WeakSet[AccountLockoutTracker] = weakref.WeakSet()


class AccountLockoutTracker:
    """Thread-safe, memory-bounded per-email failed-login lockout tracker with TTL."""

    def __init__(
        self,
        *,
        max_failures: int = 5,
        lockout_seconds: float = 900.0,
        failure_window_seconds: float = 900.0,
        max_entries: int = 4096,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_failures = max(1, int(max_failures))
        self.lockout_seconds = max(1.0, float(lockout_seconds))
        self.failure_window_seconds = max(1.0, float(failure_window_seconds))
        self.max_entries = max(16, int(max_entries))
        self._clock = clock
        self._lock = threading.Lock()
        # email -> (failure_count, first_failure_ts, locked_until_ts)
        self._records: OrderedDict[str, tuple[int, float, float]] = OrderedDict()

        with _ACTIVE_LOCKOUTS_LOCK:
            _ACTIVE_LOCKOUTS.add(self)

    def reset(self) -> None:
        with self._lock:
            self._records.clear()

    def _evict_locked(self, now: float) -> None:
        if len(self._records) < self.max_entries:
            return
        expired = [
            key
            for key, (_cnt, first_ts, locked_until) in self._records.items()
            if locked_until <= now and (now - first_ts) >= self.failure_window_seconds
        ]
        for key in expired:
            self._records.pop(key, None)
        while len(self._records) >= self.max_entries:
            self._records.popitem(last=False)

    def get_lockout_retry_after(self, email: str) -> int:
        """Return remaining lockout seconds for `email`, or 0 if not locked."""
        now = self._clock()
        with self._lock:
            rec = self._records.get(email)
            if rec is None:
                return 0
            _cnt, first_ts, locked_until = rec
            if locked_until > now:
                self._records.move_to_end(email)
                return max(1, int(math.ceil(locked_until - now)))
            if locked_until > 0.0 or (now - first_ts) >= self.failure_window_seconds:
                self._records.pop(email, None)
            return 0

    def record_failure(self, email: str) -> int:
        """Record a failed login attempt for `email`. Returns lockout Retry-After if now locked, else 0."""
        now = self._clock()
        with self._lock:
            rec = self._records.get(email)
            if rec is None:
                self._evict_locked(now)
                count = 1
                first_ts = now
            else:
                prev_count, prev_first_ts, prev_locked_until = rec
                if prev_locked_until > now:
                    return max(1, int(math.ceil(prev_locked_until - now)))
                if prev_locked_until > 0.0 or (now - prev_first_ts) >= self.failure_window_seconds:
                    count = 1
                    first_ts = now
                else:
                    count = prev_count + 1
                    first_ts = prev_first_ts

            locked_until = (now + self.lockout_seconds) if count >= self.max_failures else 0.0
            self._records[email] = (count, first_ts, locked_until)
            self._records.move_to_end(email)
            if locked_until > now:
                return max(1, int(math.ceil(locked_until - now)))
            return 0

    def clear(self, email: str) -> None:
        with self._lock:
            self._records.pop(email, None)


def reset_login_lockouts() -> None:
    """Clear all active in-memory account lockout trackers (for deterministic tests)."""
    with _ACTIVE_LOCKOUTS_LOCK:
        trackers = list(_ACTIVE_LOCKOUTS)
    for tracker in trackers:
        tracker.reset()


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

    def __init__(
        self,
        store: UserStore,
        session_ttl_days: int = 30,
        *,
        mailer: Mailer | None = None,
        lockout_tracker: AccountLockoutTracker | None = None,
        max_failed_logins: int = 5,
        lockout_seconds: float = 900.0,
        reset_token_ttl_minutes: int = 30,
    ) -> None:
        self.store = store
        self.session_ttl_days = max(1, int(session_ttl_days))
        self.mailer = mailer or Mailer()
        self.lockout_tracker = lockout_tracker or AccountLockoutTracker(
            max_failures=max_failed_logins,
            lockout_seconds=lockout_seconds,
        )
        self.reset_token_ttl_minutes = max(1, int(reset_token_ttl_minutes))

    def reset_login_lockouts(self) -> None:
        """Clear tracked failed login attempts on this AuthService instance."""
        self.lockout_tracker.reset()

    def _build_session_response(self, user_row: dict) -> AuthSessionResponse:
        user_id = str(user_row.get("user_id") or user_row["id"])
        prefs_row = self.store.get_preferences(user_id)
        pinned = self.store.get_default_watchlist_tickers(user_id)
        raw_provider = str(user_row.get("auth_provider") or "password")
        auth_provider = "google" if raw_provider == "google" else "password"
        return AuthSessionResponse(
            authenticated=True,
            user=AuthUserPublic(
                id=user_id,
                email=str(user_row["email"]),
                display_name=str(user_row["display_name"]),
                created_at=str(user_row["created_at"]),
                auth_provider=auth_provider,
                has_password=bool(user_row.get("has_password", 1)),
                email_verified=bool(user_row.get("email_verified", 0)),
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
        if not req.terms_accepted:
            raise AuthServiceError(
                400,
                "You must accept the Terms & Disclaimer and Privacy & KVKK Notice to create an account.",
            )
        email = normalize_email(req.email)
        password = validate_password(req.password)
        display_name = normalize_display_name(req.display_name, email)
        guest_tickers = sanitize_tickers(req.guest_tickers)
        now = _utc_now()
        now_iso = _to_iso(now)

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
                auth_provider="password",
                has_password=True,
                email_verified=False,
                terms_accepted_at=now_iso,
                legal_version=CURRENT_LEGAL_VERSION,
            )
        except DuplicateEmailError as exc:
            raise AuthServiceError(409, "An account with this email already exists.") from exc

        if guest_tickers:
            self.store.replace_default_watchlist_tickers(user_id, guest_tickers, now_iso)

        verify_raw_token, verify_token_hash = generate_session_token()
        verify_expires_at = _to_iso(now + timedelta(hours=24))
        self.store.create_email_verification_token(
            token_hash=verify_token_hash,
            user_id=user_id,
            created_at=now_iso,
            expires_at=verify_expires_at,
        )
        try:
            self.mailer.send_verification_email(
                to_email=email,
                verify_token=verify_raw_token,
                ttl_hours=24,
            )
        except MailerError as exc:
            logger.warning("Verification email delivery failed for user_id=%s: %s", user_id, exc)

        raw_token = self._issue_session(user_id, user_agent=user_agent)
        return self._build_session_response(user_row), raw_token

    def login(self, req: LoginRequest, user_agent: str = "") -> tuple[AuthSessionResponse, str]:
        email = normalize_email(req.email)
        password = str(req.password or "")

        retry_after = self.lockout_tracker.get_lockout_retry_after(email)
        if retry_after > 0:
            raise AuthServiceError(
                429,
                f"Account temporarily locked due to too many failed login attempts. Try again in {retry_after}s.",
                retry_after=retry_after,
            )

        if not password or len(password) > 128:
            user_row = self.store.get_user_by_email(email)
            if user_row is not None:
                self.lockout_tracker.record_failure(email)
            raise AuthServiceError(401, "Invalid email or password.")

        user_row = self.store.get_user_by_email(email)
        if user_row is None:
            # Equalize timing to avoid simple user-enumeration side channels
            verify_password(password, _DUMMY_HASH)
            raise AuthServiceError(401, "Invalid email or password.")

        if not verify_password(password, str(user_row.get("password_hash") or "")):
            self.lockout_tracker.record_failure(email)
            raise AuthServiceError(401, "Invalid email or password.")

        self.lockout_tracker.clear(email)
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

    def logout_all(self, user_id: str) -> int:
        return self.store.delete_all_user_sessions(user_id)

    def change_password(
        self,
        user_id: str,
        current_password: str,
        new_password: str,
        *,
        user_agent: str = "",
    ) -> str:
        user_row = self.store.get_user_by_id(user_id)
        if user_row is None:
            raise AuthServiceError(401, "Authentication required.")

        has_password = bool(user_row.get("has_password", 1))
        if has_password:
            raw_current = str(current_password or "")
            if not raw_current or len(raw_current) > 128:
                raise AuthServiceError(401, "Current password is incorrect.")
            if not verify_password(raw_current, str(user_row.get("password_hash") or "")):
                raise AuthServiceError(401, "Current password is incorrect.")

            validated_new = validate_password(new_password)
            if hmac.compare_digest(raw_current.encode("utf-8"), validated_new.encode("utf-8")):
                raise AuthServiceError(400, "New password must be different from your current password.")
        else:
            validated_new = validate_password(new_password)

        now_iso = _to_iso(_utc_now())
        new_hash = hash_password(validated_new)
        self.store.update_password_hash(user_id, new_hash, now_iso)
        # Revoke all existing sessions (including other devices) and rotate to a fresh session token
        self.store.delete_all_user_sessions(user_id)
        self.lockout_tracker.clear(str(user_row["email"]).strip().lower())
        return self._issue_session(user_id, user_agent=user_agent)

    def request_password_reset(self, raw_email: str) -> None:
        """
        Initiate password reset without disclosing whether the email exists.

        Generates a single-use SHA-256 hashed token with TTL and dispatches it via Mailer.
        """
        email = str(raw_email or "").strip().lower()
        if not email or len(email) > 254 or not EMAIL_RE.fullmatch(email):
            return

        now = _utc_now()
        now_iso = _to_iso(now)
        self.store.purge_expired_password_reset_tokens(now_iso)

        user_row = self.store.get_user_by_email(email)
        if user_row is None:
            return

        raw_token, token_hash = generate_session_token()
        expires_at = _to_iso(now + timedelta(minutes=self.reset_token_ttl_minutes))
        self.store.create_password_reset_token(
            token_hash=token_hash,
            user_id=str(user_row["id"]),
            created_at=now_iso,
            expires_at=expires_at,
        )
        try:
            self.mailer.send_password_reset_email(
                to_email=email,
                reset_token=raw_token,
                ttl_minutes=self.reset_token_ttl_minutes,
            )
        except MailerError as exc:
            logger.error("Password reset email delivery failed for user_id=%s: %s", user_row["id"], exc)

    def reset_password(self, raw_token: str, new_password: str) -> None:
        """Validate single-use reset token, update password hash, and revoke all user sessions."""
        validated_new = validate_password(new_password)
        cleaned_token = str(raw_token or "").strip()
        if not cleaned_token or len(cleaned_token) > 256:
            raise AuthServiceError(400, "Invalid or expired password reset token.")

        token_hash = hash_session_token(cleaned_token)
        token_row = self.store.get_password_reset_token(token_hash)
        if token_row is None:
            raise AuthServiceError(400, "Invalid or expired password reset token.")

        now = _utc_now()
        now_iso = _to_iso(now)
        expires_at = _parse_iso(str(token_row.get("expires_at") or ""))
        if token_row.get("used_at") is not None or expires_at is None or expires_at <= now:
            raise AuthServiceError(400, "Invalid or expired password reset token.")

        if not self.store.consume_password_reset_token(token_hash, now_iso):
            raise AuthServiceError(400, "Invalid or expired password reset token.")

        user_id = str(token_row["user_id"])
        user_row = self.store.get_user_by_id(user_id)
        if user_row is None:
            raise AuthServiceError(400, "Invalid or expired password reset token.")

        new_hash = hash_password(validated_new)
        self.store.update_password_hash(user_id, new_hash, now_iso)
        self.store.delete_all_user_sessions(user_id)
        self.lockout_tracker.clear(str(user_row["email"]).strip().lower())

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

    def request_email_verification(self, user_id: str) -> bool:
        """Issue and dispatch a fresh 24h verification email if the user is not yet verified."""
        user_row = self.store.get_user_by_id(user_id)
        if user_row is None:
            raise AuthServiceError(401, "Authentication required.")
        if bool(user_row.get("email_verified", 0)):
            return False

        now = _utc_now()
        now_iso = _to_iso(now)
        self.store.purge_expired_email_verification_tokens(now_iso)

        raw_token, token_hash = generate_session_token()
        expires_at = _to_iso(now + timedelta(hours=24))
        self.store.create_email_verification_token(
            token_hash=token_hash,
            user_id=user_id,
            created_at=now_iso,
            expires_at=expires_at,
        )
        try:
            self.mailer.send_verification_email(
                to_email=str(user_row["email"]),
                verify_token=raw_token,
                ttl_hours=24,
            )
        except MailerError as exc:
            logger.warning("Verification email delivery failed for user_id=%s: %s", user_id, exc)
        return True

    def verify_email(self, raw_token: str) -> None:
        """Validate and atomically consume a single-use email verification token."""
        cleaned_token = str(raw_token or "").strip()
        if not cleaned_token or len(cleaned_token) > 256:
            raise AuthServiceError(400, "Invalid or expired email verification token.")

        token_hash = hash_session_token(cleaned_token)
        token_row = self.store.get_email_verification_token(token_hash)
        if token_row is None:
            raise AuthServiceError(400, "Invalid or expired email verification token.")

        now = _utc_now()
        now_iso = _to_iso(now)
        expires_at = _parse_iso(str(token_row.get("expires_at") or ""))
        if token_row.get("used_at") is not None or expires_at is None or expires_at <= now:
            raise AuthServiceError(400, "Invalid or expired email verification token.")

        if not self.store.consume_email_verification_token(token_hash, now_iso):
            raise AuthServiceError(400, "Invalid or expired email verification token.")

        user_id = str(token_row["user_id"])
        user_row = self.store.get_user_by_id(user_id)
        if user_row is None:
            raise AuthServiceError(400, "Invalid or expired email verification token.")

        self.store.mark_email_verified(user_id, now_iso)

    def delete_account(self, user_id: str, password: str = "", *, confirm_email: str = "") -> None:
        user_row = self.store.get_user_by_id(user_id)
        if user_row is None:
            raise AuthServiceError(401, "Authentication required.")
        if bool(user_row.get("has_password", 1)):
            raw_pwd = str(password or "")
            if not raw_pwd or len(raw_pwd) > 128:
                raise AuthServiceError(401, "Invalid password.")
            if not verify_password(raw_pwd, str(user_row.get("password_hash") or "")):
                raise AuthServiceError(401, "Invalid password.")
        else:
            expected_email = str(user_row["email"]).strip().lower().encode("utf-8")
            provided_email = str(confirm_email or "").strip().lower().encode("utf-8")
            if not provided_email or not hmac.compare_digest(provided_email, expected_email):
                raise AuthServiceError(
                    400,
                    "Please enter your account email address to confirm permanent deletion.",
                )
        self.store.delete_user(user_id)

    def login_or_register_oauth_user(
        self,
        *,
        email: str,
        display_name: str = "",
        lang: str = "en",
        theme: str = "light",
        user_agent: str = "",
        terms_accepted: bool = False,
    ) -> tuple[AuthSessionResponse, str]:
        """Sign in an existing verified-email account or create a new passwordless-random account."""
        norm_email = normalize_email(email)
        now_iso = _to_iso(_utc_now())
        clean_lang = "tr" if lang == "tr" else "en"
        clean_theme = "dark" if theme == "dark" else "light"

        self.lockout_tracker.clear(norm_email)
        existing = self.store.get_user_by_email(norm_email)
        if existing is not None:
            user_id = str(existing["id"])
            self.store.update_last_login(user_id, now_iso)
            if not bool(existing.get("email_verified", 0)):
                self.store.mark_email_verified(user_id, now_iso)
                existing["email_verified"] = 1
                existing["email_verified_at"] = existing.get("email_verified_at") or now_iso
            raw_token = self._issue_session(user_id, user_agent=user_agent)
            return self._build_session_response(existing), raw_token

        if not terms_accepted:
            raise AuthServiceError(400, "google_consent_required")

        norm_name = normalize_display_name(display_name, norm_email)
        user_id = str(uuid.uuid4())
        pw_hash = hash_password(secrets.token_urlsafe(32))
        try:
            user_row = self.store.create_user(
                user_id=user_id,
                email=norm_email,
                password_hash=pw_hash,
                display_name=norm_name,
                now_iso=now_iso,
                lang=clean_lang,
                theme=clean_theme,
                default_quarters=12,
                auth_provider="google",
                has_password=False,
                email_verified=True,
                email_verified_at=now_iso,
                terms_accepted_at=now_iso,
                legal_version=CURRENT_LEGAL_VERSION,
            )
        except DuplicateEmailError:
            # Handle rare concurrent callback for the same email gracefully
            user_row = self.store.get_user_by_email(norm_email)
            if user_row is None:
                raise AuthServiceError(500, "Unable to complete Google sign-in.") from None
            user_id = str(user_row["id"])
            self.store.update_last_login(user_id, now_iso)
            if not bool(user_row.get("email_verified", 0)):
                self.store.mark_email_verified(user_id, now_iso)
                user_row["email_verified"] = 1
                user_row["email_verified_at"] = user_row.get("email_verified_at") or now_iso

        raw_token = self._issue_session(str(user_row["id"]), user_agent=user_agent)
        return self._build_session_response(user_row), raw_token

    def export_account_data(self, user_id: str) -> dict:
        data = self.store.export_user_data(user_id)
        if data is None:
            raise AuthServiceError(401, "Authentication required.")
        return {
            "service": "Colure",
            "exported_at": _to_iso(_utc_now()),
            **data,
        }
