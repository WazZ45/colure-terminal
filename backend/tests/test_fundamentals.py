"""Deterministic zero-network unit & API tests for the SEC EDGAR XBRL fundamentals engine."""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.fundamentals import get_fundamentals_service, router as fundamentals_router
from app.db.cache import SQLiteCache
from app.services.sec_edgar import (
    FundamentalsNotFoundError,
    FundamentalsService,
    SEC_HEADERS,
    SecEdgarUnavailableError,
    TICKER_CIK_CACHE_KEY,
    normalize_ticker_cik_payload,
    parse_company_fundamentals,
)


def _fact(
    start: str,
    end: str,
    val: float,
    *,
    filed: str,
    form: str = "10-Q",
    fy: int,
    fp: str,
    accn: str = "0000000001-00-000001",
) -> dict[str, Any]:
    return {
        "start": start,
        "end": end,
        "val": val,
        "filed": filed,
        "form": form,
        "fy": fy,
        "fp": fp,
        "accn": accn,
    }


def _build_two_year_calendar_facts(
    *,
    entity_name: str = "Acme Cloud Corp.",
    rev_tag: str = "RevenueFromContractWithCustomerExcludingAssessedTax",
) -> dict[str, Any]:
    """
    Build realistic 3-year SEC companyfacts payload (2023, 2024, 2025) where:
    - Each year has standalone Q1, Q2, Q3 (10-Q) + cumulative 6M/9M YTD distractions
      + a full-year 10-K entry (so Q4 MUST be derived as FY - (Q1+Q2+Q3)).
    - Yields 12 complete consecutive quarters (2023 Q1 .. 2025 Q4) with zero Q4 gaps.
    """
    # (year, q1_rev, q2_rev, q3_rev, q4_rev) in USD millions
    yearly_revs = [
        (2023, 1000.0, 1050.0, 1100.0, 1250.0),  # FY = 4400
        (2024, 1100.0, 1155.0, 1210.0, 1375.0),  # +10% YoY each quarter; FY = 4840
        (2025, 1320.0, 1386.0, 1452.0, 1650.0),  # +20% YoY each quarter; FY = 5808
    ]

    rev_entries: list[dict[str, Any]] = []
    net_entries: list[dict[str, Any]] = []
    gross_entries: list[dict[str, Any]] = []
    op_entries: list[dict[str, Any]] = []

    for yr, r1, r2, r3, r4 in yearly_revs:
        fy_rev = r1 + r2 + r3 + r4
        periods = [
            (f"{yr}-01-01", f"{yr}-03-31", r1, f"{yr}-05-01", "10-Q", "Q1"),
            (f"{yr}-04-01", f"{yr}-06-30", r2, f"{yr}-08-01", "10-Q", "Q2"),
            (f"{yr}-07-01", f"{yr}-09-30", r3, f"{yr}-11-01", "10-Q", "Q3"),
            # Full-year 10-K (Q4 is omitted as standalone and must be derived)
            (f"{yr}-01-01", f"{yr}-12-31", fy_rev, f"{yr + 1}-02-20", "10-K", "FY"),
            # Cumulative 6-month & 9-month YTD entries that MUST be ignored
            (f"{yr}-01-01", f"{yr}-06-30", r1 + r2, f"{yr}-08-01", "10-Q", "Q2"),
            (f"{yr}-01-01", f"{yr}-09-30", r1 + r2 + r3, f"{yr}-11-01", "10-Q", "Q3"),
        ]
        for start, end, r_musd, filed, form, fp in periods:
            rev_usd = r_musd * 1e6
            net_usd = rev_usd * 0.25   # 25% net margin
            gross_usd = rev_usd * 0.70  # 70% gross margin
            op_usd = rev_usd * 0.35     # 35% operating margin
            rev_entries.append(_fact(start, end, rev_usd, filed=filed, form=form, fy=yr, fp=fp))
            net_entries.append(_fact(start, end, net_usd, filed=filed, form=form, fy=yr, fp=fp))
            gross_entries.append(_fact(start, end, gross_usd, filed=filed, form=form, fy=yr, fp=fp))
            op_entries.append(_fact(start, end, op_usd, filed=filed, form=form, fy=yr, fp=fp))

    return {
        "cik": 1045810,
        "entityName": entity_name,
        "facts": {
            "us-gaap": {
                rev_tag: {"units": {"USD": rev_entries}},
                "NetIncomeLoss": {"units": {"USD": net_entries}},
                "GrossProfit": {"units": {"USD": gross_entries}},
                "OperatingIncomeLoss": {"units": {"USD": op_entries}},
            }
        },
    }


class StubSecEdgarClient:
    """Deterministic in-memory stub implementing SecEdgarClientProtocol."""

    def __init__(
        self,
        ticker_map: dict[str, dict[str, str]] | None = None,
        facts_by_cik: dict[str, dict[str, Any]] | None = None,
        fail_ticker_map: bool = False,
        fail_facts: bool = False,
    ) -> None:
        self.ticker_map = ticker_map or {
            "ACME": {"cik": "0001045810", "title": "Acme Cloud Corp."},
            "BRK-B": {"cik": "0001067983", "title": "Berkshire Hathaway Inc."},
            "EMPTY": {"cik": "0009999999", "title": "Empty Shell Corp."},
        }
        self.facts_by_cik = facts_by_cik or {
            "0001045810": _build_two_year_calendar_facts(),
            "0001067983": _build_two_year_calendar_facts(entity_name="Berkshire Hathaway Inc."),
            "0009999999": {"cik": 9999999, "entityName": "Empty Shell Corp.", "facts": {}},
        }
        self.fail_ticker_map = fail_ticker_map
        self.fail_facts = fail_facts
        self.ticker_map_calls = 0
        self.facts_calls = 0

    def fetch_ticker_cik_map(self) -> dict[str, dict[str, str]]:
        self.ticker_map_calls += 1
        if self.fail_ticker_map:
            raise SecEdgarUnavailableError("Simulated SEC registry outage")
        return dict(self.ticker_map)

    def fetch_company_facts(self, cik: str) -> dict[str, Any]:
        self.facts_calls += 1
        if self.fail_facts:
            raise SecEdgarUnavailableError("Simulated SEC companyfacts timeout")
        if cik not in self.facts_by_cik:
            raise FundamentalsNotFoundError(f"No XBRL facts for CIK {cik}")
        return self.facts_by_cik[cik]


# ---------------------------------------------------------------------------
# 1. Pure XBRL Parser Tests
# ---------------------------------------------------------------------------


def test_parse_standalone_10q_and_q4_derivation_zero_gaps() -> None:
    facts = _build_two_year_calendar_facts()
    report = parse_company_fundamentals(
        ticker="ACME",
        cik="0001045810",
        company_name="Acme Cloud Corp.",
        company_facts=facts,
        quarters=8,
        as_of="2026-03-01",
    )

    assert report.ticker == "ACME"
    assert report.cik == "0001045810"
    assert report.company_name == "Acme Cloud Corp."
    assert report.source == "SEC EDGAR XBRL"
    assert report.cached is False
    assert report.summary.quarters_available == 8
    assert len(report.quarters) == 8

    # Verify 8 consecutive quarters (2025 Q4 down to 2024 Q1) with zero Q4 gaps
    expected_labels = [
        "Q4 2025",
        "Q3 2025",
        "Q2 2025",
        "Q1 2025",
        "Q4 2024",
        "Q3 2024",
        "Q2 2024",
        "Q1 2024",
    ]
    assert [q.fiscal_label for q in report.quarters] == expected_labels

    # Derived Q4 2025: FY 5808 - (1320 + 1386 + 1452) = 1650 MUSD
    q4_2025 = report.quarters[0]
    assert q4_2025.period_end == "2025-12-31"
    assert q4_2025.form == "10-K"
    assert q4_2025.revenue_musd == pytest.approx(1650.0)
    assert q4_2025.net_income_musd == pytest.approx(412.5)
    assert q4_2025.net_margin_pct == pytest.approx(25.0)
    assert q4_2025.gross_margin_pct == pytest.approx(70.0)
    assert q4_2025.operating_margin_pct == pytest.approx(35.0)
    assert q4_2025.revenue_yoy_pct == pytest.approx(20.0)

    # Standalone Q3 2025 from 10-Q
    q3_2025 = report.quarters[1]
    assert q3_2025.period_end == "2025-09-30"
    assert q3_2025.form == "10-Q"
    assert q3_2025.revenue_musd == pytest.approx(1452.0)
    assert q3_2025.revenue_yoy_pct == pytest.approx(20.0)

    # Oldest returned quarter (Q1 2024) STILL has YoY computed against Q1 2023 before slicing!
    q1_2024 = report.quarters[-1]
    assert q1_2024.fiscal_label == "Q1 2024"
    assert q1_2024.revenue_musd == pytest.approx(1100.0)
    assert q1_2024.revenue_yoy_pct == pytest.approx(10.0)

    # Summary checks
    assert report.summary.latest_revenue_musd == pytest.approx(1650.0)
    assert report.summary.latest_revenue_yoy_pct == pytest.approx(20.0)
    assert report.summary.latest_net_margin_pct == pytest.approx(25.0)
    assert report.summary.avg_net_margin_pct == pytest.approx(25.0)
    assert report.summary.latest_gross_margin_pct == pytest.approx(70.0)
    assert report.summary.revenue_trend == "Expanding"


def test_non_calendar_fiscal_year_q4_derivation() -> None:
    """Verify Q4 derivation works cleanly for non-calendar fiscal years (e.g. Jan-end like NVDA)."""
    rev_entries = [
        _fact("2025-01-27", "2025-04-27", 44_062e6, filed="2025-05-28", form="10-Q", fy=2026, fp="Q1"),
        _fact("2025-04-28", "2025-07-27", 46_743e6, filed="2025-08-27", form="10-Q", fy=2026, fp="Q2"),
        _fact("2025-07-28", "2025-10-26", 50_000e6, filed="2025-11-20", form="10-Q", fy=2026, fp="Q3"),
        _fact("2025-01-27", "2026-01-25", 195_805e6, filed="2026-02-26", form="10-K", fy=2026, fp="FY"),
    ]
    net_entries = [
        _fact("2025-01-27", "2025-04-27", 18_775e6, filed="2025-05-28", form="10-Q", fy=2026, fp="Q1"),
        _fact("2025-04-28", "2025-07-27", 20_000e6, filed="2025-08-27", form="10-Q", fy=2026, fp="Q2"),
        _fact("2025-07-28", "2025-10-26", 22_000e6, filed="2025-11-20", form="10-Q", fy=2026, fp="Q3"),
        _fact("2025-01-27", "2026-01-25", 85_775e6, filed="2026-02-26", form="10-K", fy=2026, fp="FY"),
    ]
    payload = {
        "entityName": "NVIDIA CORP",
        "facts": {
            "us-gaap": {
                "Revenues": {"units": {"USD": rev_entries}},
                "NetIncomeLoss": {"units": {"USD": net_entries}},
            }
        },
    }

    report = parse_company_fundamentals(
        ticker="NVDA",
        cik="0001045810",
        company_name="NVIDIA CORP",
        company_facts=payload,
        quarters=8,
    )

    assert len(report.quarters) == 4
    q4 = report.quarters[0]
    assert q4.period_end == "2026-01-25"
    assert q4.fiscal_label == "Q4 2026"
    assert q4.form == "10-K"
    assert q4.revenue_musd == pytest.approx(55_000.0)
    assert q4.net_income_musd == pytest.approx(25_000.0)
    assert q4.net_margin_pct == pytest.approx(round(25_000.0 / 55_000.0 * 100, 2))
    assert q4.gross_margin_pct is None
    assert q4.operating_margin_pct is None
    assert report.summary.revenue_trend == "N/A"


def test_deduplication_restated_and_comparative_filings() -> None:
    """Latest filed value must win on restatement while preserving true original fiscal label."""
    rev_entries = [
        # Original Q1 2025 10-Q
        _fact(
            "2025-01-01",
            "2025-03-31",
            1_000e6,
            filed="2025-05-01",
            form="10-Q",
            fy=2025,
            fp="Q1",
            accn="0001-25-000010",
        ),
        # Restated Q1 2025 reported as comparative column in Q1 2026 10-Q (fy=2026!)
        _fact(
            "2025-01-01",
            "2025-03-31",
            1_080e6,
            filed="2026-05-02",
            form="10-Q",
            fy=2026,
            fp="Q1",
            accn="0001-26-000010",
        ),
        # Current Q1 2026 10-Q
        _fact(
            "2026-01-01",
            "2026-03-31",
            1_134e6,
            filed="2026-05-02",
            form="10-Q",
            fy=2026,
            fp="Q1",
            accn="0001-26-000010",
        ),
    ]
    net_entries = [
        _fact("2025-01-01", "2025-03-31", 100e6, filed="2025-05-01", form="10-Q", fy=2025, fp="Q1"),
        _fact("2025-01-01", "2025-03-31", 108e6, filed="2025-07-15", form="10-Q/A", fy=2025, fp="Q1"),
        _fact("2026-01-01", "2026-03-31", 170.1e6, filed="2026-05-02", form="10-Q", fy=2026, fp="Q1"),
    ]
    payload = {
        "entityName": "Restated Inc.",
        "facts": {
            "us-gaap": {
                "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": rev_entries}},
                "NetIncomeLoss": {"units": {"USD": net_entries}},
            }
        },
    }

    report = parse_company_fundamentals(
        ticker="RST",
        cik="0000000001",
        company_name="Restated Inc.",
        company_facts=payload,
        quarters=8,
    )

    assert len(report.quarters) == 2
    q1_2026, q1_2025 = report.quarters

    # Restated value (1080M, not 1000M) won, and fiscal_label remained "Q1 2025" (not "Q1 2026")
    assert q1_2025.fiscal_label == "Q1 2025"
    assert q1_2025.revenue_musd == pytest.approx(1080.0)
    assert q1_2025.net_income_musd == pytest.approx(108.0)
    assert q1_2025.net_margin_pct == pytest.approx(10.0)

    # YoY growth computed against restated 1080M: (1134 - 1080) / 1080 = +5.0% -> Expanding
    assert q1_2026.fiscal_label == "Q1 2026"
    assert q1_2026.revenue_yoy_pct == pytest.approx(5.0)
    assert q1_2026.net_margin_pct == pytest.approx(15.0)
    assert report.summary.avg_net_margin_pct == pytest.approx(12.5)
    assert report.summary.revenue_trend == "Expanding"


@pytest.mark.parametrize(
    ("prior_rev", "curr_rev", "expected_trend"),
    [
        (1000e6, 1050e6, "Expanding"),     # +5.0%
        (1000e6, 1049e6, "Stable"),        # +4.9%
        (1000e6, 951e6, "Stable"),         # -4.9%
        (1000e6, 950e6, "Contracting"),    # -5.0%
    ],
)
def test_revenue_trend_thresholds(prior_rev: float, curr_rev: float, expected_trend: str) -> None:
    payload = {
        "entityName": "Trend Co",
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "units": {
                        "USD": [
                            _fact("2024-01-01", "2024-03-31", prior_rev, filed="2024-05-01", fy=2024, fp="Q1"),
                            _fact("2025-01-01", "2025-03-31", curr_rev, filed="2025-05-01", fy=2025, fp="Q1"),
                        ]
                    }
                }
            }
        },
    }
    report = parse_company_fundamentals(
        ticker="TRND",
        cik="0000000002",
        company_name="Trend Co",
        company_facts=payload,
        quarters=4,
    )
    assert report.summary.revenue_trend == expected_trend


def test_tag_priority_and_ifrs_fallback() -> None:
    # 1. Higher priority tag beats lower priority on same period end; lower fills older periods
    payload_us = {
        "entityName": "Priority Corp",
        "facts": {
            "us-gaap": {
                "RevenueFromContractWithCustomerExcludingAssessedTax": {
                    "units": {
                        "USD": [
                            _fact("2025-01-01", "2025-03-31", 500e6, filed="2025-05-01", fy=2025, fp="Q1"),
                        ]
                    }
                },
                "Revenues": {
                    "units": {
                        "USD": [
                            _fact("2025-01-01", "2025-03-31", 999e6, filed="2025-05-01", fy=2025, fp="Q1"),
                            _fact("2024-01-01", "2024-03-31", 400e6, filed="2024-05-01", fy=2024, fp="Q1"),
                        ]
                    }
                },
                "ProfitLoss": {
                    "units": {
                        "USD": [
                            _fact("2025-01-01", "2025-03-31", 50e6, filed="2025-05-01", fy=2025, fp="Q1"),
                        ]
                    }
                },
            }
        },
    }
    r_us = parse_company_fundamentals(
        ticker="PRIO",
        cik="0000000003",
        company_name="Priority Corp",
        company_facts=payload_us,
        quarters=4,
    )
    assert r_us.quarters[0].revenue_musd == pytest.approx(500.0)
    assert r_us.quarters[1].revenue_musd == pytest.approx(400.0)
    assert r_us.quarters[0].revenue_yoy_pct == pytest.approx(25.0)
    assert r_us.quarters[0].net_income_musd == pytest.approx(50.0)

    # 2. IFRS fallback when us-gaap is absent
    payload_ifrs = {
        "entityName": "EuroTech NV",
        "facts": {
            "ifrs-full": {
                "Revenue": {
                    "units": {
                        "USD": [
                            _fact("2025-01-01", "2025-03-31", 800e6, filed="2025-05-01", form="6-K", fy=2025, fp="Q1"),
                        ]
                    }
                },
                "ProfitLoss": {
                    "units": {
                        "USD": [
                            _fact("2025-01-01", "2025-03-31", 160e6, filed="2025-05-01", form="6-K", fy=2025, fp="Q1"),
                        ]
                    }
                },
            }
        },
    }
    r_ifrs = parse_company_fundamentals(
        ticker="EURO",
        cik="0000000004",
        company_name="EuroTech NV",
        company_facts=payload_ifrs,
        quarters=4,
    )
    assert r_ifrs.quarters[0].revenue_musd == pytest.approx(800.0)
    assert r_ifrs.quarters[0].net_margin_pct == pytest.approx(20.0)


def test_explicit_standalone_q4_not_overwritten_by_derivation() -> None:
    """If a company reports standalone Q4 directly, keep it without double-deriving."""
    rev_entries = [
        _fact("2025-01-01", "2025-03-31", 100e6, filed="2025-05-01", form="10-Q", fy=2025, fp="Q1"),
        _fact("2025-04-01", "2025-06-30", 110e6, filed="2025-08-01", form="10-Q", fy=2025, fp="Q2"),
        _fact("2025-07-01", "2025-09-30", 120e6, filed="2025-11-01", form="10-Q", fy=2025, fp="Q3"),
        _fact("2025-10-01", "2025-12-31", 145e6, filed="2026-02-20", form="10-K", fy=2025, fp="Q4"),
        _fact("2025-01-01", "2025-12-31", 475e6, filed="2026-02-20", form="10-K", fy=2025, fp="FY"),
    ]
    payload = {"entityName": "Direct Q4 Corp", "facts": {"us-gaap": {"Revenues": {"units": {"USD": rev_entries}}}}}
    report = parse_company_fundamentals(
        ticker="DQ4",
        cik="0000000005",
        company_name="Direct Q4 Corp",
        company_facts=payload,
        quarters=4,
    )
    assert len(report.quarters) == 4
    assert report.quarters[0].fiscal_label == "Q4 2025"
    assert report.quarters[0].revenue_musd == pytest.approx(145.0)


def test_normalize_ticker_cik_payload_and_sec_headers() -> None:
    assert "User-Agent" in SEC_HEADERS
    assert "Colure" in SEC_HEADERS["User-Agent"]
    assert ".local" not in SEC_HEADERS["User-Agent"]
    assert SEC_HEADERS["Accept-Encoding"] == "gzip, deflate"

    raw = {
        "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
        "1": {"cik_str": 1045810, "ticker": "nvda", "title": "NVIDIA CORP"},
    }
    normalized = normalize_ticker_cik_payload(raw)
    assert normalized["AAPL"] == {"cik": "0000320193", "title": "Apple Inc."}
    assert normalized["NVDA"] == {"cik": "0001045810", "title": "NVIDIA CORP"}


# ---------------------------------------------------------------------------
# 2. Service, SQLite Cache & Stale Fallback / SWR Tests
# ---------------------------------------------------------------------------


def _expire_cache_key(db_path: Path, key: str) -> None:
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute("UPDATE api_cache SET expires_at = ? WHERE cache_key = ?", (time.time() - 10.0, key))
        conn.commit()


def test_service_caching_and_stale_fallback(tmp_path: Path) -> None:
    db_path = tmp_path / "sec_cache.sqlite3"
    cache = SQLiteCache(db_path)
    stub = StubSecEdgarClient()
    service = FundamentalsService(cache=cache, client=stub, stale_while_revalidate=False)

    # 1st call -> misses both ticker map and company facts
    r1 = service.get_fundamentals("acme", quarters=8)
    assert r1.ticker == "ACME"
    assert r1.cached is False
    assert stub.ticker_map_calls == 1
    assert stub.facts_calls == 1
    assert cache.get(TICKER_CIK_CACHE_KEY) is not None

    # 2nd call -> cache hit, zero upstream calls
    r2 = service.get_fundamentals("ACME", quarters=8)
    assert r2.cached is True
    assert stub.ticker_map_calls == 1
    assert stub.facts_calls == 1

    # Dotted share-class ticker (BRK.B -> BRK-B in SEC registry) reuses cached ticker map!
    r_brk = service.get_fundamentals("BRK.B", quarters=8)
    assert r_brk.ticker == "BRK.B"
    assert r_brk.cik == "0001067983"
    assert stub.ticker_map_calls == 1
    assert stub.facts_calls == 2

    # Force refresh bypasses cached fundamentals
    r3 = service.get_fundamentals("ACME", quarters=8, force_refresh=True)
    assert r3.cached is False
    assert stub.facts_calls == 3

    # Expire ACME fundamentals & simulate SEC outage -> serves stale cache cleanly
    _expire_cache_key(db_path, "sec:fundamentals:ACME:q8")
    stub.fail_facts = True
    r_stale = service.get_fundamentals("ACME", quarters=8)
    assert r_stale.cached is True
    assert r_stale.ticker == "ACME"
    assert r_stale.summary.latest_revenue_musd == pytest.approx(1650.0)


def test_service_stale_while_revalidate_background_refresh(tmp_path: Path) -> None:
    db_path = tmp_path / "sec_swr.sqlite3"
    cache = SQLiteCache(db_path)
    stub = StubSecEdgarClient()
    refreshed_event = threading.Event()

    orig_fetch = stub.fetch_company_facts

    def _tracked_fetch(cik: str) -> dict[str, Any]:
        result = orig_fetch(cik)
        if stub.facts_calls >= 2:
            refreshed_event.set()
        return result

    stub.fetch_company_facts = _tracked_fetch  # type: ignore[method-assign]

    service = FundamentalsService(cache=cache, client=stub, stale_while_revalidate=True)
    first = service.get_fundamentals("ACME", quarters=8)
    assert first.cached is False
    assert stub.facts_calls == 1

    # Mark entry stale; next request returns stale immediately AND triggers async refresh
    _expire_cache_key(db_path, "sec:fundamentals:ACME:q8")
    second = service.get_fundamentals("ACME", quarters=8)
    assert second.cached is True

    assert refreshed_event.wait(timeout=3.0), "Background SWR refresh did not run"
    assert stub.facts_calls == 2


# ---------------------------------------------------------------------------
# 3. FastAPI Router Tests (200 / 400 / 404 / 422 / 503)
# ---------------------------------------------------------------------------


def _make_test_app(service: FundamentalsService) -> TestClient:
    app = FastAPI()
    app.include_router(fundamentals_router, prefix="/api/v1")
    app.dependency_overrides[get_fundamentals_service] = lambda: service
    return TestClient(app)


def test_fundamentals_router_responses(tmp_path: Path) -> None:
    cache = SQLiteCache(tmp_path / "router_cache.sqlite3")
    stub = StubSecEdgarClient()
    service = FundamentalsService(cache=cache, client=stub, stale_while_revalidate=False)
    client = _make_test_app(service)

    # 200 OK (miss -> hit -> refresh=true)
    resp1 = client.get("/api/v1/fundamentals/acme?quarters=8")
    assert resp1.status_code == 200
    body1 = resp1.json()
    assert body1["ticker"] == "ACME"
    assert body1["cik"] == "0001045810"
    assert body1["cached"] is False
    assert body1["source"] == "SEC EDGAR XBRL"
    assert len(body1["quarters"]) == 8
    assert body1["quarters"][0]["fiscal_label"] == "Q4 2025"

    resp2 = client.get("/api/v1/fundamentals/ACME?quarters=8")
    assert resp2.status_code == 200
    assert resp2.json()["cached"] is True

    resp3 = client.get("/api/v1/fundamentals/ACME?quarters=8&refresh=true")
    assert resp3.status_code == 200
    assert resp3.json()["cached"] is False

    # 400 Bad Request -> invalid ticker characters
    r400 = client.get("/api/v1/fundamentals/BAD$$$")
    assert r400.status_code == 400

    # 404 Not Found -> unknown ticker
    r404_unknown = client.get("/api/v1/fundamentals/ZZZZ")
    assert r404_unknown.status_code == 404

    # 404 Not Found -> known ticker with empty XBRL facts
    r404_empty = client.get("/api/v1/fundamentals/EMPTY")
    assert r404_empty.status_code == 404

    # 422 Validation Error -> quarters outside 4..16 bounds
    assert client.get("/api/v1/fundamentals/ACME?quarters=3").status_code == 422
    assert client.get("/api/v1/fundamentals/ACME?quarters=17").status_code == 422

    # 503 Service Unavailable -> SEC EDGAR error with no cached fallback
    stub.fail_facts = True
    r503 = client.get("/api/v1/fundamentals/BRK-B?quarters=8")
    assert r503.status_code == 503
