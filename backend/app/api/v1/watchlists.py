"""HTTP API routes for multi-watchlist CRUD and enriched earnings summary."""

from __future__ import annotations

from typing import NoReturn

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from app.api.v1.auth import (
    _assert_same_origin,
    _set_no_store,
    get_auth_service,
    require_accounts_enabled,
)
from app.api.v1.earnings import get_earnings_service
from app.config import settings
from app.models.watchlists import (
    AddWatchlistItemRequest,
    AddWatchlistItemResponse,
    CreateWatchlistRequest,
    DeleteWatchlistItemResponse,
    DeleteWatchlistResponse,
    RenameWatchlistRequest,
    ReorderWatchlistRequest,
    ReorderWatchlistResponse,
    UpdateWatchlistItemRequest,
    UpdateWatchlistItemResponse,
    WatchlistListResponse,
    WatchlistResponse,
    WatchlistSummaryResponse,
)
from app.services.auth_service import AuthService, AuthServiceError
from app.services.earnings_service import EarningsService
from app.services.watchlist_service import WatchlistService, WatchlistServiceError

router = APIRouter(prefix="/watchlists", tags=["Watchlists"])


def get_watchlist_service(
    auth_service: AuthService = Depends(get_auth_service),
    earnings_service: EarningsService = Depends(get_earnings_service),
) -> WatchlistService:
    return WatchlistService(store=auth_service.store, earnings_service=earnings_service)


def get_guest_watchlist_service(
    earnings_service: EarningsService = Depends(get_earnings_service),
) -> WatchlistService:
    """Store-free WatchlistService for guest summaries (never touches UserStore)."""
    return WatchlistService(store=None, earnings_service=earnings_service)


def _require_authenticated_user(
    request: Request,
    auth_service: AuthService,
) -> str:
    raw_token = request.cookies.get(settings.session_cookie_name)
    try:
        return auth_service.require_user_id(raw_token)
    except AuthServiceError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
            headers={"Cache-Control": "no-store"},
        ) from exc


def _raise_wl_http_error(exc: WatchlistServiceError) -> NoReturn:
    raise HTTPException(
        status_code=exc.status_code,
        detail=exc.detail,
        headers={"Cache-Control": "no-store"},
    ) from exc


@router.get(
    "",
    response_model=WatchlistListResponse,
    dependencies=[Depends(require_accounts_enabled)],
)
def list_user_watchlists(
    request: Request,
    response: Response,
    auth_service: AuthService = Depends(get_auth_service),
    service: WatchlistService = Depends(get_watchlist_service),
) -> WatchlistListResponse:
    _set_no_store(response)
    user_id = _require_authenticated_user(request, auth_service)
    return service.list_watchlists(user_id)


@router.post(
    "",
    response_model=WatchlistResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_accounts_enabled)],
)
def create_user_watchlist(
    payload: CreateWatchlistRequest,
    request: Request,
    response: Response,
    auth_service: AuthService = Depends(get_auth_service),
    service: WatchlistService = Depends(get_watchlist_service),
) -> WatchlistResponse:
    _assert_same_origin(request)
    _set_no_store(response)
    user_id = _require_authenticated_user(request, auth_service)
    try:
        return service.create_watchlist(user_id, payload.name)
    except WatchlistServiceError as exc:
        _raise_wl_http_error(exc)


@router.get("/guest/summary", response_model=WatchlistSummaryResponse)
def get_guest_watchlist_summary(
    response: Response,
    tickers: str = Query(default="", max_length=1024, description="Comma-separated ticker symbols (max 50)"),
    quarters: int = Query(default=12, ge=1, le=20, description="Number of historical quarters bucket"),
    service: WatchlistService = Depends(get_guest_watchlist_service),
) -> WatchlistSummaryResponse:
    _set_no_store(response)
    return service.get_guest_summary(raw_tickers=tickers, quarters=quarters)


@router.get(
    "/{watchlist_id}/summary",
    response_model=WatchlistSummaryResponse,
    dependencies=[Depends(require_accounts_enabled)],
)
def get_user_watchlist_summary(
    watchlist_id: str,
    request: Request,
    response: Response,
    quarters: int = Query(default=12, ge=1, le=20, description="Number of historical quarters bucket"),
    auth_service: AuthService = Depends(get_auth_service),
    service: WatchlistService = Depends(get_watchlist_service),
) -> WatchlistSummaryResponse:
    _set_no_store(response)
    user_id = _require_authenticated_user(request, auth_service)
    try:
        return service.get_watchlist_summary(
            user_id=user_id,
            watchlist_id=watchlist_id,
            quarters=quarters,
        )
    except WatchlistServiceError as exc:
        _raise_wl_http_error(exc)


@router.patch(
    "/{watchlist_id}",
    response_model=WatchlistResponse,
    dependencies=[Depends(require_accounts_enabled)],
)
def rename_user_watchlist(
    watchlist_id: str,
    payload: RenameWatchlistRequest,
    request: Request,
    response: Response,
    auth_service: AuthService = Depends(get_auth_service),
    service: WatchlistService = Depends(get_watchlist_service),
) -> WatchlistResponse:
    _assert_same_origin(request)
    _set_no_store(response)
    user_id = _require_authenticated_user(request, auth_service)
    try:
        return service.rename_watchlist(user_id, watchlist_id, payload.name)
    except WatchlistServiceError as exc:
        _raise_wl_http_error(exc)


@router.delete(
    "/{watchlist_id}",
    response_model=DeleteWatchlistResponse,
    dependencies=[Depends(require_accounts_enabled)],
)
def delete_user_watchlist(
    watchlist_id: str,
    request: Request,
    response: Response,
    auth_service: AuthService = Depends(get_auth_service),
    service: WatchlistService = Depends(get_watchlist_service),
) -> DeleteWatchlistResponse:
    _assert_same_origin(request)
    _set_no_store(response)
    user_id = _require_authenticated_user(request, auth_service)
    try:
        return service.delete_watchlist(user_id, watchlist_id)
    except WatchlistServiceError as exc:
        _raise_wl_http_error(exc)


@router.post(
    "/{watchlist_id}/items",
    response_model=AddWatchlistItemResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_accounts_enabled)],
)
def add_item_to_watchlist(
    watchlist_id: str,
    payload: AddWatchlistItemRequest,
    request: Request,
    response: Response,
    auth_service: AuthService = Depends(get_auth_service),
    service: WatchlistService = Depends(get_watchlist_service),
) -> AddWatchlistItemResponse:
    _assert_same_origin(request)
    _set_no_store(response)
    user_id = _require_authenticated_user(request, auth_service)
    try:
        return service.add_item(user_id, watchlist_id, payload)
    except WatchlistServiceError as exc:
        _raise_wl_http_error(exc)


@router.patch(
    "/{watchlist_id}/items/{ticker}",
    response_model=UpdateWatchlistItemResponse,
    dependencies=[Depends(require_accounts_enabled)],
)
def update_item_in_watchlist(
    watchlist_id: str,
    ticker: str,
    payload: UpdateWatchlistItemRequest,
    request: Request,
    response: Response,
    auth_service: AuthService = Depends(get_auth_service),
    service: WatchlistService = Depends(get_watchlist_service),
) -> UpdateWatchlistItemResponse:
    _assert_same_origin(request)
    _set_no_store(response)
    user_id = _require_authenticated_user(request, auth_service)
    try:
        return service.update_item(user_id, watchlist_id, ticker, payload)
    except WatchlistServiceError as exc:
        _raise_wl_http_error(exc)


@router.delete(
    "/{watchlist_id}/items/{ticker}",
    response_model=DeleteWatchlistItemResponse,
    dependencies=[Depends(require_accounts_enabled)],
)
def delete_item_from_watchlist(
    watchlist_id: str,
    ticker: str,
    request: Request,
    response: Response,
    auth_service: AuthService = Depends(get_auth_service),
    service: WatchlistService = Depends(get_watchlist_service),
) -> DeleteWatchlistItemResponse:
    _assert_same_origin(request)
    _set_no_store(response)
    user_id = _require_authenticated_user(request, auth_service)
    try:
        return service.delete_item(user_id, watchlist_id, ticker)
    except WatchlistServiceError as exc:
        _raise_wl_http_error(exc)


@router.put(
    "/{watchlist_id}/reorder",
    response_model=ReorderWatchlistResponse,
    dependencies=[Depends(require_accounts_enabled)],
)
def reorder_user_watchlist(
    watchlist_id: str,
    payload: ReorderWatchlistRequest,
    request: Request,
    response: Response,
    auth_service: AuthService = Depends(get_auth_service),
    service: WatchlistService = Depends(get_watchlist_service),
) -> ReorderWatchlistResponse:
    _assert_same_origin(request)
    _set_no_store(response)
    user_id = _require_authenticated_user(request, auth_service)
    try:
        return service.reorder_items(user_id, watchlist_id, payload.tickers)
    except WatchlistServiceError as exc:
        _raise_wl_http_error(exc)
