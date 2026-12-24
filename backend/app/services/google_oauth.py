"""Minimal, zero-dependency Google OAuth 2.0 Authorization Code flow helpers with PKCE and signed state."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
import secrets
import time
from urllib.parse import urlencode

import requests

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"


class GoogleOAuthError(Exception):
    """Raised when Google OAuth token exchange or profile verification fails."""


@dataclass(frozen=True)
class GoogleUserInfo:
    sub: str
    email: str
    name: str
    email_verified: bool


def get_google_oauth_config() -> tuple[str, str, str]:
    """Read Google OAuth settings dynamically from environment variables."""
    client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
    redirect_uri = os.getenv("GOOGLE_REDIRECT_URI", "").strip()
    return client_id, client_secret, redirect_uri


def is_google_oauth_configured() -> bool:
    """Return True iff both GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are configured."""
    client_id, client_secret, _ = get_google_oauth_config()
    return bool(client_id and client_secret)


def resolve_google_redirect_uri(request_base_url: str) -> str:
    """Use explicit GOOGLE_REDIRECT_URI if set, else derive callback URL from request origin."""
    _, _, configured_uri = get_google_oauth_config()
    if configured_uri:
        return configured_uri
    return f"{request_base_url.rstrip('/')}/api/v1/auth/google/callback"


def resolve_oauth_state_secret(client_secret: str) -> str:
    """Resolve the HMAC signing secret for the OAuth state cookie."""
    return os.getenv("OAUTH_STATE_SECRET", "").strip() or client_secret


def generate_pkce_pair() -> tuple[str, str]:
    """Generate a high-entropy PKCE (code_verifier, S256 code_challenge) pair."""
    code_verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    code_challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return code_verifier, code_challenge


def _hmac_state_signature(body: str, secret: str) -> str:
    mac = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).decode("ascii").rstrip("=")


def sign_oauth_state_payload(payload: dict[str, str], secret: str) -> str:
    """Serialize, timestamp, and HMAC-SHA256 sign an OAuth state cookie payload."""
    if not secret:
        raise ValueError("OAuth state secret must not be empty.")
    signed_payload = {str(k): str(v) for k, v in payload.items()}
    signed_payload["iat"] = str(int(time.time()))
    raw = json.dumps(signed_payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    body = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = _hmac_state_signature(body, secret)
    return f"{body}.{sig}"


def verify_oauth_state_payload(
    raw_cookie: str | None,
    secret: str,
    *,
    max_age_seconds: int = 600,
) -> dict[str, str]:
    """Verify HMAC signature and freshness of an OAuth state cookie; return {} on failure."""
    if not raw_cookie or not secret:
        return {}
    parts = raw_cookie.split(".")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return {}
    body, sig = parts
    expected_sig = _hmac_state_signature(body, secret)
    if not hmac.compare_digest(sig, expected_sig):
        return {}
    try:
        padded = body + ("=" * ((4 - len(body) % 4) % 4))
        parsed = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        if not isinstance(parsed, dict):
            return {}
        iat = int(str(parsed.get("iat", "")))
        age = int(time.time()) - iat
        if age < -30 or age > max_age_seconds:
            return {}
        return {str(k): str(v) for k, v in parsed.items()}
    except Exception:
        return {}


def build_google_authorize_url(
    *,
    client_id: str,
    redirect_uri: str,
    state_token: str,
    code_challenge: str | None = None,
) -> str:
    """Build the Google OAuth 2.0 consent screen URL."""
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state_token,
        "prompt": "select_account",
        "access_type": "online",
    }
    if code_challenge:
        params["code_challenge"] = code_challenge
        params["code_challenge_method"] = "S256"
    return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"


def exchange_google_code_for_userinfo(
    *,
    code: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    code_verifier: str | None = None,
    timeout: float = 10.0,
) -> GoogleUserInfo:
    """Exchange an authorization code for a verified Google user profile."""
    token_payload = {
        "code": code,
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
    }
    if code_verifier:
        token_payload["code_verifier"] = code_verifier
    try:
        token_resp = requests.post(
            GOOGLE_TOKEN_URL,
            data=token_payload,
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise GoogleOAuthError(f"Failed to contact Google token endpoint: {exc}") from exc

    if token_resp.status_code != 200:
        raise GoogleOAuthError(f"Google token exchange returned HTTP {token_resp.status_code}")

    try:
        token_data = token_resp.json()
    except ValueError as exc:
        raise GoogleOAuthError("Invalid JSON from Google token endpoint") from exc

    access_token = str(token_data.get("access_token") or "").strip()
    if not access_token:
        raise GoogleOAuthError("Google token response did not include access_token")

    try:
        info_resp = requests.get(
            GOOGLE_USERINFO_URL,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise GoogleOAuthError(f"Failed to contact Google userinfo endpoint: {exc}") from exc

    if info_resp.status_code != 200:
        raise GoogleOAuthError(f"Google userinfo endpoint returned HTTP {info_resp.status_code}")

    try:
        info = info_resp.json()
    except ValueError as exc:
        raise GoogleOAuthError("Invalid JSON from Google userinfo endpoint") from exc

    email = str(info.get("email") or "").strip().lower()
    email_verified = info.get("email_verified") is True
    sub = str(info.get("sub") or "").strip()
    name = str(info.get("name") or "").strip()

    if not email or not email_verified:
        raise GoogleOAuthError("Google account email is missing or not verified")

    return GoogleUserInfo(
        sub=sub,
        email=email,
        name=name,
        email_verified=True,
    )
