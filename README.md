# Catalyst & Earnings Backtest Terminal

US equities earnings & macroeconomic catalyst event-study platform with a **Rust + Python** quantitative pricing core, options implied-move analytics, dark-mode terminal dashboard, and retina PNG data cards.

## Architecture Overview
- `engine/` — **Rust (`cdylib` + `rlib`, zero external crates)** Black-Scholes pricer, Greeks, safeguarded Newton-Raphson + Bisection IV solver, term-structure variance decomposition, and event-study summaries exposed via C-ABI (`ffi.rs`).
- `backend/app/services/rust_bridge.py` — Zero-dependency Python `ctypes` bridge loading `catalyst_engine.{dll,so,dylib}` automatically with transparent pure-Python fallback.
- `backend/app/services/analytics.py` & `macro_analytics.py` — Pure I/O-free earnings & macro event-study engines (BMO/AMC alignment, Gap & Go/Fade, 5D/20D drift, look-ahead-free `T-1` VIX regime filters).
- `backend/app/services/providers/` — Swappable `MarketDataProvider` protocol with exponential-backoff retry `YFinanceProvider`.
- `backend/app/db/cache.py` — SQLite WAL-mode TTL cache with **stale-while-revalidate** fallback on upstream failures.
- `backend/app/services/sec_edgar.py` & `backend/app/api/v1/fundamentals.py` — Keyless official **SEC EDGAR US-GAAP XBRL** quarterly fundamentals (`10-Q` + derived `10-K` Q4, YoY growth, Gross/Net/Operating margins) with 24h SQLite SWR caching.
- `backend/app/static/`, `card_renderer.py` & `macro_card_renderer.py` — Koyfin/Finviz charcoal terminal UI (`IBM Plex Sans/Mono`) + 2400×1350 retina PNG data cards for both **Earnings** and **Macro Catalysts**.
- `scripts/batch_etl.py` & `.github/workflows/daily_etl.yml` — Polite rate-limited daily cache pre-warmer.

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

# 2. (Optional) Build native Rust engine for 21x faster IV solving
cd engine
cargo test
cargo build --release
cd ..

# 3. Pre-warm local SQLite cache (optional)
python scripts/batch_etl.py --tickers NVDA,AVGO,AAPL,MSFT,META,AMZN,TSLA,ORCL,AMD,NFLX,ADBE,COST --delay 0.8

# 4. Run the FastAPI server (Dashboard: http://127.0.0.1:8000 | Swagger: /docs)
$env:PYTHONPATH = "backend"
uvicorn app.main:app --reload --port 8000

# 5. Run automated tests (157 Python + 7 Rust = 164 tests)
pytest -v
```

## Key API Endpoints
- `GET /` — Interactive dark-mode Web Terminal
- `GET /health` — Service health & native Rust engine status (`rust_engine: true|false`)
- `GET /api/v1/earnings/upcoming?days=60` — Tracked upcoming earnings catalysts
- `GET /api/v1/earnings/{ticker}?quarters=12` — Historical earnings reaction & options implied move
- `GET /api/v1/earnings/{ticker}/card.png?download=true` — Shareable 2400×1350 retina PNG earnings card
- `GET /api/v1/fundamentals/{ticker}?quarters=8` — Keyless SEC EDGAR XBRL quarterly revenue, YoY %, and margins
- `GET /api/v1/macro/upcoming?days=60` — Upcoming FOMC, CPI, and NFP release dates
- `GET /api/v1/macro/{event_type}?asset=SPY&vix_max=20` — Macro catalyst event study with `T-1` VIX regime filters
- `GET /api/v1/macro/{event_type}/card.png?asset=SPY&download=true` — Shareable 2400×1350 retina PNG macro card

## Deployment (Docker & Render Free Tier)

No paid API keys are required — all market, SEC EDGAR, and FRED data sources are keyless.

### Run Locally with Docker
```bash
# Build multi-stage image (compiles Rust libcatalyst_engine.so + installs Python & headless Chromium)
docker build -t catalyst-terminal .

# Run container (Dashboard: http://127.0.0.1:8000 | Health: http://127.0.0.1:8000/health)
docker run --rm -p 8000:8000 catalyst-terminal
```

### Deploy Free (0 TL) on Render via Blueprint
1. Push this repository to GitHub (includes `Dockerfile` and `render.yaml`).
2. In the [Render Dashboard](https://dashboard.render.com/), click **New +** → **Blueprint** and connect your repository.
3. Render automatically detects `render.yaml` (`runtime: docker`, `plan: free`, `healthCheckPath: /health`) with safe non-secret defaults:
   - `CACHE_DB_PATH=/app/data/cache.sqlite3`
   - `EARNINGS_CACHE_TTL_SECONDS=14400`
   - `CORS_ORIGINS=*` (narrow to your `https://<service>.onrender.com` origin if desired)
   - `PORT` is injected automatically by Render and bound by `uvicorn`.
4. Click **Apply** to build and deploy. Verify `/health` returns `{"status":"ok","rust_engine":true}`.

> **Free Tier Notes:** Render Free web services sleep after ~15 minutes of inactivity (~30–60s cold start) and use an ephemeral filesystem, so `/app/data/cache.sqlite3` resets cleanly on each redeploy/restart and warms on demand.

## Docs
- [Rust Engine Guide (TR)](docs/RUST_ENGINE_GUIDE.md)
- [API Contract & Architecture v0.1](docs/API_CONTRACT.md)
- [Project Summary (TR)](PROJE_OZETI.md)
