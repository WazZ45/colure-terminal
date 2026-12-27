"""RFC 5545 (.ics) calendar export endpoints for scheduled earnings catalysts."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import logging
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response

from app.api.v1.earnings import get_earnings_service
from app.db.cache import SQLiteCache
from app.services.earnings_service import (
    EarningsService,
    TICKER_PATTERN,
    TickerNotFoundError,
    us_market_today,
)
from app.services.providers import ProviderError
from app.services.seo import resolve_public_base_url

router = APIRouter(prefix="/earnings", tags=["Calendar Export"])
logger = logging.getLogger(__name__)

_NY_TZ = ZoneInfo("America/New_York")
_VALID_SESSIONS = frozenset({"BMO", "AMC", "TBD"})


def escape_ics_text(value: str) -> str:
    """Escape text fields according to RFC 5545 Section 3.3.11."""
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace("\r\n", "\\n")
        .replace("\r", "\\n")
        .replace("\n", "\\n")
        .replace(";", "\\;")
        .replace(",", "\\,")
    )


def fold_ics_line(line: str, max_octets: int = 75) -> str:
    """Fold content lines exceeding 75 octets per RFC 5545 Section 3.1."""
    raw = line.encode("utf-8")
    if len(raw) <= max_octets:
        return line

    chunks: list[str] = []
    current = ""
    current_bytes = 0
    limit = max_octets

    for ch in line:
        ch_bytes = len(ch.encode("utf-8"))
        if current and current_bytes + ch_bytes > limit:
            chunks.append(current)
            current = " " + ch
            current_bytes = 1 + ch_bytes
            limit = max_octets
        else:
            current += ch
            current_bytes += ch_bytes

    if current:
        chunks.append(current)
    return "\r\n".join(chunks)


def _format_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def build_earnings_ics(
    *,
    ticker: str,
    earnings_date: date,
    session: str = "TBD",
    base_url: str = "https://colureterminal.com",
    company_name: str | None = None,
    implied_move_pct: float | None = None,
    valuation_vs_history: str | None = None,
    avg_realized_move_pct: float | None = None,
    eps_estimate: float | None = None,
    dtstamp: datetime | None = None,
) -> str:
    """Build a valid RFC 5545 VCALENDAR string for a ticker's next scheduled earnings."""
    sym = ticker.strip().upper()
    norm_sess = (session or "TBD").strip().upper()
    if norm_sess not in _VALID_SESSIONS:
        norm_sess = "TBD"

    now_utc = dtstamp or datetime.now(timezone.utc)
    date_compact = earnings_date.strftime("%Y%m%d")
    clean_base = base_url.rstrip("/")
    page_url = f"{clean_base}/earnings/{quote(sym, safe='.-')}"

    if norm_sess == "BMO":
        start_et = datetime(earnings_date.year, earnings_date.month, earnings_date.day, 8, 0, tzinfo=_NY_TZ)
        end_et = start_et + timedelta(minutes=30)
        dtstart_line = f"DTSTART:{_format_utc(start_et)}"
        dtend_line = f"DTEND:{_format_utc(end_et)}"
        sess_desc = "Before Market Open (08:00 ET)"
    elif norm_sess == "AMC":
        start_et = datetime(earnings_date.year, earnings_date.month, earnings_date.day, 16, 5, tzinfo=_NY_TZ)
        end_et = start_et + timedelta(minutes=30)
        dtstart_line = f"DTSTART:{_format_utc(start_et)}"
        dtend_line = f"DTEND:{_format_utc(end_et)}"
        sess_desc = "After Market Close (16:05 ET)"
    else:
        next_day_compact = (earnings_date + timedelta(days=1)).strftime("%Y%m%d")
        dtstart_line = f"DTSTART;VALUE=DATE:{date_compact}"
        dtend_line = f"DTEND;VALUE=DATE:{next_day_compact}"
        sess_desc = "Release time TBD"

    if company_name and company_name.strip():
        summary = f"{sym} ({company_name.strip()}) Earnings Release ({norm_sess})"
    else:
        summary = f"{sym} Earnings Release ({norm_sess})"

    desc_parts = [f"Scheduled {sym} earnings release — {sess_desc}."]
    if implied_move_pct is not None:
        imp_note = f"Options Implied Move: ±{abs(implied_move_pct):.2f}%"
        if valuation_vs_history and valuation_vs_history != "N/A":
            imp_note += f" ({valuation_vs_history}"
            if avg_realized_move_pct is not None:
                imp_note += f" vs ±{abs(avg_realized_move_pct):.2f}% historical avg"
            imp_note += ")"
        desc_parts.append(imp_note)
    elif avg_realized_move_pct is not None:
        desc_parts.append(f"Historical Avg Realized Move: ±{abs(avg_realized_move_pct):.2f}%")

    if eps_estimate is not None:
        desc_parts.append(f"Consensus EPS Estimate: ${eps_estimate:.2f}")

    desc_parts.append(f"Full Earnings Memory & Options Greeks: {page_url}")
    description = "\n".join(desc_parts)

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Colure//Earnings & Macro Catalyst Calendar//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{escape_ics_text(f'Colure Earnings — {sym}')}",
        "BEGIN:VEVENT",
        f"UID:colure-earnings-{sym}-{date_compact}@colureterminal.com",
        f"DTSTAMP:{_format_utc(now_utc)}",
        dtstart_line,
        dtend_line,
        f"SUMMARY:{escape_ics_text(summary)}",
        f"DESCRIPTION:{escape_ics_text(description)}",
        f"URL:{page_url}",
        "CATEGORIES:EARNINGS,FINANCE,COLURE",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return "\r\n".join(fold_ics_line(line) for line in lines) + "\r\n"


def _parse_iso_date(raw: Any) -> date | None:
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()[:10]
    try:
        return date.fromisoformat(cleaned)
    except ValueError:
        return None


def _get_prefix_entries(cache: SQLiteCache, prefix: str) -> dict[str, Any]:
    """Batch-read cached entries for a prefix, falling back cleanly for minimal test fakes."""
    batch_reader = getattr(cache, "get_by_prefix", None)
    if callable(batch_reader):
        raw = batch_reader(prefix, allow_stale=True)
        return {
            key: value[0] if isinstance(value, tuple) and value else value
            for key, value in raw.items()
        }
    return {
        key: cache.get(key, allow_stale=True)
        for key in cache.list_keys_by_prefix(prefix)
    }


def _lookup_cached_schedule(cache: SQLiteCache, sym: str) -> dict[str, Any]:
    """Check cached upcoming/calendar/report entries for next earnings metadata without network I/O."""
    info: dict[str, Any] = {
        "earnings_date": None,
        "session": None,
        "company_name": None,
        "implied_move_pct": None,
        "valuation_vs_history": None,
        "avg_realized_move_pct": None,
        "eps_estimate": None,
    }
    today_et = us_market_today()

    # 1. Cached upcoming earnings lists (live + legacy prefixes; include BMO/AMC session + eps_estimate)
    for prefix in ("upcoming:", "earnings:upcoming:"):
        entries = _get_prefix_entries(cache, prefix)
        for key in sorted(entries):
            payload = entries[key]
            items = payload.get("items") if isinstance(payload, dict) else None
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                if str(item.get("ticker") or "").strip().upper() != sym:
                    continue
                dt = _parse_iso_date(item.get("earnings_date"))
                if dt is not None and dt >= today_et:
                    info["earnings_date"] = dt
                    sess = str(item.get("session") or "").strip().upper()
                    if sess in _VALID_SESSIONS:
                        info["session"] = sess
                    if item.get("eps_estimate") is not None:
                        info["eps_estimate"] = float(item["eps_estimate"])
                    break
            if info["earnings_date"] is not None:
                break
        if info["earnings_date"] is not None:
            break

    # 2. Cached Nasdaq daily calendar entries (live + legacy prefixes; if not yet found)
    if info["earnings_date"] is None:
        best_dt: date | None = None
        for prefix in ("cal_day:", "calendar:nasdaq:"):
            entries = _get_prefix_entries(cache, prefix)
            for key in sorted(entries):
                payload = entries[key]
                items = payload.get("items") if isinstance(payload, dict) else None
                if not isinstance(items, list):
                    continue
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    if str(item.get("ticker") or "").strip().upper() != sym:
                        continue
                    dt = _parse_iso_date(item.get("earnings_date"))
                    if dt is not None and dt >= today_et and (best_dt is None or dt < best_dt):
                        best_dt = dt
                        info["earnings_date"] = dt
                        sess = str(item.get("session") or "").strip().upper()
                        if sess in _VALID_SESSIONS:
                            info["session"] = sess
                        if item.get("company_name"):
                            info["company_name"] = str(item["company_name"])
                        if item.get("eps_estimate") is not None:
                            info["eps_estimate"] = float(item["eps_estimate"])

    # 3. Cached earnings report (enriches implied move, avg realized move, company name, or fallback date)
    for key in (f"earnings:{sym}:q12", *cache.list_keys_by_prefix(f"earnings:{sym}:q")):
        payload = cache.get(key, allow_stale=True)
        if not isinstance(payload, dict):
            continue
        if not info["company_name"] and payload.get("company_name"):
            info["company_name"] = str(payload["company_name"])
        summary = payload.get("summary")
        if isinstance(summary, dict) and summary.get("avg_realized_move_pct") is not None:
            info["avg_realized_move_pct"] = float(summary["avg_realized_move_pct"])
        opt = payload.get("options_implied")
        if isinstance(opt, dict):
            imp = opt.get("pure_earnings_implied_move_pct")
            if imp is None:
                imp = opt.get("total_expiry_implied_move_pct")
            if imp is not None:
                info["implied_move_pct"] = float(imp)
            if opt.get("valuation_vs_history"):
                info["valuation_vs_history"] = str(opt["valuation_vs_history"])
            if info["earnings_date"] is None:
                dt = _parse_iso_date(opt.get("next_earnings_date"))
                if dt is not None:
                    info["earnings_date"] = dt
        break

    return info


@router.get(
    "/{ticker}/calendar.ics",
    summary="Download RFC 5545 (.ics) calendar invite for a ticker's next scheduled earnings",
    responses={
        200: {"content": {"text/calendar": {}}},
        400: {"description": "Invalid ticker symbol"},
        404: {"description": "No upcoming earnings date known for ticker"},
    },
)
def download_earnings_calendar_ics(
    ticker: str,
    request: Request,
    session: str | None = Query(default=None, description="Optional session hint (BMO, AMC, TBD)"),
    service: EarningsService = Depends(get_earnings_service),
) -> Response:
    sym = ticker.strip().upper()
    if not TICKER_PATTERN.fullmatch(sym) or ".." in sym:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid ticker symbol '{ticker}'. Expected 1-10 alphanumeric characters (A-Z, 0-9, ., -).",
        )

    sess_override: str | None = None
    if session is not None and session.strip():
        cand = session.strip().upper()
        if cand not in _VALID_SESSIONS:
            raise HTTPException(status_code=400, detail="Invalid session. Expected BMO, AMC, or TBD.")
        sess_override = cand

    info = _lookup_cached_schedule(service.cache, sym)

    # If no date cached yet, attempt live/service lookup via EarningsService
    if info["earnings_date"] is None:
        try:
            report = service.get_earnings_report(raw_ticker=sym, quarters=12)
        except TickerNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ProviderError as exc:
            logger.warning("ICS calendar upstream error for %s: %s", sym, exc)
            raise HTTPException(
                status_code=503,
                detail="Upstream market data temporarily unavailable. Please try again shortly.",
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if report.company_name and not info["company_name"]:
            info["company_name"] = report.company_name
        if report.summary and report.summary.avg_realized_move_pct is not None:
            info["avg_realized_move_pct"] = report.summary.avg_realized_move_pct
        if report.options_implied:
            opt = report.options_implied
            info["earnings_date"] = _parse_iso_date(opt.next_earnings_date)
            imp = (
                opt.pure_earnings_implied_move_pct
                if opt.pure_earnings_implied_move_pct is not None
                else opt.total_expiry_implied_move_pct
            )
            if imp is not None:
                info["implied_move_pct"] = imp
            if opt.valuation_vs_history:
                info["valuation_vs_history"] = opt.valuation_vs_history

    earnings_dt: date | None = info["earnings_date"]
    if earnings_dt is None:
        raise HTTPException(
            status_code=404,
            detail=f"No upcoming scheduled earnings date found for '{sym}'.",
        )

    effective_session = sess_override or info["session"] or "TBD"
    ics_body = build_earnings_ics(
        ticker=sym,
        earnings_date=earnings_dt,
        session=effective_session,
        base_url=resolve_public_base_url(request),
        company_name=info["company_name"],
        implied_move_pct=info["implied_move_pct"],
        valuation_vs_history=info["valuation_vs_history"],
        avg_realized_move_pct=info["avg_realized_move_pct"],
        eps_estimate=info["eps_estimate"],
    )
    filename = f"{sym}_earnings_{earnings_dt.isoformat()}.ics"
    return Response(
        content=ics_body,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-cache",
        },
    )
