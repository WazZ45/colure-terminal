"""SEO metadata, clean SPA route rendering, dynamic XML sitemap, and robots.txt builders."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from datetime import date
import html
import json
import os
import re
import threading
from typing import Any
from urllib.parse import quote
from xml.sax.saxutils import escape as xml_escape

from fastapi import Request

from app.db.cache import SQLiteCache
from app.services.earnings_service import DEFAULT_WATCHLIST, TICKER_PATTERN, us_market_today
from app.services.macro_service import MACRO_ASSET_PATTERN, SUPPORTED_EVENT_TYPES

DEFAULT_TITLE = "Colure — Institutional Earnings & Macro Analytics"
DEFAULT_DESCRIPTION = (
    "Event-driven historical earnings memory, Black-Scholes options implied move "
    "decomposition, and macroeconomic catalyst backtests for US equities."
)

_TITLE_TAG_RE = re.compile(r"<title>.*?</title>", re.IGNORECASE | re.DOTALL)
_SITEMAP_MAX_URLS = 500
_SITEMAP_CACHE_MAX = 8
_SITEMAP_CACHE_LOCK = threading.Lock()
_SITEMAP_CACHE: OrderedDict[tuple[Any, ...], str] = OrderedDict()
_MACRO_EVENT_NAMES: dict[str, str] = {
    "FOMC": "Federal Reserve FOMC Rate Decision",
    "CPI": "US Consumer Price Index (CPI)",
    "NFP": "US Non-Farm Payrolls (NFP)",
    "PCE": "US Personal Consumption Expenditures (PCE)",
}


@dataclass(frozen=True)
class SeoPageMeta:
    """Validated, safe-to-render SEO and social preview metadata for an HTML page."""

    title: str
    description: str
    canonical_url: str
    og_title: str
    og_description: str
    og_image: str
    og_url: str
    json_ld: dict[str, Any]


def resolve_public_base_url(request: Request) -> str:
    """Resolve canonical public origin from PUBLIC_BASE_URL or request headers."""
    configured = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if configured.startswith(("http://", "https://")):
        return configured

    base_url = str(request.base_url).rstrip("/")
    fwd_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    if fwd_proto == "https" and base_url.startswith("http://"):
        base_url = "https://" + base_url[len("http://") :]
    return base_url


def parse_og_quarters(raw_quarters: str | None) -> int:
    if not raw_quarters:
        return 12
    cleaned = raw_quarters.strip()
    if not cleaned.isdigit():
        return 12
    val = int(cleaned)
    return val if 1 <= val <= 20 else 12


def _normalize_valid_ticker(raw: str | None) -> str | None:
    if not raw:
        return None
    norm = raw.strip().upper()
    if TICKER_PATTERN.fullmatch(norm) and ".." not in norm:
        return norm
    return None


def _normalize_valid_event(raw: str | None) -> str | None:
    if not raw:
        return None
    norm = raw.strip().upper()
    return norm if norm in SUPPORTED_EVENT_TYPES else None


def _normalize_valid_asset(raw: str | None) -> str | None:
    if not raw:
        return None
    norm = raw.strip().upper()
    if MACRO_ASSET_PATTERN.fullmatch(norm) and ".." not in norm:
        return norm
    return None


def _web_app_json_ld(base_url: str, *, page_url: str, name: str, description: str) -> dict[str, Any]:
    return {
        "@context": "https://schema.org",
        "@type": "WebApplication",
        "name": name,
        "url": page_url,
        "applicationCategory": "FinanceApplication",
        "operatingSystem": "Web",
        "description": description,
        "publisher": {
            "@type": "Organization",
            "name": "Colure",
            "url": f"{base_url}/",
        },
        "inLanguage": ["en", "tr"],
        "isAccessibleForFree": True,
    }


def _dataset_json_ld(
    base_url: str,
    *,
    page_url: str,
    name: str,
    description: str,
    keywords: list[str],
) -> dict[str, Any]:
    return {
        "@context": "https://schema.org",
        "@type": "Dataset",
        "name": name,
        "description": description,
        "url": page_url,
        "creator": {
            "@type": "Organization",
            "name": "Colure",
            "url": f"{base_url}/",
        },
        "keywords": keywords,
        "isAccessibleForFree": True,
        "inLanguage": ["en", "tr"],
    }


def build_seo_context(
    *,
    base_url: str,
    route_tab: str | None = None,
    ticker: str | None = None,
    tab: str | None = None,
    event: str | None = None,
    asset: str | None = None,
    quarters: str | None = None,
    lang: str | None = None,
) -> SeoPageMeta:
    """Build strictly validated SEO metadata, canonical URL, OG tags, and JSON-LD."""
    clean_base = base_url.rstrip("/")
    q = parse_og_quarters(quarters)
    is_tr_og = str(lang or "").strip().lower() == "tr"
    og_lang_q = "?lang=tr" if is_tr_og else ""
    og_lang_amp = "&lang=tr" if is_tr_og else ""
    default_img = f"{clean_base}/api/v1/radar/card.png{og_lang_q}"
    default_canonical = f"{clean_base}/"

    norm_tab = (route_tab or tab or "").strip().lower()

    if norm_tab == "radar":
        canonical = f"{clean_base}/radar"
        title = "Catalyst Radar — Implied vs. Historical Volatility & Earnings Scorecard — Colure"
        desc = (
            "Daily US equity catalyst radar comparing options-implied moves above and below "
            "historical averages, behavioral streaks, next macro VIX regime pulse, and recent expected-vs-actual scorecard."
        )
        return SeoPageMeta(
            title=title,
            description=desc,
            canonical_url=canonical,
            og_title=title,
            og_description=desc,
            og_image=f"{clean_base}/api/v1/radar/card.png{og_lang_q}",
            og_url=canonical,
            json_ld=_dataset_json_ld(
                clean_base,
                page_url=canonical,
                name="Colure Catalyst Radar & Earnings Scorecard",
                description=desc,
                keywords=["catalyst radar", "options implied move", "implied vs realized volatility", "earnings scorecard", "Colure"],
            ),
        )

    elif norm_tab == "macro":
        raw_ev = (event or "").strip()
        raw_asset = (asset or "").strip()
        ev = _normalize_valid_event(raw_ev) if raw_ev else "FOMC"
        ast = _normalize_valid_asset(raw_asset) if raw_asset else "SPY"
        if ev is not None and ast is not None:
            canonical = (
                f"{clean_base}/macro/{ev}"
                if ast == "SPY"
                else f"{clean_base}/macro/{ev}?asset={quote(ast, safe='')}"
            )
            ev_full = _MACRO_EVENT_NAMES.get(ev, ev)
            title = f"{ev} × {ast} Macro Study — Colure"
            desc = (
                f"Historical {ev} macro catalyst reactions, Day-1 moves, 5D drift, "
                f"and prior-close VIX regime breakdown for {ast}."
            )
            og_image = f"{clean_base}/api/v1/macro/{ev}/card.png?asset={quote(ast, safe='')}{og_lang_amp}"
            json_ld = _dataset_json_ld(
                clean_base,
                page_url=canonical,
                name=f"{ev_full} × {ast} Historical Reaction Dataset",
                description=desc,
                keywords=[ev, ast, "macro catalyst", "event study", "VIX regime", "Colure"],
            )
            return SeoPageMeta(
                title=title,
                description=desc,
                canonical_url=canonical,
                og_title=title,
                og_description=desc,
                og_image=og_image,
                og_url=canonical,
                json_ld=json_ld,
            )

    elif norm_tab == "screener":
        canonical = f"{clean_base}/screener"
        title = "US Equities & Earnings Catalyst Screener — Colure"
        desc = (
            "Screen 5,000+ US stocks by upcoming earnings dates, options implied vs realized moves, "
            "valuation ratios, revenue growth, profitability margins, and post-earnings drift."
        )
        return SeoPageMeta(
            title=title,
            description=desc,
            canonical_url=canonical,
            og_title=title,
            og_description=desc,
            og_image=default_img,
            og_url=canonical,
            json_ld=_dataset_json_ld(
                clean_base,
                page_url=canonical,
                name="Colure US Equities & Earnings Catalyst Screener",
                description=desc,
                keywords=["US stock screener", "earnings implied move", "options valuation", "Colure"],
            ),
        )

    elif norm_tab == "calendar":
        canonical = f"{clean_base}/calendar"
        title = "Earnings & Macro Catalyst Calendar — Colure"
        desc = (
            "Interactive weekly and monthly US corporate earnings calendar (Pre-Market & After-Market) "
            "and FOMC, CPI, NFP, and PCE macroeconomic release schedules."
        )
        return SeoPageMeta(
            title=title,
            description=desc,
            canonical_url=canonical,
            og_title=title,
            og_description=desc,
            og_image=default_img,
            og_url=canonical,
            json_ld=_dataset_json_ld(
                clean_base,
                page_url=canonical,
                name="Colure US Earnings & Macro Catalyst Calendar",
                description=desc,
                keywords=["earnings calendar", "FOMC calendar", "CPI dates", "NFP schedule", "Colure"],
            ),
        )

    elif norm_tab == "watchlist":
        canonical = f"{clean_base}/watchlist"
        title = "Earnings & Options Watchlist Workspace — Colure"
        desc = (
            "Monitor your US equity watchlist with earnings countdowns, options implied vs "
            "realized volatility, EPS beat rates, and 5D post-earnings drift."
        )
        return SeoPageMeta(
            title=title,
            description=desc,
            canonical_url=canonical,
            og_title=title,
            og_description=desc,
            og_image=default_img,
            og_url=canonical,
            json_ld=_web_app_json_ld(
                clean_base,
                page_url=canonical,
                name="Colure Watchlist Workspace",
                description=desc,
            ),
        )

    elif ticker is not None and ticker.strip():
        norm_ticker = _normalize_valid_ticker(ticker)
        if norm_ticker is not None:
            canonical = f"{clean_base}/earnings/{quote(norm_ticker, safe='.-')}"
            og_title = f"{norm_ticker} Earnings Memory — Colure"
            title = f"{norm_ticker} Earnings Memory & Options Implied Move — Colure"
            desc = (
                f"Historical {norm_ticker} earnings reactions, options implied move vs realized "
                f"volatility, gap-and-fade rates, and ATM Greeks over {q} quarters."
            )
            og_image = f"{clean_base}/api/v1/earnings/{quote(norm_ticker, safe='.-')}/card.png?quarters={q}{og_lang_amp}"
            json_ld = _dataset_json_ld(
                clean_base,
                page_url=canonical,
                name=f"{norm_ticker} Historical Earnings & Options Implied Move Dataset",
                description=desc,
                keywords=[norm_ticker, f"{norm_ticker} earnings", "implied move", "ATM Greeks", "Colure"],
            )
            return SeoPageMeta(
                title=title,
                description=desc,
                canonical_url=canonical,
                og_title=og_title,
                og_description=desc,
                og_image=og_image,
                og_url=canonical,
                json_ld=json_ld,
            )

    return SeoPageMeta(
        title=DEFAULT_TITLE,
        description=DEFAULT_DESCRIPTION,
        canonical_url=default_canonical,
        og_title=DEFAULT_TITLE,
        og_description=DEFAULT_DESCRIPTION,
        og_image=default_img,
        og_url=default_canonical,
        json_ld=_web_app_json_ld(
            clean_base,
            page_url=default_canonical,
            name="Colure",
            description=DEFAULT_DESCRIPTION,
        ),
    )


def build_seo_head_tags(meta: SeoPageMeta) -> str:
    """Serialize strictly escaped meta, canonical, OG, Twitter Card, and JSON-LD tags."""
    esc_desc = html.escape(meta.description, quote=True)
    esc_canonical = html.escape(meta.canonical_url, quote=True)
    esc_og_type = html.escape("website", quote=True)
    esc_og_site = html.escape("Colure", quote=True)
    esc_og_url = html.escape(meta.og_url, quote=True)
    esc_og_title = html.escape(meta.og_title, quote=True)
    esc_og_desc = html.escape(meta.og_description, quote=True)
    esc_og_image = html.escape(meta.og_image, quote=True)
    esc_tw_card = html.escape("summary_large_image", quote=True)

    # Escape "</" so JSON-LD can never break out of its script block.
    safe_json_ld = json.dumps(meta.json_ld, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

    return "\n".join(
        [
            f'  <meta name="description" content="{esc_desc}" />',
            f'  <link rel="canonical" href="{esc_canonical}" />',
            f'  <meta property="og:site_name" content="{esc_og_site}" />',
            f'  <meta property="og:type" content="{esc_og_type}" />',
            f'  <meta property="og:url" content="{esc_og_url}" />',
            f'  <meta property="og:title" content="{esc_og_title}" />',
            f'  <meta property="og:description" content="{esc_og_desc}" />',
            f'  <meta property="og:image" content="{esc_og_image}" />',
            f'  <meta name="twitter:card" content="{esc_tw_card}" />',
            f'  <meta name="twitter:title" content="{esc_og_title}" />',
            f'  <meta name="twitter:description" content="{esc_og_desc}" />',
            f'  <meta name="twitter:image" content="{esc_og_image}" />',
            f'  <script type="application/ld+json">{safe_json_ld}</script>',
        ]
    )


def render_dashboard_html(index_html: str, meta: SeoPageMeta) -> str:
    """Inject page-specific <title> and SEO head tags into the SPA HTML shell."""
    esc_title = html.escape(meta.title, quote=False)
    head_tags = build_seo_head_tags(meta)

    rendered = _TITLE_TAG_RE.sub(f"<title>{esc_title}</title>", index_html, count=1)
    if "</head>" in rendered:
        return rendered.replace("</head>", f"{head_tags}\n</head>", 1)
    return f"{head_tags}\n{rendered}"


def collect_sitemap_tickers(cache: SQLiteCache | None, *, max_tickers: int = 480) -> list[str]:
    """Collect deduplicated valid US equity tickers from DEFAULT_WATCHLIST and local cache."""
    seen: set[str] = set()
    ordered: list[str] = []

    def _add(raw_sym: Any) -> None:
        if len(ordered) >= max_tickers:
            return
        if not isinstance(raw_sym, str):
            return
        sym = _normalize_valid_ticker(raw_sym)
        if sym and sym not in seen:
            seen.add(sym)
            ordered.append(sym)

    for sym in DEFAULT_WATCHLIST:
        _add(sym)

    if cache is None or len(ordered) >= max_tickers:
        return ordered

    extras: set[str] = set()
    try:
        # 1. Tickers from cached upcoming earnings payloads (live + legacy prefixes)
        for prefix in ("upcoming:", "earnings:upcoming:"):
            for key in cache.list_keys_by_prefix(prefix):
                payload = cache.get(key, allow_stale=True)
                if isinstance(payload, dict) and isinstance(payload.get("items"), list):
                    for item in payload["items"]:
                        if isinstance(item, dict):
                            sym = _normalize_valid_ticker(item.get("ticker"))
                            if sym and sym not in seen:
                                extras.add(sym)

        # 2. Tickers from cached per-ticker earnings reports (key format: earnings:{TICKER}:q{N})
        for key in cache.list_keys_by_prefix("earnings:"):
            parts = key.split(":")
            if len(parts) == 3 and parts[0] == "earnings" and parts[2].startswith("q"):
                sym = _normalize_valid_ticker(parts[1])
                if sym and sym not in seen:
                    extras.add(sym)

        # 3. Tickers from cached Nasdaq daily calendar days (bounded scan, live + legacy prefixes)
        for prefix in ("cal_day:", "calendar:nasdaq:"):
            for key in cache.list_keys_by_prefix(prefix)[:30]:
                payload = cache.get(key, allow_stale=True)
                items = payload.get("items") if isinstance(payload, dict) else None
                if isinstance(items, list):
                    for item in items:
                        if isinstance(item, dict):
                            sym = _normalize_valid_ticker(item.get("ticker"))
                            if sym and sym not in seen:
                                extras.add(sym)
    except Exception:
        # Never break sitemap generation on cache read hiccups
        pass

    for sym in sorted(extras):
        if len(ordered) >= max_tickers:
            break
        _add(sym)

    return ordered


def build_sitemap_xml(
    base_url: str,
    *,
    cache: SQLiteCache | None = None,
    max_urls: int = _SITEMAP_MAX_URLS,
    lastmod_date: date | None = None,
) -> str:
    """Generate a standards-compliant XML sitemap capped cleanly at `max_urls`."""
    clean_base = base_url.rstrip("/")
    lastmod = (lastmod_date or us_market_today()).isoformat()
    cache_key: tuple[Any, ...] = (
        clean_base,
        max_urls,
        lastmod,
        id(cache) if cache is not None else 0,
        getattr(cache, "mutation_version", -1) if cache is not None else -1,
    )
    with _SITEMAP_CACHE_LOCK:
        cached_xml = _SITEMAP_CACHE.get(cache_key)
        if cached_xml is not None:
            _SITEMAP_CACHE.move_to_end(cache_key)
            return cached_xml

    entries: list[tuple[str, str, str]] = [
        (f"{clean_base}/", "daily", "1.0"),
        (f"{clean_base}/radar", "daily", "0.95"),
        (f"{clean_base}/screener", "daily", "0.9"),
        (f"{clean_base}/calendar", "daily", "0.9"),
        (f"{clean_base}/watchlist", "weekly", "0.8"),
        (f"{clean_base}/privacy", "monthly", "0.3"),
        (f"{clean_base}/terms", "monthly", "0.3"),
        (f"{clean_base}/cookies", "monthly", "0.3"),
    ]

    for ev in SUPPORTED_EVENT_TYPES:
        entries.append((f"{clean_base}/macro/{ev}", "weekly", "0.85"))

    remaining = max(0, max_urls - len(entries))
    for sym in collect_sitemap_tickers(cache, max_tickers=remaining):
        entries.append((f"{clean_base}/earnings/{quote(sym, safe='.-')}", "daily", "0.8"))

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for loc, changefreq, priority in entries[:max_urls]:
        lines.append("  <url>")
        lines.append(f"    <loc>{xml_escape(loc)}</loc>")
        lines.append(f"    <lastmod>{lastmod}</lastmod>")
        lines.append(f"    <changefreq>{changefreq}</changefreq>")
        lines.append(f"    <priority>{priority}</priority>")
        lines.append("  </url>")
    lines.append("</urlset>")
    xml_out = "\n".join(lines) + "\n"
    with _SITEMAP_CACHE_LOCK:
        _SITEMAP_CACHE[cache_key] = xml_out
        _SITEMAP_CACHE.move_to_end(cache_key)
        while len(_SITEMAP_CACHE) > _SITEMAP_CACHE_MAX:
            _SITEMAP_CACHE.popitem(last=False)
    return xml_out


def build_robots_txt(base_url: str) -> str:
    """Build robots.txt with crawl rules and dynamic Sitemap directive."""
    clean_base = base_url.rstrip("/")
    return (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /api/\n"
        "Disallow: /docs\n"
        "Disallow: /redoc\n"
        "Disallow: /openapi.json\n"
        f"Sitemap: {clean_base}/sitemap.xml\n"
    )
