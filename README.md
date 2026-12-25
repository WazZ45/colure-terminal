# Colure

[![CI](https://github.com/WazZ45/colure-terminal/actions/workflows/ci.yml/badge.svg)](https://github.com/WazZ45/colure-terminal/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)](requirements.txt)
[![Rust 1.84+](https://img.shields.io/badge/rust-1.84%2B-000000?logo=rust&logoColor=white)](engine/)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPLv3-blue.svg)](LICENSE)

Open-source, institutional-grade US equities earnings & macroeconomic catalyst event-study platform powered by a **Rust + Python** quantitative options pricing engine, bilingual **EN / TR** web workspaces, clean SEO routes, and shareable editorial 2400×1350 retina PNG data cards.

## Visual Highlights

Generated in-process in ~80 ms with pure-Python Pillow (`<12 MB` RAM, zero headless browser required) in both **Daylight Light** and **Obsidian Dark** themes:

![Catalyst Radar Snapshot Card](docs/assets/radar_card.png)

| Earnings Memory (Light) | Macro Catalysts (Dark) |
| --- | --- |
| ![NVDA Earnings Memory Card](docs/assets/nvda_earnings_card.png) | ![FOMC SPY Macro Card](docs/assets/fomc_macro_card.png) |

## Six Integrated Workspaces
1. **Catalyst Radar** (`/radar`) — Zero-latency daily overview highlighting overpriced (*Rich*) vs. underpriced (*Cheap*) earnings options, behavioral streaks, next macro event VIX regime pulse, recent expected-vs-actual scorecard, and shareable 2400×1350 Radar snapshot PNG cards.
2. **Earnings Memory** (`/earnings/{ticker}`) — Multi-quarter historical earnings reactions (BMO/AMC aligned), Black-Scholes options implied move vs. realized volatility (*Rich / Fair / Cheap*), Gap & Go / Fade rates, ATM Greeks, SEC EDGAR XBRL fundamentals, and one-click `.ics` + retina PNG card sharing.
3. **Macro Catalysts** (`/macro/{event_type}`) — Historical **FOMC, CPI, NFP, and PCE** event studies across major ETFs/indices (`SPY`, `QQQ`, `TLT`, `GLD`, `IWM`, etc.) with look-ahead-free `T-1` VIX regime filters, Day-1 / 5D / 20D drift, and macro data cards.
4. **Screener** (`/screener`) — Cross-sectional 5,700+ US equity & earnings catalyst screener with sector/valuation/margin/implied-move filters and instant ticker drill-down.
5. **Calendar** (`/calendar`) — Unified upcoming earnings & macro release calendar with day inspector and `.ics` calendar export.
6. **Watchlist** (`/watchlist`) — Persistent cloud-synced watchlists (via Neon PostgreSQL accounts, email/password or Google OAuth) or local browser Quick Watch with upcoming 30D/90D earnings tracking and bulk `.ics` export.

## Architecture Overview
- `engine/` — **Rust (`cdylib` + `rlib`, zero external crates)** Black-Scholes pricer, Greeks, safeguarded Newton-Raphson + Bisection IV solver, term-structure variance decomposition, and event-study summaries exposed via C-ABI (`ffi.rs`).
- `backend/app/services/rust_bridge.py` — Zero-dependency Python `ctypes` bridge loading `catalyst_engine.{dll,so,dylib}` automatically with transparent pure-Python fallback.
- `backend/app/services/analytics.py` & `macro_analytics.py` — Pure I/O-free earnings & macro event-study engines.
- `backend/app/services/sec_edgar.py` & `backend/app/api/v1/fundamentals.py` — Keyless official **SEC EDGAR US-GAAP XBRL** quarterly fundamentals (`10-Q` + derived `10-K` Q4, YoY growth, Gross/Net/Operating margins) with 24h SQLite SWR caching and configurable `SEC_USER_AGENT`.
- `backend/app/db/cache.py` & `backend/app/db/user_store.py` — Hybrid **L1 local SQLite WAL + L2 Neon PostgreSQL** cache (boot hydration + coalescing async write-through for zero-latency `<5ms` reads and cold-start resilience) + dual-backend user/session/watchlist store (**Neon PostgreSQL** in production, SQLite WAL locally).
- `backend/app/services/google_oauth.py` & `backend/app/services/warmup.py` — Optional zero-dependency Google OAuth 2.0 Sign-In with PKCE & HMAC-SHA256 signed state (auto-enabled when `GOOGLE_CLIENT_ID` & `GOOGLE_CLIENT_SECRET` are set), passwordless OAuth account management, non-blocking email verification, and Radar-first startup warmup tracking powering Cloudflare-safe `Cache-Control` headers.
- `backend/app/middleware/security.py` & `backend/app/services/auth_service.py` — Reverse-proxy-aware client IP extraction (`TRUSTED_PROXY_HOPS`, `TRUST_CLOUDFLARE_HEADER`), endpoint rate limiting, Selective GZip compression, `X-Request-ID` correlation, structured JSON logging (`LOG_FORMAT=json`), scrypt password hashing, account lockout, password reset & email verification tokens (`Resend` / `SMTP`), and strict security headers.
- `backend/app/static/`, `card_renderer.py` & `macro_card_renderer.py` — Bilingual EN/TR zero-build editorial light & Obsidian dark terminal UI with bundled immutable CSS (`/static/bundle.css?v=...`), PWA support (`manifest.webmanifest`, `/sw.js`, icons), 2400×1350 Pillow retina PNG cards, crawlable `/privacy`, `/terms`, `/cookies`, `/sitemap.xml`, and clean SPA routes.
- `scripts/batch_etl.py` & `.github/workflows/` — Polite rate-limited daily cache pre-warmer plus CI checks (`cargo test`, `cargo clippy`, `ruff`, `pytest`, `node --check`, and config/secret hygiene).

## Benchmark: Pure Python vs Compiled Rust (`50,000` Option Contracts, Newton-Raphson IV)

| Engine | Time | Throughput | Speedup | Max \|Py - Rust\| |
|---|---:|---:|---:|---:|
| Pure Python | `275.32 ms` | `181,605 solves/sec` | `1.0x` | — |
| **Rust (`catalyst_engine.dll`)** | **`12.88 ms`** | **`3,880,692 solves/sec`** | **`21.4x`** | **`0.00e+00`** |

## Quick Start (Local)

```powershell
# 1. Python virtual environment
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt

# 2. Configure local environment (optional — works keyless out of the box)
Copy-Item .env.example .env

# 3. (Optional) Build native Rust engine for 21x faster IV solving
cd engine
cargo test
cargo build --release
cd ..

# 4. Run the FastAPI server (App: http://127.0.0.1:8000 | Swagger: /docs when DISABLE_DOCS=0)
$env:PYTHONPATH = "backend"
uvicorn app.main:app --reload --port 8000

# 5. Run automated tests (268 Python + 7 Rust = 275 tests)
$env:PYTHONPATH = "backend"
$env:CATALYST_DISABLE_WARMUP = "1"
pytest -q
```

## Key Routes & API Endpoints
- `GET /`, `/radar`, `/earnings/{ticker}`, `/macro/{event_type}`, `/screener`, `/calendar`, `/watchlist` — Clean SEO-ready SPA workspaces with dynamic Open Graph, Twitter Cards, canonical links, and JSON-LD
- `GET /privacy`, `/terms`, `/cookies` — Crawlable bilingual (`?lang=en` / `?lang=tr`) KVKK/GDPR & SPK/SEC legal pages
- `GET /sitemap.xml`, `GET /robots.txt`, `GET /manifest.webmanifest`, `GET /sw.js` — Dynamic XML sitemap, crawler directives, and PWA manifest/Service Worker
- `GET /health` — Enhanced service health, native Rust engine status (`rust_engine: true|false`), and cache/DB readiness diagnostics
- `GET /api/v1/radar` & `/api/v1/radar/card.png` — Catalyst Radar snapshot & 2400×1350 retina PNG card
- `GET /api/v1/earnings/{ticker}?quarters=12` — Historical earnings reaction & options implied move
- `GET /api/v1/earnings/{ticker}/card.png` & `/calendar.ics` — 2400×1350 retina PNG card & RFC 5545 calendar export
- `GET /api/v1/fundamentals/{ticker}?quarters=8` — Keyless SEC EDGAR XBRL quarterly fundamentals
- `GET /api/v1/macro/{event_type}?asset=SPY&vix_max=20` — Macro catalyst event study & `/card.png`
- `POST /api/v1/auth/{register,login,logout,logout-all,change-password,forgot-password,reset-password,verify-email,resend-verification,delete-account}` & `GET /api/v1/auth/google/{start,callback}` — Account lifecycle, email verification, Google OAuth 2.0 (PKCE + signed state) & session management

---

## Production `.com` Deployment Guide

All market, SEC EDGAR, and FRED data sources are keyless. For a reliable, persistent `.com` production launch, pair the multi-stage Docker container with the following stack:

### 1. Database — Neon PostgreSQL (Required for Persistent Accounts)
1. Create a free/launch project in [Neon](https://neon.tech/) (pick the region closest to your app host, e.g., US-East or EU-Central).
2. Copy the pooled connection URI (`postgresql://USER:PASSWORD@ep-....neon.tech/neondb?sslmode=require`).
3. Set `DATABASE_URL` and `REQUIRE_PERSISTENT_DB=1` in your host's environment so Colure refuses to start if Postgres is misconfigured instead of silently falling back to ephemeral container SQLite.

### 2. Application Host — Render Starter (Fastest) or Hetzner / DigitalOcean VPS
- **Option A — Render Blueprint (`render.yaml`):**
  1. Push the repository to GitHub and connect it via **Render Dashboard → New + → Blueprint**.
  2. `render.yaml` defaults to `plan: free` for zero-cost staging & CI validation. For live `.com` traffic, switch the service plan to **Starter ($7/mo)** in the Render Dashboard to eliminate 15-minute idle sleeps and cold starts.
  3. Add your secret environment variables in **Render → Environment** (see table below) and attach your custom domain (`colureterminal.com` + `www.colureterminal.com`).
- **Option B — Hetzner / DigitalOcean VPS (Docker + Caddy/Nginx):**
  ```bash
  docker build -t colure:prod .
  docker run -d --name colure --restart unless-stopped \
    --env-file /etc/colure/.env \
    -p 127.0.0.1:8000:8000 \
    -v colure_cache:/app/data \
    colure:prod
  ```
  Place Caddy or Nginx on `:80/:443` reverse-proxying to `127.0.0.1:8000` with `TRUSTED_PROXY_HOPS=1` (or `TRUST_CLOUDFLARE_HEADER=1` if origin is restricted to Cloudflare IPs).

### 3. Edge DNS, SSL & WAF — Cloudflare
1. Point your `.com` domain nameservers to Cloudflare and create proxied (`Orange Cloud`) DNS records (`@` and `www`) targeting Render or your VPS.
2. Under **SSL/TLS**, set encryption mode to **Full (strict)** and enable **Always Use HTTPS** + **Auto Minify / Brotli**.
3. Under **Security → WAF**, add a basic rate-limiting rule for `/api/v1/auth/*` and `/api/v1/*` as defense-in-depth alongside FastAPI's built-in sliding-window rate limiter.
4. Set `TRUST_CLOUDFLARE_HEADER=1` in Colure **only** after restricting origin access to Cloudflare (or set `TRUSTED_PROXY_HOPS=2` for `Cloudflare → Render/Nginx`).

### 4. Transactional Email — Resend (Password Reset)
1. Add and verify your `.com` domain (SPF, DKIM, DMARC) in [Resend](https://resend.com/).
2. Generate an API key and set `RESEND_API_KEY=re_...` and `MAIL_FROM=contact@colureterminal.com` (or configure `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS` if using an SMTP relay).

### 5. Observability — Plausible / Umami, Structured Logging & Sentry (Optional)
- **Privacy-First Analytics:** Use cookieless [Plausible](https://plausible.io/) or self-hosted [Umami](https://umami.is/) so no invasive ad-tracking cookie banner is required (update `/cookies` and CSP `script-src`/`connect-src` if you add an external script).
- **Logging, Error Tracking & Uptime:** Production containers default to structured JSON logs (`LOG_FORMAT=json`) correlated via `X-Request-ID`. Point an uptime monitor (Better Stack / UptimeRobot) at `GET https://colureterminal.com/health` (`status`, `version`, `rust_engine`, and cache/DB readiness), and optionally enable Sentry error tracking & tracing with `SENTRY_DSN` and `SENTRY_TRACES_SAMPLE_RATE`.

### Production Environment Variables Reference

| Variable | Production Example | Purpose |
|---|---|---|
| `DATABASE_URL` | `postgresql://...@ep-....neon.tech/neondb?sslmode=require` | Persistent Neon PostgreSQL store for users, sessions & watchlists |
| `REQUIRE_PERSISTENT_DB` | `1` | Fail fast at startup if `DATABASE_URL` is missing/non-Postgres |
| `PUBLIC_BASE_URL` | `https://colureterminal.com` | Canonical URL for SEO meta tags, `sitemap.xml`, and reset links |
| `CORS_ORIGINS` | `https://colureterminal.com,https://www.colureterminal.com` | Strict comma-separated CORS allowlist |
| `DISABLE_DOCS` | `1` | Disables `/docs`, `/redoc`, and `/openapi.json` in production |
| `ENABLE_ACCOUNTS` | `0` (public demo) / `1` | Enables/disables accounts, auth cookies & user DB access (`0` = zero-personal-data guest mode) |
| `TRUSTED_PROXY_HOPS` | `1` (or `2` behind CF + proxy) | Rightmost reverse-proxy hop count for spoof-resistant IP extraction |
| `TRUST_CLOUDFLARE_HEADER` | `1` (only when behind CF proxy) | Trust `CF-Connecting-IP` header for rate limiting |
| `CONTACT_EMAIL` | `contact@colureterminal.com` | KVKK/GDPR Data Controller email on legal pages & modals |
| `DATA_CONTROLLER_NAME` | *(optional override)* | Overrides the KVKK/GDPR Data Controller name shown on `/privacy` |
| `SOURCE_REPO_URL` | `https://github.com/WazZ45/colure-terminal` | Optional override for AGPL-3.0 source link on legal pages |
| `SEC_USER_AGENT` | `Colure/1.0 (contact@colureterminal.com)` | Required SEC EDGAR Fair Access User-Agent header |
| `RESEND_API_KEY` | `re_...` | Resend API key for password-reset & verification emails (preferred) |
| `SMTP_HOST` / `SMTP_PORT` | `smtp.example.com` / `587` | Alternative SMTP relay (`SMTP_USER`, `SMTP_PASS`) |
| `MAIL_FROM` | `contact@colureterminal.com` | Verified sender email for password-reset & verification messages |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | `...apps.googleusercontent.com` | Optional Google OAuth 2.0 Sign-In (button auto-hides when unset) |
| `GOOGLE_REDIRECT_URI` | `https://colureterminal.com/api/v1/auth/google/callback` | Optional explicit OAuth callback URI (defaults to request origin) |
| `OAUTH_STATE_SECRET` | *(random 32+ byte secret)* | Secret for HMAC-SHA256 signing Google OAuth state cookies |
| `LOG_FORMAT` | `json` (default `text` locally) | Log output format (`text` for local dev, `json` for structured production logs) |
| `LOG_LEVEL` | `INFO` | Minimum log level (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |
| `SENTRY_DSN` | `https://...@sentry.io/...` | Optional Sentry DSN for error tracking & tracing (disabled when unset) |
| `SENTRY_TRACES_SAMPLE_RATE` | `0.05` | Transaction tracing sample rate (`0.0`–`1.0`) when `SENTRY_DSN` is set |

## Security, Contributing & Roadmap
- **Security Policy:** See [SECURITY.md](SECURITY.md) for responsible disclosure and built-in hardening details.
- **Contributing:** See [CONTRIBUTING.md](CONTRIBUTING.md) for local dev setup, test commands, and PR guidelines.
- **Code of Conduct:** See [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) for community standards.
- **Third-Party Licenses:** See [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) for bundled font, dependency, and public dataset attributions.
- **Roadmap:** Planned polish items and upcoming features are tracked in [TODO.md](TODO.md).

## License
Colure is licensed under the **GNU Affero General Public License v3.0 (AGPL-3.0)** — see [LICENSE](LICENSE) for full terms.

## Docs
- [Rust Engine Guide (TR)](docs/RUST_ENGINE_GUIDE.md)
- [API Contract & Architecture v1](docs/API_CONTRACT.md)
