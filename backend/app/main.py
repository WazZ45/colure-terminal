"""FastAPI application entry point."""

from __future__ import annotations

from pathlib import Path

from contextlib import asynccontextmanager
import logging
import os
import threading
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import yfinance as yf

from app.api.v1.cards import router as cards_router
from app.api.v1.earnings import router as earnings_router
from app.api.v1.fundamentals import router as fundamentals_router
from app.api.v1.macro import router as macro_router
from app.api.v1.macro_cards import router as macro_cards_router
from app.config import settings
from app.models.earnings import HealthResponse
from app.services.rust_bridge import get_rust_engine

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).resolve().parent / "static"


def _warmup_yfinance_session() -> None:
    """Pre-establish yfinance cookie/crumb session in background so first cold query is ~1.5s."""
    try:
        _ = yf.Ticker("SPY").options
        logger.info("yfinance session warm-up complete")
    except Exception as exc:
        logger.debug("yfinance session warm-up skipped: %s", exc)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    if os.getenv("PYTEST_CURRENT_TEST") is None and os.getenv("CATALYST_DISABLE_WARMUP") != "1":
        threading.Thread(target=_warmup_yfinance_session, name="yf-warmup", daemon=True).start()
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description=(
        "Event-driven historical earnings & macroeconomic catalyst analytics API "
        "for US equities and options markets."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(earnings_router, prefix="/api/v1")
app.include_router(cards_router, prefix="/api/v1")
app.include_router(fundamentals_router, prefix="/api/v1")
app.include_router(macro_router, prefix="/api/v1")
app.include_router(macro_cards_router, prefix="/api/v1")

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_dashboard() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health", response_model=HealthResponse, tags=["System"])
def health_check() -> HealthResponse:
    return HealthResponse(
        status="ok",
        version=settings.app_version,
        rust_engine=get_rust_engine() is not None,
    )
