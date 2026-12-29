# Security Policy

## Supported Versions

Security fixes are applied to the latest commit on the `main` branch.

| Version / Branch | Supported |
| --- | --- |
| `main` (latest) | Yes |
| Older snapshots | No |

## Reporting a Vulnerability

If you discover a security vulnerability in **Colure**, please **do not** open a public GitHub issue.

Instead, report it privately via one of the following channels:
1. **GitHub Security Advisories** (preferred): Open a private draft advisory on this repository (`Security → Advisories → Report a vulnerability`).
2. **Email**: `contact@colureterminal.com` with the subject prefix `[SECURITY]`.

Please include:
- A clear description of the issue and potential impact.
- Minimal reproduction steps or a proof-of-concept request.
- Any affected endpoint, file path, or configuration setting.

You can expect an acknowledgment within 72 hours and a status update as soon as the issue is triaged.

## Built-In Security Architecture

- **No LLM / AI Execution Surface**: Pure deterministic Python + Rust calculations (`eval`, `exec`, and `shell=True` are not used).
- **Database Safety**: Parameterized SQL queries for the hybrid SQLite WAL / optional Neon PostgreSQL market data cache.
- **Zero-Account Architecture**: No user accounts, passwords, session cookies, OAuth tokens, or personal profile databases.
- **HTTP Hardening**: Strict CSP (`script-src 'self' https://static.cloudflareinsights.com` for cookie-free Cloudflare Web Analytics, `frame-ancestors 'none'`, `object-src 'none'`), HSTS on HTTPS, spoof-resistant reverse-proxy IP extraction, and sliding-window per-IP rate limiting.
- **Runtime Isolation**: Multi-stage Docker runtime executing as a non-root user (`appuser`) with in-process Pillow PNG rendering (no headless browser subprocess in production).

> **Deployment reminder**: In production, set `DISABLE_DOCS=1`, `REQUIRE_PERSISTENT_DB=1` (when using Neon PostgreSQL), strict `CORS_ORIGINS`, and place **Cloudflare WAF + Rate Limiting** in front of the origin for multi-IP DDoS and abuse protection.
