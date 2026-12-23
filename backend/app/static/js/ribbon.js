/* Catalyst Terminal v3.0 — Watchlist Live Quote & Sparkline Hydrator */

import { DEFAULT_WATCH_TICKERS } from "./constants.js";
import { state } from "./state.js";
import { renderQuickWatch } from "./watchlist.js";

const RIBBON_MAX_RETRIES = 3;
const RIBBON_RETRY_MS = 5000;
let ribbonRetryTimer = null;

export async function hydrateLeaderQuotes(attempt = 0) {
  if (ribbonRetryTimer) {
    clearTimeout(ribbonRetryTimer);
    ribbonRetryTimer = null;
  }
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
    let hasSpotPrice = false;
    items.forEach((it) => {
      const sym = String(it.ticker || "").toUpperCase();
      if (!sym) return;
      if (it.spot_price !== null && it.spot_price !== undefined && Number(it.spot_price) > 0) {
        hasSpotPrice = true;
      }
      state.tickerQuotes[sym] = {
        spot_price: it.spot_price,
        change_pct: it.change_pct,
        company_name: it.company_name || "",
        sector: it.sector || "",
      };
    });
    renderQuickWatch();
    if ((!items.length || !hasSpotPrice) && attempt < RIBBON_MAX_RETRIES) {
      ribbonRetryTimer = setTimeout(() => {
        ribbonRetryTimer = null;
        hydrateLeaderQuotes(attempt + 1);
      }, RIBBON_RETRY_MS);
    }
  } catch {
    // Non-blocking decorative enhancement; keep static layout intact
  }
}
