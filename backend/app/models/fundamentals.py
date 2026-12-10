"""Pydantic v2 response schemas for SEC EDGAR US-GAAP XBRL fundamentals endpoints."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class FundamentalQuarter(BaseModel):
    period_end: str = Field(..., description="Fiscal quarter end date (YYYY-MM-DD)")
    fiscal_label: str = Field(..., description="Fiscal quarter label (e.g. 'Q3 2026' or 'Q4 2025')")
    form: str = Field(..., description="Source SEC filing form ('10-Q' or '10-K')")
    revenue_musd: float | None = Field(None, description="Quarterly revenue in millions of USD")
    revenue_yoy_pct: float | None = Field(None, description="Year-over-year quarterly revenue growth (%)")
    net_income_musd: float | None = Field(None, description="Quarterly net income in millions of USD")
    net_margin_pct: float | None = Field(None, description="Net profit margin: net income / revenue * 100 (%)")
    gross_margin_pct: float | None = Field(None, description="Gross profit margin: gross profit / revenue * 100 (%)")
    operating_margin_pct: float | None = Field(
        None, description="Operating profit margin: operating income / revenue * 100 (%)"
    )


class FundamentalsSummary(BaseModel):
    quarters_available: int = Field(..., description="Number of quarters returned in this report")
    latest_revenue_musd: float | None = Field(None, description="Most recent quarter revenue (USD millions)")
    latest_revenue_yoy_pct: float | None = Field(None, description="Most recent quarter revenue YoY growth (%)")
    latest_net_margin_pct: float | None = Field(None, description="Most recent quarter net margin (%)")
    avg_net_margin_pct: float | None = Field(None, description="Mean net margin across returned quarters (%)")
    latest_gross_margin_pct: float | None = Field(None, description="Most recent quarter gross margin (%)")
    revenue_trend: Literal["Expanding", "Stable", "Contracting", "N/A"] = Field(
        "N/A",
        description="Revenue growth regime based on latest YoY growth (>=5% Expanding, <=-5% Contracting)",
    )


class FundamentalsResponse(BaseModel):
    ticker: str
    cik: str = Field(..., description="10-digit zero-padded SEC Central Index Key")
    company_name: str
    as_of: str = Field(..., description="Report date (YYYY-MM-DD)")
    source: str = "SEC EDGAR XBRL"
    cached: bool = False
    summary: FundamentalsSummary
    quarters: list[FundamentalQuarter] = Field(
        ..., description="Quarterly fundamentals ordered most recent first"
    )
