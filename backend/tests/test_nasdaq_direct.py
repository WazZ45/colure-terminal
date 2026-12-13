"""Unit tests for Nasdaq crumb-free options & upcoming earnings fallback."""

from __future__ import annotations

from datetime import date

import pytest

from app.services.analytics import RawEarningsRelease
from app.services.providers.base import ProviderError
from app.services.providers.nasdaq_direct import (
    fetch_nasdaq_earnings_surprises,
    parse_nasdaq_earnings_date_payload,
    parse_nasdaq_earnings_surprises_payload,
    parse_nasdaq_option_chain_payload,
)


def test_parse_nasdaq_option_chain_payload_groups_expiries() -> None:
    payload = {
        "data": {
            "table": {
                "rows": [
                    {"expirygroup": "December 18, 2026", "strike": None},
                    {
                        "expirygroup": "",
                        "strike": "125.00",
                        "c_Bid": "4.20",
                        "c_Ask": "4.40",
                        "c_Last": "4.30",
                        "p_Bid": "1.80",
                        "p_Ask": "1.90",
                        "p_Last": "1.85",
                    },
                    {
                        "expirygroup": "",
                        "strike": "128.00",
                        "c_Bid": "2.40",
                        "c_Ask": "2.60",
                        "c_Last": "--",
                        "p_Bid": "3.10",
                        "p_Ask": "3.30",
                        "p_Last": "3.20",
                    },
                    {"expirygroup": "January 15, 2027", "strike": None},
                    {
                        "expirygroup": "",
                        "strike": "128.00",
                        "c_Bid": "6.10",
                        "c_Ask": "6.50",
                        "c_Last": "6.30",
                        "p_Bid": "6.40",
                        "p_Ask": "6.80",
                        "p_Last": "6.60",
                    },
                ]
            }
        }
    }

    chains = parse_nasdaq_option_chain_payload(payload)
    assert sorted(chains.keys()) == ["2026-12-18", "2027-01-15"]
    dec = chains["2026-12-18"]
    assert len(dec.calls) == 2
    assert len(dec.puts) == 2
    assert dec.calls[0].strike == 125.0
    assert dec.calls[0].bid == 4.2
    assert dec.calls[0].ask == 4.4
    assert dec.calls[0].last_price == 4.3
    assert dec.calls[1].last_price is None
    assert dec.calls[1].bid == 2.4
    assert dec.calls[1].ask == 2.6
    assert dec.puts[1].bid == 3.1
    assert dec.puts[1].ask == 3.3


def test_parse_nasdaq_earnings_date_payload_announcement_and_past_filter() -> None:
    payload_mu = {
        "data": {
            "announcement": "Earnings announcement* for MU: Dec 17, 2026",
            "reportText": "Micron Technology is expected to report earnings on 12/17/2026 after market close.",
        }
    }
    rel = parse_nasdaq_earnings_date_payload(payload_mu, today_et=date(2026, 12, 13))
    assert rel is not None
    assert rel.earnings_date == date(2026, 12, 17)
    assert rel.session == "AMC"

    payload_bmo = {
        "data": {
            "announcement": "Earnings announcement* for JPM: Jan 14, 2027",
            "reportText": "Expected to report before market open on 01/14/2027.",
        }
    }
    rel_bmo = parse_nasdaq_earnings_date_payload(payload_bmo, today_et=date(2026, 12, 13))
    assert rel_bmo is not None
    assert rel_bmo.earnings_date == date(2027, 1, 14)
    assert rel_bmo.session == "BMO"

    # Past date must be ignored
    assert parse_nasdaq_earnings_date_payload(payload_mu, today_et=date(2026, 12, 18)) is None

    # Missing date -> None
    empty_payload = {
        "data": {
            "announcement": "Earnings announcement* for NVDA: ",
            "reportText": "Our vendor hasn't provided us with the upcoming earnings report date.",
        }
    }
    assert parse_nasdaq_earnings_date_payload(empty_payload, today_et=date(2026, 12, 13)) is None


def test_parse_nasdaq_earnings_surprises_payload_signed_and_fallback_pct() -> None:
    payload = {
        "data": {
            "symbol": "intc",
            "earningsSurpriseTable": {
                "rows": [
                    {
                        "fiscalQtrEnd": "Mar 2026",
                        "dateReported": "4/23/2026",
                        "eps": 0.17,
                        "consensusForecast": "-0.10",
                        "percentageSurprise": "270",
                    },
                    {
                        "fiscalQtrEnd": "Sep 2026",
                        "dateReported": "10/29/2026",
                        "eps": -0.25,
                        "consensusForecast": "-0.20",
                        "percentageSurprise": "-25.0",
                    },
                    {
                        "fiscalQtrEnd": "Jun 2026",
                        "dateReported": "7/23/2026",
                        "eps": "0.33",
                        "consensusForecast": "$0.30",
                        "percentageSurprise": "N/A",
                    },
                    {
                        # Duplicate fiscal quarter should be ignored
                        "fiscalQtrEnd": "Sep 2026",
                        "dateReported": "10/29/2026",
                        "eps": 9.99,
                        "consensusForecast": 9.99,
                        "percentageSurprise": "0",
                    },
                    {
                        # Empty EPS row skipped
                        "fiscalQtrEnd": "Dec 2025",
                        "dateReported": "1/22/2026",
                        "eps": "--",
                        "consensusForecast": "N/A",
                        "percentageSurprise": "N/A",
                    },
                ]
            },
        }
    }

    parsed = parse_nasdaq_earnings_surprises_payload(payload)
    assert parsed == [
        (date(2026, 9, 30), -0.2, -0.25, -25.0),
        (date(2026, 6, 30), 0.3, 0.33, 10.0),  # computed fallback (0.33 - 0.30) / 0.30 * 100
        (date(2026, 3, 31), -0.1, 0.17, 270.0),
    ]

    assert parse_nasdaq_earnings_surprises_payload({}) == []
    assert parse_nasdaq_earnings_surprises_payload({"data": None}) == []


def test_fetch_nasdaq_earnings_surprises_rejects_unsafe_ticker() -> None:
    with pytest.raises(ProviderError, match="Invalid ticker symbol"):
        fetch_nasdaq_earnings_surprises("../etc/passwd")


def test_sec_fast_falls_back_to_nasdaq_surprises_when_yahoo_returns_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.services.providers.nasdaq_direct as nasdaq_mod
    import app.services.providers.sec_earnings_fast as fast_mod

    # Simulate Yahoo quoteSummary 429 error on Render
    def _raise_yahoo_429(_ticker: str):
        raise ProviderError("HTTP 429 rate limited")

    expected_upcoming = RawEarningsRelease(
        earnings_date=date(2027, 2, 24),
        session="AMC",
        eps_estimate=None,
        eps_actual=None,
        eps_surprise_pct=None,
    )
    expected_surprises = [
        (date(2026, 10, 31), 2.47, 2.68, 8.5),
        (date(2026, 7, 31), 2.09, 2.22, 6.22),
    ]

    monkeypatch.setattr(fast_mod, "fetch_yahoo_quote_summary_earnings", _raise_yahoo_429)
    monkeypatch.setattr(nasdaq_mod, "fetch_nasdaq_upcoming_release", lambda _sym: expected_upcoming)
    monkeypatch.setattr(nasdaq_mod, "fetch_nasdaq_earnings_surprises", lambda _sym: expected_surprises)

    upcoming, recent_eps = fast_mod._fetch_yahoo_light_eps_and_next("NVDA")
    assert upcoming == expected_upcoming
    assert recent_eps == expected_surprises
