/* Catalyst Terminal — Formula-Safe CSV Export (Earnings, Macro, Screener) */

import { t } from "./i18n.js";
import { getFilteredSortedScreenerItems } from "./screener.js";
import { state } from "./state.js";
import { isFiniteNum, showToast } from "./utils.js";

// --- RFC-4180 & Formula-Safe Client-Side CSV Export ---
export function escapeCsvCell(val) {
  if (val === null || val === undefined) return "";
  if (typeof val === "number") {
    return Number.isFinite(val) ? String(val) : "";
  }
  let str = String(val);
  if (/^[=@\t\r]/.test(str) || (/^[+-]/.test(str) && !/^[+-]?\d+(\.\d+)?%?$/.test(str))) {
    str = `'${str}`;
  }
  if (/[",\r\n]/.test(str)) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
}

export function downloadCsv(filename, headers, rows) {
  const lines = [headers.map(escapeCsvCell).join(",")];
  rows.forEach((row) => {
    lines.push(row.map(escapeCsvCell).join(","));
  });
  const csvContent = lines.join("\r\n") + "\r\n";
  const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.style.display = "none";
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function exportEarningsCsv() {
  const report = state.currentReport;
  const events = report && Array.isArray(report.events) ? report.events : [];
  if (!events.length) {
    showToast(t("toast.csv_earnings_empty"), "info");
    return;
  }
  const ticker = String(report.ticker || state.ticker).replace(/[^A-Za-z0-9._-]/g, "");
  const headers = [
    "Earnings Date",
    "Session",
    "Reaction Day",
    "EPS Est",
    "EPS Act",
    "EPS Surprise %",
    "Gap %",
    "Intraday %",
    "Day-1 %",
    "5D Drift %",
    "20D Drift %",
    "Gap Behavior",
  ];
  const rows = events.map((ev) => [
    ev.earnings_date ?? "",
    ev.session ?? "",
    ev.reaction_date ?? "",
    isFiniteNum(ev.eps_estimate) ? Number(ev.eps_estimate) : "",
    isFiniteNum(ev.eps_actual) ? Number(ev.eps_actual) : "",
    isFiniteNum(ev.eps_surprise_pct) ? Number(ev.eps_surprise_pct) : "",
    isFiniteNum(ev.gap_pct) ? Number(ev.gap_pct) : "",
    isFiniteNum(ev.intraday_pct) ? Number(ev.intraday_pct) : "",
    isFiniteNum(ev.day1_move_pct) ? Number(ev.day1_move_pct) : "",
    isFiniteNum(ev.drift_5d_pct) ? Number(ev.drift_5d_pct) : "",
    isFiniteNum(ev.drift_20d_pct) ? Number(ev.drift_20d_pct) : "",
    ev.gap_behavior ?? "",
  ]);
  downloadCsv(`${ticker}_earnings_${events.length}Q.csv`, headers, rows);
  showToast(
    rows.length === 1
      ? t("toast.csv_earnings_ok_one", { ticker })
      : t("toast.csv_earnings_ok", { ticker, count: rows.length }),
    "success"
  );
}

export function exportMacroCsv() {
  const data = state.currentMacroReport;
  const events =
    data && Array.isArray(data.events)
      ? data.events
      : data && Array.isArray(data.reactions)
      ? data.reactions
      : [];
  if (!events.length) {
    showToast(t("toast.csv_macro_empty"), "info");
    return;
  }
  const isBps = String((data && data.unit) || "").toLowerCase() === "bps" || state.macroAsset === "US10Y";
  const evName = String(state.macroEvent || "MACRO").replace(/[^A-Za-z0-9._-]/g, "");
  const assetName = String(state.macroAsset || "ASSET").replace(/[^A-Za-z0-9._-]/g, "");
  const headers = [
    "Event Date",
    "Reaction Date",
    isBps ? "Day-1 Yield Delta (bps)" : "Day-1 Move %",
    isBps ? "5D Yield Delta (bps)" : "5D Drift %",
    "Macro Value",
  ];
  const rows = events.map((ev) => [
    ev.event_date ?? "",
    ev.reaction_date ?? "",
    isFiniteNum(ev.day1_move_pct) ? Number(ev.day1_move_pct) : "",
    isFiniteNum(ev.drift_5d_pct) ? Number(ev.drift_5d_pct) : "",
    isFiniteNum(ev.fred_value) ? Number(ev.fred_value) : "",
  ]);
  downloadCsv(`${evName}_${assetName}_macro_reactions.csv`, headers, rows);
  showToast(
    rows.length === 1
      ? t("toast.csv_macro_ok_one", { event: evName, asset: assetName })
      : t("toast.csv_macro_ok", { event: evName, asset: assetName, count: rows.length }),
    "success"
  );
}

export function exportScreenerCsv() {
  const items = getFilteredSortedScreenerItems();
  if (!items.length) {
    showToast(t("toast.csv_screener_empty"), "info");
    return;
  }
  const headers = [
    "Ticker",
    "Company",
    "Sector",
    "Industry",
    "Country",
    "Market Cap ($M)",
    "Spot Price",
    "1D Change %",
    "Volume",
    "P/E Ratio",
    "P/S Ratio",
    "Next Earnings",
    "Days Until",
    "Implied Move %",
    "ATM IV %",
    "Avg Realized %",
    "Median Realized %",
    "Pricing",
    "Exceed Rate %",
    "Quarterly Rev ($M)",
    "Net Income ($M)",
    "Cash ($M)",
    "Rev YoY %",
    "Net Margin %",
    "Gross Margin %",
    "Op Margin %",
    "Rev Trend",
    "EPS Beat %",
    "Up %",
    "Follow-Thru %",
    "Intraday Style",
    "Gap-Up Fade %",
    "5D Drift %",
    "20D Drift %",
    "Straddle Daily Theta",
  ];
  const rows = items.map((item) => [
    item.ticker ?? "",
    item.company_name ?? "",
    item.sector ?? "Other",
    item.industry ?? "",
    item.country ?? "",
    isFiniteNum(item.market_cap_musd) ? Number(item.market_cap_musd) : "",
    isFiniteNum(item.spot_price) ? Number(item.spot_price) : "",
    isFiniteNum(item.change_pct) ? Number(item.change_pct) : "",
    isFiniteNum(item.volume) ? Number(item.volume) : "",
    isFiniteNum(item.pe_ratio) ? Number(item.pe_ratio) : "",
    isFiniteNum(item.ps_ratio) ? Number(item.ps_ratio) : "",
    item.next_earnings_date ?? "",
    isFiniteNum(item.days_until_earnings) ? Number(item.days_until_earnings) : "",
    isFiniteNum(item.implied_move_pct) ? Number(item.implied_move_pct) : "",
    isFiniteNum(item.atm_iv_pct) ? Number(item.atm_iv_pct) : "",
    isFiniteNum(item.avg_realized_move_pct) ? Number(item.avg_realized_move_pct) : "",
    isFiniteNum(item.median_realized_move_pct) ? Number(item.median_realized_move_pct) : "",
    item.valuation_vs_history ?? "",
    isFiniteNum(item.exceed_rate_pct) ? Number(item.exceed_rate_pct) : "",
    isFiniteNum(item.latest_revenue_musd) ? Number(item.latest_revenue_musd) : "",
    isFiniteNum(item.net_income_musd) ? Number(item.net_income_musd) : "",
    isFiniteNum(item.cash_musd) ? Number(item.cash_musd) : "",
    isFiniteNum(item.revenue_yoy_pct) ? Number(item.revenue_yoy_pct) : "",
    isFiniteNum(item.net_margin_pct) ? Number(item.net_margin_pct) : "",
    isFiniteNum(item.gross_margin_pct) ? Number(item.gross_margin_pct) : "",
    isFiniteNum(item.operating_margin_pct) ? Number(item.operating_margin_pct) : "",
    item.revenue_trend ?? "",
    isFiniteNum(item.eps_beat_rate_pct) ? Number(item.eps_beat_rate_pct) : "",
    isFiniteNum(item.up_rate_pct) ? Number(item.up_rate_pct) : "",
    isFiniteNum(item.follow_through_pct) ? Number(item.follow_through_pct) : "",
    item.intraday_style ?? "",
    isFiniteNum(item.gap_up_fade_rate_pct) ? Number(item.gap_up_fade_rate_pct) : "",
    isFiniteNum(item.avg_drift_5d_pct) ? Number(item.avg_drift_5d_pct) : "",
    isFiniteNum(item.avg_drift_20d_pct) ? Number(item.avg_drift_20d_pct) : "",
    isFiniteNum(item.straddle_theta_daily) ? Number(item.straddle_theta_daily) : "",
  ]);
  const univ = state.screenerUniverse || "all";
  const filename =
    univ === "catalyst"
      ? `catalyst_screener_catalyst_${state.screenerMeta.quarters || state.quarters}Q.csv`
      : univ === "watchlist"
      ? "catalyst_screener_watchlist.csv"
      : "catalyst_screener_us_equities.csv";
  downloadCsv(filename, headers, rows);
  showToast(
    rows.length === 1 ? t("toast.csv_screener_ok_one") : t("toast.csv_screener_ok", { count: rows.length }),
    "success"
  );
}

export function exportWatchlistCsv() {
  const summary = state.watchlistSummary;
  const items = summary && Array.isArray(summary.items) ? summary.items : [];
  if (!items.length) {
    showToast(t("toast.csv_watchlist_empty"), "info");
    return;
  }
  const headers = [
    "Ticker",
    "Company",
    "Sector",
    "Spot Price",
    "1D Change %",
    "Market Cap ($M)",
    "Next Earnings",
    "Session",
    "Days Until",
    "Implied Move %",
    "Avg Realized %",
    "Median Realized %",
    "Implied/Realized Ratio",
    "Beat Rate %",
    "5D Drift %",
    "Thesis Note",
  ];
  const rows = items.map((item) => [
    item.ticker ?? "",
    item.company_name ?? "",
    item.sector ?? "",
    isFiniteNum(item.spot_price) ? Number(item.spot_price) : "",
    isFiniteNum(item.change_pct) ? Number(item.change_pct) : "",
    isFiniteNum(item.market_cap_musd) ? Number(item.market_cap_musd) : "",
    item.next_earnings_date ?? "",
    item.next_earnings_session ?? "",
    isFiniteNum(item.days_until_earnings) ? Number(item.days_until_earnings) : "",
    isFiniteNum(item.implied_move_pct) ? Number(item.implied_move_pct) : "",
    isFiniteNum(item.avg_realized_move_pct) ? Number(item.avg_realized_move_pct) : "",
    isFiniteNum(item.median_realized_move_pct) ? Number(item.median_realized_move_pct) : "",
    isFiniteNum(item.implied_vs_realized_ratio) ? Number(item.implied_vs_realized_ratio) : "",
    isFiniteNum(item.beat_rate_pct) ? Number(item.beat_rate_pct) : "",
    isFiniteNum(item.avg_drift_5d_pct) ? Number(item.avg_drift_5d_pct) : "",
    item.note ?? "",
  ]);
  const rawName = (summary.watchlist && summary.watchlist.name) || "quick_watch";
  const slug = String(rawName)
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 40) || "watchlist";
  downloadCsv(`catalyst_watchlist_${slug}.csv`, headers, rows);
  showToast(
    rows.length === 1 ? t("toast.csv_watchlist_ok_one") : t("toast.csv_watchlist_ok", { count: rows.length }),
    "success"
  );
}
