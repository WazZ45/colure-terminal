"""SEC EDGAR US-GAAP XBRL fundamentals v1 REST endpoints."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.models.fundamentals import FundamentalsResponse
from app.services.sec_edgar import (
    FundamentalsNotFoundError,
    FundamentalsService,
    SecEdgarUnavailableError,
)

PUBLIC_FUNDAMENTALS_CACHE_CONTROL = "public, max-age=300, s-maxage=900, stale-while-revalidate=1800"
logger = logging.getLogger(__name__)
router = APIRouter(prefix="/fundamentals", tags=["SEC Fundamentals"])

_default_service = FundamentalsService(stale_while_revalidate=True)


def get_fundamentals_service() -> FundamentalsService:
    return _default_service


@router.get(
    "/{ticker}",
    response_model=FundamentalsResponse,
    summary="Quarterly US-GAAP XBRL fundamentals from SEC EDGAR (revenue, YoY growth, margins)",
)
def get_ticker_fundamentals(
    ticker: str,
    response: Response,
    quarters: int = Query(
        default=8,
        ge=4,
        le=16,
        description="Number of most recent fiscal quarters to return (4..16)",
    ),
    refresh: bool = Query(
        default=False,
        description="Bypass cache and fetch fresh SEC EDGAR filings",
    ),
    service: FundamentalsService = Depends(get_fundamentals_service),
) -> FundamentalsResponse:
    try:
        result = service.get_fundamentals(
            raw_ticker=ticker,
            quarters=quarters,
            force_refresh=refresh,
        )
        response.headers["Cache-Control"] = (
            "no-store" if refresh else PUBLIC_FUNDAMENTALS_CACHE_CONTROL
        )
        return result
    except FundamentalsNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SecEdgarUnavailableError as exc:
        logger.warning("SEC EDGAR upstream error for ticker=%s: %s", ticker, exc)
        raise HTTPException(
            status_code=503,
            detail="Financial filings data is temporarily unavailable. Please try again shortly.",
        ) from exc
