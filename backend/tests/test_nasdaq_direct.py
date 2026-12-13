"""Unit tests for Nasdaq crumb-free options & upcoming earnings fallback."""

from __future__ import annotations

from datetime import date

from app.services.providers.nasdaq_direct import (
    parse_nasdaq_earnings_date_payload,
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
