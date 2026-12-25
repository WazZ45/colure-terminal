"""Pydantic models for authentication, user preferences, and synced watchlists."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class AuthUserPublic(BaseModel):
    id: str
    email: str
    display_name: str
    created_at: str
    auth_provider: Literal["password", "google"] = "password"
    has_password: bool = True
    email_verified: bool = False


class UserPreferencesPublic(BaseModel):
    theme: Literal["light", "dark"] = "light"
    lang: Literal["en", "tr"] = "en"
    default_quarters: int = Field(default=12, ge=1, le=20)


class AuthSessionResponse(BaseModel):
    authenticated: bool
    user: AuthUserPublic | None = None
    preferences: UserPreferencesPublic | None = None
    pinned_tickers: list[str] = Field(default_factory=list)
    google_oauth_enabled: bool = False
    accounts_enabled: bool = True


class RegisterRequest(BaseModel):
    email: str
    password: str
    display_name: str = ""
    guest_tickers: list[str] = Field(default_factory=list)
    lang: Literal["en", "tr"] = "en"
    theme: Literal["light", "dark"] = "light"
    terms_accepted: bool = False


class LoginRequest(BaseModel):
    email: str
    password: str
    guest_tickers: list[str] = Field(default_factory=list)


class UpdatePreferencesRequest(BaseModel):
    theme: Literal["light", "dark"] | None = None
    lang: Literal["en", "tr"] | None = None
    default_quarters: int | None = Field(default=None, ge=1, le=20)


class UpdateWatchlistRequest(BaseModel):
    tickers: list[str] = Field(default_factory=list)


class WatchlistSyncResponse(BaseModel):
    pinned_tickers: list[str]


class DeleteAccountRequest(BaseModel):
    password: str = ""
    confirm_email: str = ""


class ChangePasswordRequest(BaseModel):
    current_password: str = ""
    new_password: str


class ForgotPasswordRequest(BaseModel):
    email: str


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str


class VerifyEmailRequest(BaseModel):
    token: str


class AuthMessageResponse(BaseModel):
    ok: bool = True
    message: str
