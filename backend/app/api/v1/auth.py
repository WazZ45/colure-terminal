"""HTTP API routes for user authentication, preferences, and synced Quick Watch."""

from __future__ import annotations

from functools import lru_cache
import hmac
import logging
import os
import secrets
from typing import NoReturn
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse, RedirectResponse

from app.config import is_accounts_enabled, settings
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
    VerifyEmailRequest,
    WatchlistSyncResponse,
)
from app.services.auth_service import AuthService, AuthServiceError
from app.services.google_oauth import (
    GoogleOAuthError,
    build_google_authorize_url,
    exchange_google_code_for_userinfo,
    generate_pkce_pair,
    get_google_oauth_config,
    is_google_oauth_configured,
    resolve_google_redirect_uri,
    resolve_oauth_state_secret,
    sign_oauth_state_payload,
    verify_oauth_state_payload,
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


def require_accounts_enabled() -> None:
    """Block account/auth routes cleanly without touching UserStore or cookies when disabled."""
    if not is_accounts_enabled():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User accounts are disabled on this deployment.",
            headers={"Cache-Control": "no-store"},
        )


def _trusted_proxy_hops() -> int:
    raw = os.getenv("TRUSTED_PROXY_HOPS")
    if raw is None or not raw.strip():
        return settings.trusted_proxy_hops
    try:
        return max(0, int(raw.strip()))
    except ValueError:
        return settings.trusted_proxy_hops


def _assert_same_origin(request: Request) -> None:
    """Defense-in-depth CSRF check: reject cross-origin mutating auth/watchlist requests."""
    sec_fetch_site = request.headers.get("sec-fetch-site", "").strip().lower()
    if sec_fetch_site == "cross-site":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cross-origin auth request rejected.",
        )
    forwarded_host = (
        request.headers.get("x-forwarded-host", "").split(",")[0].strip().lower()
        if _trusted_proxy_hops() > 0
        else ""
    )
    expected_host = forwarded_host or request.headers.get("host", "").strip().lower()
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


@router.post(
    "/register",
    response_model=AuthSessionResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_accounts_enabled)],
)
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


@router.post(
    "/login",
    response_model=AuthSessionResponse,
    dependencies=[Depends(require_accounts_enabled)],
)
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


@router.post(
    "/logout",
    response_model=AuthSessionResponse,
    dependencies=[Depends(require_accounts_enabled)],
)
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


@router.post(
    "/logout-all",
    response_model=AuthSessionResponse,
    dependencies=[Depends(require_accounts_enabled)],
)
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


@router.post(
    "/change-password",
    response_model=AuthMessageResponse,
    dependencies=[Depends(require_accounts_enabled)],
)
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


@router.post(
    "/forgot-password",
    response_model=AuthMessageResponse,
    dependencies=[Depends(require_accounts_enabled)],
)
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


@router.post(
    "/reset-password",
    response_model=AuthMessageResponse,
    dependencies=[Depends(require_accounts_enabled)],
)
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


@router.post(
    "/verify-email",
    response_model=AuthMessageResponse,
    dependencies=[Depends(require_accounts_enabled)],
)
def verify_email(
    payload: VerifyEmailRequest,
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> AuthMessageResponse:
    _assert_same_origin(request)
    _set_no_store(response)
    try:
        service.verify_email(payload.token)
    except AuthServiceError as exc:
        _raise_auth_http_error(exc)
    return AuthMessageResponse(
        ok=True,
        message="Your email address has been verified.",
    )


@router.post(
    "/resend-verification",
    response_model=AuthMessageResponse,
    dependencies=[Depends(require_accounts_enabled)],
)
def resend_verification(
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
) -> AuthMessageResponse:
    _assert_same_origin(request)
    _set_no_store(response)
    raw_token = request.cookies.get(settings.session_cookie_name)
    try:
        user_id = service.require_user_id(raw_token)
        sent = service.request_email_verification(user_id)
    except AuthServiceError as exc:
        _raise_auth_http_error(exc)
    if not sent:
        return AuthMessageResponse(
            ok=True,
            message="Your email address is already verified.",
        )
    return AuthMessageResponse(
        ok=True,
        message="A new verification email has been sent.",
    )


@router.get(
    "/google/start",
    include_in_schema=False,
    dependencies=[Depends(require_accounts_enabled)],
)
def google_oauth_start(
    request: Request,
    next: str = Query(default="/"),
    lang: str = Query(default="en"),
    theme: str = Query(default="light"),
    terms_accepted: bool = Query(default=False),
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

    client_id, client_secret, _ = get_google_oauth_config()
    redirect_uri = resolve_google_redirect_uri(_request_origin_url(request))
    state_token = secrets.token_urlsafe(24)
    code_verifier, code_challenge = generate_pkce_pair()
    authorize_url = build_google_authorize_url(
        client_id=client_id,
        redirect_uri=redirect_uri,
        state_token=state_token,
        code_challenge=code_challenge,
    )
    resp = RedirectResponse(
        url=authorize_url,
        status_code=status.HTTP_302_FOUND,
        headers={"Cache-Control": "no-store"},
    )
    cookie_val = sign_oauth_state_payload(
        {
            "state": state_token,
            "verifier": code_verifier,
            "next": safe_next,
            "lang": clean_lang,
            "theme": clean_theme,
            "terms_accepted": "1" if terms_accepted else "0",
        },
        resolve_oauth_state_secret(client_secret),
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


@router.get(
    "/google/callback",
    include_in_schema=False,
    dependencies=[Depends(require_accounts_enabled)],
)
def google_oauth_callback(
    request: Request,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    service: AuthService = Depends(get_auth_service),
) -> RedirectResponse:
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
        cancel_next = "/"
        if is_google_oauth_configured():
            _, client_secret, _ = get_google_oauth_config()
            cancel_cookie = verify_oauth_state_payload(
                request.cookies.get(_OAUTH_STATE_COOKIE),
                resolve_oauth_state_secret(client_secret),
                max_age_seconds=_OAUTH_STATE_TTL_SECONDS,
            )
            cancel_next = _sanitize_next_path(cancel_cookie.get("next", "/"))
        return _finish_redirect(_append_query_param(cancel_next, "auth_error", "google_cancelled"))

    if not is_google_oauth_configured():
        return _finish_redirect(_append_query_param("/", "auth_error", "google_unconfigured"))

    client_id, client_secret, _ = get_google_oauth_config()
    cookie_data = verify_oauth_state_payload(
        request.cookies.get(_OAUTH_STATE_COOKIE),
        resolve_oauth_state_secret(client_secret),
        max_age_seconds=_OAUTH_STATE_TTL_SECONDS,
    )
    expected_state = cookie_data.get("state", "")
    safe_next = _sanitize_next_path(cookie_data.get("next", "/"))
    clean_lang = "tr" if cookie_data.get("lang") == "tr" else "en"
    clean_theme = "dark" if cookie_data.get("theme") == "dark" else "light"

    if not code or not state or not expected_state or not hmac.compare_digest(expected_state, state):
        return _finish_redirect(_append_query_param(safe_next, "auth_error", "google_state"))

    redirect_uri = resolve_google_redirect_uri(_request_origin_url(request))
    try:
        user_info = exchange_google_code_for_userinfo(
            code=code,
            client_id=client_id,
            client_secret=client_secret,
            redirect_uri=redirect_uri,
            code_verifier=cookie_data.get("verifier") or None,
        )
    except GoogleOAuthError as exc:
        logger.warning("Google OAuth callback failed: %s", exc)
        return _finish_redirect(_append_query_param(safe_next, "auth_error", "google_failed"))

    terms_accepted = str(cookie_data.get("terms_accepted", "")).strip() == "1"
    try:
        _, raw_token = service.login_or_register_oauth_user(
            email=user_info.email,
            display_name=user_info.name,
            lang=clean_lang,
            theme=clean_theme,
            user_agent=request.headers.get("user-agent", ""),
            terms_accepted=terms_accepted,
        )
    except AuthServiceError as exc:
        if exc.detail == "google_consent_required":
            return _finish_redirect(_append_query_param(safe_next, "auth_error", "google_consent_required"))
        raise
    resp = _finish_redirect(_append_query_param(safe_next, "auth_provider", "google"))
    _set_session_cookie(resp, request, raw_token)
    return resp


@router.get("/me", response_model=AuthSessionResponse)
def get_current_account(
    request: Request,
    response: Response,
) -> AuthSessionResponse:
    _set_no_store(response)
    if not is_accounts_enabled():
        return AuthSessionResponse(
            authenticated=False,
            accounts_enabled=False,
            google_oauth_enabled=False,
        )
    auth_dep = request.app.dependency_overrides.get(get_auth_service, get_auth_service)
    service: AuthService = auth_dep()
    raw_token = request.cookies.get(settings.session_cookie_name)
    session_resp, should_clear = service.get_session(raw_token)
    if should_clear:
        _clear_session_cookie(response, request)
    session_resp.accounts_enabled = True
    session_resp.google_oauth_enabled = is_google_oauth_configured()
    return session_resp


@router.put(
    "/preferences",
    response_model=UserPreferencesPublic,
    dependencies=[Depends(require_accounts_enabled)],
)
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
        _raise_auth_http_error(exc)
    return service.update_preferences(user_id, payload)


@router.put(
    "/watchlist",
    response_model=WatchlistSyncResponse,
    dependencies=[Depends(require_accounts_enabled)],
)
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
        _raise_auth_http_error(exc)
    synced = service.update_watchlist(user_id, payload.tickers)
    return WatchlistSyncResponse(pinned_tickers=synced)


@router.get(
    "/export",
    dependencies=[Depends(require_accounts_enabled)],
)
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


@router.post(
    "/delete-account",
    response_model=AuthSessionResponse,
    dependencies=[Depends(require_accounts_enabled)],
)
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
        service.delete_account(
            user_id,
            password=payload.password,
            confirm_email=payload.confirm_email,
        )
    except AuthServiceError as exc:
        _raise_auth_http_error(exc)
    _clear_session_cookie(response, request)
    return AuthSessionResponse(authenticated=False)
