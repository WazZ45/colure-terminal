"""Tests for CSS bundling, index.html caching, selective GZip, observability, cache stats, and PWA assets."""

from __future__ import annotations

import builtins
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sys
from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI, Response
from fastapi.testclient import TestClient
from PIL import Image
import pytest

from app.db.cache import SQLiteCache, _PostgresCacheSyncer
from app.models.earnings import HealthResponse
from app.services import assets, observability

REPO_ROOT = Path(__file__).resolve().parents[2]
STATIC_DIR = REPO_ROOT / "backend" / "app" / "static"


# ---------------------------------------------------------------------------
# 1. Asset caching, CSS bundling, HTML rewriting, and SelectiveGZipMiddleware
# ---------------------------------------------------------------------------


def test_index_html_template_cache_and_invalidation(tmp_path: Path) -> None:
    index_path = tmp_path / "index.html"
    index_path.write_text("<html><body>v1</body></html>", encoding="utf-8")

    first = assets.get_index_html_template(tmp_path)
    second = assets.get_index_html_template(tmp_path)
    assert first == "<html><body>v1</body></html>"
    assert second == first

    # Change content length -> invalidated even if filesystem timestamp granularity matches.
    index_path.write_text("<html><body>version-2</body></html>", encoding="utf-8")
    updated = assets.get_index_html_template(tmp_path)
    assert updated == "<html><body>version-2</body></html>"

    # Same size, changed mtime_ns -> invalidated.
    st = index_path.stat()
    index_path.write_text("<html><body>version-3</body></html>", encoding="utf-8")
    os.utime(index_path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000))
    bumped = assets.get_index_html_template(tmp_path)
    assert bumped == "<html><body>version-3</body></html>"


def test_bundled_css_order_hash_stability_and_invalidation(tmp_path: Path) -> None:
    css_dir = tmp_path / "css"
    css_dir.mkdir()
    (css_dir / "a.css").write_text(".a { color: red; }\n", encoding="utf-8")
    (css_dir / "b.css").write_text(".b { color: blue; }\n", encoding="utf-8")
    (css_dir / "ignored.css").write_text(".ignored { display: none; }\n", encoding="utf-8")
    styles_path = tmp_path / "styles.css"
    styles_path.write_text(
        '/* @import url("./css/ignored.css"); */\n'
        '@import url("./css/b.css");\n'
        '@import url("./css/a.css");\n',
        encoding="utf-8",
    )

    bundle_1, hash_1 = assets.get_bundled_css(tmp_path)
    bundle_2, hash_2 = assets.get_bundled_css(tmp_path)

    assert bundle_1 == bundle_2
    assert hash_1 == hash_2
    assert re.fullmatch(r"[0-9a-f]{12}", hash_1)
    assert hash_1 == hashlib.sha256(bundle_1.encode("utf-8")).hexdigest()[:12]
    assert bundle_1.index(".b { color: blue; }") < bundle_1.index(".a { color: red; }")
    assert ".ignored" not in bundle_1

    # Updating an imported module invalidates the cached bundle and changes its hash.
    mod_a = css_dir / "a.css"
    mod_a_st = mod_a.stat()
    mod_a.write_text(".a { color: green; }\n", encoding="utf-8")
    os.utime(mod_a, ns=(mod_a_st.st_atime_ns, mod_a_st.st_mtime_ns + 5_000_000))
    bundle_3, hash_3 = assets.get_bundled_css(tmp_path)
    assert ".a { color: green; }" in bundle_3
    assert hash_3 != hash_1

    # Updating styles.css import order invalidates the bundle.
    styles_st = styles_path.stat()
    styles_path.write_text(
        '@import url("./css/a.css");\n@import url("./css/b.css");\n',
        encoding="utf-8",
    )
    os.utime(styles_path, ns=(styles_st.st_atime_ns, styles_st.st_mtime_ns + 5_000_000))
    bundle_4, hash_4 = assets.get_bundled_css(tmp_path)
    assert bundle_4.index(".a { color: green; }") < bundle_4.index(".b { color: blue; }")
    assert hash_4 != hash_3


def test_bundled_css_real_static_dir_and_traversal_guard(tmp_path: Path) -> None:
    bundle, css_hash = assets.get_bundled_css(STATIC_DIR)
    assert len(bundle) > 1000
    assert re.fullmatch(r"[0-9a-f]{12}", css_hash)
    assert "--bg-base" in bundle

    (tmp_path / "styles.css").write_text('@import url("./css/../../escape.css");\n', encoding="utf-8")
    with pytest.raises(ValueError, match="escapes static directory"):
        assets.get_bundled_css(tmp_path)


def test_rewrite_asset_links_replaces_once() -> None:
    html = (
        '<link rel="stylesheet" href="/static/styles.css" />'
        '<link rel="alternate" href="/static/styles.css" />'
    )
    rewritten = assets.rewrite_asset_links(html, css_hash="abc123def456")
    assert rewritten == (
        '<link rel="stylesheet" href="/static/bundle.css?v=abc123def456" />'
        '<link rel="alternate" href="/static/styles.css" />'
    )


def test_selective_gzip_middleware_compresses_text_and_bypasses_binary() -> None:
    mini = FastAPI()
    mini.add_middleware(assets.SelectiveGZipMiddleware, minimum_size=512)
    large_payload = b"x" * 2048

    @mini.get("/page")
    def page() -> Response:
        return Response(content=large_payload, media_type="text/html")

    @mini.get("/asset.PNG")
    def upper_png() -> Response:
        return Response(content=large_payload, media_type="image/png")

    @mini.get("/asset.jpg")
    def jpg() -> Response:
        return Response(content=large_payload, media_type="image/jpeg")

    @mini.get("/asset.jpeg")
    def jpeg() -> Response:
        return Response(content=large_payload, media_type="image/jpeg")

    @mini.get("/asset.webp")
    def webp() -> Response:
        return Response(content=large_payload, media_type="image/webp")

    @mini.get("/favicon.ico")
    def ico() -> Response:
        return Response(content=large_payload, media_type="image/x-icon")

    @mini.get("/font.woff2")
    def woff2() -> Response:
        return Response(content=large_payload, media_type="font/woff2")

    @mini.get("/api/v1/earnings/NVDA/card.png")
    def card_png() -> Response:
        return Response(content=large_payload, media_type="image/png")

    @mini.get("/api/v1/logo/AAPL")
    def logo() -> Response:
        return Response(content=large_payload, media_type="image/svg+xml")

    client = TestClient(mini)
    headers = {"Accept-Encoding": "gzip"}

    compressed = client.get("/page", headers=headers)
    assert compressed.status_code == 200
    assert compressed.headers.get("content-encoding") == "gzip"

    for bypass_path in (
        "/asset.PNG",
        "/asset.jpg",
        "/asset.jpeg",
        "/asset.webp",
        "/favicon.ico",
        "/font.woff2",
        "/api/v1/earnings/NVDA/card.png",
        "/api/v1/logo/AAPL",
    ):
        resp = client.get(bypass_path, headers=headers)
        assert resp.status_code == 200
        assert "content-encoding" not in {k.lower() for k in resp.headers}, f"Unexpected gzip on {bypass_path}"


# ---------------------------------------------------------------------------
# 2. Observability: JSON logs, configure_logging, Sentry, RequestIdMiddleware
# ---------------------------------------------------------------------------


def test_json_log_formatter_single_line_and_optional_exc_info() -> None:
    formatter = observability._JsonLogFormatter()
    token = observability.request_id_var.set("req-42")
    try:
        record = logging.LogRecord(
            name="colure.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=10,
            msg="hello %s",
            args=("world",),
            exc_info=None,
        )
        formatted = formatter.format(record)
        assert "\n" not in formatted
        data = json.loads(formatted)
        assert {"ts", "level", "logger", "message", "request_id"} == set(data.keys())
        assert data["level"] == "INFO"
        assert data["logger"] == "colure.test"
        assert data["message"] == "hello world"
        assert data["request_id"] == "req-42"

        try:
            raise RuntimeError("boom")
        except RuntimeError:
            exc_record = logging.LogRecord(
                name="colure.test",
                level=logging.ERROR,
                pathname=__file__,
                lineno=20,
                msg="failed",
                args=(),
                exc_info=sys.exc_info(),
            )
        exc_data = json.loads(formatter.format(exc_record))
        assert "RuntimeError: boom" in exc_data["exc_info"]
    finally:
        observability.request_id_var.reset(token)


def test_configure_logging_modes_and_idempotency(monkeypatch: pytest.MonkeyPatch) -> None:
    root = logging.getLogger()
    orig_handlers = list(root.handlers)
    orig_level = root.level
    try:
        root.handlers = []
        monkeypatch.delenv("LOG_FORMAT", raising=False)
        monkeypatch.setenv("LOG_LEVEL", "NOT_A_LEVEL")
        assert observability.configure_logging() == "text"
        assert root.level == logging.INFO
        assert len(root.handlers) == 1
        assert not isinstance(root.handlers[0].formatter, observability._JsonLogFormatter)

        monkeypatch.setenv("LOG_FORMAT", "JSON")
        monkeypatch.setenv("LOG_LEVEL", "DEBUG")
        assert observability.configure_logging() == "json"
        assert observability.configure_logging() == "json"
        assert root.level == logging.DEBUG
        assert len(root.handlers) == 1
        assert isinstance(root.handlers[0].formatter, observability._JsonLogFormatter)
    finally:
        root.handlers = orig_handlers
        root.setLevel(orig_level)


def test_init_sentry_if_configured(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    assert observability.init_sentry_if_configured() is False

    # Missing sentry_sdk logs warning and never crashes.
    monkeypatch.setenv("SENTRY_DSN", "https://public@example.ingest.sentry.io/1")
    real_import = builtins.__import__

    def fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "sentry_sdk":
            raise ImportError("No module named 'sentry_sdk'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    monkeypatch.delitem(sys.modules, "sentry_sdk", raising=False)
    with caplog.at_level(logging.WARNING):
        assert observability.init_sentry_if_configured() is False
    assert "sentry_sdk is not installed" in caplog.text

    # Present sentry_sdk initializes with send_default_pii=False and parsed sample rate.
    monkeypatch.setattr(builtins, "__import__", real_import)
    captured: dict[str, Any] = {}
    fake_sentry = SimpleNamespace(init=lambda **kw: captured.update(kw))
    monkeypatch.setitem(sys.modules, "sentry_sdk", fake_sentry)
    monkeypatch.setenv("SENTRY_TRACES_SAMPLE_RATE", "0.2")
    assert observability.init_sentry_if_configured() is True
    assert captured == {
        "dsn": "https://public@example.ingest.sentry.io/1",
        "traces_sample_rate": 0.2,
        "send_default_pii": False,
    }

    # Invalid sample rate falls back to 0.05.
    captured.clear()
    monkeypatch.setenv("SENTRY_TRACES_SAMPLE_RATE", "invalid")
    assert observability.init_sentry_if_configured() is True
    assert captured["traces_sample_rate"] == 0.05


def test_request_id_middleware_propagation_sanitization_and_metrics() -> None:
    mini = FastAPI()
    mini.add_middleware(observability.RequestIdMiddleware)

    @mini.get("/ok")
    def ok() -> dict[str, str]:
        return {"rid": observability.request_id_var.get()}

    @mini.get("/preset")
    def preset() -> Response:
        return Response(content="ok", headers={"X-Request-ID": "upstream-id"})

    @mini.get("/fail")
    def fail() -> Response:
        return Response(content="err", status_code=503)

    @mini.get("/boom")
    def boom() -> Response:
        raise RuntimeError("unhandled")

    client = TestClient(mini, raise_server_exceptions=False)
    before = observability.get_request_metrics()

    r_gen = client.get("/ok")
    assert r_gen.status_code == 200
    gen_id = r_gen.headers["x-request-id"]
    assert re.fullmatch(r"[0-9a-f]{12}", gen_id)
    assert r_gen.json()["rid"] == gen_id
    assert observability.request_id_var.get() == "-"

    r_valid = client.get("/ok", headers={"X-Request-ID": "abc_DEF-123"})
    assert r_valid.headers["x-request-id"] == "abc_DEF-123"
    assert r_valid.json()["rid"] == "abc_DEF-123"

    r_long = client.get("/ok", headers={"X-Request-ID": "a" * 80})
    assert r_long.headers["x-request-id"] == "a" * 64

    r_bad = client.get("/ok", headers={"X-Request-ID": "bad id!@#"})
    assert re.fullmatch(r"[0-9a-f]{12}", r_bad.headers["x-request-id"])

    r_preset = client.get("/preset", headers={"X-Request-ID": "caller-1"})
    assert r_preset.headers["x-request-id"] == "upstream-id"

    r_fail = client.get("/fail")
    assert r_fail.status_code == 503

    r_boom = client.get("/boom")
    assert r_boom.status_code == 500

    after = observability.get_request_metrics()
    assert after["total_requests"] - before["total_requests"] == 7
    assert after["errors_5xx"] - before["errors_5xx"] == 2
    assert isinstance(observability.get_uptime_seconds(), int)
    assert observability.get_uptime_seconds() >= 0


# ---------------------------------------------------------------------------
# 3. SQLiteCache stats, syncer pending_count, and HealthResponse model
# ---------------------------------------------------------------------------


def test_sqlite_cache_get_stats_and_pending_count(tmp_path: Path) -> None:
    cache = SQLiteCache(tmp_path / "cache.db", database_url="")
    assert cache.get_stats() == {
        "hits": 0,
        "stale_hits": 0,
        "misses": 0,
        "writes": 0,
        "hit_rate_pct": None,
        "remote_enabled": False,
        "pending_remote_ops": 0,
    }

    assert cache.get_with_meta("missing") == (None, False)
    cache.set("fresh", {"ok": True}, ttl_seconds=60)
    assert cache.get_with_meta("fresh") == ({"ok": True}, False)

    # Mark an entry stale and insert a corrupt JSON entry.
    cache.set("old", {"ok": "stale"}, ttl_seconds=60)
    with cache._connect() as conn:
        conn.execute("UPDATE api_cache SET expires_at = 1.0 WHERE cache_key = 'old'")
        conn.execute(
            "INSERT INTO api_cache (cache_key, payload, expires_at, updated_at) VALUES ('corrupt', '{bad', 9999999999, 1.0)"
        )
        conn.commit()

    assert cache.get_with_meta("old") == ({"ok": "stale"}, True)
    assert cache.get_with_meta("corrupt") == (None, False)

    stats = cache.get_stats()
    assert stats["writes"] == 2
    assert stats["hits"] == 1
    assert stats["stale_hits"] == 1
    assert stats["misses"] == 2
    assert stats["hit_rate_pct"] == 50.0
    assert stats["remote_enabled"] is False
    assert stats["pending_remote_ops"] == 0

    syncer = _PostgresCacheSyncer("postgresql://user:pass@localhost/db", connect_fn=lambda: None)
    assert syncer.pending_count == 0
    syncer._pending["k1"] = ("delete",)
    syncer._pending["k2"] = ("delete",)
    assert syncer.pending_count == 2

    remote_cache = SQLiteCache(
        tmp_path / "remote.db",
        database_url="postgresql://user:pass@localhost/db",
        remote_connect_fn=lambda: None,
    )
    assert remote_cache._remote_syncer is not None
    remote_cache._remote_syncer._pending["queued"] = ("delete",)
    remote_stats = remote_cache.get_stats()
    assert remote_stats["remote_enabled"] is True
    assert remote_stats["pending_remote_ops"] == 1


def test_health_response_additive_defaults() -> None:
    model = HealthResponse(version="1.2.3")
    assert model.status == "ok"
    assert model.rust_engine is False
    assert model.uptime_seconds == 0
    assert model.warmup_phase == "idle"
    assert model.warmup_ready is False
    assert model.cache_backend == "sqlite"
    assert model.cache_hit_rate_pct is None

    pg_model = HealthResponse(
        version="1.2.3",
        rust_engine=True,
        uptime_seconds=42,
        warmup_phase="ready",
        warmup_ready=True,
        cache_backend="sqlite+postgres",
        cache_hit_rate_pct=91.4,
    )
    assert pg_model.cache_backend == "sqlite+postgres"
    assert pg_model.cache_hit_rate_pct == 91.4


# ---------------------------------------------------------------------------
# 4. PWA manifest, PNG icons, and Service Worker static checks
# ---------------------------------------------------------------------------


def test_pwa_manifest_icons_and_service_worker() -> None:
    manifest_path = STATIC_DIR / "manifest.webmanifest"
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["name"] == "Colure — Institutional Earnings & Macro Analytics"
    assert manifest["short_name"] == "Colure"
    assert manifest["start_url"] == "/"
    assert manifest["scope"] == "/"
    assert manifest["display"] == "standalone"
    assert manifest["background_color"] == "#F6F8FB"
    assert manifest["theme_color"] == "#0F172A"
    icons_by_size = {icon["sizes"]: icon for icon in manifest["icons"]}
    assert icons_by_size["192x192"] == {
        "src": "/static/icons/icon-192.png",
        "sizes": "192x192",
        "type": "image/png",
        "purpose": "any maskable",
    }
    assert icons_by_size["512x512"] == {
        "src": "/static/icons/icon-512.png",
        "sizes": "512x512",
        "type": "image/png",
        "purpose": "any maskable",
    }

    expected_icons = {
        "apple-touch-icon.png": (180, 180),
        "icon-192.png": (192, 192),
        "icon-512.png": (512, 512),
    }
    for filename, expected_size in expected_icons.items():
        icon_path = STATIC_DIR / "icons" / filename
        assert icon_path.is_file(), f"Missing icon {icon_path}"
        with Image.open(icon_path) as img:
            assert img.format == "PNG"
            assert img.size == expected_size

    sw_path = STATIC_DIR / "sw.js"
    assert sw_path.is_file()
    assert not (STATIC_DIR / "js" / "sw.js").exists()
    sw_src = sw_path.read_text(encoding="utf-8")
    assert 'CACHE_VERSION = "colure-shell-v1"' in sw_src
    assert "skipWaiting" in sw_src
    assert "clients.claim" in sw_src
    for excluded in ("/api/v1/", "/health"):
        assert excluded in sw_src
    assert "/static/bundle.css" in sw_src
    assert "/static/icons/" in sw_src
    assert "/static/js/" in sw_src
    assert "/static/app.js" in sw_src
    assert "CatalystTerminal" not in sw_src
    assert "catalyst-terminal.local" not in sw_src


# ---------------------------------------------------------------------------
# 5. HTTP integration tests (run after Wave 2 wires main.py)
# ---------------------------------------------------------------------------


def test_integration_bundle_css_route() -> None:
    from app.main import app

    client = TestClient(app)
    resp = client.get("/static/bundle.css")
    assert resp.status_code == 200
    assert "text/css" in resp.headers.get("content-type", "")
    assert "--bg-base" in resp.text


def test_integration_gzip_on_root_and_bypass_on_icon() -> None:
    from app.main import app

    client = TestClient(app)
    root_resp = client.get("/", headers={"Accept-Encoding": "gzip"})
    assert root_resp.status_code == 200
    assert root_resp.headers.get("content-encoding") == "gzip"

    icon_resp = client.get("/static/icons/icon-512.png", headers={"Accept-Encoding": "gzip"})
    assert icon_resp.status_code == 200
    assert "content-encoding" not in {k.lower() for k in icon_resp.headers}


def test_integration_pwa_routes() -> None:
    from app.main import app

    client = TestClient(app)
    manifest_resp = client.get("/manifest.webmanifest")
    assert manifest_resp.status_code == 200
    assert manifest_resp.json()["short_name"] == "Colure"

    sw_resp = client.get("/sw.js")
    assert sw_resp.status_code == 200
    assert "colure-shell-v1" in sw_resp.text

    for icon in ("apple-touch-icon.png", "icon-192.png", "icon-512.png"):
        icon_resp = client.get(f"/static/icons/{icon}")
        assert icon_resp.status_code == 200
        assert icon_resp.headers.get("content-type", "").startswith("image/png")


def test_integration_health_extended_fields() -> None:
    from app.main import app

    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert "x-request-id" in {k.lower() for k in resp.headers}
    body = resp.json()
    assert body["status"] == "ok"
    for field in (
        "uptime_seconds",
        "warmup_phase",
        "warmup_ready",
        "cache_backend",
        "cache_hit_rate_pct",
    ):
        assert field in body


# ---------------------------------------------------------------------------
# 6. Speed optimizations: SQLite pooling/batching, Radar snapshot cache,
#    pre-gzipped bundle.css, HTML ETag/304, and sitemap live prefixes
# ---------------------------------------------------------------------------


def test_sqlite_cache_pooling_batch_reads_and_mutation_version(tmp_path: Path) -> None:
    cache = SQLiteCache(tmp_path / "opt.sqlite3", database_url="")
    try:
        conn1 = cache._connect()
        conn2 = cache._connect()
        assert conn1 is conn2

        v0 = cache.mutation_version
        cache.set("alpha:1", {"v": 1}, ttl_seconds=60)
        cache.set("alpha:2", {"v": 2}, ttl_seconds=60)
        cache.set("beta:1", {"v": 3}, ttl_seconds=60)
        assert cache.mutation_version > v0

        # Mark alpha:2 stale
        with cache._connect() as conn:
            conn.execute("UPDATE api_cache SET expires_at = 1.0 WHERE cache_key = 'alpha:2'")
            conn.commit()

        many_fresh = cache.get_many(["alpha:1", "alpha:2", "missing"], allow_stale=False)
        assert list(many_fresh.keys()) == ["alpha:1"]
        assert many_fresh["alpha:1"] == ({"v": 1}, False)

        many_stale = cache.get_many(["alpha:1", "alpha:2"], allow_stale=True)
        assert set(many_stale.keys()) == {"alpha:1", "alpha:2"}
        assert many_stale["alpha:2"] == ({"v": 2}, True)

        by_pref = cache.get_by_prefix("alpha:", allow_stale=True)
        assert set(by_pref.keys()) == {"alpha:1", "alpha:2"}

        v1 = cache.mutation_version
        cache.delete("beta:1")
        assert cache.mutation_version > v1
    finally:
        cache.close()


def test_radar_snapshot_cache_hit_and_mutation_invalidation(tmp_path: Path) -> None:
    from app.services.earnings_service import EarningsService
    from app.services.macro_service import MacroService
    from app.services.radar_service import RadarService

    e_cache = SQLiteCache(tmp_path / "e.sqlite3", database_url="")
    m_cache = SQLiteCache(tmp_path / "m.sqlite3", database_url="")
    try:
        e_svc = EarningsService(cache=e_cache)
        m_svc = MacroService(cache=m_cache)
        radar_svc = RadarService(earnings_service=e_svc, macro_service=m_svc)

        call_count = 0
        orig_collect = radar_svc._collect_cached_reports

        def _counting_collect(quarters: int):
            nonlocal call_count
            call_count += 1
            return orig_collect(quarters)

        radar_svc._collect_cached_reports = _counting_collect  # type: ignore[method-assign]

        r1 = radar_svc.get_radar(window_days=14, quarters=12, scorecard_days=45)
        r1.warming_up = True  # Mutating returned copy must not pollute cache
        r2 = radar_svc.get_radar(window_days=14, quarters=12, scorecard_days=45)
        assert call_count == 1
        assert r2.warming_up is False

        # Mutating underlying cache invalidates snapshot automatically
        e_cache.set("dummy:inv", {"ok": True}, ttl_seconds=60)
        radar_svc.get_radar(window_days=14, quarters=12, scorecard_days=45)
        assert call_count == 2
    finally:
        e_cache.close()
        m_cache.close()


def test_bundle_css_pre_gzip_and_html_etag_304() -> None:
    import gzip
    from app.main import app

    client = TestClient(app)

    css_resp = client.get("/static/bundle.css", headers={"Accept-Encoding": "gzip"})
    assert css_resp.status_code == 200
    assert css_resp.headers.get("content-encoding") == "gzip"
    assert "accept-encoding" in css_resp.headers.get("vary", "").lower()
    raw_css, css_hash = assets.get_bundled_css(STATIC_DIR)
    assert css_resp.text == raw_css
    assert css_resp.headers.get("etag") == f'"{css_hash}"'
    # Verify pre-gzipped cache returns valid single-layer gzip bytes
    gz_bytes, gz_hash = assets.get_bundled_css_gzip(STATIC_DIR)
    assert gz_hash == css_hash
    assert gzip.decompress(gz_bytes).decode("utf-8") == raw_css

    html_resp = client.get("/")
    assert html_resp.status_code == 200
    etag = html_resp.headers.get("etag")
    assert etag and etag.startswith('W/"')

    not_mod = client.get("/", headers={"If-None-Match": etag})
    assert not_mod.status_code == 304
    assert not_mod.headers.get("etag") == etag


def test_sitemap_collects_live_and_legacy_cache_prefixes(tmp_path: Path) -> None:
    from app.services.seo import collect_sitemap_tickers

    cache = SQLiteCache(tmp_path / "seo.sqlite3", database_url="")
    try:
        cache.set("upcoming:d60:w100", {"items": [{"ticker": "UPNEW"}]}, ttl_seconds=60)
        cache.set("earnings:upcoming:60", {"items": [{"ticker": "UPOLD"}]}, ttl_seconds=60)
        cache.set("cal_day:2026-12-28", {"items": [{"ticker": "CALNEW"}]}, ttl_seconds=60)
        cache.set("calendar:nasdaq:2026-12-28", {"items": [{"ticker": "CALOLD"}]}, ttl_seconds=60)

        tickers = set(collect_sitemap_tickers(cache, max_tickers=480))
        assert {"UPNEW", "UPOLD", "CALNEW", "CALOLD"}.issubset(tickers)
    finally:
        cache.close()


# ---------------------------------------------------------------------------
# 7. Geo-language defaulting via Cloudflare CF-IPCountry + locale fallback
# ---------------------------------------------------------------------------


def test_spa_geo_lang_cf_ipcountry_and_etag_isolation() -> None:
    from app.main import app

    client = TestClient(app)

    r_tr = client.get("/", headers={"CF-IPCountry": "TR"})
    assert r_tr.status_code == 200
    assert '<html lang="tr" data-theme="light" data-geo-lang="tr">' in r_tr.text
    assert "cf-ipcountry" in r_tr.headers.get("vary", "").lower()
    etag_tr = r_tr.headers.get("etag")
    assert etag_tr

    r_us = client.get("/", headers={"CF-IPCountry": "US"})
    assert r_us.status_code == 200
    assert '<html lang="en" data-theme="light" data-geo-lang="en">' in r_us.text
    assert "cf-ipcountry" in r_us.headers.get("vary", "").lower()
    etag_us = r_us.headers.get("etag")
    assert etag_us and etag_us != etag_tr

    # Conditional 304 respects per-geo ETag and preserves Vary
    nm_tr = client.get("/", headers={"CF-IPCountry": "TR", "If-None-Match": etag_tr})
    assert nm_tr.status_code == 304
    assert "cf-ipcountry" in nm_tr.headers.get("vary", "").lower()

    nm_us = client.get("/", headers={"CF-IPCountry": "US", "If-None-Match": etag_us})
    assert nm_us.status_code == 304
    assert "cf-ipcountry" in nm_us.headers.get("vary", "").lower()

    # Cross-geo ETag must NOT return 304
    mismatch = client.get("/", headers={"CF-IPCountry": "TR", "If-None-Match": etag_us})
    assert mismatch.status_code == 200
    assert 'data-geo-lang="tr"' in mismatch.text

    # No CF-IPCountry header -> omit data-geo-lang so client navigator.language fallback can run
    r_none = client.get("/")
    assert r_none.status_code == 200
    assert '<html lang="en" data-theme="light">' in r_none.text
    assert "data-geo-lang=" not in r_none.text

    # Cloudflare unknown country "XX" also leaves data-geo-lang unset
    r_xx = client.get("/", headers={"CF-IPCountry": "XX"})
    assert r_xx.status_code == 200
    assert '<html lang="en" data-theme="light">' in r_xx.text
    assert "data-geo-lang=" not in r_xx.text


def test_not_found_and_legal_pages_respect_geo_lang() -> None:
    from app.main import app

    client = TestClient(app)

    # 404 priority: ?lang= > CF-IPCountry > Accept-Language
    nf_tr_geo = client.get("/nonexistent-page", headers={"Accept": "text/html", "CF-IPCountry": "TR"})
    assert nf_tr_geo.status_code == 404
    assert '<html lang="tr">' in nf_tr_geo.text
    assert "Sayfa bulunamadı" in nf_tr_geo.text
    assert "cf-ipcountry" in nf_tr_geo.headers.get("vary", "").lower()

    nf_us_geo = client.get(
        "/nonexistent-page",
        headers={"Accept": "text/html", "CF-IPCountry": "US", "Accept-Language": "tr-TR,tr;q=0.9"},
    )
    assert nf_us_geo.status_code == 404
    assert '<html lang="en">' in nf_us_geo.text
    assert "Page not found" in nf_us_geo.text

    nf_query_override = client.get(
        "/nonexistent-page?lang=en",
        headers={"Accept": "text/html", "CF-IPCountry": "TR"},
    )
    assert nf_query_override.status_code == 404
    assert '<html lang="en">' in nf_query_override.text

    nf_accept_fallback = client.get(
        "/nonexistent-page",
        headers={"Accept": "text/html", "Accept-Language": "tr-TR,tr;q=0.9"},
    )
    assert nf_accept_fallback.status_code == 404
    assert '<html lang="tr">' in nf_accept_fallback.text

    # Standalone legal pages: ?lang= > CF-IPCountry: TR > English default
    for slug in ("/terms", "/privacy", "/cookies"):
        l_tr = client.get(slug, headers={"CF-IPCountry": "TR"})
        assert l_tr.status_code == 200
        assert 'lang="tr"' in l_tr.text
        assert "cf-ipcountry" in l_tr.headers.get("vary", "").lower()

        l_override = client.get(f"{slug}?lang=en", headers={"CF-IPCountry": "TR"})
        assert l_override.status_code == 200
        assert 'lang="en"' in l_override.text

        l_default = client.get(slug, headers={"CF-IPCountry": "DE"})
        assert l_default.status_code == 200
        assert 'lang="en"' in l_default.text


def test_i18n_js_geo_lang_and_navigator_fallback_present() -> None:
    i18n_src = (STATIC_DIR / "js" / "i18n.js").read_text(encoding="utf-8")
    assert "document.documentElement?.dataset?.geoLang" in i18n_src
    assert "navigator.languages" in i18n_src
    assert "navigator.language" in i18n_src
    assert 'navLang.startsWith("tr-")' in i18n_src
    # Check loadSavedLang order: url param -> localStorage -> geoLang -> navigator
    idx_url = i18n_src.index('params.get("lang")')
    idx_ls = i18n_src.index("localStorage.getItem(LANG_STORAGE_KEY)")
    idx_geo = i18n_src.index("dataset?.geoLang")
    idx_nav = i18n_src.index("navigator.language")
    assert idx_url < idx_ls < idx_geo < idx_nav


def test_root_icons_and_head_root_routes() -> None:
    from app.main import app

    client = TestClient(app)

    for method in ("GET", "HEAD"):
        r_fav = client.request(method, "/favicon.ico", headers={"Accept-Encoding": "gzip"})
        assert r_fav.status_code == 200
        assert r_fav.headers.get("content-type", "").startswith("image/x-icon")
        assert "public" in r_fav.headers.get("cache-control", "")
        assert "content-encoding" not in {k.lower() for k in r_fav.headers}

        for path in ("/apple-touch-icon.png", "/apple-touch-icon-precomposed.png"):
            r_icon = client.request(method, path, headers={"Accept-Encoding": "gzip"})
            assert r_icon.status_code == 200
            assert r_icon.headers.get("content-type", "").startswith("image/png")
            assert "content-encoding" not in {k.lower() for k in r_icon.headers}

    r_head = client.head("/")
    assert r_head.status_code == 200
    assert "cf-ipcountry" in r_head.headers.get("vary", "").lower()


def test_health_status_radar_and_retry_regression() -> None:
    radar_src = (STATIC_DIR / "js" / "radar.js").read_text(encoding="utf-8")
    health_src = (STATIC_DIR / "js" / "health.js").read_text(encoding="utf-8")
    app_src = (STATIC_DIR / "app.js").read_text(encoding="utf-8")

    assert 'import { markApiOnline } from "./health.js";' in radar_src
    assert "markApiOnline();" in radar_src

    assert "if (retriesLeft > 0)" in health_src
    assert "window.addEventListener(\"online\"" in health_src
    assert "visibilitychange" in health_src

    assert "checkHealth(1)" in app_src
    assert "checkHealth(0)" not in app_src


def test_calendar_export_lookup_hits_live_upcoming_and_cal_day_prefixes(tmp_path: Path) -> None:
    from datetime import date, timedelta
    from app.api.v1.calendar_export import _lookup_cached_schedule
    from app.services.earnings_service import us_market_today

    future_up = (us_market_today() + timedelta(days=14)).isoformat()
    future_cal = (us_market_today() + timedelta(days=21)).isoformat()

    cache = SQLiteCache(tmp_path / "ics.sqlite3", database_url="")
    try:
        cache.set(
            "upcoming:d60:w100",
            {
                "items": [
                    {
                        "ticker": "NVDA",
                        "earnings_date": future_up,
                        "session": "AMC",
                        "eps_estimate": 1.25,
                    }
                ]
            },
            ttl_seconds=60,
        )
        cache.set(
            f"cal_day:{future_cal}",
            {
                "items": [
                    {
                        "ticker": "ACME",
                        "earnings_date": future_cal,
                        "session": "BMO",
                        "company_name": "Acme Corp.",
                        "eps_estimate": 0.42,
                    }
                ]
            },
            ttl_seconds=60,
        )

        up_info = _lookup_cached_schedule(cache, "NVDA")
        assert up_info["earnings_date"] == date.fromisoformat(future_up)
        assert up_info["session"] == "AMC"
        assert up_info["eps_estimate"] == pytest.approx(1.25)

        cal_info = _lookup_cached_schedule(cache, "ACME")
        assert cal_info["earnings_date"] == date.fromisoformat(future_cal)
        assert cal_info["session"] == "BMO"
        assert cal_info["company_name"] == "Acme Corp."
        assert cal_info["eps_estimate"] == pytest.approx(0.42)
    finally:
        cache.close()


def test_privacy_page_discloses_cf_ipcountry_en_and_tr() -> None:
    from app.main import app

    client = TestClient(app)
    for lang in ("en", "tr"):
        resp = client.get(f"/privacy?lang={lang}")
        assert resp.status_code == 200
        assert "CF-IPCountry" in resp.text


def test_index_html_modulepreload_links_match_existing_static_modules() -> None:
    import re
    from app.main import app

    client = TestClient(app)
    resp = client.get("/")
    assert resp.status_code == 200

    hrefs = re.findall(r'<link\s+rel="modulepreload"\s+href="([^"]+)"', resp.text)
    assert len(hrefs) >= 26
    assert "/static/app.js" in hrefs
    assert "/static/js/radar.js" in hrefs
    assert "/static/js/i18n.js" in hrefs
    for href in hrefs:
        assert href.startswith("/static/"), f"Unexpected modulepreload href: {href}"
        rel = href.removeprefix("/static/")
        assert (STATIC_DIR / rel).is_file(), f"Missing preloaded static module: {href}"


def test_calendar_today_button_and_inspector_sync_regression() -> None:
    index_html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    i18n_src = (STATIC_DIR / "js" / "i18n.js").read_text(encoding="utf-8")
    cal_src = (STATIC_DIR / "js" / "calendar.js").read_text(encoding="utf-8")

    nav_start = index_html.index('<div class="cal-nav-group">')
    nav_end = index_html.index("</div>", nav_start)
    nav_group = index_html[nav_start:nav_end]
    assert 'id="calendar-today-btn"' not in nav_group
    assert 'id="calendar-today-btn" class="cal-nav-today-btn hidden"' in index_html
    assert 'data-i18n="cal.today"' in index_html

    assert '"cal.today": "Back to Today"' in i18n_src
    assert '"cal.today": "Bugüne dön"' in i18n_src
    assert '"radar.col_hit": "Exceed"' in i18n_src
    assert '"Hit > Imp"' not in i18n_src

    assert '$("calendar-today-btn")?.classList.toggle("hidden", isCurrentPeriod);' in cal_src
    assert 'state.calendarSelectedDate = "";' in cal_src
    assert "state.calendarSelectedDate < spec.startIso" in cal_src


def test_privacy_and_cookies_disclose_cloudflare_web_analytics_en_and_tr() -> None:
    from app.main import app

    client = TestClient(app)
    for slug in ("/privacy", "/cookies"):
        for lang in ("en", "tr"):
            resp = client.get(f"{slug}?lang={lang}")
            assert resp.status_code == 200
            assert "Cloudflare Web Analytics" in resp.text
            assert "Cloudflare Web Analytics is disabled" not in resp.text
            assert "Cloudflare Web Analytics kapalıdır" not in resp.text
    for lang in ("en", "tr"):
        assert "CF-IPCountry" in client.get(f"/privacy?lang={lang}").text


def test_cf_web_analytics_beacon_injection_env_gated_and_sanitized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.main import app

    client = TestClient(app)

    monkeypatch.delenv("CF_WEB_ANALYTICS_TOKEN", raising=False)
    r_off = client.get("/")
    assert r_off.status_code == 200
    assert "beacon.min.js" not in r_off.text

    monkeypatch.setenv("CF_WEB_ANALYTICS_TOKEN", "testtoken1234567890")
    expected_tag = (
        '<script defer src="https://static.cloudflareinsights.com/beacon.min.js" '
        'data-cf-beacon=\'{"token": "testtoken1234567890"}\'></script>'
    )
    for route in ("/", "/radar"):
        resp = client.get(route)
        assert resp.status_code == 200
        assert expected_tag in resp.text

    r_privacy = client.get("/privacy?lang=en")
    assert r_privacy.status_code == 200
    assert "<script" not in r_privacy.text.lower()

    monkeypatch.setenv("CF_WEB_ANALYTICS_TOKEN", 'bad"><script>alert(1)</script>')
    r_bad = client.get("/")
    assert r_bad.status_code == 200
    assert "beacon.min.js" not in r_bad.text
    assert "alert(1)" not in r_bad.text


def test_sec_company_suffix_us_holidays_and_radar_empty_window_fixes() -> None:
    from app.services.pillow_card_renderer import _clean_company_name

    assert _clean_company_name("Bank of America Corp /de/") == "Bank of America Corp"
    assert _clean_company_name("Wells Fargo & Company/Mn") == "Wells Fargo & Company"
    assert _clean_company_name("Acme Holdings /NEW/") == "Acme Holdings"
    assert _clean_company_name("Example Corp \\DE\\") == "Example Corp"
    assert _clean_company_name("Novo Nordisk A/S") == "Novo Nordisk A/S"
    assert _clean_company_name("AT&T Inc.") == "AT&T Inc."

    utils_js = (STATIC_DIR / "js" / "utils.js").read_text(encoding="utf-8")
    assert "SEC_COMPANY_SUFFIX_RE" in utils_js
    fmt_idx = utils_js.index("export function fmtCompanyName(")
    replace_idx = utils_js.index(".replace(SEC_COMPANY_SUFFIX_RE", fmt_idx)
    early_ret_idx = utils_js.index("if (/[a-zçğıöşü]/.test(trimmed)) return trimmed;", fmt_idx)
    assert replace_idx < early_ret_idx

    health_js = (STATIC_DIR / "js" / "health.js").read_text(encoding="utf-8")
    assert "export function isUsMarketHoliday(" in health_js
    assert 't("market.desc.holiday")' in health_js

    radar_js = (STATIC_DIR / "js" / "radar.js").read_text(encoding="utf-8")
    assert "${richItems.length} / ${richTotal}" in radar_js
    assert "${cheapItems.length} / ${cheapTotal}" in radar_js
    assert "radar-empty-expand-btn" in radar_js
    assert "setRadarWindow(Number(btn.dataset.expandWindow))" in radar_js
