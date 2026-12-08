# Catalyst & Earnings Backtest Terminal

US equities earnings & macroeconomic catalyst historical reaction engine with options implied-move analytics.

## Architecture Overview
- `backend/app/services/analytics.py` — Pure financial analytics & event-study engine (zero I/O; clean boundary for Phase 2 Rust/PyO3 migration).
- `backend/app/services/earnings_service.py` — Market data ingestion (OHLCV, BMO/AMC earnings calendar, ATM options term structure).
- `backend/app/db/cache.py` — SQLite TTL cache (WAL mode; easily swappable to PostgreSQL/Redis).
- `backend/app/api/v1/earnings.py` — FastAPI v1 REST endpoints + automatic Swagger UI (`/docs`).

## Quick Start (Local)

```powershell
# 1. Create virtual environment and install dependencies
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt

# 2. Run the FastAPI backend (Swagger UI: http://127.0.0.1:8000/docs)
$env:PYTHONPATH = "backend"
uvicorn app.main:app --reload --port 8000

# 3. Run the automated test suite
pytest -v
```

### Example API Calls
- `GET http://127.0.0.1:8000/health`
- `GET http://127.0.0.1:8000/api/v1/earnings/NVDA?quarters=12`
- `GET http://127.0.0.1:8000/api/v1/earnings/AAPL?quarters=12&refresh=true`

## Docs
- [Project Summary (TR)](PROJE_OZETI.md)
- [API Contract & Architecture v0.1](docs/API_CONTRACT.md)
