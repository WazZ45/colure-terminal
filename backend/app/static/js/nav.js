/* Catalyst Terminal — Decoupled Navigation Dispatcher (prevents circular module imports) */

let handlers = {
  setTab: null,
  openTicker: null,
};

export function registerNavHandlers(nextHandlers) {
  handlers = { ...handlers, ...nextHandlers };
}

export function navigateToTab(tab, options = {}) {
  if (typeof handlers.setTab === "function") {
    handlers.setTab(tab, options);
  }
}

export function openEarningsTicker(ticker, quarters, refresh = false) {
  if (typeof handlers.openTicker === "function") {
    return handlers.openTicker(ticker, quarters, refresh);
  }
  return undefined;
}
