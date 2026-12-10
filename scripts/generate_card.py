"""
CLI wrapper to generate a high-resolution (2400x1350 retina) Earnings Memory Card PNG
using the single source-of-truth `app.services.card_renderer`.

Usage:
    python scripts/generate_card.py AVGO
    python scripts/generate_card.py --from-json path/to/report.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT_DIR / "backend"))

from app.services.card_renderer import render_card_png_bytes  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Earnings Memory PNG card (v2).")
    parser.add_argument("ticker", nargs="?", help="Ticker symbol (e.g. AVGO)")
    parser.add_argument("--from-json", type=Path, help="Render directly from an existing report JSON file")
    parser.add_argument("--quarters", type=int, default=12)
    parser.add_argument("--out", type=Path, help="Output PNG path")
    args = parser.parse_args()

    if args.from_json:
        report = json.loads(args.from_json.read_text(encoding="utf-8"))
    elif args.ticker:
        from app.services.earnings_service import EarningsService

        report = EarningsService().get_earnings_report(args.ticker, quarters=args.quarters).model_dump()
    else:
        parser.error("Provide either a ticker or --from-json")

    out_path = args.out or (ROOT_DIR / "cards" / f"{report['ticker']}_earnings_card.png")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    png_bytes = render_card_png_bytes(report)
    out_path.write_bytes(png_bytes)
    print(f"Saved v2 card: {out_path} ({len(png_bytes):,} bytes)")


if __name__ == "__main__":
    main()
