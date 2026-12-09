"""
Abstract market data provider interface and normalized transport types.

Separating market data I/O behind ``MarketDataProvider`` keeps analytics and
service orchestration independent of any single vendor (e.g., yfinance, Polygon,
Databento) and enables deterministic unit testing without live network calls.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from app.services.analytics import DailyBar, RawEarningsRelease


class ProviderError(RuntimeError):
    """Raised when an upstream market data provider fails after retries."""


@dataclass(frozen=True)
class OptionContract:
    """Normalized option quote contract returned by a MarketDataProvider."""

    strike: float
    bid: float | None = None
    ask: float | None = None
    last_price: float | None = None
    implied_volatility: float | None = None


@dataclass(frozen=True)
class OptionChainData:
    """Normalized calls and puts for a single options expiration date."""

    expiry: str
    calls: tuple[OptionContract, ...] = ()
    puts: tuple[OptionContract, ...] = ()


@runtime_checkable
class MarketDataProvider(Protocol):
    """Protocol defining market data operations required by Catalyst Terminal."""

    def get_daily_bars(self, ticker: str, start_date: str) -> list[DailyBar]:
        """Return chronologically ordered adjusted daily bars from ``start_date``."""
        ...

    def get_earnings_dates(self, ticker: str, limit: int = 24) -> list[RawEarningsRelease]:
        """Return historical and scheduled earnings releases for ``ticker``."""
        ...

    def get_options_expirations(self, ticker: str) -> list[str]:
        """Return available options expiration dates (YYYY-MM-DD) for ``ticker``."""
        ...

    def get_option_chain(self, ticker: str, expiry: str) -> OptionChainData | None:
        """Return normalized calls and puts for ``ticker`` at ``expiry``."""
        ...
