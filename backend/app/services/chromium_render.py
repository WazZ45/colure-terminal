"""Shared headless Chromium/Edge HTML-to-PNG screenshot helper."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import Any


def render_html_to_png_chromium(
    *,
    browser: Path,
    html_content: str,
    temp_prefix: str,
    html_filename: str,
    png_filename: str,
    label: str,
    timeout_seconds: float = 30.0,
    run_fn: Any = subprocess.run,
) -> bytes:
    """Render self-contained 1200x675 HTML to 2x retina PNG bytes via headless Chromium/Edge."""
    # Lazy import avoids circular dependency with card_renderer while preserving its exact exception class.
    from app.services.card_renderer import CardRenderError

    with tempfile.TemporaryDirectory(prefix=temp_prefix) as tmp_dir:
        tmp = Path(tmp_dir)
        html_file = tmp / html_filename
        out_png = tmp / png_filename
        profile_dir = tmp / "browser_profile"
        profile_dir.mkdir(parents=True, exist_ok=True)
        html_file.write_text(html_content, encoding="utf-8")

        cmd = [
            str(browser),
            "--headless=new",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--hide-scrollbars",
            "--virtual-time-budget=2500",
            "--force-device-scale-factor=2",
            "--window-size=1200,675",
            f"--user-data-dir={profile_dir}",
            f"--screenshot={out_png.resolve()}",
            html_file.resolve().as_uri(),
        ]

        try:
            completed = run_fn(
                cmd,
                capture_output=True,
                timeout=timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise CardRenderError(
                f"Headless browser timed out after {timeout_seconds:.0f}s while rendering {label}."
            ) from exc
        except OSError as exc:
            raise CardRenderError(f"Failed to launch headless browser: {exc}") from exc

        if completed.returncode != 0:
            stderr_preview = completed.stderr.decode("utf-8", errors="replace").strip()[:300]
            raise CardRenderError(
                f"Headless browser exited with code {completed.returncode}: {stderr_preview}"
            )

        if not out_png.exists() or out_png.stat().st_size == 0:
            raise CardRenderError("Headless browser completed but produced no PNG output.")

        return out_png.read_bytes()
