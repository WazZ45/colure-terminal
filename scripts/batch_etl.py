"""
Polite, rate-limited batch ETL script to pre-warm Catalyst Terminal's SQLiteCache.

Examples:
    python scripts/batch_etl.py --watchlist --delay 1.5 --quarters 12
    python scripts/batch_etl.py --tickers NVDA,AAPL,MSFT --delay 1.5 --quarters 12
    python scripts/batch_etl.py --watchlist path/to/tickers.txt --force-refresh
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal, Sequence

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT_DIR / "backend"))

from app.config import settings  # noqa: E402
from app.db.cache import SQLiteCache  # noqa: E402
from app.services.earnings_service import (  # noqa: E402
    DEFAULT_WATCHLIST,
    EarningsService,
    TickerNotFoundError,
)

logger = logging.getLogger("catalyst.batch_etl")


@dataclass(frozen=True)
class TickerETLResult:
    ticker: str
    status: Literal["ok", "cached", "failed"]
    attempts: int
    quarters_analyzed: int = 0
    duration_seconds: float = 0.0
    error: str | None = None


@dataclass(frozen=True)
class BatchETLSummary:
    total: int
    succeeded: int
    cached: int
    failed: int
    duration_seconds: float
    upcoming_warmed: bool
    results: tuple[TickerETLResult, ...]


def normalize_tickers(raw_items: Sequence[str]) -> list[str]:
    """Split comma/whitespace-delimited tickers, uppercase, and deduplicate in order."""
    seen: set[str] = set()
    normalized: list[str] = []
    for item in raw_items:
        for token in item.replace(",", " ").split():
            sym = token.strip().upper()
            if sym and sym not in seen:
                seen.add(sym)
                normalized.append(sym)
    return normalized


def load_watchlist_file(path: Path) -> list[str]:
    """Read ticker symbols from a text file (ignoring blank lines and # comments)."""
    raw_lines: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.split("#", 1)[0].strip()
        if stripped:
            raw_lines.append(stripped)
    return normalize_tickers(raw_lines)


TOP_50_WATCHLIST: tuple[str, ...] = tuple(
    normalize_tickers(
        list(DEFAULT_WATCHLIST)
        + [
            "JPM", "GS", "BAC", "WFC", "V", "MA",
            "LLY", "UNH", "WMT", "HD", "MCD", "DIS", "BA", "XOM",
        ]
    )
)


def resolve_tickers(
    tickers_arg: Sequence[str] | None,
    watchlist_arg: str | None,
) -> list[str]:
    """Resolve final ticker list from CLI flags, falling back to DEFAULT_WATCHLIST."""
    combined: list[str] = []
    if watchlist_arg is not None:
        if watchlist_arg == "default":
            combined.extend(DEFAULT_WATCHLIST)
        elif watchlist_arg.lower() == "top50":
            combined.extend(TOP_50_WATCHLIST)
        else:
            combined.extend(load_watchlist_file(Path(watchlist_arg)))
    if tickers_arg:
        combined.extend(normalize_tickers(tickers_arg))
    if not combined:
        combined.extend(DEFAULT_WATCHLIST)
    return normalize_tickers(combined)


def run_batch_etl(
    tickers: Sequence[str],
    service: EarningsService,
    *,
    quarters: int = 12,
    delay_seconds: float = 1.5,
    force_refresh: bool = False,
    max_retries: int = 2,
    retry_base_delay: float = 2.0,
    include_upcoming: bool = False,
    upcoming_days: int = 60,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> BatchETLSummary:
    """
    Sequentially warm SQLiteCache for ``tickers`` with polite rate limiting and retries.
    """
    normalized = normalize_tickers(tickers)
    batch_start = time.monotonic()
    results: list[TickerETLResult] = []
    max_attempts = max(1, max_retries + 1)

    total = len(normalized)
    logger.info(
        "Starting batch ETL: %d tickers | quarters=%d | delay=%.2fs | force_refresh=%s",
        total,
        quarters,
        delay_seconds,
        force_refresh,
    )

    for idx, symbol in enumerate(normalized, start=1):
        ticker_start = time.monotonic()
        result: TickerETLResult | None = None

        for attempt in range(1, max_attempts + 1):
            try:
                report = service.get_earnings_report(
                    raw_ticker=symbol,
                    quarters=quarters,
                    force_refresh=force_refresh,
                )
                elapsed = round(time.monotonic() - ticker_start, 3)
                status: Literal["ok", "cached"] = "cached" if report.cached else "ok"
                result = TickerETLResult(
                    ticker=symbol,
                    status=status,
                    attempts=attempt,
                    quarters_analyzed=report.quarters_analyzed,
                    duration_seconds=elapsed,
                )
                logger.info(
                    "[%d/%d] %-6s %s (%d quarters, %.2fs)",
                    idx,
                    total,
                    symbol,
                    status.upper(),
                    report.quarters_analyzed,
                    elapsed,
                )
                break
            except (TickerNotFoundError, ValueError) as exc:
                elapsed = round(time.monotonic() - ticker_start, 3)
                result = TickerETLResult(
                    ticker=symbol,
                    status="failed",
                    attempts=attempt,
                    duration_seconds=elapsed,
                    error=str(exc),
                )
                logger.warning("[%d/%d] %-6s FAILED (non-retryable): %s", idx, total, symbol, exc)
                break
            except Exception as exc:
                if attempt < max_attempts:
                    backoff = retry_base_delay * (2 ** (attempt - 1))
                    logger.warning(
                        "[%d/%d] %-6s attempt %d/%d failed (%s); retrying in %.2fs",
                        idx,
                        total,
                        symbol,
                        attempt,
                        max_attempts,
                        exc,
                        backoff,
                    )
                    if backoff > 0:
                        sleep_fn(backoff)
                else:
                    elapsed = round(time.monotonic() - ticker_start, 3)
                    result = TickerETLResult(
                        ticker=symbol,
                        status="failed",
                        attempts=attempt,
                        duration_seconds=elapsed,
                        error=str(exc),
                    )
                    logger.error(
                        "[%d/%d] %-6s FAILED after %d attempts: %s",
                        idx,
                        total,
                        symbol,
                        attempt,
                        exc,
                    )

        assert result is not None
        results.append(result)

        if idx < total and delay_seconds > 0:
            sleep_fn(delay_seconds)

    upcoming_warmed = False
    if include_upcoming and normalized:
        try:
            service.get_upcoming_earnings(
                days=upcoming_days,
                force_refresh=force_refresh,
                watchlist=tuple(normalized),
            )
            upcoming_warmed = True
            logger.info("Warmed upcoming earnings calendar (%d-day window).", upcoming_days)
        except Exception as exc:
            logger.warning("Failed to warm upcoming earnings calendar: %s", exc)

    succeeded = sum(1 for r in results if r.status == "ok")
    cached = sum(1 for r in results if r.status == "cached")
    failed = sum(1 for r in results if r.status == "failed")
    total_duration = round(time.monotonic() - batch_start, 3)

    logger.info(
        "Batch ETL complete in %.2fs | total=%d | refreshed=%d | cached=%d | failed=%d",
        total_duration,
        total,
        succeeded,
        cached,
        failed,
    )

    return BatchETLSummary(
        total=total,
        succeeded=succeeded,
        cached=cached,
        failed=failed,
        duration_seconds=total_duration,
        upcoming_warmed=upcoming_warmed,
        results=tuple(results),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Pre-warm Catalyst Terminal SQLiteCache for tracked US equities.",
    )
    parser.add_argument(
        "--tickers",
        nargs="+",
        default=None,
        help="One or more ticker symbols (space or comma separated), e.g. --tickers NVDA,AAPL MSFT",
    )
    parser.add_argument(
        "--watchlist",
        nargs="?",
        const="default",
        default=None,
        help="Use DEFAULT_WATCHLIST (no value) or load symbols from a file path",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=1.5,
        help="Polite delay in seconds between ticker fetches (default: 1.5)",
    )
    parser.add_argument(
        "--quarters",
        type=int,
        default=12,
        help="Historical quarters to compute per ticker (default: 12)",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=2,
        help="Additional retries per ticker on transient errors (default: 2)",
    )
    parser.add_argument(
        "--retry-delay",
        type=float,
        default=2.0,
        help="Base exponential backoff delay in seconds for retries (default: 2.0)",
    )
    parser.add_argument(
        "--force-refresh",
        action="store_true",
        help="Bypass fresh cache entries and fetch fresh upstream data",
    )
    parser.add_argument(
        "--include-upcoming",
        action="store_true",
        help="Also pre-warm the upcoming earnings calendar cache",
    )
    parser.add_argument(
        "--include-macro",
        action="store_true",
        help="Also pre-warm SPY macro catalyst studies for Radar Macro Pulse",
    )
    parser.add_argument(
        "--include-directory",
        action="store_true",
        help="Also pre-warm the Nasdaq US equity market directory",
    )
    parser.add_argument(
        "--include-fundamentals",
        action="store_true",
        help="Also pre-warm SEC EDGAR bulk quarterly fundamentals for Screener",
    )
    parser.add_argument(
        "--upcoming-days",
        type=int,
        default=60,
        help="Lookahead window in days for --include-upcoming (default: 60)",
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=None,
        help="Override SQLite cache database path (defaults to settings.cache_db_path)",
    )
    parser.add_argument(
        "--ttl",
        type=int,
        default=None,
        help="Override cache TTL in seconds (defaults to settings.earnings_cache_ttl_seconds)",
    )
    parser.add_argument(
        "--allow-partial",
        action="store_true",
        help="Return exit code 0 if at least one ticker succeeded despite partial failures",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(message)s",
        datefmt="%H:%M:%S",
    )
    parser = build_parser()
    args = parser.parse_args(argv)

    tickers = resolve_tickers(args.tickers, args.watchlist)
    cache = SQLiteCache(args.db_path or settings.cache_db_path)
    service = EarningsService(cache=cache, ttl_seconds=args.ttl)

    summary = run_batch_etl(
        tickers=tickers,
        service=service,
        quarters=args.quarters,
        delay_seconds=args.delay,
        force_refresh=args.force_refresh,
        max_retries=args.max_retries,
        retry_base_delay=args.retry_delay,
        include_upcoming=args.include_upcoming,
        upcoming_days=args.upcoming_days,
    )

    if args.include_directory:
        try:
            dir_cnt = service.warm_market_directory(force_refresh=args.force_refresh)
            logger.info("Warmed market directory (%d equities).", dir_cnt)
        except Exception as exc:
            logger.warning("Failed to warm market directory: %s", exc)

    if args.include_macro:
        try:
            from app.services.macro_service import MacroService

            macro_svc = MacroService(cache=cache, ttl_seconds=args.ttl)
            macro_summary = macro_svc.prewarm_radar_macro(force_refresh=args.force_refresh)
            logger.info("Warmed SPY macro pulse studies: %s", macro_summary)
        except Exception as exc:
            logger.warning("Failed to warm SPY macro pulse studies: %s", exc)

    if args.include_fundamentals:
        try:
            from app.services.sec_bulk_frames import warm_sec_bulk_fundamentals

            fund_cnt = warm_sec_bulk_fundamentals(cache)
            logger.info("Warmed SEC bulk fundamentals (%d tickers).", fund_cnt)
        except Exception as exc:
            logger.warning("Failed to warm SEC bulk fundamentals: %s", exc)

    if cache.remote_enabled:
        flushed = cache.flush_remote(timeout=30.0)
        logger.info("Flushed cache updates to remote PostgreSQL L2 (ok=%s).", flushed)

    if summary.failed == 0:
        return 0
    if args.allow_partial and (summary.succeeded + summary.cached) > 0:
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
