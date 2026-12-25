# Third-Party Licenses & Data Attributions

**Colure** itself is licensed under the **GNU Affero General Public License v3.0 (AGPL-3.0)** — see [LICENSE](LICENSE) for full terms.

This document records the licenses and attribution notices for bundled fonts, software dependencies, native Rust crates, and external public data sources used by Colure.

---

## 1. Bundled Self-Hosted Fonts (SIL OFL 1.1)

All web interface fonts are self-hosted from `backend/app/static/fonts/` with zero external font CDN requests and redistributed under the **SIL Open Font License, Version 1.1**. The full license text and copyright notices are included in [`backend/app/static/fonts/OFL-1.1.txt`](backend/app/static/fonts/OFL-1.1.txt).

| Font Family | Files | Copyright | License |
|---|---|---|---|
| **IBM Plex Mono** | `ibm-plex-mono-400/500/600-*.woff2` | Copyright © 2017 IBM Corp. | SIL OFL 1.1 |
| **Newsreader** | `newsreader-700-*.woff2` | Copyright © 2020 The Newsreader Project Authors (Production Type) | SIL OFL 1.1 |
| **Plus Jakarta Sans** | `plus-jakarta-sans-400-*.woff2` | Copyright © 2020 The Plus Jakarta Sans Project Authors (Tokotype) | SIL OFL 1.1 |

---

## 2. Python Dependencies (`requirements.txt`)

All Python dependencies listed in [`requirements.txt`](requirements.txt) (and key transitive runtime libraries verified below) carry licenses compatible with **AGPL-3.0**:

| Package | License | Notes |
|---|---|---|
| `yfinance` | Apache-2.0 | Market data wrapper |
| `pandas` | BSD-3-Clause | Time-series & tabular analytics |
| `numpy` | BSD-3-Clause (and 0BSD / MIT / Zlib / CC0-1.0) | Numerical computation |
| `requests` | Apache-2.0 | HTTP client |
| `curl_cffi` | MIT | IPv4 HTTP transport |
| `tzdata` | Apache-2.0 | IANA timezone database |
| `fastapi` | MIT | Web API framework |
| `uvicorn` | BSD-3-Clause | ASGI server |
| `pydantic` | MIT | Data validation & schemas |
| `Pillow` | MIT-CMU | In-process 2400×1350 retina PNG rendering |
| `psycopg` (`psycopg[binary]`) | LGPL-3.0-only | Optional PostgreSQL / Neon driver |
| `pytest` | MIT | Automated test framework |
| `httpx` | BSD-3-Clause | HTTP client used in tests |
| `starlette` | BSD-3-Clause | ASGI toolkit (transitive via FastAPI) |
| `urllib3` | MIT | HTTP connection pooling (transitive via `requests`) |

---

## 3. Native Rust Engine (`engine/`)

The native quantitative pricing and event-study library (`catalyst_engine`) in [`engine/`](engine/) is written in pure Rust standard library with **zero external crates** in `Cargo.toml` and is licensed under **AGPL-3.0-only**.

---

## 4. Public Datasets, Market Feeds & Trademarks

### Government & Regulatory Public-Domain Datasets
- **SEC EDGAR** — U.S. Securities and Exchange Commission public corporate filings (`10-Q`, `10-K`, `8-K`, `company_tickers.json`, and XBRL companyfacts/frames). Accessed in accordance with SEC EDGAR Fair Access guidelines via configurable `SEC_USER_AGENT`.
- **FRED (Federal Reserve Economic Data)** — Federal Reserve Bank of St. Louis public macroeconomic CSV series: `CPIAUCSL`, `DFF`, `DGS10`, and `PCEPI`.
- **Official Macroeconomic Release Schedules** — Federal Reserve Board (FOMC), U.S. Bureau of Labor Statistics (CPI, NFP), and U.S. Bureau of Economic Analysis (PCE).

### Third-Party Market Feeds
- Public market quote, historical OHLCV, options chain, and earnings calendar feeds (fetched on-demand from **Yahoo Finance** and **Nasdaq** public web/JSON endpoints) are used for free, informational, and educational research analytics. Commercial deployments or paid redistribution of real-time/delayed exchange data require appropriate licensed data agreements with the respective data providers/exchanges.

### Trademarks & Company Logos
- Company names, ticker symbols, and corporate logos (fetched server-side from **Parqet** / **FinancialModelingPrep** with HTTPS redirect allowlisting, cached and proxied same-origin via `/api/v1/logo/{ticker}`) are the trademarks or registered trademarks of their respective owners. They are displayed strictly for nominative identification and informational purposes, without implying endorsement or affiliation. Trademark owners may request removal via `contact@colureterminal.com`.
