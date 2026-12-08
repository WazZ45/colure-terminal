# Catalyst & Earnings Backtest Terminal

US equities earnings & macroeconomic catalyst historical reaction engine with options implied-move analytics.

## Current Status — Phase 0 (Data Verification)
- Verified free US market & earnings data pipeline (`scripts/phase0_verify.py`) with BMO/AMC-aware reaction day mapping (`Gap & Go / Fade`, 1D/5D/20D drift, ATM straddle implied move).
- Verified free US macro data series via FRED public CSV (`CPIAUCSL`, `DFF`, `DGS10`).
- Drafted initial REST API contract (`docs/API_CONTRACT.md`).

## Quick Start (Local)
```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt

python scripts/phase0_verify.py NVDA AAPL TSLA --quarters 12 --macro
```

## Docs
- [Project Summary (TR)](PROJE_OZETI.md)
- [API Contract & Architecture v0.1](docs/API_CONTRACT.md)
