# syntax=docker/dockerfile:1

# ---------------------------------------------------------------------------
# Stage 1: Compile native Rust quantitative engine (libcatalyst_engine.so)
# Pin both stages to Debian Bookworm so glibc ABI matches identically.
# ---------------------------------------------------------------------------
FROM rust:1.84-slim-bookworm AS rust-builder

WORKDIR /build/engine

COPY engine/Cargo.toml engine/Cargo.lock ./
COPY engine/src ./src

RUN cargo build --release

# ---------------------------------------------------------------------------
# Stage 2: Python 3.12 runtime + headless Chromium for retina PNG cards
# ---------------------------------------------------------------------------
FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/backend \
    PORT=8000 \
    CACHE_DB_PATH=/app/data/cache.sqlite3 \
    CATALYST_BROWSER_PATH=/usr/bin/chromium \
    CATALYST_CARD_BACKEND=auto

WORKDIR /app

# Install runtime OS packages: IANA tzdata, headless Chromium, and core fonts
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        tzdata \
        chromium \
        fonts-dejavu-core \
        fonts-liberation \
        fontconfig \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies first for better Docker layer caching
COPY requirements.txt ./
RUN python -m pip install --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# Copy backend source, utility scripts, and compiled Rust shared library
COPY backend ./backend
COPY scripts ./scripts
COPY --from=rust-builder /build/engine/target/release/libcatalyst_engine.so /app/engine/target/release/libcatalyst_engine.so

# Run as non-root user with a writable SQLite cache directory and home dir
RUN groupadd --system appuser \
    && useradd --system --gid appuser --create-home --home-dir /home/appuser appuser \
    && mkdir -p /app/data \
    && chown -R appuser:appuser /app/data

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; port = os.getenv('PORT', '8000'); urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=4).read()"]

CMD ["sh", "-c", "exec uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port ${PORT:-8000}"]
