"""Relational persistence layer for user accounts, sessions, preferences, and watchlists."""

from app.db.user_store import DuplicateEmailError, UserStore

__all__ = ["DuplicateEmailError", "UserStore"]
