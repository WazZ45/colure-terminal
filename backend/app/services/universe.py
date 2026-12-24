"""Institutional ticker universe, sector taxonomy, and US Eastern market-clock helpers."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

_NY_TZ = ZoneInfo("America/New_York")

QUICK_WATCH_WARMUP_TICKERS: tuple[str, ...] = (
    "NVDA",
    "AVGO",
    "AAPL",
    "MSFT",
    "META",
    "AMZN",
    "TSLA",
    "MU",
)


def us_market_now() -> datetime:
    """Return current wall-clock time in US Eastern Time (America/New_York)."""
    return datetime.now(_NY_TZ)


def us_market_today() -> date:
    """Return current calendar date in US Eastern Time (America/New_York)."""
    return us_market_now().date()


def _is_release_past(earnings_date: date, session: str, now_et: datetime) -> bool:
    """
    Return True once an earnings release has already occurred in US Eastern time:
    - Any date strictly before today (ET)
    - Same-day BMO release after 10:00 ET (market open)
    - Same-day AMC release after 20:00 ET (US after-hours close)
    """
    today_et = now_et.date()
    if earnings_date < today_et:
        return True
    if earnings_date == today_et:
        sess = (session or "").upper()
        if sess == "BMO" and now_et.hour >= 10:
            return True
        if sess == "AMC" and now_et.hour >= 20:
            return True
    return False


WATCHLIST_SECTORS: dict[str, str] = {
    # Tech & AI (12)
    "NVDA": "Tech & AI",
    "AAPL": "Tech & AI",
    "MSFT": "Tech & AI",
    "AMZN": "Tech & AI",
    "META": "Tech & AI",
    "GOOGL": "Tech & AI",
    "TSLA": "Tech & AI",
    "NFLX": "Tech & AI",
    "CSCO": "Tech & AI",
    "IBM": "Tech & AI",
    "DELL": "Tech & AI",
    "ANET": "Tech & AI",
    # Semis (16)
    "AVGO": "Semis",
    "AMD": "Semis",
    "MU": "Semis",
    "QCOM": "Semis",
    "INTC": "Semis",
    "TXN": "Semis",
    "AMAT": "Semis",
    "LRCX": "Semis",
    "KLAC": "Semis",
    "MRVL": "Semis",
    "ARM": "Semis",
    "TSM": "Semis",
    "ASML": "Semis",
    "SMCI": "Semis",
    "ON": "Semis",
    "ADI": "Semis",
    # Software (16)
    "PLTR": "Software",
    "ORCL": "Software",
    "CRM": "Software",
    "ADBE": "Software",
    "CRWD": "Software",
    "PANW": "Software",
    "DDOG": "Software",
    "NOW": "Software",
    "SNOW": "Software",
    "APP": "Software",
    "NET": "Software",
    "ZS": "Software",
    "FTNT": "Software",
    "WDAY": "Software",
    "INTU": "Software",
    "MDB": "Software",
    # Financials (10)
    "JPM": "Financials",
    "GS": "Financials",
    "BAC": "Financials",
    "MS": "Financials",
    "WFC": "Financials",
    "C": "Financials",
    "BLK": "Financials",
    "SCHW": "Financials",
    "AXP": "Financials",
    "SPGI": "Financials",
    # Healthcare (10)
    "LLY": "Healthcare",
    "UNH": "Healthcare",
    "JNJ": "Healthcare",
    "ABBV": "Healthcare",
    "MRK": "Healthcare",
    "TMO": "Healthcare",
    "ABT": "Healthcare",
    "ISRG": "Healthcare",
    "AMGN": "Healthcare",
    "PFE": "Healthcare",
    # Consumer (12)
    "COST": "Consumer",
    "WMT": "Consumer",
    "HD": "Consumer",
    "DIS": "Consumer",
    "NKE": "Consumer",
    "MCD": "Consumer",
    "SBUX": "Consumer",
    "TGT": "Consumer",
    "LOW": "Consumer",
    "BKNG": "Consumer",
    "CMG": "Consumer",
    "LULU": "Consumer",
    # Energy & Ind (12)
    "XOM": "Energy & Ind",
    "CVX": "Energy & Ind",
    "COP": "Energy & Ind",
    "SLB": "Energy & Ind",
    "CAT": "Energy & Ind",
    "DE": "Energy & Ind",
    "GE": "Energy & Ind",
    "HON": "Energy & Ind",
    "RTX": "Energy & Ind",
    "LMT": "Energy & Ind",
    "BA": "Energy & Ind",
    "UPS": "Energy & Ind",
    # Fintech & Growth (12)
    "V": "Fintech & Growth",
    "MA": "Fintech & Growth",
    "PYPL": "Fintech & Growth",
    "COIN": "Fintech & Growth",
    "MSTR": "Fintech & Growth",
    "HOOD": "Fintech & Growth",
    "ABNB": "Fintech & Growth",
    "UBER": "Fintech & Growth",
    "SHOP": "Fintech & Growth",
    "DASH": "Fintech & Growth",
    "SOFI": "Fintech & Growth",
    "SPOT": "Fintech & Growth",
}

DEFAULT_WATCHLIST: tuple[str, ...] = tuple(WATCHLIST_SECTORS.keys())

MARKET_DIRECTORY_CACHE_KEY = "market:equity_directory"
MARKET_DIRECTORY_TTL_SECONDS = 24 * 3600  # 24 hours

_NASDAQ_SECTOR_MAP: dict[str, str] = {
    "technology": "Tech & AI",
    "telecommunications": "Tech & AI",
    "finance": "Financials",
    "health care": "Healthcare",
    "healthcare": "Healthcare",
    "consumer discretionary": "Consumer",
    "consumer staples": "Consumer",
    "energy": "Energy & Ind",
    "industrials": "Energy & Ind",
    "basic materials": "Energy & Ind",
    "utilities": "Energy & Ind",
    "real estate": "Financials",
}


def get_ticker_sector(ticker: str, fallback_nasdaq_sector: str | None = None) -> str:
    """Return the canonical Screener sector label for a ticker, falling back to Nasdaq sector if known."""
    mapped = WATCHLIST_SECTORS.get(ticker.strip().upper())
    if mapped:
        return mapped
    if fallback_nasdaq_sector:
        cand = _NASDAQ_SECTOR_MAP.get(fallback_nasdaq_sector.strip().lower())
        if cand:
            return cand
    return "Other"
