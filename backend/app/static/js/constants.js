/* Catalyst Terminal — Domain Constants & Symbol Validators */

export const VALID_TABS = new Set(["radar", "earnings", "macro", "screener", "calendar", "watchlist"]);

export const VALID_RADAR_WINDOWS = new Set(["7", "14", "30", "60", "0"]);

export const VALID_LANGS = new Set(["en", "tr"]);

export const LANG_STORAGE_KEY = "catalyst_lang";

export const VALID_THEMES = new Set(["light", "dark"]);

export const THEME_STORAGE_KEY = "catalyst_theme";

export const RIBBON_TICKERS = ["NVDA", "AAPL", "MSFT", "META", "TSLA", "AVGO", "AMZN", "AMD"];

export const VALID_MACRO_EVENTS = new Set(["FOMC", "CPI", "NFP", "PCE"]);

export const VALID_MACRO_ASSETS = new Set(["SPY", "QQQ", "DIA", "TLT", "GLD", "IWM", "US10Y"]);

export const DEFAULT_WATCH_TICKERS = ["NVDA", "AVGO", "AAPL", "MSFT", "META", "AMZN", "TSLA", "ORCL", "AMD", "NFLX"];

export const DEFAULT_WATCH_SET = new Set(DEFAULT_WATCH_TICKERS);

export const PINNED_STORAGE_KEY = "catalyst_pinned_tickers";

// --- BoardUI Micro-Chart Helpers (Sparklines & Progress Gauges) ---
export const PRO_METRICS_STORAGE_KEY = "catalyst_pro_metrics_open";

export const VALID_TICKER_RE = /^[A-Z0-9][A-Z0-9.\-]{0,9}$/;

export const MACRO_CUSTOM_TICKER_RE = /^[A-Z][A-Z0-9.\-]{0,9}$/;

export const SIM_RISK_FREE_RATE = 0.045;

export function isValidTickerSymbol(sym) {
  return VALID_TICKER_RE.test(sym) && !sym.includes("..");
}

export function isValidCustomMacroAsset(sym) {
  return MACRO_CUSTOM_TICKER_RE.test(sym) && !sym.includes("..");
}

export function isValidStrictTicker(sym) {
  return MACRO_CUSTOM_TICKER_RE.test(sym) && !sym.includes("..");
}

export const VALID_SCREENER_FILTERS = new Set([
  "all",
  "mega_cap",
  "high_growth",
  "value_pe",
  "high_margin",
  "upcoming_14d",
  "rich",
  "fair",
  "cheap",
  "momentum",
  "mean-rev",
]);

export const VALID_SCREENER_UNIVERSES = new Set(["all", "catalyst", "watchlist"]);

export const VALID_SCREENER_SECTORS = new Set([
  "Tech & AI",
  "Semis",
  "Software",
  "Financials",
  "Healthcare",
  "Consumer",
  "Energy & Ind",
  "Fintech & Growth",
  "Other",
]);

export const VALID_SCREENER_COUNTRIES = new Set(["us", "non_us", "China", "Canada", "Israel", "United Kingdom"]);

export const VALID_SCREENER_WINDOWS = new Set(["7", "14", "30", "60"]);

export const VALID_SCREENER_IMPLIED = new Set(["5", "8", "10"]);

export const VALID_SCREENER_BEAT = new Set(["75", "90", "100"]);

export const VALID_SCREENER_MCAPS = new Set(["mega", "large", "mid", "small", "gt50", "gt100"]);

export const VALID_SCREENER_PRICES = new Set(["u20", "u50", "50_200", "o100", "o200", "o500"]);

export const VALID_SCREENER_CHGS = new Set(["up", "up3", "up5", "dn", "dn3", "dn5"]);

export const VALID_SCREENER_VOLS = new Set(["500k", "1m", "5m", "10m"]);

export const VALID_SCREENER_PES = new Set(["u15", "u20", "u25", "15_30", "o30", "o50"]);

export const VALID_SCREENER_PSS = new Set(["u2", "u5", "u10", "o10"]);

export const VALID_SCREENER_YOY = new Set(["pos", "10", "20", "40", "neg"]);

export const VALID_SCREENER_NET_MARGINS = new Set(["pos", "10", "20", "30", "neg"]);

export const VALID_SCREENER_GROSS_MARGINS = new Set(["40", "60", "75", "lt30"]);

export const VALID_SCREENER_OP_MARGINS = new Set(["pos", "15", "25", "40", "neg"]);

export const VALID_SCREENER_TRENDS = new Set(["Expanding", "Stable", "Contracting"]);

export const VALID_SCREENER_IV = new Set(["low", "mid", "high", "extreme"]);

export const VALID_SCREENER_DRIFT = new Set(["pos", "strong", "neg"]);

export const VALID_SCREENER_VIEWS = new Set(["overview", "valuation", "fundamentals", "options", "behavior"]);

export const VALID_SCREENER_CATS = new Set(["all", "profile", "fundamentals", "catalyst"]);

export const VALID_SCREENER_SORT_KEYS = new Set([
  "ticker",
  "market_cap_musd",
  "spot_price",
  "change_pct",
  "volume",
  "pe_ratio",
  "ps_ratio",
  "days_until_earnings",
  "implied_move_pct",
  "avg_realized_move_pct",
  "valuation_vs_history",
  "eps_beat_rate_pct",
  "up_rate_pct",
  "exceed_rate_pct",
  "atm_iv_pct",
  "follow_through_pct",
  "gap_up_fade_rate_pct",
  "avg_drift_5d_pct",
  "avg_drift_20d_pct",
  "straddle_theta_daily",
  "latest_revenue_musd",
  "net_income_musd",
  "cash_musd",
  "revenue_yoy_pct",
  "net_margin_pct",
  "gross_margin_pct",
  "operating_margin_pct",
  "revenue_trend",
]);

export const SCREENER_DEFAULT_ASC_KEYS = new Set(["ticker", "days_until_earnings", "straddle_theta_daily", "pe_ratio", "ps_ratio"]);
