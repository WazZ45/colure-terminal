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
# Stage 2: Lightweight Python 3.12 runtime + Pillow retina PNG cards (512MB safe)
# Production secrets & overrides (pass via `docker run -e` / Render / compose):
#   DATABASE_URL, CORS_ORIGINS, REQUIRE_PERSISTENT_DB, TRUSTED_PROXY_HOPS,
#   TRUST_CLOUDFLARE_HEADER, DISABLE_DOCS, ENABLE_ACCOUNTS, PUBLIC_BASE_URL, CONTACT_EMAIL,
#   SEC_USER_AGENT, RESEND_API_KEY (or SMTP_HOST/SMTP_PORT/SMTP_USER/SMTP_PASS),
#   MAIL_FROM, OAUTH_STATE_SECRET, LOG_FORMAT, LOG_LEVEL, SENTRY_DSN,
#   SENTRY_TRACES_SAMPLE_RATE
# ---------------------------------------------------------------------------
FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MALLOC_ARENA_MAX=2 \
    PYTHONPATH=/app/backend \
    PORT=8000 \
    CACHE_DB_PATH=/app/data/cache.sqlite3 \
    USER_DB_PATH=/app/data/users.sqlite3 \
    CATALYST_CARD_BACKEND=pillow \
    CATALYST_PREWARM_LIMIT=25 \
    DISABLE_DOCS=1 \
    ENABLE_ACCOUNTS=1 \
    REQUIRE_PERSISTENT_DB=0 \
    TRUSTED_PROXY_HOPS=1 \
    TRUST_CLOUDFLARE_HEADER=0 \
    LOG_FORMAT=json \
    PUBLIC_BASE_URL=https://colureterminal.com \
    CONTACT_EMAIL=contact@colureterminal.com \
    MAIL_FROM=contact@colureterminal.com \
    SEC_USER_AGENT="Colure/1.0 (contact@colureterminal.com)"

WORKDIR /app

# Install minimal runtime OS packages: IANA tzdata and core fonts for Pillow cards
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        tzdata \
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
