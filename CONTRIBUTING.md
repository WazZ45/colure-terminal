# Contributing to Colure

Thank you for your interest in contributing to **Colure**! Contributions ranging from bug reports and documentation improvements to analytics fixes and UI refinements are welcome.

## Local Development Setup

```bash
# 1. Create and activate a Python virtual environment
python -m venv .venv
# Windows (PowerShell):
.\.venv\Scripts\activate
# macOS / Linux:
source .venv/bin/activate

# 2. Install Python dependencies
pip install -r requirements.txt

# 3. Copy example environment variables (works keyless out of the box)
cp .env.example .env

# 4. (Optional) Build the native Rust quantitative engine
cd engine
cargo test
cargo build --release
cd ..

# 5. Start the local FastAPI server
PYTHONPATH=backend uvicorn app.main:app --reload --port 8000
```

## Running Tests

All unit and integration tests run deterministically with **zero live network access**:

```bash
# Python test suite (240 tests)
PYTHONPATH=backend CATALYST_DISABLE_WARMUP=1 pytest -q

# Lint & syntax checks enforced by CI
ruff check backend scripts
node --check backend/app/static/app.js
node --check backend/app/static/sw.js

# Rust engine tests (7 tests, optional if Rust toolchain is installed)
cd engine && cargo test
```

## Pull Request Guidelines

- **Keep PRs focused** on a single bug fix, improvement, or feature.
- **Add tests** for behavioral changes; do not depend on live Yahoo Finance, SEC EDGAR, or FRED calls in tests.
- **Preserve EN / TR i18n parity**: Any new UI string added to `backend/app/static/js/i18n.js` must include both `en` and `tr` entries.
- **Security hygiene**: Never commit `.env` files, API keys, database files (`*.sqlite3`), or hardcoded personal credentials.
- **Zero-build frontend**: Keep `backend/app/static/` as clean vanilla ES modules and layered CSS without introducing unnecessary bundlers.

## License

By contributing to this repository, you agree that your contributions will be licensed under the **GNU Affero General Public License v3.0 (AGPL-3.0)** — see [LICENSE](LICENSE) for full terms.
