"""FastAPI endpoint & SQLite cache behavior tests (no external network calls)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.api.v1.earnings import get_earnings_service
from app.db.cache import SQLiteCache
from app.main import app
from app.models.earnings import (
    EarningsEvent,
    EarningsReportResponse,
    EarningsSummary,
    UpcomingEarningsItem,
    UpcomingEarningsResponse,
)
from app.services.earnings_service import EarningsService, TickerNotFoundError


class StubEarningsService(EarningsService):
    """Subclass overriding network fetch so API + SQLite cache run deterministically."""

    def __init__(self, cache: SQLiteCache) -> None:
        super().__init__(cache=cache, ttl_seconds=3600)
        self.fetch_calls = 0
        self.upcoming_calls = 0

    def _fetch_upcoming_calendar(self, days: int, watchlist: tuple[str, ...]) -> UpcomingEarningsResponse:
        self.upcoming_calls += 1
        return UpcomingEarningsResponse(
            as_of="2026-12-08",
            window_days=days,
            watchlist_size=len(watchlist),
            cached=False,
            items=[
                UpcomingEarningsItem(
                    ticker="ORCL",
                    earnings_date="2026-12-10",
                    session="AMC",
                    days_until=2,
                    eps_estimate=1.48,
                )
            ],
        )

    def _fetch_and_compute(self, ticker_symbol: str, quarters: int) -> EarningsReportResponse:
        self.fetch_calls += 1
        if ticker_symbol == "MISSING":
            raise TickerNotFoundError("Ticker not found")

        return EarningsReportResponse(
            ticker=ticker_symbol,
            as_of="2026-12-07",
            spot_price=130.87,
            quarters_analyzed=1,
            cached=False,
            summary=EarningsSummary(
                avg_realized_move_pct=2.9,
                median_realized_move_pct=2.9,
                eps_beat_rate_pct=100.0,
                gap_up_count=1,
                gap_up_fade_rate_pct=100.0,
            ),
            options_implied=None,
            events=[
                EarningsEvent(
                    earnings_date="2026-11-17",
                    session="AMC",
                    reaction_date="2026-11-18",
                    eps_estimate=0.74,
                    eps_actual=0.80,
                    eps_surprise_pct=8.3,
                    gap_pct=2.4,
                    intraday_pct=-5.2,
                    day1_move_pct=-2.9,
                    abs_move_pct=2.9,
                    gap_behavior="Gap-Up & Fade",
                    drift_5d_pct=-1.1,
                    drift_20d_pct=None,
                )
            ],
        )


def test_health_endpoint() -> None:
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_earnings_endpoint_cache_and_errors(tmp_path: Path) -> None:
    cache = SQLiteCache(tmp_path / "test_cache.sqlite3")
    stub = StubEarningsService(cache=cache)
    app.dependency_overrides[get_earnings_service] = lambda: stub

    try:
        client = TestClient(app)

        # 1st call -> cache miss
        r1 = client.get("/api/v1/earnings/nvda?quarters=12")
        assert r1.status_code == 200
        data1 = r1.json()
        assert data1["ticker"] == "NVDA"
        assert data1["cached"] is False
        assert stub.fetch_calls == 1

        # 2nd call -> cache hit
        r2 = client.get("/api/v1/earnings/NVDA?quarters=12")
        assert r2.status_code == 200
        data2 = r2.json()
        assert data2["cached"] is True
        assert stub.fetch_calls == 1

        # refresh=true -> forces fresh fetch
        r3 = client.get("/api/v1/earnings/NVDA?quarters=12&refresh=true")
        assert r3.status_code == 200
        assert r3.json()["cached"] is False
        assert stub.fetch_calls == 2

        # Unknown ticker -> 404
        r404 = client.get("/api/v1/earnings/MISSING")
        assert r404.status_code == 404

        # Invalid ticker characters -> 400
        r400 = client.get("/api/v1/earnings/BAD$$$")
        assert r400.status_code == 400

        # Upcoming calendar endpoint -> miss then hit
        u1 = client.get("/api/v1/earnings/upcoming?days=30")
        assert u1.status_code == 200
        assert u1.json()["cached"] is False
        assert u1.json()["items"][0]["ticker"] == "ORCL"
        assert stub.upcoming_calls == 1

        u2 = client.get("/api/v1/earnings/upcoming?days=30")
        assert u2.status_code == 200
        assert u2.json()["cached"] is True
        assert stub.upcoming_calls == 1
    finally:
        app.dependency_overrides.clear()
