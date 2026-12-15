/* Catalyst Terminal v3.0 — Watchlist Live Quote & Sparkline Hydrator */

import { DEFAULT_WATCH_TICKERS } from "./constants.js";
import { state } from "./state.js";
import { renderQuickWatch } from "./watchlist.js";

export async function hydrateLeaderQuotes() {
  const symbols = Array.from(new Set([...DEFAULT_WATCH_TICKERS, ...state.pinnedTickers]));
  if (!symbols.length) return;
  try {
    const params = new URLSearchParams({
      universe: "all",
      tickers: symbols.join(","),
      page: "1",
      page_size: String(Math.min(50, symbols.length + 5)),
    });
    const resp = await fetch(`/api/v1/earnings/screener?quarters=12&${params.toString()}`);
    if (!resp.ok) return;
    const data = await resp.json();
    const items = Array.isArray(data.items) ? data.items : [];
    items.forEach((it) => {
      const sym = String(it.ticker || "").toUpperCase();
      if (!sym) return;
      state.tickerQuotes[sym] = {
        spot_price: it.spot_price,
        change_pct: it.change_pct,
        company_name: it.company_name || "",
        sector: it.sector || "",
      };
    });
    renderQuickWatch();
  } catch {
    // Non-blocking decorative enhancement; keep static layout intact
  }
}
