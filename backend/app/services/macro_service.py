"""
Macroeconomic catalyst backtest orchestration service.

Loads verified FOMC, CPI, and NFP release calendars from local curated JSON,
fetches daily asset & ^VIX OHLC bars via yfinance (explicit start_date) and
optional keyless FRED public CSV series (CPIAUCSL, DFF, DGS10), delegates
calculations to pure analytics functions, and caches results in SQLite.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import math
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
import threading
import time
from typing import Any, Literal, cast
from urllib.error import URLError
from zoneinfo import ZoneInfo

import requests

from app.config import settings
from app.db.cache import SQLiteCache
from app.models.macro import (
    MACRO_ASSET_REGEX,
    MacroAsset,
    MacroEventType,
    MacroPresetAsset,
    MacroReportResponse,
    MacroUpcomingResponse,
)
from app.services.analytics import DailyBar
from app.services.providers.base import ProviderError
from app.services.providers.yfinance_provider import fetch_yahoo_v8_daily_bars
from app.services.macro_analytics import (
    compute_macro_reactions,
    compute_macro_summary,
    filter_upcoming_macro_events,
)

logger = logging.getLogger(__name__)

SUPPORTED_EVENT_TYPES: tuple[MacroEventType, ...] = ("FOMC", "CPI", "NFP", "PCE")
SUPPORTED_ASSETS: tuple[MacroPresetAsset, ...] = ("SPY", "QQQ", "DIA", "TLT", "GLD", "IWM", "US10Y")
MACRO_ASSET_PATTERN = re.compile(MACRO_ASSET_REGEX)
ASSET_MARKET_SYMBOLS: dict[str, str] = {
    "US10Y": "^TNX",
}
YIELD_ASSETS: frozenset[str] = frozenset({"US10Y"})
VIX_SYMBOL = "^VIX"

# Keyless public FRED graph CSV endpoint (filtered to start_date via cosd for fast <1s downloads)
FRED_CSV_URL_TEMPLATE = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}&cosd={start_date}"
FRED_SERIES_IDS: tuple[str, ...] = ("CPIAUCSL", "DFF", "DGS10", "PCEPI")
FRED_FAILURE_COOLDOWN_SECONDS = 120.0
_FRED_SESSION_LOCK = threading.Lock()
_FRED_SESSION: requests.Session | None = None
_FRED_FAILED_UNTIL: dict[str, float] = {}


def _get_fred_session() -> requests.Session:
    global _FRED_SESSION
    with _FRED_SESSION_LOCK:
        if _FRED_SESSION is None:
            sess = requests.Session()
            sess.headers.update(
                {
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                    "Accept": "text/csv,text/plain;q=0.9,*/*;q=0.8",
                }
            )
            _FRED_SESSION = sess
        return _FRED_SESSION
EVENT_TO_FRED_SERIES: dict[MacroEventType, str] = {
    "FOMC": "DFF",
    "CPI": "CPIAUCSL",
    "NFP": "DGS10",
    "PCE": "PCEPI",
}

DEFAULT_CALENDAR_PATH = Path(__file__).resolve().parents[1] / "data" / "macro_calendar.json"
DEFAULT_START_DATE = "2021-12-01"
FRED_CACHE_TTL_SECONDS = 21600  # 6 hours


class MacroDataUnavailableError(RuntimeError):
    """Raised when required upstream market data for a macro backtest cannot be fetched."""


class MacroAssetNotFoundError(LookupError):
    """Raised when no historical market bars exist for the requested macro asset symbol."""


def normalize_macro_asset(raw_asset: str) -> str:
    """Validate and normalize a preset or custom US equity/ETF ticker for macro studies."""
    norm = raw_asset.strip().upper()
    if not MACRO_ASSET_PATTERN.fullmatch(norm) or ".." in norm:
        raise ValueError(
            f"Invalid asset symbol '{raw_asset}'. Expected a curated preset or 1-10 character US ticker."
        )
    return norm


def load_macro_calendar(calendar_path: Path = DEFAULT_CALENDAR_PATH) -> dict[str, Any]:
    """Load and validate the curated macro catalyst release calendar JSON."""
    if not calendar_path.exists():
        raise FileNotFoundError(f"Macro calendar file not found: {calendar_path}")

    with calendar_path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)

    events = data.get("events")
    if not isinstance(events, dict):
        raise ValueError("Invalid macro calendar format: missing 'events' mapping.")

    for ev_type in SUPPORTED_EVENT_TYPES:
        if ev_type not in events or not isinstance(events[ev_type].get("dates"), list):
            raise ValueError(f"Invalid macro calendar format: missing dates for '{ev_type}'.")

    return data


def parse_fred_csv(
    csv_text: str,
    series_id: str,
    min_date: date | None = None,
) -> dict[date, float]:
    """Parse a FRED public graph CSV payload into a {date: float} mapping."""
    result: dict[date, float] = {}
    reader = csv.DictReader(io.StringIO(csv_text))
    if not reader.fieldnames:
        return result

    date_col = "observation_date" if "observation_date" in reader.fieldnames else "DATE"
    if date_col not in reader.fieldnames or series_id not in reader.fieldnames:
        return result

    for row in reader:
        raw_date = (row.get(date_col) or "").strip()
        raw_val = (row.get(series_id) or "").strip()
        if not raw_date or not raw_val or raw_val == ".":
            continue
        try:
            obs_date = date.fromisoformat(raw_date)
            val = float(raw_val)
        except ValueError:
            continue
        if math.isnan(val) or math.isinf(val):
            continue
        if min_date is not None and obs_date < min_date:
            continue
        result[obs_date] = round(val, 4)

    return result


def _fmt_vix_key(val: float | None) -> str:
    return "none" if val is None else f"{val:.2f}"


class MacroService:
    def __init__(
        self,
        cache: SQLiteCache | None = None,
        ttl_seconds: int | None = None,
        calendar_path: Path = DEFAULT_CALENDAR_PATH,
        start_date: str = DEFAULT_START_DATE,
    ) -> None:
        self.cache = cache or SQLiteCache(settings.cache_db_path)
        self.ttl_seconds = ttl_seconds if ttl_seconds is not None else settings.earnings_cache_ttl_seconds
        self.calendar_path = calendar_path
        self.start_date = start_date
        self._calendar_cache: dict[str, Any] | None = None
        self._bars_cache_lock = threading.Lock()
        self._bars_cache: dict[tuple[str, str], tuple[float, list[DailyBar]]] = {}

    def _get_calendar(self, force_reload: bool = False) -> dict[str, Any]:
        if self._calendar_cache is None or force_reload:
            self._calendar_cache = load_macro_calendar(self.calendar_path)
        return self._calendar_cache

    def get_macro_report(
        self,
        event_type: str,
        asset: str = "SPY",
        vix_min: float | None = None,
        vix_max: float | None = None,
        force_refresh: bool = False,
    ) -> MacroReportResponse:
        norm_event = event_type.strip().upper()
        if norm_event not in SUPPORTED_EVENT_TYPES:
            raise ValueError(
                f"Unsupported macro event type '{event_type}'. Supported: {', '.join(SUPPORTED_EVENT_TYPES)}"
            )

        norm_asset = normalize_macro_asset(asset)

        if vix_min is not None and (not math.isfinite(vix_min) or vix_min < 0):
            raise ValueError("vix_min must be a finite non-negative number.")
        if vix_max is not None and (not math.isfinite(vix_max) or vix_max < 0):
            raise ValueError("vix_max must be a finite non-negative number.")
        if vix_min is not None and vix_max is not None and vix_min > vix_max:
            raise ValueError("vix_min cannot be greater than vix_max.")

        ev_literal = cast(MacroEventType, norm_event)
        asset_literal = cast(MacroAsset, norm_asset)

        cache_key = (
            f"macro:report:{ev_literal}:{asset_literal}:"
            f"vmin={_fmt_vix_key(vix_min)}:vmax={_fmt_vix_key(vix_max)}"
        )
        if not force_refresh:
            cached_payload = self.cache.get(cache_key)
            if cached_payload is not None:
                cached_payload["cached"] = True
                return MacroReportResponse.model_validate(cached_payload)

        report = self._fetch_and_compute_report(
            event_type=ev_literal,
            asset=asset_literal,
            vix_min=vix_min,
            vix_max=vix_max,
            force_refresh=force_refresh,
        )
        self.cache.set(cache_key, report.model_dump(), ttl_seconds=self.ttl_seconds)
        return report

    def get_upcoming_macro(
        self,
        days: int = 60,
        *,
        as_of: date | None = None,
        force_refresh: bool = False,
    ) -> MacroUpcomingResponse:
        if days < 1:
            raise ValueError("days must be at least 1.")

        ref_date = as_of or datetime.now(ZoneInfo("America/New_York")).date()
        cache_key = f"macro:upcoming:{ref_date.isoformat()}:d{days}"
        if not force_refresh:
            cached_payload = self.cache.get(cache_key)
            if cached_payload is not None:
                cached_payload["cached"] = True
                return MacroUpcomingResponse.model_validate(cached_payload)

        calendar = self._get_calendar(force_reload=force_refresh)
        items = filter_upcoming_macro_events(calendar["events"], as_of=ref_date, days=days)
        response = MacroUpcomingResponse(
            as_of=ref_date.isoformat(),
            window_days=days,
            cached=False,
            items=items,
        )
        self.cache.set(cache_key, response.model_dump(), ttl_seconds=max(self.ttl_seconds, 21600))
        return response

    def prewarm_radar_macro(self, *, force_refresh: bool = False) -> dict[str, int]:
        """Pre-warm SPY macro catalyst studies (next upcoming event first) for Radar Pulse."""
        summary = {"warmed": 0, "skipped": 0, "failed": 0}
        ordered_events: list[str] = []
        seen: set[str] = set()

        try:
            upcoming = self.get_upcoming_macro(days=90, force_refresh=force_refresh)
            for item in upcoming.items:
                ev = str(item.event_type).upper()
                if ev in SUPPORTED_EVENT_TYPES and ev not in seen:
                    seen.add(ev)
                    ordered_events.append(ev)
        except Exception as exc:
            logger.warning("Macro prewarm upcoming calendar lookup failed: %s", exc)

        for ev in SUPPORTED_EVENT_TYPES:
            if ev not in seen:
                seen.add(ev)
                ordered_events.append(ev)

        for ev_type in ordered_events:
            cache_key = f"macro:report:{ev_type}:SPY:vmin=none:vmax=none"
            if not force_refresh and self.cache.get(cache_key) is not None:
                summary["skipped"] += 1
                continue
            try:
                self.get_macro_report(event_type=ev_type, asset="SPY", force_refresh=force_refresh)
                summary["warmed"] += 1
            except Exception as exc:
                summary["failed"] += 1
                logger.warning("Macro prewarm failed for %s/SPY: %s", ev_type, exc)

        return summary

    _BARS_CACHE_TTL_SECONDS = 300.0
    _BARS_CACHE_MAX_ENTRIES = 16

    def _get_daily_bars_cached(
        self,
        symbol: str,
        start_date: str,
        *,
        force_refresh: bool = False,
    ) -> list[DailyBar]:
        key = (symbol, start_date)
        now = time.monotonic()
        if not force_refresh:
            with self._bars_cache_lock:
                cached = self._bars_cache.get(key)
                if cached is not None and (now - cached[0]) < self._BARS_CACHE_TTL_SECONDS:
                    return cached[1]
        bars = self._fetch_daily_bars(symbol, start_date=start_date)
        with self._bars_cache_lock:
            self._bars_cache[key] = (time.monotonic(), bars)
            if len(self._bars_cache) > self._BARS_CACHE_MAX_ENTRIES:
                oldest_key = min(self._bars_cache.items(), key=lambda item: item[1][0])[0]
                self._bars_cache.pop(oldest_key, None)
        return bars

    def _fetch_daily_bars(self, symbol: str, start_date: str) -> list[DailyBar]:
        """Fetch daily OHLC bars via crumb-free Yahoo v8 chart with yfinance fallback."""
        try:
            v8_bars = fetch_yahoo_v8_daily_bars(symbol, start_date=start_date)
            if v8_bars:
                return v8_bars
            raise MacroAssetNotFoundError(f"No historical price data found for '{symbol}'.")
        except ProviderError as exc:
            logger.warning("Direct Yahoo v8 chart failed for macro symbol %s (%s); falling back to yfinance", symbol, exc)

        try:
            import pandas as pd
            import yfinance as yf

            hist = yf.Ticker(symbol).history(start=start_date, auto_adjust=True)
        except Exception as exc:
            raise MacroDataUnavailableError(f"Failed to fetch daily bars for '{symbol}': {exc}") from exc

        if hist is None or hist.empty:
            raise MacroAssetNotFoundError(f"No historical price data found for '{symbol}'.")

        hist = hist.copy()
        hist.index = pd.to_datetime(hist.index).tz_localize(None).normalize()

        bars: list[DailyBar] = []
        for ts, row in hist.iterrows():
            open_px = float(row["Open"])
            close_px = float(row["Close"])
            if math.isnan(open_px) or math.isnan(close_px):
                continue
            bars.append(DailyBar(trading_date=ts.date(), open=open_px, close=close_px))

        if not bars:
            raise MacroAssetNotFoundError(f"No valid OHLC bars returned for '{symbol}'.")
        return bars

    def _fetch_fred_series(
        self,
        series_id: str,
        *,
        force_refresh: bool = False,
    ) -> dict[date, float]:
        """
        Fetch a public FRED series CSV without any API key.
        Returns an empty dict gracefully if FRED is unreachable.
        """
        cache_key = f"macro:fred:{series_id}"
        if not force_refresh:
            cached = self.cache.get(cache_key)
            if cached is not None and isinstance(cached.get("values"), dict):
                return {date.fromisoformat(k): float(v) for k, v in cached["values"].items()}
            if time.monotonic() < _FRED_FAILED_UNTIL.get(series_id, 0.0):
                return {}

        url = FRED_CSV_URL_TEMPLATE.format(series_id=series_id, start_date=self.start_date)
        min_date = date.fromisoformat(self.start_date)
        try:
            resp = _get_fred_session().get(url, timeout=10.0)
            resp.raise_for_status()
            csv_text = resp.text
            parsed = parse_fred_csv(csv_text, series_id=series_id, min_date=min_date)
            if parsed:
                _FRED_FAILED_UNTIL.pop(series_id, None)
                self.cache.set(
                    cache_key,
                    {"values": {d.isoformat(): v for d, v in parsed.items()}},
                    ttl_seconds=FRED_CACHE_TTL_SECONDS,
                )
            return parsed
        except (requests.RequestException, URLError, TimeoutError, OSError) as exc:
            _FRED_FAILED_UNTIL[series_id] = time.monotonic() + FRED_FAILURE_COOLDOWN_SECONDS
            logger.warning("Optional FRED fetch failed for %s: %s", series_id, exc)
            return {}

    def _fetch_and_compute_report(
        self,
        *,
        event_type: MacroEventType,
        asset: MacroAsset,
        vix_min: float | None,
        vix_max: float | None,
        force_refresh: bool = False,
    ) -> MacroReportResponse:
        calendar = self._get_calendar()
        event_meta = calendar["events"][event_type]
        event_name = str(event_meta["name"])
        event_dates = [date.fromisoformat(d) for d in event_meta["dates"]]

        market_symbol = ASSET_MARKET_SYMBOLS.get(asset, asset)
        unit: Literal["pct", "bps"] = "bps" if asset in YIELD_ASSETS else "pct"
        paired_series = EVENT_TO_FRED_SERIES[event_type]
        fred_series_map: dict[str, dict[date, float]] = {}
        latest_fred_values: dict[str, float | None] = {}
        vix_bars: list[DailyBar] = []

        with ThreadPoolExecutor(max_workers=len(FRED_SERIES_IDS) + 2) as pool:
            asset_fut = pool.submit(
                self._get_daily_bars_cached,
                market_symbol,
                self.start_date,
                force_refresh=force_refresh,
            )
            vix_fut = pool.submit(
                self._get_daily_bars_cached,
                VIX_SYMBOL,
                self.start_date,
                force_refresh=force_refresh,
            )
            fred_futs = {
                sid: pool.submit(self._fetch_fred_series, sid, force_refresh=force_refresh)
                for sid in FRED_SERIES_IDS
            }

            asset_bars = asset_fut.result()
            try:
                vix_bars = vix_fut.result()
            except (MacroDataUnavailableError, MacroAssetNotFoundError):
                if vix_min is not None or vix_max is not None:
                    raise
                logger.warning("Optional ^VIX bars unavailable; proceeding without VIX context.")

            for series_id, fut in fred_futs.items():
                observations = fut.result()
                fred_series_map[series_id] = observations
                if observations:
                    latest_date = max(observations.keys())
                    latest_fred_values[series_id] = observations[latest_date]
                else:
                    latest_fred_values[series_id] = None

        reactions = compute_macro_reactions(
            bars=asset_bars,
            event_dates=event_dates,
            vix_bars=vix_bars,
            vix_min=vix_min,
            vix_max=vix_max,
            fred_series_values=fred_series_map.get(paired_series),
            move_mode=unit,
        )
        summary = compute_macro_summary(reactions)

        return MacroReportResponse(
            event_type=event_type,
            event_name=event_name,
            asset=asset,
            unit=unit,
            as_of=asset_bars[-1].trading_date.isoformat(),
            vix_min=vix_min,
            vix_max=vix_max,
            fred_series=paired_series,
            latest_fred_values=latest_fred_values,
            cached=False,
            summary=summary,
            events=reactions,
        )
