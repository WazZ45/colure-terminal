# Architecture & API Contract (v1)

Complete reference for the shipped **Colure** HTTP API, SPA/PWA/SEO routes, repository layout, and cross-cutting runtime contracts.

---

## 1. Repository Layout

```text
.
├── backend/
│   ├── app/
│   │   ├── main.py                # FastAPI app factory, middleware stack, SPA/SEO/PWA routes, /health
│   │   ├── config.py              # Environment-driven frozen Settings dataclass
│   │   ├── api/v1/                # Versioned REST routers (auth, earnings, cards, calendar_export,
│   │   │                          # fundamentals, logos, macro, macro_cards, radar, watchlists, legal_pages)
│   │   ├── data/
│   │   │   └── macro_calendar.json  # Curated official FOMC / CPI / NFP / PCE release dates (2022–2027)
│   │   ├── db/
│   │   │   ├── cache.py           # Hybrid L1 SQLite WAL + L2 Neon PostgreSQL market/analytics cache
│   │   │   └── user_store.py      # Dual-backend Neon PostgreSQL / SQLite WAL user & watchlist store
│   │   ├── middleware/
│   │   │   └── security.py        # Reverse-proxy IP extraction, rate limiting, security headers
│   │   ├── models/                # Pydantic v2 schemas (auth, earnings, fundamentals, macro, radar, watchlists)
│   │   ├── services/              # Domain logic, providers, rust_bridge, warmup, mailer, google_oauth,
│   │   │                          # sec_edgar, sec_bulk_frames, screener_engine, seo, card renderers
│   │   └── static/                # Zero-build frontend (index.html, app.js, styles.css, js/, css/, PWA assets)
│   └── tests/                     # Pytest suite (unit, API, security, i18n, static & deployment checks)
├── engine/                        # Zero-dependency Rust cdylib + rlib quantitative engine
│   ├── Cargo.toml
│   └── src/                       # lib.rs, black_scholes.rs, event_study.rs, ffi.rs
├── scripts/                       # batch_etl.py, benchmark_rust.py, generate_card.py, phase0_verify.py, verify_neon.py
├── .github/workflows/             # ci.yml & daily_etl.yml
├── docs/                          # API_CONTRACT.md, RUST_ENGINE_GUIDE.md
├── Dockerfile                     # Multi-stage rust-builder + python:3.12-slim-bookworm non-root runtime
├── render.yaml                    # Render Blueprint deployment config
└── requirements.txt
```

---

## 2. System, PWA, SEO & Legal Routes

| Method & Path | Query Params / Notes | Response / Cache Policy |
|---|---|---|
| `GET /health` | — | JSON health payload (`status`, `version`, `rust_engine`, cache/DB & warmup readiness details) |
| `GET /sitemap.xml` | — | Dynamic XML sitemap (`application/xml`, `public, max-age=900`) |
| `GET /robots.txt` | — | Crawler directives pointing to canonical `sitemap.xml` (`text/plain`) |
| `GET /manifest.webmanifest` | — | PWA web app manifest (`application/manifest+json`) |
| `GET /sw.js` | — | PWA Service Worker script |
| `GET /static/bundle.css` | `v=<hash>` | Concatenated CSS bundle served with immutable cache headers when versioned |
| `GET /privacy` | `lang=en\|tr` | Standalone crawlable bilingual KVKK/GDPR privacy policy (`no-cache`) |
| `GET /terms` | `lang=en\|tr` | Standalone crawlable bilingual SPK/SEC terms of service (`no-cache`) |
| `GET /cookies` | `lang=en\|tr` | Standalone crawlable bilingual cookie disclosure (`no-cache`) |
| `GET /` | `ticker`, `tab`, `event`, `asset`, `quarters` | SPA shell with dynamic Open Graph, Twitter Card, canonical & JSON-LD metadata |
| `GET /radar` | — | Clean SPA route for **Catalyst Radar** |
| `GET /earnings/{ticker}` | `quarters` | Clean SPA route for **Earnings Memory** |
| `GET /macro/{event_type}` | `asset` | Clean SPA route for **Macro Catalysts** (`FOMC`, `CPI`, `NFP`, `PCE`) |
| `GET /screener` | — | Clean SPA route for **Screener** |
| `GET /calendar` | — | Clean SPA route for **Calendar** |
| `GET /watchlist` | — | Clean SPA route for **Watchlist** |

---

## 3. Catalyst Radar (`/api/v1/radar`)

| Method & Path | Query Params | Description |
|---|---|---|
| `GET /api/v1/radar` | `window_days` (`0–90`, default `14`), `quarters` (`1–20`, default `12`), `scorecard_days` (`7–180`, default `45`) | Zero-latency Catalyst Radar snapshot: *Rich / Cheap* options anomalies, behavioral streaks, next macro event VIX regime pulse, and recent expected-vs-actual scorecard. Uses `no-store` while warmup is running, Cloudflare-safe public cache headers once ready. |
| `GET /api/v1/radar/card.png` | `window_days`, `quarters`, `scorecard_days`, `theme` (`light\|dark`, default `light`), `download` (`bool`) | 2400×1350 retina PNG Catalyst Radar Snapshot Card (`image/png`). |

---

## 4. Earnings, Screener, Fundamentals & Logos (`/api/v1`)

| Method & Path | Query Params | Description |
|---|---|---|
| `GET /api/v1/earnings/{ticker}` | `quarters` (`1–20`, default `12`), `refresh` (`bool`) | Historical earnings reaction report (BMO/AMC aligned), summary stats, Gap & Go / Fade rates, post-earnings drift, and Black-Scholes options implied move + Greeks. |
| `GET /api/v1/earnings/{ticker}/card.png` | `quarters` (`1–20`), `theme` (`light\|dark`), `refresh` (`bool`), `download` (`bool`) | 2400×1350 retina PNG Earnings Memory Card (`image/png`). |
| `GET /api/v1/earnings/{ticker}/calendar.ics` | `session` (`BMO\|AMC\|TBD`, optional) | RFC 5545 `.ics` calendar invite for the ticker's next scheduled earnings date. |
| `GET /api/v1/earnings/upcoming` | `days` (`1–120`, default `60`), `refresh` (`bool`) | Upcoming earnings list for tracked liquid US equities (warmup-gated cache headers). |
| `GET /api/v1/earnings/calendar` | `start` (`YYYY-MM-DD`), `end` (`YYYY-MM-DD`), `refresh` (`bool`) | Market-wide US earnings calendar across up to 45 days (defaults to current calendar month in ET). |
| `GET /api/v1/earnings/screener` | `quarters` (`1–20`), `universe` (`catalyst\|all`), `page`, `page_size` (`1–250`), `search`, `tickers`, `preset`, `sector`, `country`, `mcap`, `price`, `chg`, `vol`, `pe`, `ps`, `yoy`, `nm`, `gm`, `om`, `trend`, `window`, `min_implied`, `iv`, `min_beat`, `drift`, `sort`, `dir` | Multi-filter cross-sectional equity & earnings catalyst screener across 5,700+ US equities (`universe=all`) or deep cached catalyst studies (`universe=catalyst`). |
| `GET /api/v1/earnings/search` | `q`, `limit` (`1–20`, default `8`) | Zero-network ticker & company name autocomplete against the cached US equity directory. |
| `GET /api/v1/fundamentals/{ticker}` | `quarters` (`4–16`, default `8`), `refresh` (`bool`) | Quarterly US-GAAP XBRL fundamentals from SEC EDGAR (`10-Q` + derived Q4 `10-K`): revenue, YoY growth, Gross/Operating/Net margins. |
| `GET /api/v1/logo/{ticker}` | — | Cached official company logo PNG with SVG monogram fallback (`public, max-age=604800`). |

### Example Response: `GET /api/v1/earnings/NVDA?quarters=12` (abbreviated)

```json
{
  "ticker": "NVDA",
  "as_of": "2026-12-07",
  "spot_price": 130.87,
  "quarters_analyzed": 12,
  "summary": {
    "avg_realized_move_pct": 5.6,
    "median_realized_move_pct": 4.36,
    "eps_beat_rate_pct": 100.0,
    "gap_up_count": 8,
    "gap_up_fade_rate_pct": 62.5,
    "gap_down_count": 3,
    "gap_down_bounce_rate_pct": 0.0,
    "avg_drift_5d_pct": -2.85,
    "avg_drift_20d_pct": 1.56
  },
  "options_implied": {
    "next_earnings_date": "2027-02-24",
    "selected_expiry": "2027-03-19",
    "dte_days": 101,
    "is_earnings_expiry": true,
    "atm_strike": 130.0,
    "total_expiry_implied_move_pct": 21.17,
    "pure_earnings_implied_move_pct": null
  },
  "events": [
    {
      "earnings_date": "2026-11-17",
      "session": "AMC",
      "reaction_date": "2026-11-18",
      "eps_estimate": 0.74,
      "eps_actual": 0.80,
      "eps_surprise_pct": 8.3,
      "gap_pct": 2.4,
      "intraday_pct": -5.2,
      "day1_move_pct": -2.9,
      "abs_move_pct": 2.9,
      "gap_behavior": "Gap-Up & Fade",
      "drift_5d_pct": -1.1,
      "drift_20d_pct": null
    }
  ]
}
```

---

## 5. Macro Catalysts (`/api/v1/macro`)

Supported `event_type` values: `FOMC`, `CPI`, `NFP`, `PCE`.

| Method & Path | Query Params | Description |
|---|---|---|
| `GET /api/v1/macro/upcoming` | `days`, `refresh` (`bool`) | Upcoming scheduled US macroeconomic catalyst releases. |
| `GET /api/v1/macro/{event_type}` | `asset` (default `SPY`; presets `SPY`, `QQQ`, `DIA`, `TLT`, `GLD`, `IWM`, `US10Y` or US equity/ETF ticker), `vix_min` (`0–150`), `vix_max` (`0–150`), `refresh` (`bool`) | Historical macro reaction backtest with look-ahead-free prior-close (`T-1`) `^VIX` regime filtering. |
| `GET /api/v1/macro/{event_type}/card.png` | `asset`, `vix_min`, `vix_max`, `theme` (`light\|dark`), `refresh` (`bool`), `download` (`bool`) | 2400×1350 retina PNG Macro Catalyst Backtest Card (`image/png`). |

---

## 6. Authentication & Account Lifecycle (`/api/v1/auth`)

When `ENABLE_ACCOUNTS=0` (privacy-by-default guest-only mode, used in `render.yaml`):
- `GET /api/v1/auth/me` returns `200` with `authenticated: false`, `accounts_enabled: false`, `google_oauth_enabled: false`, `Cache-Control: no-store`, and **zero** `Set-Cookie` headers without touching `UserStore`.
- All other `/api/v1/auth/*` routes and authenticated `/api/v1/watchlists/*` routes return `403 Forbidden` with `Cache-Control: no-store` and **zero** `Set-Cookie` headers.
- `GET /api/v1/watchlists/guest/summary` stays active using a store-free dependency.

All auth responses set `Cache-Control: no-store`. State-changing endpoints enforce same-origin checks against CSRF. Sessions use `HttpOnly`, `SameSite=Lax` cookies (`catalyst_session`, `SESSION_TTL_DAYS`, default `30`).

| Method & Path | Auth | Description |
|---|---|---|
| `POST /api/v1/auth/register` | Public | Create account with email/password (`scrypt`), issue session cookie, and send non-blocking verification email when mail is configured. |
| `POST /api/v1/auth/login` | Public | Authenticate with email/password (account lockout protection) and issue session cookie. |
| `POST /api/v1/auth/logout` | Cookie | Revoke current session and clear session cookie. |
| `POST /api/v1/auth/logout-all` | Cookie | Revoke all active sessions for the signed-in user. |
| `POST /api/v1/auth/change-password` | Cookie | Update password (also supports first-time password setting for passwordless Google OAuth accounts). |
| `POST /api/v1/auth/forgot-password` | Public | Issue password-reset token and send email via Resend or SMTP. |
| `POST /api/v1/auth/reset-password` | Public | Consume valid reset token and set new password. |
| `POST /api/v1/auth/verify-email` | Public | Verify account email address using single-use verification token. |
| `POST /api/v1/auth/resend-verification` | Cookie | Re-send verification email for an unverified signed-in account. |
| `POST /api/v1/auth/delete-account` | Cookie | Permanently delete account and sessions (passwordless confirmation supported for Google OAuth-only accounts). |
| `GET /api/v1/auth/me` | Optional | Current session status, user profile, preferences, pinned tickers, and `google_oauth_enabled` flag. |
| `GET /api/v1/auth/export` | Cookie | Download GDPR/KVKK account data export as `colure-account-data.json`. |
| `GET /api/v1/auth/google/start` | Public | Initiate Google OAuth 2.0 flow with **PKCE** (`code_challenge`) and **HMAC-SHA256 signed state** cookie. |
| `GET /api/v1/auth/google/callback` | Public | Validate signed state & PKCE verifier, exchange code, link/create account, set session cookie, redirect safely. |
| `PUT /api/v1/auth/preferences` | Cookie | Persist user UI preferences (language, theme, defaults). |
| `PUT /api/v1/auth/watchlist` | Cookie | Sync legacy pinned Quick Watch ticker list. |

---

## 7. Watchlists (`/api/v1/watchlists`)

Authenticated endpoints require a valid session cookie and return `Cache-Control: no-store`. Mutations enforce same-origin checks.

| Method & Path | Query Params / Body | Description |
|---|---|---|
| `GET /api/v1/watchlists` | — | List all watchlists owned by the authenticated user. |
| `POST /api/v1/watchlists` | `{ name }` | Create a new watchlist (`201 Created`). |
| `GET /api/v1/watchlists/guest/summary` | `tickers` (comma-separated, max 50), `quarters` (`1–20`) | Enriched earnings summary for unauthenticated browser Quick Watch lists. |
| `GET /api/v1/watchlists/{watchlist_id}/summary` | `quarters` (`1–20`) | Enriched earnings summary for a saved user watchlist. |
| `PATCH /api/v1/watchlists/{watchlist_id}` | `{ name }` | Rename a watchlist. |
| `DELETE /api/v1/watchlists/{watchlist_id}` | — | Delete a watchlist. |
| `POST /api/v1/watchlists/{watchlist_id}/items` | `{ ticker, note? }` | Add a ticker (with optional note) to a watchlist (`201 Created`). |
| `PATCH /api/v1/watchlists/{watchlist_id}/items/{ticker}` | `{ note }` | Update item note within a watchlist. |
| `DELETE /api/v1/watchlists/{watchlist_id}/items/{ticker}` | — | Remove a ticker from a watchlist. |
| `PUT /api/v1/watchlists/{watchlist_id}/reorder` | `{ tickers: [...] }` | Persist custom ticker ordering. |

> **Calendar (`.ics`) Export Note:** Single-ticker server-side `.ics` invites are served at `GET /api/v1/earnings/{ticker}/calendar.ics`. Bulk multi-ticker Watchlist `.ics` exports are generated client-side in RFC 5545 format via `backend/app/static/js/ics.js`.

---

## 8. Cross-Cutting HTTP Contracts

- **Request Correlation:** Every response includes `X-Request-ID` for structured log correlation (`LOG_FORMAT=json`).
- **Compression:** **Selective GZip** compresses compressible text/JSON/HTML/SVG/JS/CSS payloads while skipping already-compressed binary responses (such as PNG cards).
- **Security Headers & Rate Limiting:** CSP, `X-Content-Type-Options`, `Referrer-Policy`, `X-Frame-Options`, HSTS (under TLS), and sliding-window per-client-IP rate limiting powered by spoof-resistant reverse-proxy hop / Cloudflare header handling (`TRUSTED_PROXY_HOPS`, `TRUST_CLOUDFLARE_HEADER`).
- **OpenAPI Docs:** Swagger (`/docs`), ReDoc (`/redoc`), and `/openapi.json` are enabled in development and automatically disabled when `DISABLE_DOCS=1`.
