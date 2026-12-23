"""HTTP API routes for user authentication, preferences, and synced Quick Watch."""

from __future__ import annotations

import base64
from functools import lru_cache
import hmac
import json
import logging
import secrets
from typing import NoReturn
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse, RedirectResponse

from app.config import settings
from app.db.user_store import UserStore
from app.models.auth import (
    AuthMessageResponse,
    AuthSessionResponse,
    ChangePasswordRequest,
    DeleteAccountRequest,
    ForgotPasswordRequest,
    LoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
    UpdatePreferencesRequest,
    UpdateWatchlistRequest,
    UserPreferencesPublic,
    WatchlistSyncResponse,
)
from app.services.auth_service import AuthService, AuthServiceError
from app.services.google_oauth import (
    GoogleOAuthError,
    build_google_authorize_url,
    exchange_google_code_for_userinfo,
    get_google_oauth_config,
    is_google_oauth_configured,
    resolve_google_redirect_uri,
)

router = APIRouter(prefix="/auth", tags=["Auth"])
logger = logging.getLogger(__name__)
_OAUTH_STATE_COOKIE = "colure_oauth_state"
_OAUTH_STATE_TTL_SECONDS = 600


def _sanitize_next_path(raw: str | None) -> str:
    """Allow only safe relative same-origin redirect paths (blocks open redirects)."""
    candidate = str(raw or "").strip()
    if (
        not candidate
        or len(candidate) > 256
        or not candidate.startswith("/")
        or candidate.startswith("//")
        or "\\" in candidate
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in candidate)
    ):
        return "/"
    return candidate


def _append_query_param(path: str, key: str, value: str) -> str:
    parsed = urlsplit(_sanitize_next_path(path))
    pairs = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k != key]
    pairs.append((key, value))
    return urlunsplit(("", "", parsed.path or "/", urlencode(pairs), parsed.fragment))


def _request_origin_url(request: Request) -> str:
    base = str(request.base_url).rstrip("/")
    fwd_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    if fwd_proto == "https" and base.startswith("http://"):
        base = "https://" + base[len("http://") :]
    return base


def _encode_oauth_state_cookie(payload: dict[str, str]) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_oauth_state_cookie(raw_cookie: str | None) -> dict[str, str]:
    if not raw_cookie:
        return {}
    try:
        padded = raw_cookie + ("=" * ((4 - len(raw_cookie) % 4) % 4))
        parsed = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        if isinstance(parsed, dict):
            return {str(k): str(v) for k, v in parsed.items()}
    except Exception:
        return {}
    return {}


@lru_cache(maxsize=1)
def get_auth_service() -> AuthService:
    store = UserStore(
        database_url=settings.database_url,
        sqlite_path=settings.user_db_path,
    )
    return AuthService(store=store, session_ttl_days=settings.session_ttl_days)


def _is_https_request(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    fwd_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return fwd_proto == "https"


def _assert_same_origin(request: Request) -> None:
    """Defense-in-depth CSRF check: reject cross-origin mutating auth/watchlist requests."""
    sec_fetch_site = request.headers.get("sec-fetch-site", "").strip().lower()
    if sec_fetch_site == "cross-site":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cross-origin auth request rejected.",
        )
    expected_host = (
        request.headers.get("x-forwarded-host", "").split(",")[0].strip().lower()
        or request.headers.get("host", "").strip().lower()
    )
    origin = request.headers.get("origin", "").strip()
    if origin:
        origin_host = urlsplit(origin).netloc.lower()
        if not origin_host or not expected_host or origin_host != expected_host:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cross-origin auth request rejected.",
            )
        return
    referer = request.headers.get("referer", "").strip()
    if referer:
        referer_host = urlsplit(referer).netloc.lower()
        if not referer_host or not expected_host or referer_host != expected_host:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cross-origin auth request rejected.",
            )


def _set_session_cookie(response: Response, request: Request, raw_token: str) -> None:
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=_is_https_request(request),
        path="/",
        max_age=settings.session_ttl_days * 86400,
    )


def _clear_session_cookie(response: Response, request: Request) -> None:
    response.delete_cookie(
        key=settings.session_cookie_name,
        httponly=True,
        samesite="lax",
        secure=_is_https_request(request),
        path="/",
    )


def _set_no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def _raise_auth_http_error(exc: AuthServiceError) -> NoReturn:
    headers = {"Cache-Control": "no-store"}
    if exc.retry_after is not None:
        headers["Retry-After"] = str(exc.retry_after)
    raise HTTPException(
        status_code=exc.status_code,
        detail=exc.detail,
        headers=headers,
    ) from exc


@router.post("/register", response_model=AuthSessionResponse, status_code=status.HTTP_201_CREATED)
def register_account(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> AuthSessionResponse:
    _assert_same_origin(request)
    _set_no_store(response)
    try:
        session_resp, raw_token = service.register(
            payload,
            user_agent=request.headers.get("user-agent", ""),
        )
    except AuthServiceError as exc:
        _raise_auth_http_error(exc)
    _set_session_cookie(response, request, raw_token)
    return session_resp


@router.post("/login", response_model=AuthSessionResponse)
def login_account(
    payload: LoginRequest,
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> AuthSessionResponse:
    _assert_same_origin(request)
    _set_no_store(response)
    try:
        session_resp, raw_token = service.login(
            payload,
            user_agent=request.headers.get("user-agent", ""),
        )
    except AuthServiceError as exc:
        _raise_auth_http_error(exc)
    _set_session_cookie(response, request, raw_token)
    return session_resp


@router.post("/logout", response_model=AuthSessionResponse)
def logout_account(
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> AuthSessionResponse:
    _assert_same_origin(request)
    _set_no_store(response)
    raw_token = request.cookies.get(settings.session_cookie_name)
    service.logout(raw_token)
    _clear_session_cookie(response, request)
    return AuthSessionResponse(authenticated=False)


@router.post("/logout-all", response_model=AuthSessionResponse)
def logout_all_sessions(
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> AuthSessionResponse:
    _assert_same_origin(request)
    _set_no_store(response)
    raw_token = request.cookies.get(settings.session_cookie_name)
    try:
        user_id = service.require_user_id(raw_token)
    except AuthServiceError as exc:
        _raise_auth_http_error(exc)
    service.logout_all(user_id)
    _clear_session_cookie(response, request)
    return AuthSessionResponse(authenticated=False)


@router.post("/change-password", response_model=AuthMessageResponse)
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> AuthMessageResponse:
    _assert_same_origin(request)
    _set_no_store(response)
    raw_token = request.cookies.get(settings.session_cookie_name)
    try:
        user_id = service.require_user_id(raw_token)
        fresh_token = service.change_password(
            user_id,
            payload.current_password,
            payload.new_password,
            user_agent=request.headers.get("user-agent", ""),
        )
    except AuthServiceError as exc:
        _raise_auth_http_error(exc)
    _set_session_cookie(response, request, fresh_token)
    return AuthMessageResponse(
        ok=True,
        message="Password updated. Other sessions have been signed out.",
    )


@router.post("/forgot-password", response_model=AuthMessageResponse)
def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> AuthMessageResponse:
    _assert_same_origin(request)
    _set_no_store(response)
    service.request_password_reset(payload.email)
    return AuthMessageResponse(
        ok=True,
        message="If an account exists for that email, we have sent password reset instructions.",
    )


@router.post("/reset-password", response_model=AuthMessageResponse)
def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> AuthMessageResponse:
    _assert_same_origin(request)
    _set_no_store(response)
    try:
        service.reset_password(payload.token, payload.new_password)
    except AuthServiceError as exc:
        _raise_auth_http_error(exc)
    _clear_session_cookie(response, request)
    return AuthMessageResponse(
        ok=True,
        message="Your password has been reset. Please sign in with your new password.",
    )


@router.get("/google/start", include_in_schema=False)
def google_oauth_start(
    request: Request,
    next: str = Query(default="/"),
    lang: str = Query(default="en"),
    theme: str = Query(default="light"),
) -> RedirectResponse:
    safe_next = _sanitize_next_path(next)
    clean_lang = "tr" if lang.strip().lower() == "tr" else "en"
    clean_theme = "dark" if theme.strip().lower() == "dark" else "light"

    if not is_google_oauth_configured():
        return RedirectResponse(
            url=_append_query_param(safe_next, "auth_error", "google_unconfigured"),
            status_code=status.HTTP_302_FOUND,
            headers={"Cache-Control": "no-store"},
        )

    client_id, _, _ = get_google_oauth_config()
    redirect_uri = resolve_google_redirect_uri(_request_origin_url(request))
    state_token = secrets.token_urlsafe(24)
    authorize_url = build_google_authorize_url(
        client_id=client_id,
        redirect_uri=redirect_uri,
        state_token=state_token,
    )
    resp = RedirectResponse(
        url=authorize_url,
        status_code=status.HTTP_302_FOUND,
        headers={"Cache-Control": "no-store"},
    )
    cookie_val = _encode_oauth_state_cookie(
        {
            "state": state_token,
            "next": safe_next,
            "lang": clean_lang,
            "theme": clean_theme,
        }
    )
    resp.set_cookie(
        key=_OAUTH_STATE_COOKIE,
        value=cookie_val,
        httponly=True,
        samesite="lax",
        secure=_is_https_request(request),
        path="/api/v1/auth/google",
        max_age=_OAUTH_STATE_TTL_SECONDS,
    )
    return resp


@router.get("/google/callback", include_in_schema=False)
def google_oauth_callback(
    request: Request,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    service: AuthService = Depends(get_auth_service),
) -> RedirectResponse:
    cookie_data = _decode_oauth_state_cookie(request.cookies.get(_OAUTH_STATE_COOKIE))
    expected_state = cookie_data.get("state", "")
    safe_next = _sanitize_next_path(cookie_data.get("next", "/"))
    clean_lang = "tr" if cookie_data.get("lang") == "tr" else "en"
    clean_theme = "dark" if cookie_data.get("theme") == "dark" else "light"

    def _finish_redirect(target_url: str) -> RedirectResponse:
        redirect = RedirectResponse(
            url=target_url,
            status_code=status.HTTP_302_FOUND,
            headers={"Cache-Control": "no-store"},
        )
        redirect.delete_cookie(
            key=_OAUTH_STATE_COOKIE,
            httponly=True,
            samesite="lax",
            secure=_is_https_request(request),
            path="/api/v1/auth/google",
        )
        return redirect

    if error:
        return _finish_redirect(_append_query_param(safe_next, "auth_error", "google_cancelled"))

    if not code or not state or not expected_state or not hmac.compare_digest(expected_state, state):
        return _finish_redirect(_append_query_param(safe_next, "auth_error", "google_state"))

    if not is_google_oauth_configured():
        return _finish_redirect(_append_query_param(safe_next, "auth_error", "google_unconfigured"))

    client_id, client_secret, _ = get_google_oauth_config()
    redirect_uri = resolve_google_redirect_uri(_request_origin_url(request))
    try:
        user_info = exchange_google_code_for_userinfo(
            code=code,
            client_id=client_id,
            client_secret=client_secret,
            redirect_uri=redirect_uri,
        )
    except GoogleOAuthError as exc:
        logger.warning("Google OAuth callback failed: %s", exc)
        return _finish_redirect(_append_query_param(safe_next, "auth_error", "google_failed"))

    _, raw_token = service.login_or_register_oauth_user(
        email=user_info.email,
        display_name=user_info.name,
        lang=clean_lang,
        theme=clean_theme,
        user_agent=request.headers.get("user-agent", ""),
    )
    resp = _finish_redirect(_append_query_param(safe_next, "auth_provider", "google"))
    _set_session_cookie(resp, request, raw_token)
    return resp


@router.get("/me", response_model=AuthSessionResponse)
def get_current_account(
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> AuthSessionResponse:
    _set_no_store(response)
    raw_token = request.cookies.get(settings.session_cookie_name)
    session_resp, should_clear = service.get_session(raw_token)
    if should_clear:
        _clear_session_cookie(response, request)
    session_resp.google_oauth_enabled = is_google_oauth_configured()
    return session_resp


@router.put("/preferences", response_model=UserPreferencesPublic)
def update_account_preferences(
    payload: UpdatePreferencesRequest,
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> UserPreferencesPublic:
    _assert_same_origin(request)
    _set_no_store(response)
    raw_token = request.cookies.get(settings.session_cookie_name)
    try:
        user_id = service.require_user_id(raw_token)
    except AuthServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return service.update_preferences(user_id, payload)


@router.put("/watchlist", response_model=WatchlistSyncResponse)
def update_account_watchlist(
    payload: UpdateWatchlistRequest,
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> WatchlistSyncResponse:
    _assert_same_origin(request)
    _set_no_store(response)
    raw_token = request.cookies.get(settings.session_cookie_name)
    try:
        user_id = service.require_user_id(raw_token)
    except AuthServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    synced = service.update_watchlist(user_id, payload.tickers)
    return WatchlistSyncResponse(pinned_tickers=synced)


@router.get("/export")
def export_account_data(
    request: Request,
    service: AuthService = Depends(get_auth_service),
) -> JSONResponse:
    raw_token = request.cookies.get(settings.session_cookie_name)
    try:
        user_id = service.require_user_id(raw_token)
        payload = service.export_account_data(user_id)
    except AuthServiceError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
            headers={"Cache-Control": "no-store"},
        ) from exc
    return JSONResponse(
        content=payload,
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": 'attachment; filename="colure-account-data.json"',
        },
    )


@router.post("/delete-account", response_model=AuthSessionResponse)
def delete_account(
    payload: DeleteAccountRequest,
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> AuthSessionResponse:
    _assert_same_origin(request)
    _set_no_store(response)
    raw_token = request.cookies.get(settings.session_cookie_name)
    try:
        user_id = service.require_user_id(raw_token)
        service.delete_account(user_id, payload.password)
    except AuthServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    _clear_session_cookie(response, request)
    return AuthSessionResponse(authenticated=False)
