# Changelog

All notable releases of **Colure**.

## [Unreleased]

### Removed
- **Zero-Account Architecture (`f4c88bf`)**: Completely removed user accounts, authentication routes, session cookies, Google OAuth, Resend/SMTP mailer, `UserStore`, server-side multi-watchlist CRUD, thesis notes, and the `ENABLE_ACCOUNTS` flag. Colure now runs purely with local browser Quick Watch and cache-only `GET /api/v1/watchlists/guest/summary`.
- **Hardcoded Personal Identity (`d344236`)**: Removed personal Data Controller name defaults from public source files (`legal_pages.py`, `index.html`, `i18n.js`); operators set `DATA_CONTROLLER_NAME` via environment variable.

### Added
- **CodeQL Security Scanning (`.github/workflows/codeql.yml`)**: Automated weekly and push/PR static analysis for Python and JavaScript/TypeScript.
- **`HEAD /health` Readiness Probe**: Added `HEAD /health` support with `Cache-Control: no-store` for keep-alive uptime monitors.

### Changed
- **Legal, Cookies & UI Copy Hardening**: Unified `/terms`, `/privacy`, `/cookies`, and the in-app legal modal around the single zero-account mode, disclosing Cloudflare technical security cookies (`__cf_bm`, `cf_clearance`), 60-second in-memory rate-limit IP handling, and optional Sentry (`send_default_pii=False`). Neutralized SPK/SEC-sensitive Radar phrasing.
- **Dependencies & Docs**: Merged grouped Dependabot updates (`pandas>=3.1.2`, `pytest>=9.2.0`, `fastapi>=0.168.4`, `Pillow>=13.0.0`, `tzdata>=2026.6`, etc.), refreshed documentation, config files, and stale `Catalyst Terminal` comments to **Colure**, and updated the automated test suite (`240` Python + `7` Rust = `247` tests).

### Fixed
- **HTML Structure & CodeQL Alert**: Restored missing closing `</div>` tags in `index.html` (`.topbar-right` and `.wl-header-bar`), pruned dead watchlist CSS rules, and replaced the regex `<script>` check in `test_dashboard.py` with `html.parser.HTMLParser` (clearing the final open CodeQL alert).

---

## [v3.2.1] — 2026-12-25

### Added
- **Privacy-by-Default Guest Mode (`ENABLE_ACCOUNTS=0`)**: Added dynamic `ENABLE_ACCOUNTS` feature flag across backend (`auth.py`, `watchlists.py`, `config.py`, `legal_pages.py`), frontend (`auth.js`, `state.js`, `watchlist_workspace.js`, `index.html`), and `render.yaml` (`ENABLE_ACCOUNTS: "0"`). When disabled, zero personal data, auth cookies, or `UserStore` DB touches occur while `GET /api/v1/watchlists/guest/summary` and all analytics workspaces remain active.
- **AGPL-3.0 Open-Source Release & Legal Attributions**: Prepared open-source release under `AGPL-3.0` (`d9a6cb1`), added `backend/app/static/fonts/OFL-1.1.txt` (SIL OFL 1.1 notices for IBM Plex Mono, Newsreader, and Plus Jakarta Sans), `THIRD_PARTY_LICENSES.md`, AGPL-3.0 Section 13 source links on the web footer and legal pages, and third-party trademark/nominative-use disclosures.
- **GitHub Community & Dependency Automation**: Added `CODE_OF_CONDUCT.md`, `.github/ISSUE_TEMPLATE/` (`bug_report.yml`, `feature_request.yml`, `config.yml`), `.github/PULL_REQUEST_TEMPLATE.md`, and `.github/dependabot.yml` (`pip`, `cargo`, `github-actions`).
- **Branded 404 Page & Auth/Edge Caching Hardening**: Added bilingual branded 404 page, hardened auth error caching, and edge `Cache-Control` headers (`5ed1fca`).

### Changed
- **KVKK/GDPR Compliance, Self-Hosted Fonts & Consent Guard**: Self-hosted web fonts, enforced explicit registration consent, added mailer token redaction in production (`145d189`), documented KVKK Article 9 safeguards, optional Sentry (`send_default_pii=False`), PWA static-only caching, and same-origin proxied logos across `/terms`, `/privacy`, `/cookies`, and the in-app legal modal.
- **Canonical Domain Migration & Card/Radar Polish**: Migrated canonical domain and contact defaults to `colureterminal.com` (`615183d`), removed duplicate card brand wordmark and clarified Radar `VS PAST` labels (`a500df0`), and aligned web Catalyst Radar EN/TR column headers with PNG cards (`f715776`).
- **Legacy Renderer & Crate Hygiene**: Removed residual Google Fonts CDN links from legacy Chromium card renderers (`card_renderer.py`, `macro_card_renderer.py`) and updated `engine/Cargo.toml` metadata (`license`, `repository`, `description`).

### Fixed
- **Email Verification Link Handling**: Fixed verification query parameter being stripped by `syncUrlState` before auth bootstrap (`e13e4c8`).

---

## [v3.2.0] — 2026-12-24

### Added
- **OAuth 2.0 PKCE & HMAC-SHA256 Signed State**: Hardened Google OAuth flow with PKCE (`S256`) and HMAC-SHA256 signed state cookies (configurable via `OAUTH_STATE_SECRET`), plus passwordless OAuth account deletion and first-time password setting.
- **Email Verification Lifecycle**: Added non-blocking verification email dispatch on registration plus `POST /api/v1/auth/verify-email` and `POST /api/v1/auth/resend-verification` endpoints.
- **PWA Support**: Added web app manifest (`/manifest.webmanifest`), Service Worker (`/sw.js`), and application icons for installable desktop/mobile terminal access.
- **Performance & Asset Delivery**: Added Selective GZip compression, concatenated immutable CSS bundle (`/static/bundle.css?v=...`), and cached `index.html` template rendering.
- **Observability & Diagnostics**: Added structured JSON logging (`LOG_FORMAT=json`, `LOG_LEVEL`), `X-Request-ID` request correlation, optional Sentry integration (`SENTRY_DSN`, `SENTRY_TRACES_SAMPLE_RATE`), and enhanced `/health` diagnostics.
- **Expanded CI Quality Gates**: Added `cargo clippy`, `ruff`, and `node --check` checks alongside `cargo test`, `pytest`, and config/secret hygiene checks.

### Changed
- **Backend Modularization**: Modularized `earnings_service` and `chromium_render` helpers for cleaner maintainability and separation of concerns.
- **Documentation & Deployment Configs**: Rewrote `docs/API_CONTRACT.md` to reflect the shipped v1 platform, and updated `README.md`, `.env.example`, `render.yaml`, and `Dockerfile` with new runtime & observability variables.

---

## [v3.1.0] — 2026-12-23

### Added
- **Catalyst Radar Workspace & Snapshot Card**: Added `/radar` workspace highlighting *Rich / Cheap* earnings options anomalies, streaks, next macro VIX regime pulse, recent expected-vs-actual scorecard, and 2400×1350 retina PNG snapshot export (`/api/v1/radar/card.png`).
- **Hybrid L1 / L2 Cache**: Added local SQLite WAL (L1) + Neon PostgreSQL (L2) market/analytics caching with boot hydration and coalescing async write-through.
- **Radar-First Warmup & Cloudflare-Safe Caching**: Prioritized Radar startup warmup and gated public `Cache-Control` headers to avoid caching transient cold-start responses.
- **Editorial Pillow PNG Cards & Company Logos**: Added in-process 2400×1350 light/dark Pillow retina PNG card rendering with cached company logo overlays (`/api/v1/logo/{ticker}` with SVG monogram fallback).
- **Google OAuth 2.0 Sign-In**: Added optional zero-dependency Google OAuth 2.0 login (`/api/v1/auth/google/start`, `/api/v1/auth/google/callback`).
- **SEC EDGAR XBRL Fundamentals**: Added keyless quarterly US-GAAP fundamentals pipeline (`10-Q` + derived Q4 `10-K`) at `/api/v1/fundamentals/{ticker}`.
- **Bilingual Legal Pages & Security Hardening**: Added crawlable standalone KVKK/GDPR & SPK/SEC legal pages (`/privacy`, `/terms`, `/cookies`), reverse-proxy-safe client IP extraction (`TRUSTED_PROXY_HOPS`, `TRUST_CLOUDFLARE_HEADER`), endpoint rate limiting, and strict security headers.

---

## [v3.0.0] — 2026-12-15

### Added
- **Neo-Broker Daylight & Obsidian Craft Dual-Theme System**: Default airy Daylight light theme (`#F6F8FB` / `#FFFFFF`, Robinhood green `#00C805`, coral-orange `#FF5000`, `Plus Jakarta Sans` + `IBM Plex Mono`) with a 1-click topbar Sun/Moon switcher to toggle into Obsidian Dark mode, persisted across sessions and dynamically re-coloring all SVG charts & sparklines.
- **Live Mini-Sparkline Watchlist Cards**: Upgraded the left-rail Quick Watch into modern cards displaying live spot price, 1D `%` change pills, and directional inline SVG sparklines hydrated from the local market directory.
- **Hero Countdown Ring & Smart Verdict Pill**: Added a circular earnings countdown ring and an automatic 1-line options pricing verdict banner (*Rich / Fair / Cheap* vs historical average).
- **Expected Post-Earnings Range Probability Distribution**: Dedicated Bento card above *Historical Earnings Breakdown* visualizing a smooth Gaussian distribution with `%` Y-axis, `±1σ` / `±2σ` price & percentage ticks, and shaded expected move zone.
- **Upgraded KPI Micro-Visuals & 3-Tile IV Crush Simulator**: Added a Gaussian bell-curve micro-SVG inside *Pure Implied Move*, a 10-segment tactile pill gauge inside *Exceedance Rate*, modern colored sliders, a visual *Straddle Breakevens* range bar, and 3 color-tinted P&L tiles (*ATM Call*, *ATM Put*, *Long Straddle*).
- **Spotlight Command Palette (`⌘K` / `Ctrl+K`)**: Instant keyboard launcher to jump across 5,700+ US stocks, Macro events (`FOMC`, `CPI`, `NFP`, `PCE`), Screener, theme toggle, and language toggle.

---

## [v2.9.0] — 2026-12-15

### Added
- **Client-side sortable historical tables**: Added click and keyboard (`Enter`/`Space`) column sorting with `aria-sort` and `▲`/`▼` indicators to *Historical Earnings Breakdown*, *Quarterly Financials*, and *Macro Historical Release Reactions*.
- **Interactive Quick Watch info popover**: Converted the `(i)` storage hint into an accessible button + dismissible popover (supports click, tap, keyboard, outside click, and `Escape`).
- **Watchlist clarity & Screener badges**: Dynamic `★ Watching` / `★ İzleniyor` header toggle state, amber starred indicator dots on preset Quick Watch chips, Watchlist count badge on Screener's Watchlist tab, and `(filtered)` status hint when filters narrow the Watchlist view.
- **Localized market session tooltip**: Hovering the topbar market status cluster now displays localized US session hours and live data-feed status.
- **Automated regression coverage**: Added `test_static_dashboard_v2_9_a11y_sorting_i18n_and_ux_fixes` (total suite: `157` Python + `7` Rust = `164` tests).

### Fixed
- **Locale-safe thousands formatting**: Added `fmtInt()` (`en-US` / `tr-TR`) so Screener counters and pagination render `5,775` in EN and `5.775` in TR regardless of OS locale.
- **EN/TR localization gaps**: Translated Screener country filter options and Valuation country cells (`tCountry()`), added Turkish API validation error translation (`tApiError()`), unified TR percentage notation, and localized remaining `aria-label`/`title` attributes.
- **Screener CSV & Export PNG state**: Scoped Screener CSV filenames by active universe (`catalyst_screener_us_equities.csv`, `catalyst_screener_watchlist.csv`, `catalyst_screener_catalyst_{N}Q.csv`), fixed singular/plural toast copy, and cleared stale `href`/`download` attributes on the disabled `Export PNG` link while on Screener.
- **Accessibility landmarks**: Consolidated into a single `<main>` landmark and applied `hidden` to inactive workspace sections so hidden tabs do not leak into the accessibility tree.
- **Screener loading badge**: Replaced the initial `Showing 0 / 0 cached tickers` flash with a localized loading label.

### UI / Responsive Polish
- **Macro sidebar spacing**: Widened the left rail (`252px`) and balanced Macro column widths so `FOMC 14:00` no longer clips against release dates; clarified grouped header counts (`4 types · 10 releases`).
- **Macro inputs & KPIs**: Expanded the custom macro ticker input (`124px`) to prevent placeholder truncation and compacted FRED indicator badges (`CPI`, `FFR`, `10Y`) with full tooltips.
- **Snappier chart transitions**: Eliminated metric-switch animation lag on Earnings bar charts (`animate: false` on metric switches, `240ms` on initial render).
- **Tablet & mobile layouts**: Compacted the `1024px` topbar to 2 clean rows, enabled smooth horizontal scrolling on Screener view tabs (`390px`), allowed mobile KPI labels/subtext to wrap cleanly, and set readable minimum SVG widths (`520px`) for mobile bar charts.

---

## [v2.8.0] — 2026-12-15
- Modularized frontend into zero-build ES modules (`static/js/*`) and layered CSS (`static/css/*`).
- Added bilingual **EN / TR** internationalization engine with 100% dictionary parity.
- Upgraded Screener to 5,700+ US equities with SEC bulk XBRL frames and server-side pagination.

## [v2.7.0] — 2026-12-14
- Added Pillow 2400×1350 retina PNG card engine, multi-filter Screener, clean topbar, and portable `?watch=` watchlist sharing.
