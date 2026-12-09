"""Shareable PNG Earnings Card REST endpoints."""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.api.v1.earnings import get_earnings_service
from app.services.card_renderer import (
    BrowserNotFoundError,
    CardRenderError,
    render_card_png_bytes,
)
from app.services.earnings_service import EarningsService, TickerNotFoundError

router = APIRouter(prefix="/earnings", tags=["Cards"])

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]")


def _safe_filename_ticker(ticker: str) -> str:
    cleaned = _SAFE_FILENAME_RE.sub("", ticker.upper())
    return cleaned or "CARD"


@router.get(
    "/{ticker}/card.png",
    summary="Render a 2400x1350 retina PNG Earnings Memory Card",
    responses={
        200: {
            "content": {"image/png": {}},
            "description": "High-resolution PNG earnings summary card",
        },
        400: {"description": "Invalid ticker symbol"},
        404: {"description": "Ticker not found"},
        503: {"description": "Headless browser unavailable for PNG rendering"},
    },
)
def get_earnings_card_png(
    ticker: str,
    quarters: int = Query(default=12, ge=1, le=20, description="Number of historical quarters to analyze"),
    refresh: bool = Query(default=False, description="Bypass cache and fetch fresh market data"),
    download: bool = Query(default=False, description="Return Content-Disposition as attachment"),
    service: EarningsService = Depends(get_earnings_service),
) -> Response:
    try:
        report = service.get_earnings_report(
            raw_ticker=ticker,
            quarters=quarters,
            force_refresh=refresh,
        )
    except TickerNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        png_bytes = render_card_png_bytes(report.model_dump())
    except BrowserNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except CardRenderError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    disposition = "attachment" if download else "inline"
    filename = f"{_safe_filename_ticker(report.ticker)}_earnings_card.png"
    headers = {
        "Content-Disposition": f'{disposition}; filename="{filename}"',
        "Cache-Control": "no-cache" if refresh else "public, max-age=300",
    }
    return Response(content=png_bytes, media_type="image/png", headers=headers)
