/* Catalyst Terminal v2 — Institutional Vanilla JS Frontend (Zero Build) */

(function () {
  "use strict";

  const VALID_TABS = new Set(["earnings", "macro", "screener"]);
  const VALID_MACRO_EVENTS = new Set(["FOMC", "CPI", "NFP", "PCE"]);
  const VALID_MACRO_ASSETS = new Set(["SPY", "QQQ", "DIA", "TLT", "GLD", "IWM", "US10Y"]);
  const DEFAULT_WATCH_TICKERS = ["NVDA", "AVGO", "AAPL", "MSFT", "META", "AMZN", "TSLA", "ORCL", "AMD", "NFLX"];
  const DEFAULT_WATCH_SET = new Set(DEFAULT_WATCH_TICKERS);
  const PINNED_STORAGE_KEY = "catalyst_pinned_tickers";
  const VALID_TICKER_RE = /^[A-Z0-9][A-Z0-9.\-]{0,9}$/;
  const MACRO_CUSTOM_TICKER_RE = /^[A-Z][A-Z0-9.\-]{0,9}$/;
  const SIM_RISK_FREE_RATE = 0.045;

  function isValidTickerSymbol(sym) {
    return VALID_TICKER_RE.test(sym) && !sym.includes("..");
  }

  function isValidCustomMacroAsset(sym) {
    return MACRO_CUSTOM_TICKER_RE.test(sym) && !sym.includes("..");
  }

  function isValidStrictTicker(sym) {
    return MACRO_CUSTOM_TICKER_RE.test(sym) && !sym.includes("..");
  }

  const VALID_SCREENER_FILTERS = new Set(["all", "rich", "fair", "cheap", "momentum", "mean-rev"]);
  const VALID_SCREENER_SECTORS = new Set([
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
  const VALID_SCREENER_WINDOWS = new Set(["7", "14", "30", "60"]);
  const VALID_SCREENER_IMPLIED = new Set(["5", "8", "10"]);
  const VALID_SCREENER_BEAT = new Set(["75", "90"]);
  const VALID_SCREENER_SORT_KEYS = new Set([
    "ticker",
    "spot_price",
    "days_until_earnings",
    "implied_move_pct",
    "avg_realized_move_pct",
    "valuation_vs_history",
    "eps_beat_rate_pct",
    "up_rate_pct",
    "follow_through_pct",
    "avg_drift_5d_pct",
    "straddle_theta_daily",
  ]);
  const SCREENER_DEFAULT_ASC_KEYS = new Set(["ticker", "days_until_earnings", "straddle_theta_daily"]);

  const state = {
    activeTab: "earnings",
    ticker: "NVDA",
    quarters: 12,
    chartMetric: "day1_move_pct",
    currentReport: null,
    earningsLoading: false,
    earningsLoadedOnce: false,
    earningsLoadedQuarters: null,
    currentFundamentals: null,
    upcomingItems: [],
    macroEvent: "FOMC",
    macroAsset: "SPY",
    macroVixMin: "",
    macroVixMax: "",
    currentMacroReport: null,
    macroLoading: false,
    macroLoadedOnce: false,
    lastMacroQueryKey: "",
    screenerItems: [],
    screenerMeta: { as_of: null, quarters: 12, watchlist_size: 0, cached_count: 0 },
    screenerFilter: "all",
    screenerSector: "",
    screenerWindow: "",
    screenerMinImplied: "",
    screenerMinBeat: "",
    screenerSearch: "",
    screenerSortKey: "days_until_earnings",
    screenerSortDir: "asc",
    screenerLoading: false,
    screenerLoadedOnce: false,
    screenerLoadedQuarters: null,
    pinnedTickers: [],
    simParams: null,
  };

  // --- Utilities ---
  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function isFiniteNum(val) {
    return val !== null && val !== undefined && val !== "" && Number.isFinite(Number(val));
  }

  function fmtSigned(val, decimals = 2, suffix = "%") {
    if (!isFiniteNum(val)) return "—";
    const num = Number(val);
    const sign = num > 0 ? "+" : "";
    return `${sign}${num.toFixed(decimals)}${suffix}`;
  }

  function fmtArrowSigned(val, decimals = 2, suffix = "%") {
    if (!isFiniteNum(val)) return "N/A";
    const num = Number(val);
    if (num > 0) return `▲ +${num.toFixed(decimals)}${suffix}`;
    if (num < 0) return `▼ ${num.toFixed(decimals)}${suffix}`;
    return `${num.toFixed(decimals)}${suffix}`;
  }

  function fmtDollarSigned(val, decimals = 2, suffix = "") {
    if (!isFiniteNum(val)) return "—";
    const num = Number(val);
    const absStr = Math.abs(num).toFixed(decimals);
    if (num < 0) return `-$${absStr}${suffix}`;
    if (num > 0) return `+$${absStr}${suffix}`;
    return `$${absStr}${suffix}`;
  }

  function fmtAbsPm(val, decimals = 2) {
    if (!isFiniteNum(val)) return "N/A";
    return `±${Math.abs(Number(val)).toFixed(decimals)}%`;
  }

  function fmtPctInt(val) {
    if (!isFiniteNum(val)) return "N/A";
    return `${Math.round(Number(val))}%`;
  }

  function fmtNum(val, decimals = 2, prefix = "") {
    if (!isFiniteNum(val)) return "—";
    return `${prefix}${Number(val).toFixed(decimals)}`;
  }

  function fmtPctFixed(val, decimals = 1, empty = "—") {
    if (!isFiniteNum(val)) return empty;
    return `${Number(val).toFixed(decimals)}%`;
  }

  function fmtUsdMillions(val, decimalsB = 2, decimalsM = 1, empty = "—") {
    if (!isFiniteNum(val)) return empty;
    const num = Number(val);
    const sign = num < 0 ? "-" : "";
    const abs = Math.abs(num);
    if (abs >= 1_000_000) return `${sign}$${(abs / 1_000_000).toFixed(decimalsB)}T`;
    if (abs >= 1_000) return `${sign}$${(abs / 1_000).toFixed(decimalsB)}B`;
    return `${sign}$${abs.toFixed(decimalsM)}M`;
  }

  function fmtUsdMillionsCompact(val) {
    if (!isFiniteNum(val)) return "";
    const num = Number(val);
    if (Math.abs(num) < 1e-6) return "$0";
    const sign = num < 0 ? "-" : "";
    const abs = Math.abs(num);
    if (abs >= 1_000_000) return `${sign}$${(abs / 1_000_000).toFixed(1)}T`;
    if (abs >= 1_000) {
      const b = abs / 1_000;
      return `${sign}$${b >= 100 ? Math.round(b) : b.toFixed(1)}B`;
    }
    return `${sign}$${Math.round(abs)}M`;
  }

  function niceCeiling(val) {
    if (!Number.isFinite(val) || val <= 0) return 100;
    const exp = Math.floor(Math.log10(val));
    const base = Math.pow(10, exp);
    const frac = val / base;
    const nice =
      frac <= 1
        ? 1
        : frac <= 1.5
        ? 1.5
        : frac <= 2
        ? 2
        : frac <= 2.5
        ? 2.5
        : frac <= 3
        ? 3
        : frac <= 4
        ? 4
        : frac <= 5
        ? 5
        : frac <= 6
        ? 6
        : frac <= 8
        ? 8
        : 10;
    return nice * base;
  }

  function shortQuarter(dateStr) {
    if (!dateStr) return "";
    const parts = String(dateStr).split("-");
    if (parts.length !== 3) return String(dateStr);
    const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    const m = parseInt(parts[1], 10) - 1;
    const yy = parts[0].slice(2);
    return `${months[m] || parts[1]} '${yy}`;
  }

  function fmtDateShort(dateStr, fallback = "—") {
    if (!dateStr) return fallback;
    const parts = String(dateStr).slice(0, 10).split("-");
    if (parts.length !== 3) return String(dateStr);
    const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    const m = parseInt(parts[1], 10) - 1;
    const d = parseInt(parts[2], 10);
    if (m < 0 || m > 11 || !Number.isFinite(d)) return String(dateStr);
    const dd = String(d).padStart(2, "0");
    const yy = parts[0].slice(2);
    return `${months[m]} ${dd} '${yy}`;
  }

  function signClass(val) {
    if (!isFiniteNum(val)) return "";
    const num = Number(val);
    if (num > 0) return "pos";
    if (num < 0) return "neg";
    return "";
  }

  function fmtCountdown(days) {
    if (!isFiniteNum(days)) return "—";
    const d = Math.trunc(Number(days));
    if (d === 0) return "TODAY";
    if (d > 0) return `${d}d`;
    return "PAST";
  }

  const $ = (id) => document.getElementById(id);

  // --- Personal Watchlist (localStorage) ---
  function loadPinnedTickers() {
    try {
      const raw = window.localStorage.getItem(PINNED_STORAGE_KEY);
      if (!raw) return [];
      const parsed = JSON.parse(raw);
      if (!Array.isArray(parsed)) return [];
      const seen = new Set();
      const cleaned = [];
      for (const item of parsed) {
        const sym = String(item || "").trim().toUpperCase();
        if (sym && isValidCustomMacroAsset(sym) && !seen.has(sym)) {
          seen.add(sym);
          cleaned.push(sym);
          if (cleaned.length >= 20) break;
        }
      }
      return cleaned;
    } catch {
      return [];
    }
  }

  function savePinnedTickers() {
    try {
      window.localStorage.setItem(PINNED_STORAGE_KEY, JSON.stringify(state.pinnedTickers));
    } catch {
      // Ignore storage quota or private-mode restrictions
    }
  }

  function syncWatchToggleButton() {
    const btn = $("watch-toggle-btn");
    const icon = $("watch-toggle-icon");
    if (!btn) return;
    const sym = state.ticker;
    const isPinned = state.pinnedTickers.includes(sym);
    btn.classList.toggle("is-pinned", isPinned);
    btn.setAttribute("aria-pressed", isPinned ? "true" : "false");
    btn.title = isPinned ? `Unpin ${sym} from Quick Watch` : `Pin ${sym} to Quick Watch`;
    if (icon) {
      icon.textContent = isPinned ? "★" : "☆";
    }
  }

  function renderQuickWatch() {
    const grid = $("quick-tickers");
    if (!grid) return;

    const pinnedSet = new Set(state.pinnedTickers);
    const customPinned = state.pinnedTickers.filter((sym) => !DEFAULT_WATCH_SET.has(sym));

    const badge = $("pinned-watch-count");
    if (badge) {
      if (state.pinnedTickers.length > 0) {
        badge.textContent = `★ ${state.pinnedTickers.length}`;
        badge.classList.remove("hidden");
      } else {
        badge.classList.add("hidden");
      }
    }

    const presetHtml = DEFAULT_WATCH_TICKERS.map((sym) => {
      const activeCls = sym === state.ticker ? " active" : "";
      const starredCls = pinnedSet.has(sym) ? " is-starred" : "";
      const title = pinnedSet.has(sym) ? `${sym} (Pinned)` : sym;
      return `<button type="button" class="watch-btn mono${activeCls}${starredCls}" data-ticker="${escapeHtml(
        sym
      )}" title="${escapeHtml(title)}">${escapeHtml(sym)}</button>`;
    });

    const customHtml = customPinned.map((sym) => {
      const activeCls = sym === state.ticker ? " active" : "";
      return `
        <div class="watch-cell watch-pinned">
          <button type="button" class="watch-btn mono${activeCls}" data-ticker="${escapeHtml(
            sym
          )}" title="${escapeHtml(sym)} (Pinned)">${escapeHtml(sym)}</button>
          <button type="button" class="watch-unpin" data-unpin="${escapeHtml(
            sym
          )}" title="Unpin ${escapeHtml(sym)}" aria-label="Unpin ${escapeHtml(sym)}">&times;</button>
        </div>
      `;
    });

    grid.innerHTML = [...presetHtml, ...customHtml].join("");

    grid.querySelectorAll(".watch-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const sym = btn.dataset.ticker;
        if (sym) {
          loadEarningsReport(sym, $("quarters-select").value, false);
          syncUrlState("push");
        }
      });
    });

    grid.querySelectorAll(".watch-unpin").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const sym = btn.dataset.unpin;
        if (sym) unpinWatchTicker(sym);
      });
    });

    syncWatchToggleButton();
  }

  function toggleWatchTicker(rawSym) {
    const sym = String(rawSym || "").trim().toUpperCase();
    if (!sym || !isValidCustomMacroAsset(sym)) return;
    const idx = state.pinnedTickers.indexOf(sym);
    if (idx >= 0) {
      state.pinnedTickers.splice(idx, 1);
      savePinnedTickers();
      renderQuickWatch();
      showToast(`Removed ${sym} from Quick Watch`, "info");
    } else {
      state.pinnedTickers.push(sym);
      savePinnedTickers();
      renderQuickWatch();
      showToast(`Pinned ${sym} to Quick Watch`, "success");
    }
  }

  function unpinWatchTicker(rawSym) {
    const sym = String(rawSym || "").trim().toUpperCase();
    const idx = state.pinnedTickers.indexOf(sym);
    if (idx < 0) return;
    state.pinnedTickers.splice(idx, 1);
    savePinnedTickers();
    renderQuickWatch();
    showToast(`Removed ${sym} from Quick Watch`, "info");
  }

  function parseWatchParam(rawWatch) {
    if (!rawWatch) return [];
    const seen = new Set();
    const cleaned = [];
    for (const part of String(rawWatch).split(",")) {
      const sym = part.trim().toUpperCase();
      if (sym && isValidStrictTicker(sym) && !seen.has(sym)) {
        seen.add(sym);
        cleaned.push(sym);
        if (cleaned.length >= 20) break;
      }
    }
    return cleaned;
  }

  function syncWatchlistFromUrl(watchTickers) {
    if (!Array.isArray(watchTickers) || !watchTickers.length) return 0;
    const merged = [];
    const seen = new Set();
    for (const sym of [...watchTickers, ...state.pinnedTickers]) {
      if (isValidStrictTicker(sym) && !seen.has(sym)) {
        seen.add(sym);
        merged.push(sym);
        if (merged.length >= 20) break;
      }
    }
    state.pinnedTickers = merged;
    savePinnedTickers();
    renderQuickWatch();
    const count = watchTickers.length;
    showToast(`Synced ${count} ${count === 1 ? "ticker" : "tickers"} to Quick Watch`, "success");
    return count;
  }

  async function copyTextToClipboard(text) {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch {
        // fall through to textarea fallback
      }
    }
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.top = "-9999px";
      ta.style.left = "-9999px";
      document.body.appendChild(ta);
      ta.select();
      const copied = document.execCommand("copy");
      document.body.removeChild(ta);
      return Boolean(copied);
    } catch {
      return false;
    }
  }

  let shareWatchlistTimer = null;

  async function shareWatchlistLink() {
    const source = state.pinnedTickers.length > 0 ? state.pinnedTickers : DEFAULT_WATCH_TICKERS;
    const validTickers = source.filter((sym) => isValidStrictTicker(sym)).slice(0, 20);
    if (!validTickers.length) return;

    const shareUrl = `${window.location.origin}/?watch=${validTickers.join(",")}`;
    const copied = await copyTextToClipboard(shareUrl);

    const btn = $("share-watchlist-btn");
    if (btn) {
      const labelEl = btn.querySelector("span");
      if (shareWatchlistTimer) clearTimeout(shareWatchlistTimer);
      btn.classList.toggle("copied", copied);
      if (labelEl) labelEl.textContent = copied ? "Copied" : "Failed";
      shareWatchlistTimer = setTimeout(() => {
        btn.classList.remove("copied");
        if (labelEl) labelEl.textContent = "Share";
        shareWatchlistTimer = null;
      }, 1500);
    }

    showToast(
      copied
        ? "Watchlist link copied — open on any device to sync"
        : "Unable to copy watchlist link",
      copied ? "success" : "error"
    );
  }

  // --- RFC-4180 & Formula-Safe Client-Side CSV Export ---
  function escapeCsvCell(val) {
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

  function downloadCsv(filename, headers, rows) {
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

  function exportEarningsCsv() {
    const report = state.currentReport;
    const events = report && Array.isArray(report.events) ? report.events : [];
    if (!events.length) {
      showToast("No historical earnings rows to export", "info");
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
    showToast(`Exported ${ticker} earnings CSV (${rows.length} rows)`, "success");
  }

  function exportMacroCsv() {
    const data = state.currentMacroReport;
    const events =
      data && Array.isArray(data.events)
        ? data.events
        : data && Array.isArray(data.reactions)
        ? data.reactions
        : [];
    if (!events.length) {
      showToast("No macro reaction rows to export", "info");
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
      "T-1 VIX",
      "Macro Value",
    ];
    const rows = events.map((ev) => [
      ev.event_date ?? "",
      ev.reaction_date ?? "",
      isFiniteNum(ev.day1_move_pct) ? Number(ev.day1_move_pct) : "",
      isFiniteNum(ev.drift_5d_pct) ? Number(ev.drift_5d_pct) : "",
      isFiniteNum(ev.vix_prior_close) ? Number(ev.vix_prior_close) : "",
      isFiniteNum(ev.fred_value) ? Number(ev.fred_value) : "",
    ]);
    downloadCsv(`${evName}_${assetName}_macro_reactions.csv`, headers, rows);
    showToast(`Exported ${evName} ${assetName} macro CSV (${rows.length} rows)`, "success");
  }

  function exportScreenerCsv() {
    const items = getFilteredSortedScreenerItems();
    if (!items.length) {
      showToast("No screener rows to export", "info");
      return;
    }
    const headers = [
      "Ticker",
      "Company",
      "Sector",
      "Spot Price",
      "Next Earnings",
      "Days Until",
      "Implied Move %",
      "Avg Realized %",
      "Median Realized %",
      "Pricing",
      "EPS Beat %",
      "Up %",
      "Follow-Thru %",
      "Intraday Style",
      "5D Drift %",
      "Straddle Daily Theta",
    ];
    const rows = items.map((item) => [
      item.ticker ?? "",
      item.company_name ?? "",
      item.sector ?? "Other",
      isFiniteNum(item.spot_price) ? Number(item.spot_price) : "",
      item.next_earnings_date ?? "",
      isFiniteNum(item.days_until_earnings) ? Number(item.days_until_earnings) : "",
      isFiniteNum(item.implied_move_pct) ? Number(item.implied_move_pct) : "",
      isFiniteNum(item.avg_realized_move_pct) ? Number(item.avg_realized_move_pct) : "",
      isFiniteNum(item.median_realized_move_pct) ? Number(item.median_realized_move_pct) : "",
      item.valuation_vs_history ?? "",
      isFiniteNum(item.eps_beat_rate_pct) ? Number(item.eps_beat_rate_pct) : "",
      isFiniteNum(item.up_rate_pct) ? Number(item.up_rate_pct) : "",
      isFiniteNum(item.follow_through_pct) ? Number(item.follow_through_pct) : "",
      item.intraday_style ?? "",
      isFiniteNum(item.avg_drift_5d_pct) ? Number(item.avg_drift_5d_pct) : "",
      isFiniteNum(item.straddle_theta_daily) ? Number(item.straddle_theta_daily) : "",
    ]);
    downloadCsv(`catalyst_screener_${state.screenerMeta.quarters || state.quarters}Q.csv`, headers, rows);
    showToast(`Exported screener CSV (${rows.length} tickers)`, "success");
  }

  // --- Client-Side European Black-Scholes IV Crush & Straddle Simulator ---
  function normCdf(x) {
    const sign = x < 0 ? -1 : 1;
    const z = Math.abs(x) / Math.SQRT2;
    const t = 1 / (1 + 0.3275911 * z);
    const y =
      1 -
      (((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t) *
        Math.exp(-z * z);
    return 0.5 * (1 + sign * y);
  }

  function bsOptionPrices(S, K, T, r, sigma) {
    if (S <= 0 || K <= 0) return { call: 0, put: 0 };
    if (T <= 0 || sigma <= 0) {
      return { call: Math.max(0, S - K), put: Math.max(0, K - S) };
    }
    const sqrtT = Math.sqrt(T);
    const volSqrtT = sigma * sqrtT;
    const d1 = (Math.log(S / K) + (r + 0.5 * sigma * sigma) * T) / volSqrtT;
    const d2 = d1 - volSqrtT;
    const discK = K * Math.exp(-r * T);
    const call = Math.max(0, S * normCdf(d1) - discK * normCdf(d2));
    const put = Math.max(0, discK * normCdf(-d2) - S * normCdf(-d1));
    return { call, put };
  }

  function initScenarioSimulator(opt, fallbackSpot) {
    const simEl = $("iv-simulator");
    if (!simEl) return;

    const g = opt && opt.atm_greeks ? opt.atm_greeks : null;
    const spot = isFiniteNum(opt && opt.spot_price)
      ? Number(opt.spot_price)
      : isFiniteNum(fallbackSpot)
      ? Number(fallbackSpot)
      : 0;
    const strike = isFiniteNum(opt && opt.atm_strike) ? Number(opt.atm_strike) : spot;
    const iv = isFiniteNum(opt && opt.post_earnings_atm_iv) ? Number(opt.post_earnings_atm_iv) : 0;
    const dteDays = isFiniteNum(opt && opt.dte_days) ? Math.max(1, Number(opt.dte_days)) : 1;

    if (!g || !g.call || !g.put || spot <= 0 || strike <= 0 || iv <= 0) {
      state.simParams = null;
      simEl.classList.add("hidden");
      return;
    }

    const callEntry =
      isFiniteNum(opt.call_mid) && Number(opt.call_mid) > 0
        ? Number(opt.call_mid)
        : isFiniteNum(g.call.price)
        ? Number(g.call.price)
        : 0;
    const putEntry =
      isFiniteNum(opt.put_mid) && Number(opt.put_mid) > 0
        ? Number(opt.put_mid)
        : isFiniteNum(g.put.price)
        ? Number(g.put.price)
        : 0;
    const straddleEntry =
      isFiniteNum(opt.straddle_price) && Number(opt.straddle_price) > 0
        ? Number(opt.straddle_price)
        : callEntry + putEntry;

    if (callEntry <= 0 || putEntry <= 0 || straddleEntry <= 0) {
      state.simParams = null;
      simEl.classList.add("hidden");
      return;
    }

    state.simParams = { spot, strike, iv, dteDays, callEntry, putEntry, straddleEntry };

    const spotSlider = $("sim-spot-slider");
    const ivSlider = $("sim-iv-slider");
    if (spotSlider) spotSlider.value = "0";
    if (ivSlider) ivSlider.value = "-35";

    simEl.classList.remove("hidden");
    updateScenarioSimulator();
  }

  function updateScenarioSimulator() {
    const p = state.simParams;
    if (!p) return;

    const spotSlider = $("sim-spot-slider");
    const ivSlider = $("sim-iv-slider");
    if (!spotSlider || !ivSlider) return;

    const spotMovePct = Number(spotSlider.value) || 0;
    const ivCrushPct = Number(ivSlider.value) || 0;

    const postSpot = p.spot * (1 + spotMovePct / 100);
    const postIv = Math.max(0.01, p.iv * (1 + ivCrushPct / 100));
    const postDte = Math.max(p.dteDays - 1, 1);
    const T = postDte / 365;

    const post = bsOptionPrices(postSpot, p.strike, T, SIM_RISK_FREE_RATE, postIv);
    const straddlePost = post.call + post.put;

    const callPnl = post.call - p.callEntry;
    const putPnl = post.put - p.putEntry;
    const straddlePnl = straddlePost - p.straddleEntry;

    const callRet = (callPnl / p.callEntry) * 100;
    const putRet = (putPnl / p.putEntry) * 100;
    const straddleRet = (straddlePnl / p.straddleEntry) * 100;

    const spotBadge = $("sim-spot-badge");
    if (spotBadge) {
      spotBadge.textContent = `${spotMovePct >= 0 ? "+" : ""}${spotMovePct.toFixed(1)}%`;
      spotBadge.className = `sim-badge mono ${spotMovePct > 0 ? "pos" : spotMovePct < 0 ? "neg" : ""}`;
    }

    const ivBadge = $("sim-iv-badge");
    if (ivBadge) {
      ivBadge.textContent = `${ivCrushPct}%`;
    }

    const metaEl = $("sim-params-meta");
    if (metaEl) {
      metaEl.textContent = `Sim Spot $${postSpot.toFixed(2)} · Post IV ${(postIv * 100).toFixed(1)}% · ${postDte} DTE`;
    }

    const setRow = (prefix, price, pnl, ret) => {
      const priceEl = $(`sim-${prefix}-price`);
      const pnlEl = $(`sim-${prefix}-pnl`);
      const retEl = $(`sim-${prefix}-ret`);
      const cls = signClass(pnl);
      if (priceEl) priceEl.textContent = `$${price.toFixed(2)}`;
      if (pnlEl) {
        pnlEl.textContent = fmtDollarSigned(pnl, 2);
        pnlEl.className = `num mono ${cls}`;
      }
      if (retEl) {
        retEl.textContent = fmtSigned(ret, 1);
        retEl.className = `num mono ${cls}`;
      }
    };

    setRow("call", post.call, callPnl, callRet);
    setRow("put", post.put, putPnl, putRet);
    setRow("straddle", straddlePost, straddlePnl, straddleRet);

    const beEl = $("sim-breakeven-val");
    if (beEl) {
      const beDown = Math.max(0, p.strike - p.straddleEntry);
      const beUp = p.strike + p.straddleEntry;
      const bePct = (p.straddleEntry / p.spot) * 100;
      beEl.textContent = `$${beDown.toFixed(2)} / $${beUp.toFixed(2)} (±${bePct.toFixed(1)}%)`;
    }
  }

  // --- Restrained Institutional Toast Notifications ---
  function showToast(message, type = "info", durationMs = 3200) {
    const container = $("toast-container");
    if (!container || !message) return;

    while (container.children.length >= 3) {
      container.firstElementChild.remove();
    }

    const toast = document.createElement("div");
    const variant = type === "success" ? "toast-success" : type === "error" ? "toast-error" : "toast-info";
    toast.className = `toast ${variant}`;
    toast.setAttribute("role", type === "error" ? "alert" : "status");
    toast.innerHTML = `
      <span class="toast-msg">${escapeHtml(message)}</span>
      <button type="button" class="toast-close" aria-label="Dismiss notification">&times;</button>
    `;

    let dismissed = false;
    const dismiss = () => {
      if (dismissed) return;
      dismissed = true;
      toast.classList.add("toast-out");
      setTimeout(() => {
        if (toast.parentNode) toast.parentNode.removeChild(toast);
      }, 170);
    };

    const closeBtn = toast.querySelector(".toast-close");
    if (closeBtn) closeBtn.addEventListener("click", dismiss);

    container.appendChild(toast);
    if (durationMs > 0) {
      setTimeout(dismiss, durationMs);
    }
  }

  function classifyVixRegime(vix) {
    if (!isFiniteNum(vix)) return null;
    const v = Number(vix);
    if (v < 15) return { label: "Low", cls: "tt-badge-low" };
    if (v < 20) return { label: "Normal", cls: "" };
    if (v < 30) return { label: "Elevated", cls: "tt-badge-elev" };
    return { label: "High", cls: "tt-badge-high" };
  }

  // --- Live US Market Session & ET Clock + Silent Health Probe ---
  let apiHealthState = { online: true, version: "", rustEngine: false };

  function getUsMarketSessionInfo(now = new Date()) {
    try {
      const parts = new Intl.DateTimeFormat("en-US", {
        timeZone: "America/New_York",
        weekday: "short",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      }).formatToParts(now);

      const map = {};
      parts.forEach((p) => {
        map[p.type] = p.value;
      });
      const wk = map.weekday || "";
      const hh = parseInt(map.hour || "0", 10) % 24;
      const mm = parseInt(map.minute || "0", 10);
      const mins = hh * 60 + mm;
      const timeStr = `${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")} ET`;

      // Official US Equities 23/5 schedule (Sun 21:00 ET -> Fri 20:00 ET, daily 20:00-21:00 ET pause)
      if (wk === "Sat") {
        return { label: "CLOSED", dotCls: "status-closed", timeStr, desc: "Weekend Closed (Reopens Sun 21:00 ET)" };
      }
      if (wk === "Sun") {
        if (mins >= 1260) {
          return { label: "OVERNIGHT", dotCls: "status-night", timeStr, desc: "23/5 Overnight Session (21:00–04:00 ET)" };
        }
        return { label: "CLOSED", dotCls: "status-closed", timeStr, desc: "Weekend Closed (Reopens Sun 21:00 ET)" };
      }
      if (wk === "Fri" && mins >= 1200) {
        return { label: "CLOSED", dotCls: "status-closed", timeStr, desc: "Weekend Closed (Reopens Sun 21:00 ET)" };
      }
      if (mins >= 570 && mins < 960) {
        return { label: "US OPEN", dotCls: "status-ok", timeStr, desc: "Regular Session (09:30–16:00 ET)" };
      }
      if (mins >= 240 && mins < 570) {
        return { label: "PRE-MKT", dotCls: "status-amber", timeStr, desc: "Pre-Market (04:00–09:30 ET)" };
      }
      if (mins >= 960 && mins < 1200) {
        return { label: "AFTER-HRS", dotCls: "status-amber", timeStr, desc: "After-Hours (16:00–20:00 ET)" };
      }
      if (mins >= 1200 && mins < 1260) {
        return { label: "PAUSE", dotCls: "status-closed", timeStr, desc: "Daily 23/5 Maintenance Pause (20:00–21:00 ET)" };
      }
      return { label: "OVERNIGHT", dotCls: "status-night", timeStr, desc: "23/5 Overnight Session (21:00–04:00 ET)" };
    } catch {
      return { label: "US MKT", dotCls: "status-closed", timeStr: "ET", desc: "US Eastern Time" };
    }
  }

  function renderMarketStatusClock() {
    const dot = $("api-status-dot");
    const sessEl = $("market-session-label");
    const clockEl = $("market-clock-et");
    const cluster = $("market-status-cluster");
    if (!dot || !sessEl || !clockEl) return;

    const info = getUsMarketSessionInfo();
    if (!apiHealthState.online) {
      dot.className = "status-dot status-err";
      sessEl.textContent = "OFFLINE";
      clockEl.textContent = info.timeStr;
      return;
    }

    dot.className = `status-dot ${info.dotCls}`;
    sessEl.textContent = info.label;
    clockEl.textContent = info.timeStr;
  }

  let healthRetryTimer = null;

  function markApiOnline() {
    if (!apiHealthState.online) {
      apiHealthState.online = true;
      renderMarketStatusClock();
    }
  }

  async function checkHealth(retriesLeft = 2) {
    renderMarketStatusClock();
    try {
      const resp = await fetch("/health", { cache: "no-store" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      apiHealthState = {
        online: true,
        version: data.version || "",
        rustEngine: Boolean(data.rust_engine),
      };
      if (healthRetryTimer) {
        clearTimeout(healthRetryTimer);
        healthRetryTimer = null;
      }
    } catch {
      apiHealthState = { online: false, version: "", rustEngine: false };
      if (retriesLeft > 0 && !healthRetryTimer) {
        healthRetryTimer = setTimeout(() => {
          healthRetryTimer = null;
          checkHealth(retriesLeft - 1);
        }, 4000);
      }
    }
    renderMarketStatusClock();
  }

  // --- URL Deep-Linking & History Sync ---
  function parseUrlState(search = window.location.search) {
    const params = new URLSearchParams(search || "");
    const rawTab = (params.get("tab") || "").trim().toLowerCase();
    const tab = VALID_TABS.has(rawTab) ? rawTab : "earnings";

    const rawTicker = (params.get("ticker") || "").trim().toUpperCase();
    const ticker = isValidTickerSymbol(rawTicker) ? rawTicker : "NVDA";

    const rawQuarters = parseInt(params.get("quarters") || "", 10);
    const quarters = Number.isInteger(rawQuarters) && rawQuarters >= 1 && rawQuarters <= 20 ? rawQuarters : 12;

    const rawEvent = (params.get("event") || "").trim().toUpperCase();
    const event = VALID_MACRO_EVENTS.has(rawEvent) ? rawEvent : "FOMC";

    const rawAsset = (params.get("asset") || "").trim().toUpperCase();
    const asset =
      VALID_MACRO_ASSETS.has(rawAsset) || isValidCustomMacroAsset(rawAsset) ? rawAsset : "SPY";

    const rawVixMin = (params.get("vix_min") || "").trim();
    const vixMin = rawVixMin !== "" && isFiniteNum(rawVixMin) && Number(rawVixMin) >= 0 ? rawVixMin : "";

    const rawVixMax = (params.get("vix_max") || "").trim();
    const vixMax = rawVixMax !== "" && isFiniteNum(rawVixMax) && Number(rawVixMax) >= 0 ? rawVixMax : "";

    const rawFilter = (params.get("filter") || "").trim().toLowerCase();
    const filter = VALID_SCREENER_FILTERS.has(rawFilter) ? rawFilter : "all";

    const rawSector = (params.get("sector") || "").trim();
    const sector = VALID_SCREENER_SECTORS.has(rawSector) ? rawSector : "";

    const rawWindow = (params.get("window") || "").trim();
    const windowDays = VALID_SCREENER_WINDOWS.has(rawWindow) ? rawWindow : "";

    const rawMinImplied = (params.get("min_implied") || "").trim();
    const minImplied = VALID_SCREENER_IMPLIED.has(rawMinImplied) ? rawMinImplied : "";

    const rawMinBeat = (params.get("min_beat") || "").trim();
    const minBeat = VALID_SCREENER_BEAT.has(rawMinBeat) ? rawMinBeat : "";

    const rawSort = (params.get("sort") || "").trim();
    const sort = VALID_SCREENER_SORT_KEYS.has(rawSort) ? rawSort : "days_until_earnings";

    const rawDir = (params.get("dir") || "").trim().toLowerCase();
    const dir =
      rawDir === "asc" || rawDir === "desc"
        ? rawDir
        : SCREENER_DEFAULT_ASC_KEYS.has(sort)
        ? "asc"
        : "desc";

    const searchQ = (params.get("search") || params.get("q") || "").trim().toUpperCase().slice(0, 10);
    const watch = parseWatchParam(params.get("watch"));

    return {
      tab,
      ticker,
      quarters,
      event,
      asset,
      vixMin,
      vixMax,
      filter,
      sector,
      windowDays,
      minImplied,
      minBeat,
      sort,
      dir,
      search: searchQ,
      watch,
    };
  }

  function buildUrlForState() {
    const params = new URLSearchParams();
    if (state.activeTab === "macro") {
      params.set("tab", "macro");
      params.set("event", state.macroEvent);
      params.set("asset", state.macroAsset);
      const vMin = ($("macro-vix-min") ? $("macro-vix-min").value : state.macroVixMin).trim();
      const vMax = ($("macro-vix-max") ? $("macro-vix-max").value : state.macroVixMax).trim();
      if (vMin !== "") params.set("vix_min", vMin);
      if (vMax !== "") params.set("vix_max", vMax);
    } else if (state.activeTab === "screener") {
      params.set("tab", "screener");
      if (state.screenerFilter && state.screenerFilter !== "all") {
        params.set("filter", state.screenerFilter);
      }
      if (state.screenerSector) {
        params.set("sector", state.screenerSector);
      }
      if (state.screenerWindow) {
        params.set("window", state.screenerWindow);
      }
      if (state.screenerMinImplied) {
        params.set("min_implied", state.screenerMinImplied);
      }
      if (state.screenerMinBeat) {
        params.set("min_beat", state.screenerMinBeat);
      }
      params.set("sort", state.screenerSortKey);
      params.set("dir", state.screenerSortDir);
      if (state.quarters !== 12) {
        params.set("quarters", String(state.quarters));
      }
      if (state.screenerSearch) {
        params.set("search", state.screenerSearch);
      }
    } else {
      params.set("tab", "earnings");
      params.set("ticker", state.ticker);
      params.set("quarters", String(state.quarters));
    }
    return `${window.location.pathname}?${params.toString()}`;
  }

  function syncUrlState(mode = "push") {
    if (!mode || !window.history || typeof window.history.pushState !== "function") return;
    const nextUrl = buildUrlForState();
    const currentUrl = `${window.location.pathname}${window.location.search}`;
    if (nextUrl === currentUrl) return;
    const snapshot = { tab: state.activeTab, ticker: state.ticker, quarters: state.quarters };
    if (mode === "replace") {
      window.history.replaceState(snapshot, "", nextUrl);
    } else {
      window.history.pushState(snapshot, "", nextUrl);
    }
  }

  function setQuartersControl(quarters) {
    const sel = $("quarters-select");
    if (!sel) return;
    const valStr = String(quarters);
    const hasOpt = Array.from(sel.options).some((opt) => opt.value === valStr);
    if (hasOpt) {
      sel.value = valStr;
    }
  }

  function applyUrlState(parsed, { historyMode = null } = {}) {
    if (Array.isArray(parsed.watch) && parsed.watch.length > 0) {
      syncWatchlistFromUrl(parsed.watch);
    }

    state.ticker = parsed.ticker;
    state.quarters = parsed.quarters;
    state.macroEvent = parsed.event;
    state.macroAsset = parsed.asset;
    state.macroVixMin = parsed.vixMin;
    state.macroVixMax = parsed.vixMax;
    state.screenerFilter = parsed.filter;
    state.screenerSector = parsed.sector || "";
    state.screenerWindow = parsed.windowDays || "";
    state.screenerMinImplied = parsed.minImplied || "";
    state.screenerMinBeat = parsed.minBeat || "";
    state.screenerSortKey = parsed.sort;
    state.screenerSortDir = parsed.dir;
    state.screenerSearch = parsed.search;

    if ($("ticker-input")) $("ticker-input").value = parsed.ticker;
    setQuartersControl(parsed.quarters);
    if ($("macro-vix-min")) $("macro-vix-min").value = parsed.vixMin;
    if ($("macro-vix-max")) $("macro-vix-max").value = parsed.vixMax;
    if ($("screener-search-input")) $("screener-search-input").value = parsed.search;

    syncActiveWatch();
    syncMacroControls();
    syncScreenerControls();
    setTab(parsed.tab, { historyMode: null, autoLoad: false });

    if (parsed.tab === "earnings") {
      const needsLoad =
        !state.earningsLoadedOnce ||
        !state.currentReport ||
        state.currentReport.ticker !== parsed.ticker ||
        state.earningsLoadedQuarters !== parsed.quarters;
      if (needsLoad) {
        loadEarningsReport(parsed.ticker, parsed.quarters, false);
      }
    } else if (parsed.tab === "macro") {
      if (!state.macroLoadedOnce) {
        state.macroLoadedOnce = true;
        loadMacroUpcoming();
      }
      const macroKey = `${parsed.event}|${parsed.asset}|${parsed.vixMin}|${parsed.vixMax}`;
      if (!state.currentMacroReport || state.lastMacroQueryKey !== macroKey) {
        loadMacroReport();
      }
    } else if (parsed.tab === "screener") {
      if (!state.screenerLoadedOnce || state.screenerLoadedQuarters !== parsed.quarters) {
        loadScreener(parsed.quarters);
      } else if (state.screenerMeta.cached_count > 0) {
        renderScreenerTable();
      }
    }

    if (historyMode) {
      syncUrlState(historyMode);
    }
  }

  // --- Reliable Card PNG Fetch + Blob Download ---
  async function handleCardPngDownload(e, btnEl) {
    if (e && typeof e.preventDefault === "function") {
      e.preventDefault();
    }
    if (!btnEl) return;
    if (
      btnEl.classList.contains("disabled") ||
      btnEl.getAttribute("aria-disabled") === "true" ||
      btnEl.dataset.exporting === "true"
    ) {
      return;
    }

    let url = btnEl.getAttribute("href") || "";
    let filename = btnEl.getAttribute("download") || "";

    if (state.activeTab === "macro") {
      if (!state.currentMacroReport) return;
      url = buildMacroCardUrl(true);
      filename = `${state.macroEvent}_${state.macroAsset}_macro_card.png`;
    } else if (state.activeTab === "earnings") {
      if (!state.currentReport) return;
      const ticker = String(state.currentReport.ticker || state.ticker).replace(/[^A-Za-z0-9._-]/g, "");
      url = `/api/v1/earnings/${encodeURIComponent(ticker)}/card.png?download=true&quarters=${encodeURIComponent(
        state.quarters
      )}`;
      filename = `${ticker}_earnings_card.png`;
    } else if (!url || url === "#") {
      return;
    }

    if (!filename) {
      filename = "catalyst_card.png";
    }

    const originalText = btnEl.textContent.trim() || "Export PNG";
    btnEl.dataset.exporting = "true";
    btnEl.classList.add("is-exporting");
    btnEl.setAttribute("aria-busy", "true");
    btnEl.textContent = "Exporting...";

    try {
      const resp = await fetch(url, { cache: "no-store" });
      if (!resp.ok) {
        let friendlyErr = "Card PNG export is temporarily unavailable. Please try again shortly.";
        if (resp.status === 429) {
          friendlyErr = "Too many card exports — please wait a moment and try again.";
        } else if (resp.status === 404) {
          friendlyErr = "Snapshot card is unavailable for this selection.";
        } else if (resp.status === 400 || resp.status === 422) {
          friendlyErr = "Invalid parameters for card export.";
        }
        throw new Error(friendlyErr);
      }

      const contentType = (resp.headers.get("content-type") || "").toLowerCase();
      if (!contentType.includes("image/png")) {
        throw new Error("Unable to export card image right now. Please try again.");
      }

      const blob = await resp.blob();
      const blobUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = blobUrl;
      link.download = filename;
      link.style.display = "none";
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      setTimeout(() => URL.revokeObjectURL(blobUrl), 1500);

      showToast("Card PNG downloaded", "success");
    } catch (err) {
      const msg =
        err && err.message && !/^failed to fetch$/i.test(err.message)
          ? err.message
          : "Unable to export card PNG right now. Please try again.";
      showToast(msg, "error");
    } finally {
      delete btnEl.dataset.exporting;
      btnEl.classList.remove("is-exporting");
      btnEl.removeAttribute("aria-busy");
      btnEl.textContent = originalText;
    }
  }

  // --- Tab Switching ---
  function setTab(tab, options = {}) {
    const { historyMode = "push", autoLoad = true } = options;
    const nextTab = VALID_TABS.has(tab) ? tab : "earnings";
    state.activeTab = nextTab;

    document.querySelectorAll(".mode-tab").forEach((btn) => {
      const active = btn.dataset.tab === nextTab;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    $("workspace-earnings").classList.toggle("active", nextTab === "earnings");
    $("workspace-macro").classList.toggle("active", nextTab === "macro");
    const screenerWs = $("workspace-screener");
    if (screenerWs) {
      screenerWs.classList.toggle("active", nextTab === "screener");
    }

    if (autoLoad) {
      if (nextTab === "earnings" && !state.earningsLoadedOnce) {
        loadEarningsReport(state.ticker, state.quarters, false);
      } else if (nextTab === "macro" && !state.macroLoadedOnce) {
        state.macroLoadedOnce = true;
        loadMacroUpcoming();
        loadMacroReport();
      } else if (nextTab === "screener") {
        loadScreener(state.quarters);
      }
    }

    syncTopbarCardActions();
    if (historyMode) {
      syncUrlState(historyMode);
    }
  }

  // --- Upcoming Earnings Left Rail ---
  async function loadUpcomingEarnings(days = 60, refresh = false) {
    const listEl = $("upcoming-list");
    const metaEl = $("upcoming-meta");
    metaEl.textContent = `${days}D · Syncing ET...`;
    listEl.innerHTML =
      '<div class="skeleton-row"></div><div class="skeleton-row"></div><div class="skeleton-row"></div><div class="skeleton-row"></div>';

    try {
      const url = `/api/v1/earnings/upcoming?days=${encodeURIComponent(days)}${refresh ? "&refresh=true" : ""}`;
      const resp = await fetch(url);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      markApiOnline();
      const data = await resp.json();
      state.upcomingItems = Array.isArray(data.items) ? data.items : [];
      metaEl.textContent = `${data.window_days || days}D · ${state.upcomingItems.length} tracked · ET`;
      renderUpcomingList();
      if (refresh) {
        showToast("Upcoming catalyst calendar refreshed", "success");
      }
    } catch (err) {
      metaEl.textContent = `${days}D · Unavailable`;
      listEl.innerHTML = `
        <div class="empty-mini">
          <span>Upcoming calendar temporarily unavailable.</span>
          <button type="button" class="btn btn-ghost btn-xs upcoming-retry-btn">Retry</button>
        </div>
      `;
      const retryBtn = listEl.querySelector(".upcoming-retry-btn");
      if (retryBtn) {
        retryBtn.addEventListener("click", () => loadUpcomingEarnings(days, true));
      }
      if (refresh) {
        showToast("Unable to refresh upcoming calendar", "error");
      }
    }
  }

  function renderUpcomingList() {
    const listEl = $("upcoming-list");
    if (!state.upcomingItems.length) {
      listEl.innerHTML = '<div class="empty-mini">No scheduled earnings in window.</div>';
      return;
    }

    listEl.innerHTML = state.upcomingItems
      .map((item) => {
        const selected = item.ticker === state.ticker ? "selected" : "";
        const days = Number(item.days_until);
        const dCls = Number.isFinite(days)
          ? days <= 5
            ? "dday-urgent"
            : days <= 14
            ? "dday-near"
            : ""
          : "";
        const epsTip = isFiniteNum(item.eps_estimate) ? ` · EPS Est $${Number(item.eps_estimate).toFixed(2)}` : "";
        const fmtEarnDate = fmtDateShort(item.earnings_date, "TBD");
        const titleTxt = `${item.ticker} (${item.session || "TBD"}) on ${fmtEarnDate}${epsTip}`;
        return `
          <button type="button" class="rail-row ${selected}" data-ticker="${escapeHtml(item.ticker)}" title="${escapeHtml(titleTxt)}">
            <span class="rail-sym-cell">
              <span class="rail-sym mono">${escapeHtml(item.ticker)}</span>
              <span class="rail-sess mono">${escapeHtml(item.session || "")}</span>
            </span>
            <span class="rail-date mono">${escapeHtml(fmtEarnDate)}</span>
            <span class="rail-dday mono ${dCls}">${escapeHtml(fmtCountdown(item.days_until))}</span>
          </button>
        `;
      })
      .join("");

    listEl.querySelectorAll(".rail-row").forEach((btn) => {
      btn.addEventListener("click", () => {
        const sym = btn.dataset.ticker;
        if (sym) {
          $("ticker-input").value = sym;
          loadEarningsReport(sym, state.quarters, false);
          syncUrlState("push");
        }
      });
    });
  }

  // --- Earnings Report Fetch & Render (with AbortController) ---
  let earningsAbortController = null;
  let earningsRequestSeq = 0;

  async function loadEarningsReport(rawTicker, quarters = 12, refresh = false) {
    const ticker = String(rawTicker || "").trim().toUpperCase();
    if (!ticker || !isValidTickerSymbol(ticker)) {
      if (ticker) showToast("Enter a valid ticker symbol (e.g. NVDA, AAPL)", "error");
      return;
    }

    if (earningsAbortController) {
      earningsAbortController.abort();
    }
    earningsAbortController = new AbortController();
    const reqId = ++earningsRequestSeq;

    const isSameTicker = Boolean(state.currentReport && state.currentReport.ticker === ticker);
    const keepReportVisible = isSameTicker && !$("earnings-report").classList.contains("hidden");

    state.ticker = ticker;
    state.quarters = Number(quarters) || 12;
    state.earningsLoading = true;
    state.earningsLoadedOnce = true;
    state.earningsLoadedQuarters = state.quarters;
    if (!keepReportVisible) {
      state.currentReport = null;
    }
    $("ticker-input").value = ticker;
    setQuartersControl(state.quarters);

    syncActiveWatch();
    renderUpcomingList();
    syncTopbarCardActions();

    // Only fetch Quarterly Financials on new ticker or explicit refresh (not when changing Earnings Q window)
    if (!isSameTicker || refresh) {
      loadFundamentals(ticker, refresh);
    }

    $("earnings-error").classList.add("hidden");
    if (keepReportVisible) {
      $("earnings-report").classList.add("is-updating");
      $("hero-sub").textContent = `Loading ${state.quarters}Q...`;
    } else {
      $("earnings-report").classList.add("hidden");
      const loadingTitle = $("earnings-loading-title");
      if (loadingTitle) {
        loadingTitle.textContent = `Loading ${ticker} earnings event study & ATM Greeks...`;
      }
      $("earnings-loading").classList.remove("hidden");
    }

    const url = `/api/v1/earnings/${encodeURIComponent(ticker)}?quarters=${encodeURIComponent(state.quarters)}${refresh ? "&refresh=true" : ""}`;
    try {
      const resp = await fetch(url, { signal: earningsAbortController.signal });
      if (reqId !== earningsRequestSeq) return;
      if (resp.ok) markApiOnline();
      if (!resp.ok) {
        let detail = `Request failed (${resp.status})`;
        try {
          const errJson = await resp.json();
          if (errJson && errJson.detail) detail = errJson.detail;
        } catch {
          // ignore parse error
        }
        throw new Error(detail);
      }
      const report = await resp.json();
      if (reqId !== earningsRequestSeq) return;
      state.earningsLoading = false;
      state.currentReport = report;
      renderEarningsReport(report);
      syncTopbarCardActions();
      $("earnings-loading").classList.add("hidden");
      $("earnings-report").classList.remove("is-updating");
      $("earnings-report").classList.remove("hidden");
      if (refresh) {
        showToast(`${report.ticker} earnings study refreshed`, "success");
      }
    } catch (err) {
      if (err && err.name === "AbortError") return;
      if (reqId !== earningsRequestSeq) return;
      state.earningsLoading = false;
      syncTopbarCardActions();
      $("earnings-loading").classList.add("hidden");
      $("earnings-report").classList.remove("is-updating");
      const errBox = $("earnings-error");
      const errText = $("earnings-error-text");
      const msg = `Unable to load earnings analytics for ${ticker}. ${err && err.message ? err.message : "Please try again."}`;
      if (errText) {
        errText.textContent = msg;
      } else {
        errBox.textContent = msg;
      }
      errBox.classList.remove("hidden");
      showToast(`Failed to load ${ticker} earnings study`, "error");
    }
  }

  function syncActiveWatch() {
    document.querySelectorAll("#quick-tickers .watch-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.ticker === state.ticker);
    });
    syncWatchToggleButton();
  }

  function buildMacroCardUrl(download = false) {
    const params = new URLSearchParams({ asset: state.macroAsset });
    const vMin = $("macro-vix-min").value.trim();
    const vMax = $("macro-vix-max").value.trim();
    state.macroVixMin = vMin;
    state.macroVixMax = vMax;
    state.lastMacroQueryKey = `${state.macroEvent}|${state.macroAsset}|${vMin}|${vMax}`;
    if (vMin !== "") params.set("vix_min", vMin);
    if (vMax !== "") params.set("vix_max", vMax);
    params.set("download", download ? "true" : "false");
    return `/api/v1/macro/${encodeURIComponent(state.macroEvent)}/card.png?${params.toString()}`;
  }

  function syncTopbarCardActions() {
    const dlBtn = $("download-card-btn");
    const prevBtn = $("preview-card-btn");

    if (state.activeTab === "screener") {
      dlBtn.classList.add("disabled");
      dlBtn.setAttribute("aria-disabled", "true");
      dlBtn.title = "Open a ticker or macro study to export PNG Card";
      dlBtn.setAttribute("aria-label", "Download PNG Card (unavailable in Screener)");
      prevBtn.disabled = true;
      prevBtn.title = "Open a ticker or macro study to preview PNG Card";
      return;
    }

    if (state.activeTab === "macro") {
      const enabled = Boolean(state.currentMacroReport) && !state.macroLoading;
      const dlUrl = buildMacroCardUrl(true);
      dlBtn.href = dlUrl;
      dlBtn.setAttribute("download", `${state.macroEvent}_${state.macroAsset}_macro_card.png`);
      dlBtn.title = `Download ${state.macroEvent} · ${state.macroAsset} Macro PNG Card`;
      dlBtn.setAttribute("aria-label", `Download ${state.macroEvent} ${state.macroAsset} Macro PNG Card`);
      dlBtn.classList.toggle("disabled", !enabled);
      dlBtn.setAttribute("aria-disabled", enabled ? "false" : "true");
      prevBtn.disabled = !enabled;
      prevBtn.title = `Preview ${state.macroEvent} · ${state.macroAsset} Macro PNG Card`;
      return;
    }

    const ticker = (state.currentReport && state.currentReport.ticker) || state.ticker;
    const enabled = Boolean(state.currentReport) && !state.earningsLoading;
    const safeTicker = encodeURIComponent(ticker);
    const dlUrl = `/api/v1/earnings/${safeTicker}/card.png?download=true&quarters=${encodeURIComponent(state.quarters)}`;
    dlBtn.href = dlUrl;
    dlBtn.setAttribute("download", `${ticker}_earnings_card.png`);
    dlBtn.title = "Download PNG Card";
    dlBtn.setAttribute("aria-label", "Download PNG Card");
    dlBtn.classList.toggle("disabled", !enabled);
    dlBtn.setAttribute("aria-disabled", enabled ? "false" : "true");
    prevBtn.disabled = !enabled;
    prevBtn.title = "Preview Earnings Memory PNG Card";
  }

  // --- BoardUI Micro-Chart Helpers (Sparklines & Progress Gauges) ---
  const PRO_METRICS_STORAGE_KEY = "catalyst_pro_metrics_open";

  function renderSparklineSvg(rawValues, opts = {}) {
    const vals = (Array.isArray(rawValues) ? rawValues : []).filter(isFiniteNum).map(Number);
    if (vals.length < 2) return "";
    const w = 78;
    const h = 30;
    const padX = 3;
    const padY = 4;
    const refLine = isFiniteNum(opts.refLine) ? Number(opts.refLine) : null;
    const zeroLine = Boolean(opts.zeroLine);

    const bounds = [...vals];
    if (refLine !== null) bounds.push(refLine);
    if (zeroLine) bounds.push(0);

    let minV = Math.min(...bounds);
    let maxV = Math.max(...bounds);
    if (Math.abs(maxV - minV) < 1e-6) {
      minV -= 1;
      maxV += 1;
    }

    const xAt = (i) => padX + (i / (vals.length - 1)) * (w - padX * 2);
    const yAt = (v) => padY + ((maxV - v) / (maxV - minV)) * (h - padY * 2);

    const stroke = opts.stroke || "#8A94A6";
    const pts = vals.map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`);
    const baseY = zeroLine ? yAt(0) : h - padY + 2;
    const areaPath = `M ${xAt(0).toFixed(1)},${baseY.toFixed(1)} L ${pts.join(" L ")} L ${xAt(vals.length - 1).toFixed(1)},${baseY.toFixed(1)} Z`;

    const parts = [`<svg viewBox="0 0 ${w} ${h}" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">`];
    if (zeroLine) {
      const zy = yAt(0).toFixed(1);
      parts.push(`<line x1="${padX}" y1="${zy}" x2="${w - padX}" y2="${zy}" stroke="#323946" stroke-width="0.9" stroke-dasharray="2,2" />`);
    }
    if (refLine !== null) {
      const ry = yAt(refLine).toFixed(1);
      parts.push(`<line x1="${padX}" y1="${ry}" x2="${w - padX}" y2="${ry}" stroke="#E5A93B" stroke-width="1" stroke-dasharray="2.5,2" stroke-opacity="0.85" />`);
    }
    parts.push(`<path d="${areaPath}" fill="${stroke}" fill-opacity="0.11" />`);
    parts.push(`<polyline points="${pts.join(" ")}" fill="none" stroke="${stroke}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" />`);
    const lastX = xAt(vals.length - 1).toFixed(1);
    const lastY = yAt(vals[vals.length - 1]).toFixed(1);
    parts.push(`<circle cx="${lastX}" cy="${lastY}" r="2.2" fill="${stroke}" />`);
    parts.push("</svg>");
    return parts.join("");
  }

  function renderGaugeBar(rawPct, tone = "amber") {
    const pct = isFiniteNum(rawPct) ? Math.max(0, Math.min(100, Number(rawPct))) : 0;
    const safeTone = ["amber", "pos", "neg", "slate"].includes(tone) ? tone : "amber";
    return `<div class="kpi-gauge-track"><span class="kpi-gauge-fill gauge-${safeTone}" style="width:${pct.toFixed(1)}%"></span></div>`;
  }

  function renderSplitGaugeBar(rawUpPct) {
    if (!isFiniteNum(rawUpPct)) {
      return '<div class="kpi-gauge-track"><span class="kpi-gauge-fill gauge-slate" style="width:0%"></span></div>';
    }
    const up = Math.max(0, Math.min(100, Number(rawUpPct)));
    const dn = Math.max(0, 100 - up);
    return `<div class="kpi-gauge-track"><span class="kpi-gauge-fill gauge-pos" style="width:${up.toFixed(1)}%"></span><span class="kpi-gauge-fill gauge-neg" style="width:${dn.toFixed(1)}%"></span></div>`;
  }

  function setProMetricsExpanded(expanded, persist = true) {
    const toggle = $("pro-metrics-toggle");
    const grid = $("pro-metrics-grid");
    const label = $("pro-metrics-toggle-label");
    if (!toggle || !grid) return;
    toggle.setAttribute("aria-expanded", expanded ? "true" : "false");
    grid.classList.toggle("collapsed", !expanded);
    if (label) label.textContent = expanded ? "Hide" : "Details";
    if (persist) {
      try {
        window.localStorage.setItem(PRO_METRICS_STORAGE_KEY, expanded ? "1" : "0");
      } catch {
        // ignore storage errors
      }
    }
  }

  function initProMetricsToggle() {
    const toggle = $("pro-metrics-toggle");
    if (!toggle) return;
    let initialOpen = false;
    try {
      initialOpen = window.localStorage.getItem(PRO_METRICS_STORAGE_KEY) === "1";
    } catch {
      initialOpen = false;
    }
    setProMetricsExpanded(initialOpen, false);
    toggle.addEventListener("click", () => {
      const currentlyOpen = toggle.getAttribute("aria-expanded") === "true";
      setProMetricsExpanded(!currentlyOpen, true);
    });
  }

  function renderEarningsReport(report) {
    const s = report.summary || {};
    const opt = report.options_implied || null;
    const events = Array.isArray(report.events) ? report.events : [];

    const pureIv = opt ? opt.pure_earnings_implied_move_pct : null;
    const totalIv = opt ? opt.total_expiry_implied_move_pct : null;
    const displayImplied = isFiniteNum(pureIv)
      ? Number(pureIv)
      : isFiniteNum(totalIv)
      ? Number(totalIv)
      : null;
    const impliedLabel = isFiniteNum(pureIv) ? "Pure Implied Move" : "Expiry Implied Move";

    // Compact Ticker Header
    $("hero-ticker").textContent = report.ticker;
    const companyEl = $("hero-company-name");
    if (companyEl) {
      const compName =
        report.company_name ||
        (state.currentFundamentals &&
        state.currentFundamentals.ticker === report.ticker &&
        state.currentFundamentals.company_name) ||
        "";
      companyEl.textContent = compName;
      companyEl.title = compName;
      companyEl.classList.toggle("hidden", !compName);
    }
    $("hero-spot").textContent = `$${Number(report.spot_price || 0).toFixed(2)}`;
    $("hero-asof").textContent = `As of ${fmtDateShort(report.as_of, "N/A")}`;

    const cacheBadge = $("hero-cache-badge");
    cacheBadge.textContent = report.cached ? "CACHED" : "LIVE";
    cacheBadge.className = `status-tag mono ${report.cached ? "status-cached" : "status-live"}`;

    const nextEarn = opt && opt.next_earnings_date ? fmtDateShort(opt.next_earnings_date, "TBD") : "TBD";
    $("hero-next-earnings").textContent = `NEXT EARNINGS: ${nextEarn}`;
    $("hero-sub").textContent = `${events.length}Q BMO/AMC Study`;

    // 1. Implied Move & Valuation
    $("kpi-implied-label").textContent = impliedLabel;
    const valTag = (opt && opt.valuation_vs_history) || "N/A";
    const valEl = $("kpi-val-tag");
    valEl.textContent = valTag;
    valEl.className = `val-tag mono ${
      valTag === "Rich" ? "val-rich" : valTag === "Cheap" ? "val-cheap" : valTag === "Fair" ? "val-fair" : "val-na"
    }`;
    $("kpi-implied-val").textContent = fmtAbsPm(displayImplied, 2);
    if (opt && isFiniteNum(opt.straddle_price) && isFiniteNum(opt.straddle_pct)) {
      $("kpi-implied-sub").textContent = `Straddle $${Number(opt.straddle_price).toFixed(2)} (${Number(opt.straddle_pct).toFixed(2)}%)`;
    } else if (opt && opt.selected_expiry) {
      $("kpi-implied-sub").textContent = `Exp ${fmtDateShort(opt.selected_expiry)} (${opt.dte_days} DTE)`;
    } else {
      $("kpi-implied-sub").textContent = "Options chain unavailable";
    }

    // 2. Avg / Median Realized Move
    $("kpi-quarters-tag").textContent = `${events.length}Q`;
    $("kpi-realized-val").textContent = fmtAbsPm(s.avg_realized_move_pct, 2);
    $("kpi-realized-sub").textContent = `Median ${fmtAbsPm(s.median_realized_move_pct, 2)}`;

    // 3. Exceedance Rate
    const exceedCount =
      displayImplied !== null
        ? events.filter((e) => Math.abs(Number(e.day1_move_pct)) > displayImplied).length
        : 0;
    const exceedPct = displayImplied !== null && events.length ? Math.round((exceedCount / events.length) * 100) : null;
    $("kpi-exceed-tag").textContent = displayImplied !== null ? `${exceedCount}/${events.length}` : "--";
    $("kpi-exceed-val").textContent = exceedPct !== null ? `${exceedPct}%` : "N/A";
    $("kpi-exceed-sub").textContent =
      displayImplied !== null ? `Beat ±${displayImplied.toFixed(2)}% implied` : "No implied benchmark";

    // 4. EPS Beat vs Up-Day %
    const upDays = events.filter((e) => Number(e.day1_move_pct) > 0).length;
    const upPct = events.length ? Math.round((upDays / events.length) * 100) : 0;
    $("kpi-up-tag").textContent = `${upPct}% Up`;
    $("kpi-beat-val").textContent = fmtPctInt(s.eps_beat_rate_pct);
    $("kpi-beat-sub").textContent = `${upDays}/${events.length} positive Day-1 closes`;

    // 5. Intraday Momentum / Follow-Thru
    const gapEvents = events.filter((e) => e.gap_behavior !== "Flat Open");
    const followThru = gapEvents.filter((e) => String(e.gap_behavior || "").endsWith("& Go")).length;
    const ftPct = gapEvents.length ? Math.round((followThru / gapEvents.length) * 100) : null;
    const styleLabel = ftPct === null ? "N/A" : ftPct >= 55 ? "Momentum" : ftPct <= 45 ? "Mean-Rev" : "Balanced";
    const styleEl = $("kpi-style-tag");
    styleEl.textContent = styleLabel;
    styleEl.className = `val-tag mono ${
      styleLabel === "Momentum" ? "val-cheap" : styleLabel === "Mean-Rev" ? "val-fair" : "val-na"
    }`;
    $("kpi-ft-val").textContent = ftPct !== null ? `${ftPct}%` : "N/A";
    $("kpi-ft-sub").textContent = gapEvents.length
      ? `${followThru}/${gapEvents.length} gapped opens continued`
      : "No gapped opens in sample";

    // 6. Gap-Up Fade / Gap-Dn Bounce
    const upCnt = Number(s.gap_up_count || 0);
    const dnCnt = Number(s.gap_down_count || 0);
    $("kpi-gap-counts").textContent = `${upCnt}U / ${dnCnt}D`;
    $("kpi-fade-bounce-val").textContent = `${fmtPctInt(s.gap_up_fade_rate_pct)} / ${fmtPctInt(s.gap_down_bounce_rate_pct)}`;
    $("kpi-fade-bounce-sub").textContent = "Gap-Up Fade · Gap-Dn Bounce";

    // 7. 5D / 20D Drift
    const d5El = $("kpi-drift-val");
    d5El.textContent = fmtArrowSigned(s.avg_drift_5d_pct, 2);
    d5El.className = `metric-val mono ${signClass(s.avg_drift_5d_pct)}`;
    $("kpi-drift-sub").textContent = `20D Avg: ${fmtArrowSigned(s.avg_drift_20d_pct, 2)}`;

    // 8. Options Expiry & BS ATM IV
    const ivSrcMap = {
      black_scholes_solver: "BS SOLVER",
      market_feed: "FEED IV",
      unavailable: "--",
    };
    $("kpi-iv-src").textContent = opt ? ivSrcMap[opt.iv_source] || "IV" : "--";
    if (opt && isFiniteNum(opt.post_earnings_atm_iv)) {
      $("kpi-iv-val").textContent = `${(Number(opt.post_earnings_atm_iv) * 100).toFixed(1)}%`;
    } else {
      $("kpi-iv-val").textContent = "N/A";
    }
    if (opt && opt.selected_expiry) {
      const strikePart = isFiniteNum(opt.atm_strike) ? ` · K=$${Number(opt.atm_strike).toFixed(1)}` : "";
      $("kpi-iv-sub").textContent = `${fmtDateShort(opt.selected_expiry)} (${opt.dte_days} DTE)${strikePart}`;
    } else {
      $("kpi-iv-sub").textContent = "Options chain unavailable";
    }

    // Options methodology note
    const noteEl = $("options-note-bar");
    if (opt && opt.note) {
      noteEl.textContent = `Options Methodology: ${opt.note}`;
      noteEl.classList.remove("hidden");
    } else {
      noteEl.classList.add("hidden");
    }

    // BoardUI Micro-Charts inside the 4 Hero KPI Cards
    const chronologicalEvents = [...events].reverse();
    const absMovesAsc = chronologicalEvents.map((e) => Math.abs(Number(e.day1_move_pct))).filter(isFiniteNum);
    const sparkImpliedEl = $("spark-implied");
    if (sparkImpliedEl) {
      sparkImpliedEl.innerHTML = renderSparklineSvg(absMovesAsc, {
        stroke: "#8A94A6",
        refLine: displayImplied,
      });
    }
    const sparkRealizedEl = $("spark-realized");
    if (sparkRealizedEl) {
      sparkRealizedEl.innerHTML = renderSparklineSvg(absMovesAsc, {
        stroke: "#1EC87B",
      });
    }
    const sparkExceedEl = $("spark-exceed");
    if (sparkExceedEl) {
      const exceedTone = exceedPct === null ? "slate" : exceedPct >= 50 ? "pos" : exceedPct >= 25 ? "amber" : "slate";
      sparkExceedEl.innerHTML = renderGaugeBar(exceedPct ?? 0, exceedTone);
    }
    const sparkIvEl = $("spark-iv");
    if (sparkIvEl) {
      const ivPctVal = opt && isFiniteNum(opt.post_earnings_atm_iv) ? Number(opt.post_earnings_atm_iv) * 100 : null;
      const ivBarPct = ivPctVal !== null ? Math.min(100, (ivPctVal / 150) * 100) : 0;
      const ivTone = ivPctVal === null ? "slate" : ivPctVal >= 85 ? "neg" : ivPctVal >= 45 ? "amber" : "pos";
      sparkIvEl.innerHTML = renderGaugeBar(ivBarPct, ivTone);
    }

    // Progressive Kobra Pro Quant 1-Line Summary Preview
    const proPreview = $("pro-strip-preview");
    if (proPreview) {
      const previewParts = [
        `Beat→Up ${fmtPctInt(s.eps_beat_rate_pct)} (${upPct}% Up)`,
        `Follow-Thru ${ftPct !== null ? `${ftPct}%` : "N/A"}${styleLabel !== "N/A" ? ` · ${styleLabel}` : ""}`,
        `Gap Fade/Bn ${fmtPctInt(s.gap_up_fade_rate_pct)} / ${fmtPctInt(s.gap_down_bounce_rate_pct)}`,
        `5D Drift ${fmtArrowSigned(s.avg_drift_5d_pct, 2)}`,
      ];
      proPreview.textContent = previewParts.join("   ·   ");
    }

    // Chart + ATM Greeks + Scenario Simulator + Table
    renderEarningsChart(report);
    renderAtmGreeks(opt, report.spot_price);
    renderEventsTable(events);
  }

  // --- ATM Options & Greeks Panel (32% Right Panel) ---
  function renderAtmGreeks(opt, fallbackSpot = null) {
    const body = $("greeks-body");
    const expMeta = $("greeks-expiry-meta");

    if (opt && opt.selected_expiry) {
      expMeta.textContent = `${fmtDateShort(opt.selected_expiry)} · ${opt.dte_days} DTE`;
    } else {
      expMeta.textContent = "No expiry";
    }

    const g = opt && opt.atm_greeks ? opt.atm_greeks : null;

    const summaryStripHtml =
      opt && isFiniteNum(opt.atm_strike)
        ? `
          <div class="greeks-summary-strip">
            <div class="greeks-stat">
              <div class="greeks-stat-lbl">ATM Strike</div>
              <div class="greeks-stat-val mono">$${Number(opt.atm_strike).toFixed(2)}</div>
            </div>
            <div class="greeks-stat">
              <div class="greeks-stat-lbl">Call / Put Mid</div>
              <div class="greeks-stat-val mono">${fmtNum(opt.call_mid, 2, "$")} / ${fmtNum(opt.put_mid, 2, "$")}</div>
            </div>
            <div class="greeks-stat">
              <div class="greeks-stat-lbl">Straddle</div>
              <div class="greeks-stat-val mono text-amber">${fmtNum(opt.straddle_price, 2, "$")}</div>
            </div>
          </div>
        `
        : "";

    if (!g || !g.call || !g.put) {
      body.innerHTML = `${summaryStripHtml}<div class="greeks-empty">Greeks unavailable for this expiry</div>`;
      initScenarioSimulator(null, fallbackSpot);
      return;
    }

    const call = g.call;
    const put = g.put;
    const straddleTheta = g.straddle_theta_daily;
    const straddleVega = g.straddle_vega_per_1pct;
    const thetaValCls = isFiniteNum(straddleTheta) && Number(straddleTheta) > 0 ? "pos" : "neg";

    body.innerHTML = `
      ${summaryStripHtml}
      <table class="greeks-table">
        <thead>
          <tr>
            <th>Greek</th>
            <th class="num">ATM Call</th>
            <th class="num">ATM Put</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td class="greek-name">BS Price</td>
            <td class="num mono">${fmtNum(call.price, 2, "$")}</td>
            <td class="num mono">${fmtNum(put.price, 2, "$")}</td>
          </tr>
          <tr>
            <td class="greek-name">Delta (Δ)</td>
            <td class="num mono pos">${fmtSigned(call.delta, 3, "")}</td>
            <td class="num mono neg">${fmtSigned(put.delta, 3, "")}</td>
          </tr>
          <tr>
            <td class="greek-name">Gamma (Γ)</td>
            <td class="num mono">${fmtNum(call.gamma, 4)}</td>
            <td class="num mono">${fmtNum(put.gamma, 4)}</td>
          </tr>
          <tr>
            <td class="greek-name">Vega / 1% IV</td>
            <td class="num mono">${fmtNum(call.vega_per_1pct, 3, "$")}</td>
            <td class="num mono">${fmtNum(put.vega_per_1pct, 3, "$")}</td>
          </tr>
          <tr>
            <td class="greek-name">Daily Theta</td>
            <td class="num mono ${signClass(call.theta_daily)}">${fmtDollarSigned(call.theta_daily, 3)}</td>
            <td class="num mono ${signClass(put.theta_daily)}">${fmtDollarSigned(put.theta_daily, 3)}</td>
          </tr>
        </tbody>
      </table>
      <div class="theta-burn-box">
        <div>
          <div class="theta-burn-lbl">Straddle Daily Theta Burn</div>
          <div class="theta-burn-sub mono">Straddle Vega: ${fmtNum(straddleVega, 3, "$")} / 1% IV</div>
        </div>
        <div class="theta-burn-val mono ${thetaValCls}">${fmtDollarSigned(straddleTheta, 2, "/day")}</div>
      </div>
    `;
    initScenarioSimulator(opt, fallbackSpot);
  }

  // --- Interactive Inline SVG Bar Chart (Earnings) ---
  function renderEarningsChart(report) {
    const container = $("earnings-chart-container");
    const events = Array.isArray(report.events) ? [...report.events].reverse() : [];
    const opt = report.options_implied || {};
    const metric = state.chartMetric;

    const pureIv = opt.pure_earnings_implied_move_pct;
    const totalIv = opt.total_expiry_implied_move_pct;
    const rawImplied = isFiniteNum(pureIv) ? Number(pureIv) : isFiniteNum(totalIv) ? Number(totalIv) : null;
    const impliedMove = metric === "day1_move_pct" ? rawImplied : null;

    const metricMeta = {
      day1_move_pct: {
        title: "Historical Day-1 Move (%) vs Options Implied Band",
        sub: "Close-to-Close Reaction",
      },
      gap_pct: {
        title: "Historical Overnight Earnings Open Gap (%)",
        sub: "Prior Close to Reaction Open",
      },
      drift_5d_pct: {
        title: "5-Trading-Day Post-Earnings Drift (%)",
        sub: "T0 Close to T+5 Close",
      },
    };
    const info = metricMeta[metric] || metricMeta.day1_move_pct;
    $("chart-title").textContent = info.title;
    $("chart-subtitle").textContent = `${info.sub}${
      impliedMove !== null ? ` · Implied Band ±${impliedMove.toFixed(1)}%` : ""
    }`;

    const width = 660;
    const height = 248;
    const padL = 44;
    const padR = impliedMove !== null ? 68 : 16;
    const padT = 22;
    const padB = 34;
    const plotW = width - padL - padR;
    const plotH = height - padT - padB;

    if (!events.length) {
      container.innerHTML = `
        <svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg">
          <text x="${width / 2}" y="${height / 2}" text-anchor="middle" fill="#5C6470" font-size="12" font-family="IBM Plex Sans, Helvetica Neue, Arial, sans-serif">
            No historical earnings events available for this ticker.
          </text>
        </svg>`;
      return;
    }

    const numericValues = events
      .map((e) => e[metric])
      .filter(isFiniteNum)
      .map(Number);

    const maxAbs = Math.max(
      ...numericValues.map((v) => Math.abs(v)),
      impliedMove !== null ? Math.abs(impliedMove) : 0,
      6
    );
    const step = maxAbs > 18 ? 10 : maxAbs > 8 ? 5 : 2;
    const yLim = Math.max(step * 2, (Math.floor(maxAbs / step) + 1) * step);

    const yOf = (v) => padT + ((yLim - v) / (2 * yLim)) * plotH;
    const zeroY = yOf(0);

    const svgParts = [
      `<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Historical earnings move bar chart">`,
    ];

    // Ultra-subtle rgba(255,255,255,0.05) gridlines
    for (let tick = -yLim; tick <= yLim + 0.001; tick += step) {
      const yy = yOf(tick);
      const isZero = Math.abs(tick) < 0.01;
      const stroke = isZero ? "#323946" : "rgba(255,255,255,0.05)";
      const sw = isZero ? "1.2" : "1";
      const label = isZero ? "0%" : `${tick > 0 ? "+" : ""}${Math.round(tick)}%`;
      svgParts.push(
        `<line x1="${padL}" y1="${yy.toFixed(1)}" x2="${width - padR}" y2="${yy.toFixed(1)}" stroke="${stroke}" stroke-width="${sw}" />`
      );
      svgParts.push(
        `<text x="${padL - 7}" y="${(yy + 3.5).toFixed(1)}" text-anchor="end" fill="#5C6470" font-size="10" font-family="IBM Plex Mono, Consolas, monospace">${label}</text>`
      );
    }

    // Amber dashed Implied Band with guaranteed non-overlapping right-side labels
    if (impliedMove !== null && impliedMove > 0) {
      const yTop = yOf(impliedMove);
      const yBot = yOf(-impliedMove);
      svgParts.push(
        `<rect x="${padL}" y="${yTop.toFixed(1)}" width="${plotW}" height="${Math.max(1, yBot - yTop).toFixed(1)}" fill="#E5A93B" fill-opacity="0.07" />`
      );
      svgParts.push(
        `<line x1="${padL}" y1="${yTop.toFixed(1)}" x2="${width - padR}" y2="${yTop.toFixed(1)}" stroke="#E5A93B" stroke-width="1.2" stroke-dasharray="5,3" />`
      );
      svgParts.push(
        `<line x1="${padL}" y1="${yBot.toFixed(1)}" x2="${width - padR}" y2="${yBot.toFixed(1)}" stroke="#E5A93B" stroke-width="1.2" stroke-dasharray="5,3" />`
      );

      let topLblY = yTop + 3.5;
      let botLblY = yBot + 3.5;
      const minGap = 14;
      if (botLblY - topLblY < minGap) {
        const mid = (topLblY + botLblY) / 2;
        topLblY = mid - minGap / 2;
        botLblY = mid + minGap / 2;
      }
      topLblY = Math.max(padT + 8, Math.min(height - padB - minGap, topLblY));
      botLblY = Math.max(topLblY + minGap, Math.min(height - padB - 2, botLblY));

      const lblX = width - padR + 6;
      svgParts.push(
        `<text x="${lblX}" y="${topLblY.toFixed(1)}" text-anchor="start" fill="#E5A93B" font-size="9.5" font-weight="700" font-family="IBM Plex Mono, Consolas, monospace">+${impliedMove.toFixed(1)}% IV</text>`
      );
      svgParts.push(
        `<text x="${lblX}" y="${botLblY.toFixed(1)}" text-anchor="start" fill="#E5A93B" font-size="9.5" font-weight="700" font-family="IBM Plex Mono, Consolas, monospace">-${impliedMove.toFixed(1)}% IV</text>`
      );
    }

    // Kobra vertical dashed crosshair guide (tracks active hovered/focused bar)
    svgParts.push(
      `<line class="chart-crosshair" x1="0" y1="${padT}" x2="0" y2="${(height - padB).toFixed(1)}" />`
    );

    // Bars
    const slotW = plotW / events.length;
    const barW = Math.min(30, Math.max(8, slotW * 0.56));
    const showAllBarLabels = events.length <= 14;

    events.forEach((ev, idx) => {
      const rawVal = ev[metric];
      const cx = padL + (idx + 0.5) * slotW;
      const qLabel = shortQuarter(ev.earnings_date);

      if (events.length <= 14 || idx % 2 === 0) {
        svgParts.push(
          `<text x="${cx.toFixed(1)}" y="${height - 10}" text-anchor="middle" fill="#8A94A6" font-size="9.5" font-family="IBM Plex Sans, Helvetica Neue, Arial, sans-serif">${escapeHtml(qLabel)}</text>`
        );
      }

      if (!isFiniteNum(rawVal)) {
        svgParts.push(
          `<text x="${cx.toFixed(1)}" y="${(zeroY - 5).toFixed(1)}" text-anchor="middle" fill="#5F6878" font-size="9">N/A</text>`
        );
        return;
      }

      const v = Number(rawVal);
      const yv = yOf(v);
      const bx = cx - barW / 2;
      const by = Math.min(yv, zeroY);
      const bh = Math.max(2, Math.abs(yv - zeroY));
      const isPos = v >= 0;
      const exceeds = impliedMove !== null && Math.abs(v) > impliedMove;
      const fill = isPos ? "#1EC87B" : "#F05252";
      const opacity = exceeds ? "0.95" : "0.80";
      const animCls = isPos ? "bar-anim-up" : "bar-anim-down";
      const delayMs = idx * 42;
      const slotLeft = padL + idx * slotW;
      const barAria = `${fmtDateShort(ev.earnings_date)} ${ev.session || ""} ${info.title}: ${fmtSigned(v, 1)}`;

      svgParts.push(
        `<rect class="bar-slot-hit" data-idx="${idx}" x="${slotLeft.toFixed(1)}" y="${padT}" width="${slotW.toFixed(1)}" height="${plotH.toFixed(1)}" />`
      );
      svgParts.push(
        `<rect class="bar-hit ${animCls}" style="--bar-delay:${delayMs}ms" data-idx="${idx}" data-cx="${cx.toFixed(1)}" tabindex="0" role="button" aria-label="${escapeHtml(
          barAria
        )}" x="${bx.toFixed(1)}" y="${by.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="3" fill="${fill}" fill-opacity="${opacity}" />`
      );

      if (showAllBarLabels) {
        let lblY = isPos ? by - 5 : by + bh + 11;
        lblY = Math.max(12, Math.min(height - padB + 4, lblY));
        svgParts.push(
          `<text class="bar-val-anim" x="${cx.toFixed(1)}" y="${lblY.toFixed(1)}" text-anchor="middle" fill="${fill}" font-size="9" font-weight="700" font-family="IBM Plex Mono, Consolas, monospace" style="--bar-delay:${delayMs}ms;paint-order:stroke;stroke:#13161B;stroke-width:3px;stroke-linejoin:round;pointer-events:none;">${v >= 0 ? "+" : ""}${v.toFixed(1)}%</text>`
        );
      }
    });

    svgParts.push("</svg>");
    container.innerHTML = svgParts.join("\n");

    const tooltip = $("chart-tooltip");
    const stage = container.parentElement;
    const metricLabels = {
      day1_move_pct: "Day-1 Move",
      gap_pct: "Overnight Gap",
      drift_5d_pct: "5D Drift",
    };
    const activeMetricLbl = metricLabels[metric] || "Day-1 Move";

    bindChartBarInteractions(container, stage, tooltip, events, (ev) => {
      const primaryVal = ev[metric];
      const epsParts = [];
      if (isFiniteNum(ev.eps_surprise_pct)) {
        epsParts.push(fmtSigned(ev.eps_surprise_pct, 1));
      }
      if (isFiniteNum(ev.eps_actual) && isFiniteNum(ev.eps_estimate)) {
        epsParts.push(`(${fmtNum(ev.eps_actual, 2, "$")} vs ${fmtNum(ev.eps_estimate, 2, "$")})`);
      }
      const epsRowHtml = epsParts.length
        ? `<div class="tt-row"><span>EPS Surprise</span><span class="mono ${signClass(ev.eps_surprise_pct)}">${escapeHtml(
            epsParts.join(" ")
          )}</span></div>`
        : "";
      return `
        <div class="tt-head mono">
          <span>${escapeHtml(fmtDateShort(ev.earnings_date))}</span>
          <span class="tt-head-sub">${escapeHtml(ev.session || "")}</span>
        </div>
        <div class="tt-primary">
          <span class="tt-primary-lbl">${escapeHtml(activeMetricLbl)}</span>
          <span class="tt-primary-val mono ${signClass(primaryVal)}">${fmtSigned(primaryVal, 1)}</span>
        </div>
        <div class="tt-row"><span>Day-1 Move</span><strong class="mono ${signClass(ev.day1_move_pct)}">${fmtSigned(ev.day1_move_pct, 2)}</strong></div>
        <div class="tt-row"><span>Overnight Gap</span><span class="mono ${signClass(ev.gap_pct)}">${fmtSigned(ev.gap_pct, 2)}</span></div>
        <div class="tt-row"><span>5D Drift</span><span class="mono ${signClass(ev.drift_5d_pct)}">${fmtSigned(ev.drift_5d_pct, 2)}</span></div>
        ${epsRowHtml}
        <div class="tt-row"><span>Behavior</span><span>${escapeHtml(ev.gap_behavior || "—")}</span></div>
      `;
    });
  }

  function bindChartBarInteractions(container, stage, tooltip, items, renderHtml) {
    if (!container || !stage || !tooltip) return;
    const barsByIdx = new Map();
    container.querySelectorAll(".bar-hit").forEach((b) => {
      barsByIdx.set(Number(b.dataset.idx), b);
    });
    const crosshair = container.querySelector(".chart-crosshair");

    let activeIdx = null;

    function clearActive() {
      if (activeIdx !== null && barsByIdx.has(activeIdx)) {
        barsByIdx.get(activeIdx).classList.remove("is-active");
      }
      if (crosshair) {
        crosshair.classList.remove("is-visible");
      }
      activeIdx = null;
      tooltip.classList.add("hidden");
    }

    function showForIndex(idx, evtOrEl) {
      const item = items[idx];
      if (!item) return;
      if (activeIdx !== null && activeIdx !== idx && barsByIdx.has(activeIdx)) {
        barsByIdx.get(activeIdx).classList.remove("is-active");
      }
      activeIdx = idx;
      const bar = barsByIdx.get(idx);
      if (bar) {
        bar.classList.add("is-active");
        if (crosshair && bar.dataset.cx) {
          crosshair.setAttribute("x1", bar.dataset.cx);
          crosshair.setAttribute("x2", bar.dataset.cx);
          crosshair.classList.add("is-visible");
        }
      }

      tooltip.innerHTML = renderHtml(item, idx);
      tooltip.classList.remove("hidden");
      positionTooltip(evtOrEl || bar, stage, tooltip);
    }

    container.querySelectorAll(".bar-slot-hit, .bar-hit").forEach((el) => {
      const idx = Number(el.dataset.idx);
      el.addEventListener("mouseenter", (evt) => showForIndex(idx, evt));
      el.addEventListener("mousemove", (evt) => {
        if (activeIdx === idx) positionTooltip(evt, stage, tooltip);
      });
      el.addEventListener("mouseleave", () => clearActive());
    });

    barsByIdx.forEach((bar, idx) => {
      bar.addEventListener("focus", () => showForIndex(idx, bar));
      bar.addEventListener("blur", () => clearActive());
      bar.addEventListener("click", () => {
        if (activeIdx === idx && !tooltip.classList.contains("hidden")) {
          clearActive();
        } else {
          showForIndex(idx, bar);
        }
      });
    });

    const svg = container.querySelector("svg");
    if (svg) {
      svg.addEventListener("mouseleave", () => clearActive(), { passive: true });
    }
  }

  function positionTooltip(evtOrEl, stage, tooltip) {
    const rect = stage.getBoundingClientRect();
    const ttW = tooltip.offsetWidth || 204;
    const ttH = tooltip.offsetHeight || 132;
    const pad = 6;

    let anchorX;
    let anchorY;
    if (evtOrEl && typeof evtOrEl.clientX === "number") {
      anchorX = evtOrEl.clientX - rect.left;
      anchorY = evtOrEl.clientY - rect.top;
    } else if (evtOrEl && typeof evtOrEl.getBoundingClientRect === "function") {
      const bRect = evtOrEl.getBoundingClientRect();
      anchorX = bRect.left - rect.left + bRect.width / 2;
      anchorY = bRect.top - rect.top;
    } else {
      anchorX = rect.width / 2;
      anchorY = rect.height / 2;
    }

    let left = anchorX + 12;
    if (left + ttW > rect.width - pad) {
      left = anchorX - ttW - 12;
    }
    left = Math.max(pad, Math.min(rect.width - ttW - pad, left));

    let top = anchorY - 12;
    if (top + ttH > rect.height - pad) {
      top = rect.height - ttH - pad;
    }
    top = Math.max(pad, Math.min(rect.height - ttH - pad, top));

    tooltip.style.left = `${Math.round(left)}px`;
    tooltip.style.top = `${Math.round(top)}px`;
  }

  // --- Dense 12-Quarter Historical Table ---
  function renderEventsTable(events) {
    const tbody = $("events-tbody");
    $("table-meta").textContent = `${events.length} quarters · BMO/AMC reaction-day aligned · Most recent first`;

    if (!events.length) {
      tbody.innerHTML =
        '<tr><td colspan="12" class="table-empty-cell">No historical earnings events found.</td></tr>';
      return;
    }

    tbody.innerHTML = events
      .map((ev) => {
        const beh = String(ev.gap_behavior || "Flat Open");
        const behCls = beh.endsWith("& Go") ? "beh-go" : beh === "Flat Open" ? "beh-flat" : "beh-fade";
        return `
          <tr>
            <td class="mono">${escapeHtml(fmtDateShort(ev.earnings_date))}</td>
            <td><span class="sess-code mono">${escapeHtml(ev.session)}</span></td>
            <td class="mono text-secondary">${escapeHtml(fmtDateShort(ev.reaction_date))}</td>
            <td class="num mono">${fmtNum(ev.eps_estimate, 2, "$")}</td>
            <td class="num mono">${fmtNum(ev.eps_actual, 2, "$")}</td>
            <td class="num mono ${signClass(ev.eps_surprise_pct)}">${fmtSigned(ev.eps_surprise_pct, 1)}</td>
            <td class="num mono ${signClass(ev.gap_pct)}">${fmtSigned(ev.gap_pct, 2)}</td>
            <td class="num mono ${signClass(ev.intraday_pct)}">${fmtSigned(ev.intraday_pct, 2)}</td>
            <td class="num mono cell-strong ${signClass(ev.day1_move_pct)}">${fmtArrowSigned(ev.day1_move_pct, 2)}</td>
            <td class="num mono ${signClass(ev.drift_5d_pct)}">${fmtSigned(ev.drift_5d_pct, 2)}</td>
            <td class="num mono ${signClass(ev.drift_20d_pct)}">${fmtSigned(ev.drift_20d_pct, 2)}</td>
            <td><span class="beh-text ${behCls}">${escapeHtml(beh)}</span></td>
          </tr>
        `;
      })
      .join("");
  }

  // --- SEC EDGAR Quarterly Financials (Non-Blocking + AbortController) ---
  let fundamentalsAbortController = null;
  let fundamentalsRequestSeq = 0;

  async function loadFundamentals(ticker, refresh = false) {
    if (fundamentalsAbortController) {
      fundamentalsAbortController.abort();
    }
    fundamentalsAbortController = new AbortController();
    const reqId = ++fundamentalsRequestSeq;
    state.currentFundamentals = null;

    $("fundamentals-meta").textContent = `${ticker} · Syncing filings...`;
    const trendTag = $("fundamentals-trend-tag");
    trendTag.textContent = "--";
    trendTag.className = "val-tag val-na mono hidden";
    $("fundamentals-content").classList.add("hidden");
    $("fundamentals-unavailable").classList.add("hidden");
    const loadingText = $("fundamentals-loading-text");
    if (loadingText) {
      loadingText.textContent = `Loading ${ticker} quarterly financials`;
    }
    $("fundamentals-loading").classList.remove("hidden");

    const url = `/api/v1/fundamentals/${encodeURIComponent(ticker)}?quarters=8${refresh ? "&refresh=true" : ""}`;
    try {
      const resp = await fetch(url, { signal: fundamentalsAbortController.signal });
      if (reqId !== fundamentalsRequestSeq) return;
      if (!resp.ok) {
        let detail = `HTTP ${resp.status}`;
        try {
          const errJson = await resp.json();
          if (errJson && errJson.detail) detail = errJson.detail;
        } catch {
          // ignore parse error
        }
        const err = new Error(detail);
        err.status = resp.status;
        throw err;
      }
      const data = await resp.json();
      if (reqId !== fundamentalsRequestSeq) return;
      state.currentFundamentals = data;
      renderFundamentals(data);
    } catch (err) {
      if (err && err.name === "AbortError") return;
      if (reqId !== fundamentalsRequestSeq) return;
      const retryable = !err || err.status !== 404;
      renderFundamentalsUnavailable(ticker, err && err.message ? err.message : "Unavailable", retryable);
    }
  }

  function renderFundamentalsUnavailable(ticker, reason, retryable = false) {
    $("fundamentals-loading").classList.add("hidden");
    $("fundamentals-content").classList.add("hidden");
    $("fundamentals-meta").textContent = `${ticker} · Unavailable`;
    const trendTag = $("fundamentals-trend-tag");
    trendTag.className = "val-tag val-na mono hidden";
    const isNotFound = !retryable || /^HTTP 404$/i.test(String(reason || ""));
    const msg = isNotFound
      ? `Quarterly financials unavailable for ${ticker}.`
      : `Could not load quarterly financials for ${ticker}.`;
    $("fundamentals-unavailable-text").textContent = msg;
    const retryBtn = $("fundamentals-retry-btn");
    if (retryBtn) {
      retryBtn.classList.toggle("hidden", isNotFound);
    }
    $("fundamentals-unavailable").classList.remove("hidden");
  }

  function renderFundamentals(data) {
    const summary = data.summary || {};
    const rawQuarters = Array.isArray(data.quarters) ? data.quarters : [];
    const ticker = data.ticker || state.ticker;
    const companyEl = $("hero-company-name");
    if (companyEl && data.company_name && ticker === state.ticker && !companyEl.textContent.trim()) {
      companyEl.textContent = data.company_name;
      companyEl.title = data.company_name;
      companyEl.classList.remove("hidden");
    }

    const metaParts = [];
    if (data.company_name) metaParts.push(data.company_name);
    if (data.as_of) metaParts.push(`As of ${fmtDateShort(data.as_of)}`);
    $("fundamentals-meta").textContent = metaParts.length ? metaParts.join(" · ") : `${ticker} · SEC Filings`;

    if (!rawQuarters.length) {
      $("fundamentals-loading").classList.add("hidden");
      $("fundamentals-content").classList.add("hidden");
      $("fundamentals-trend-tag").className = "val-tag val-na mono hidden";
      $("fundamentals-unavailable-text").textContent = `No quarterly financial filings available for ${ticker}.`;
      $("fundamentals-unavailable").classList.remove("hidden");
      return;
    }

    // Sort most-recent-first for table, chronological ascending for bar chart
    const quartersDesc = [...rawQuarters].sort((a, b) =>
      String(b.period_end || "").localeCompare(String(a.period_end || ""))
    );
    const quartersAsc = [...quartersDesc].reverse();
    const latestQ = quartersDesc[0] || {};
    const qCount = summary.quarters_available ?? quartersDesc.length;

    // Trend semantic badge: Expanding / Stable / Contracting
    const trendRaw = summary.revenue_trend ? String(summary.revenue_trend) : "";
    const trendTag = $("fundamentals-trend-tag");
    if (trendRaw) {
      const lower = trendRaw.toLowerCase();
      const trendCls =
        lower === "expanding"
          ? "val-cheap"
          : lower === "contracting"
          ? "val-rich"
          : lower === "stable"
          ? "val-fair"
          : "val-na";
      trendTag.textContent = trendRaw;
      trendTag.className = `val-tag mono ${trendCls}`;
    } else {
      trendTag.className = "val-tag val-na mono hidden";
    }

    // 4-Column Summary Strip
    $("fund-quarters-tag").textContent = `${qCount}Q`;
    const latestRev = isFiniteNum(summary.latest_revenue_musd) ? summary.latest_revenue_musd : latestQ.revenue_musd;
    $("fund-rev-val").textContent = fmtUsdMillions(latestRev, 2, 1, "N/A");
    $("fund-rev-sub").textContent = `${latestQ.fiscal_label || latestQ.period_end || "Latest"}${
      latestQ.form ? ` · ${latestQ.form}` : ""
    }`;

    const yoyVal = isFiniteNum(summary.latest_revenue_yoy_pct) ? summary.latest_revenue_yoy_pct : latestQ.revenue_yoy_pct;
    const yoyEl = $("fund-yoy-val");
    yoyEl.textContent = fmtArrowSigned(yoyVal, 1);
    yoyEl.className = `metric-val mono ${signClass(yoyVal)}`;
    $("fund-yoy-tag").textContent = data.cached ? "CACHED" : "YOY";
    $("fund-yoy-sub").textContent = trendRaw ? `Revenue trend: ${trendRaw}` : "Year-over-year revenue";

    const netMargin = isFiniteNum(summary.latest_net_margin_pct)
      ? summary.latest_net_margin_pct
      : latestQ.net_margin_pct;
    const nmEl = $("fund-net-margin-val");
    nmEl.textContent = fmtPctFixed(netMargin, 1, "N/A");
    nmEl.className = `metric-val mono ${signClass(netMargin)}`;
    $("fund-net-margin-sub").textContent = isFiniteNum(summary.avg_net_margin_pct)
      ? `Avg ${qCount}Q: ${Number(summary.avg_net_margin_pct).toFixed(1)}%`
      : "GAAP Net Income / Rev";

    const grossMargin = isFiniteNum(summary.latest_gross_margin_pct)
      ? summary.latest_gross_margin_pct
      : latestQ.gross_margin_pct;
    $("fund-gross-margin-val").textContent = fmtPctFixed(grossMargin, 1, "N/A");
    $("fund-gross-margin-sub").textContent = isFiniteNum(latestQ.operating_margin_pct)
      ? `Op Margin: ${Number(latestQ.operating_margin_pct).toFixed(1)}%`
      : "GAAP Gross Profit / Rev";

    $("fund-chart-meta").textContent = `${quartersAsc.length}Q Chronological`;

    // BoardUI Micro-Charts inside the 4 Fundamentals Cards
    const revSeries = quartersAsc.map((q) => q.revenue_musd).filter(isFiniteNum);
    const sparkFundRev = $("spark-fund-rev");
    if (sparkFundRev) {
      sparkFundRev.innerHTML = renderSparklineSvg(revSeries, { stroke: "#E5A93B" });
    }
    const yoySeries = quartersAsc.map((q) => q.revenue_yoy_pct).filter(isFiniteNum);
    const sparkFundYoy = $("spark-fund-yoy");
    if (sparkFundYoy) {
      const yoyStroke = isFiniteNum(yoyVal) && Number(yoyVal) < 0 ? "#F05252" : "#1EC87B";
      sparkFundYoy.innerHTML = renderSparklineSvg(yoySeries, { stroke: yoyStroke, zeroLine: true });
    }
    const sparkFundNm = $("spark-fund-nm");
    if (sparkFundNm) {
      const nmVal = isFiniteNum(netMargin) ? Number(netMargin) : null;
      sparkFundNm.innerHTML = renderGaugeBar(
        nmVal !== null ? Math.min(100, Math.max(0, Math.abs(nmVal))) : 0,
        nmVal === null ? "slate" : nmVal >= 0 ? "pos" : "neg"
      );
    }
    const sparkFundGm = $("spark-fund-gm");
    if (sparkFundGm) {
      const gmVal = isFiniteNum(grossMargin) ? Number(grossMargin) : null;
      sparkFundGm.innerHTML = renderGaugeBar(
        gmVal !== null ? Math.min(100, Math.max(0, gmVal)) : 0,
        gmVal === null ? "slate" : gmVal >= 40 ? "pos" : "amber"
      );
    }

    renderFundamentalsChart(quartersAsc);
    renderFundamentalsTable(quartersDesc);

    $("fundamentals-loading").classList.add("hidden");
    $("fundamentals-unavailable").classList.add("hidden");
    $("fundamentals-content").classList.remove("hidden");
  }

  function renderFundamentalsChart(quartersAsc) {
    const container = $("fundamentals-chart-container");
    const items = quartersAsc.slice(-8);
    const width = 420;
    const height = 228;
    const padL = 48;
    const padR = 12;
    const padT = 22;
    const padB = 34;
    const plotW = width - padL - padR;
    const plotH = height - padT - padB;

    const numericRevs = items.map((q) => q.revenue_musd).filter(isFiniteNum).map(Number);
    if (!items.length || !numericRevs.length) {
      container.innerHTML = `
        <svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg">
          <text x="${width / 2}" y="${height / 2}" text-anchor="middle" fill="#5C6470" font-size="11.5" font-family="IBM Plex Sans, Helvetica Neue, Arial, sans-serif">
            No quarterly revenue series available.
          </text>
        </svg>`;
      return;
    }

    const rawMax = Math.max(...numericRevs, 0);
    const rawMin = Math.min(...numericRevs, 0);
    const yMax = niceCeiling(Math.max(rawMax * 1.12, 1));
    const yMin = rawMin < 0 ? -niceCeiling(Math.abs(rawMin) * 1.12) : 0;
    const ySpan = Math.max(yMax - yMin, 1);
    const yOf = (v) => padT + ((yMax - v) / ySpan) * plotH;
    const zeroY = yOf(0);

    const svgParts = [
      `<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Quarterly revenue bar chart">`,
    ];

    // 4 horizontal gridlines
    const steps = 4;
    for (let i = 0; i <= steps; i++) {
      const val = yMin + (ySpan * i) / steps;
      const yy = yOf(val);
      const isZero = Math.abs(val) < 1e-6;
      svgParts.push(
        `<line x1="${padL}" y1="${yy.toFixed(1)}" x2="${width - padR}" y2="${yy.toFixed(1)}" stroke="${
          isZero ? "#323946" : "rgba(255,255,255,0.05)"
        }" stroke-width="${isZero ? "1.2" : "1"}" />`
      );
      svgParts.push(
        `<text x="${padL - 6}" y="${(yy + 3.5).toFixed(1)}" text-anchor="end" fill="#5C6470" font-size="9.5" font-family="IBM Plex Mono, Consolas, monospace">${escapeHtml(
          fmtUsdMillionsCompact(val)
        )}</text>`
      );
    }

    const slotW = plotW / items.length;
    const barW = Math.min(34, Math.max(12, slotW * 0.56));

    items.forEach((q, idx) => {
      const cx = padL + (idx + 0.5) * slotW;
      const xLbl = q.fiscal_label || shortQuarter(q.period_end);
      svgParts.push(
        `<text x="${cx.toFixed(1)}" y="${height - 10}" text-anchor="middle" fill="#848D9C" font-size="9" font-family="IBM Plex Mono, Consolas, monospace">${escapeHtml(
          xLbl
        )}</text>`
      );

      if (!isFiniteNum(q.revenue_musd)) {
        svgParts.push(
          `<text x="${cx.toFixed(1)}" y="${(zeroY - 5).toFixed(1)}" text-anchor="middle" fill="#5C6470" font-size="9">N/A</text>`
        );
        return;
      }

      const v = Number(q.revenue_musd);
      const yv = yOf(v);
      const bx = cx - barW / 2;
      const by = Math.min(yv, zeroY);
      const bh = Math.max(2, Math.abs(yv - zeroY));
      const fill = v >= 0 ? "#E5A93B" : "#EF4444";
      const animCls = v >= 0 ? "bar-anim-up" : "bar-anim-down";
      const delayMs = idx * 50;
      const slotLeft = padL + idx * slotW;
      const barAria = `${xLbl} revenue ${fmtUsdMillions(v)}`;

      svgParts.push(
        `<rect class="bar-slot-hit" data-idx="${idx}" x="${slotLeft.toFixed(1)}" y="${padT}" width="${slotW.toFixed(1)}" height="${plotH.toFixed(1)}" />`
      );
      svgParts.push(
        `<rect class="bar-hit ${animCls}" style="--bar-delay:${delayMs}ms" data-idx="${idx}" tabindex="0" role="button" aria-label="${escapeHtml(
          barAria
        )}" x="${bx.toFixed(1)}" y="${by.toFixed(1)}" width="${barW.toFixed(
          1
        )}" height="${bh.toFixed(1)}" rx="1.5" fill="${fill}" fill-opacity="0.84" />`
      );

      const lblY = v >= 0 ? Math.max(12, by - 5) : Math.min(height - padB + 4, by + bh + 11);
      svgParts.push(
        `<text class="bar-val-anim" x="${cx.toFixed(1)}" y="${lblY.toFixed(
          1
        )}" text-anchor="middle" fill="#E6E8EC" font-size="8.5" font-weight="600" font-family="IBM Plex Mono, Consolas, monospace" style="--bar-delay:${delayMs}ms;paint-order:stroke;stroke:#13161B;stroke-width:3px;stroke-linejoin:round;pointer-events:none;">${escapeHtml(
          fmtUsdMillionsCompact(v)
        )}</text>`
      );
    });

    svgParts.push("</svg>");
    container.innerHTML = svgParts.join("\n");

    const tooltip = $("fundamentals-chart-tooltip");
    const stage = container.parentElement;
    bindChartBarInteractions(container, stage, tooltip, items, (q) => `
      <div class="tt-head mono">
        <span>${escapeHtml(q.fiscal_label || q.period_end)}</span>
        <span class="tt-head-sub">${escapeHtml(q.form || "FILING")}</span>
      </div>
      <div class="tt-primary">
        <span class="tt-primary-lbl">Revenue</span>
        <span class="tt-primary-val mono text-amber">${escapeHtml(fmtUsdMillions(q.revenue_musd))}</span>
      </div>
      <div class="tt-row"><span>Period End</span><span class="mono">${escapeHtml(fmtDateShort(q.period_end, "—"))}</span></div>
      <div class="tt-row"><span>Rev YoY</span><span class="mono ${signClass(q.revenue_yoy_pct)}">${fmtSigned(q.revenue_yoy_pct, 1)}</span></div>
      <div class="tt-row"><span>Net Income</span><span class="mono ${signClass(q.net_income_musd)}">${escapeHtml(fmtUsdMillions(q.net_income_musd))}</span></div>
      <div class="tt-row"><span>Net / Gross Marg</span><span class="mono">${fmtPctFixed(q.net_margin_pct, 1)} / ${fmtPctFixed(q.gross_margin_pct, 1)}</span></div>
      ${
        isFiniteNum(q.operating_margin_pct)
          ? `<div class="tt-row"><span>Op Margin</span><span class="mono">${fmtPctFixed(q.operating_margin_pct, 1)}</span></div>`
          : ""
      }
    `);
  }

  function renderFundamentalsTable(quartersDesc) {
    const tbody = $("fundamentals-tbody");
    const rows = quartersDesc.slice(0, 8);
    if (!rows.length) {
      tbody.innerHTML =
        '<tr><td colspan="7" class="table-empty-cell">No quarterly financials found.</td></tr>';
      return;
    }

    tbody.innerHTML = rows
      .map(
        (q) => `
          <tr>
            <td class="mono" title="Period ended ${escapeHtml(fmtDateShort(q.period_end, ""))}">${escapeHtml(
              q.fiscal_label || fmtDateShort(q.period_end, "—")
            )}</td>
            <td><span class="sess-code mono">${escapeHtml(q.form || "—")}</span></td>
            <td class="num mono cell-strong">${escapeHtml(fmtUsdMillions(q.revenue_musd))}</td>
            <td class="num mono ${signClass(q.revenue_yoy_pct)}">${fmtSigned(q.revenue_yoy_pct, 1)}</td>
            <td class="num mono ${signClass(q.net_income_musd)}">${escapeHtml(fmtUsdMillions(q.net_income_musd))}</td>
            <td class="num mono ${signClass(q.net_margin_pct)}">${fmtPctFixed(q.net_margin_pct, 1)}</td>
            <td class="num mono">${fmtPctFixed(q.gross_margin_pct, 1)}</td>
          </tr>
        `
      )
      .join("");
  }

  // --- PNG Card Preview Modal ---
  function openCardModal() {
    let previewUrl;
    let dlUrl;
    let filename;
    let title;
    let imgAlt;

    if (state.activeTab === "macro") {
      if (!state.currentMacroReport) return;
      previewUrl = buildMacroCardUrl(false);
      dlUrl = buildMacroCardUrl(true);
      filename = `${state.macroEvent}_${state.macroAsset}_macro_card.png`;
      title = `${state.macroEvent} · ${state.macroAsset} — Macro Catalyst Card`;
      imgAlt = `${state.macroEvent} ${state.macroAsset} Macro Catalyst PNG Card`;
    } else {
      if (!state.currentReport) return;
      const ticker = state.currentReport.ticker;
      const safeTicker = encodeURIComponent(ticker);
      previewUrl = `/api/v1/earnings/${safeTicker}/card.png?quarters=${encodeURIComponent(state.quarters)}`;
      dlUrl = `/api/v1/earnings/${safeTicker}/card.png?download=true&quarters=${encodeURIComponent(state.quarters)}`;
      filename = `${ticker}_earnings_card.png`;
      title = `${ticker} — Earnings Memory Card (2400×1350 PNG)`;
      imgAlt = `${ticker} Earnings Memory PNG Card`;
    }

    $("modal-title").textContent = title;
    const dlLink = $("modal-download-link");
    dlLink.href = dlUrl;
    dlLink.setAttribute("download", filename);

    const img = $("modal-img");
    const loading = $("modal-loading");
    const errBox = $("modal-error");

    img.alt = imgAlt;
    img.classList.add("hidden");
    errBox.classList.add("hidden");
    loading.classList.remove("hidden");
    $("card-modal").classList.remove("hidden");

    img.onload = () => {
      loading.classList.add("hidden");
      img.classList.remove("hidden");
    };
    img.onerror = () => {
      loading.classList.add("hidden");
      const errText = $("modal-error-text");
      const msg = "Unable to render the snapshot card right now. Please try again.";
      if (errText) {
        errText.textContent = msg;
      } else {
        errBox.textContent = msg;
      }
      errBox.classList.remove("hidden");
    };
    img.src = previewUrl;
  }

  function closeCardModal() {
    $("card-modal").classList.add("hidden");
    $("modal-img").removeAttribute("src");
  }

  // --- Macro Catalysts Workspace ---
  let macroAbortController = null;
  let macroRequestSeq = 0;

  async function loadMacroUpcoming(windowMode = null) {
    const sel = $("macro-upcoming-window");
    const mode = String(windowMode || (sel ? sel.value : "90") || "90").toLowerCase();
    const isNextOnly = mode === "next";
    const queryDays = isNextOnly ? 90 : Number(mode) || 60;

    const listEl = $("macro-upcoming-list");
    listEl.innerHTML = '<div class="skeleton-row"></div><div class="skeleton-row"></div><div class="skeleton-row"></div>';
    try {
      const resp = await fetch(`/api/v1/macro/upcoming?days=${encodeURIComponent(queryDays)}`);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      const rawItems = Array.isArray(data.items) ? data.items : Array.isArray(data.events) ? data.events : [];

      // Group occurrences by event_type, keeping chronological order inside each group
      const groupsByType = new Map();
      rawItems.forEach((item) => {
        const t = String(item.event_type || item.event || "MACRO").toUpperCase();
        if (!groupsByType.has(t)) groupsByType.set(t, []);
        groupsByType.get(t).push(item);
      });

      const groups = Array.from(groupsByType.entries())
        .map(([evType, list]) => {
          const sorted = [...list].sort((a, b) => Number(a.days_until ?? 9999) - Number(b.days_until ?? 9999));
          return {
            evType,
            primary: sorted[0],
            extra: isNextOnly ? [] : sorted.slice(1),
          };
        })
        .sort((a, b) => Number(a.primary.days_until ?? 9999) - Number(b.primary.days_until ?? 9999));

      const modeLbl = isNextOnly ? "Next" : `${queryDays}D`;
      const totalCount = isNextOnly ? groups.length : rawItems.length;
      $("macro-upcoming-meta").textContent = `${modeLbl} · ${totalCount} releases · ET`;
      if (!groups.length) {
        listEl.innerHTML = `<div class="empty-mini">No upcoming macro releases in ${escapeHtml(modeLbl)} window.</div>`;
        return;
      }

      const monthNames = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
      const fmtShortMon = (dateStr) => {
        const parts = String(dateStr || "").split("-");
        if (parts.length !== 3) return "";
        return monthNames[parseInt(parts[1], 10) - 1] || "";
      };

      listEl.innerHTML = groups
        .map(({ evType, primary, extra }) => {
          const evDateRaw = primary.event_date || primary.date || "";
          const evDate = fmtDateShort(evDateRaw, "TBD");
          const days = Number(primary.days_until);
          const dCls = Number.isFinite(days)
            ? days <= 5
              ? "dday-urgent"
              : days <= 14
              ? "dday-near"
              : ""
            : "";
          const selected = evType === state.macroEvent ? "selected" : "";
          const hasExtra = extra.length > 0;
          const tip = `${primary.event_name || evType} · ${evDate}${
            primary.release_time_et ? ` ${primary.release_time_et} ET` : ""
          }${hasExtra ? ` (+${extra.length} more in window)` : ""}`;

          const chevHtml = hasExtra
            ? '<span class="macro-chev" aria-hidden="true"><svg width="12" height="12" viewBox="0 0 12 12" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M3 4.5L6 7.5L9 4.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg></span>'
            : '<span class="macro-chev" aria-hidden="true"></span>';

          const extraHtml = hasExtra
            ? `<div class="macro-sublist">${extra
                .map((ex) => {
                  const exDays = Number(ex.days_until);
                  const exCls = Number.isFinite(exDays)
                    ? exDays <= 5
                      ? "dday-urgent"
                      : exDays <= 14
                      ? "dday-near"
                      : ""
                    : "";
                  const exDateFmt = fmtDateShort(ex.event_date, "TBD");
                  return `
                    <div class="macro-subrow" title="${escapeHtml(
                      `Scheduled: ${ex.event_name || evType} · ${exDateFmt} ${ex.release_time_et || ""} ET`
                    )}">
                      <span class="macro-sub-indent mono">${escapeHtml(ex.release_time_et ? `${ex.release_time_et} ET` : "—")}</span>
                      <span class="rail-date mono">${escapeHtml(exDateFmt)}</span>
                      <span class="rail-dday mono">${escapeHtml(fmtCountdown(ex.days_until))}</span>
                    </div>
                  `;
                })
                .join("")}</div>`
            : "";

          return `
            <div class="macro-group ${selected}" data-macro-group="${escapeHtml(evType)}">
              <button type="button" class="rail-row" data-macro-event="${escapeHtml(evType)}" aria-expanded="false" title="${escapeHtml(tip)}">
                <span class="rail-sym-cell">
                  ${chevHtml}
                  <span class="rail-sym mono">${escapeHtml(evType)}</span>
                  <span class="rail-sess mono">${escapeHtml(primary.release_time_et || "")}</span>
                </span>
                <span class="rail-date mono">${escapeHtml(evDate)}</span>
                <span class="rail-dday mono ${dCls}">${escapeHtml(fmtCountdown(primary.days_until))}</span>
              </button>
              ${extraHtml}
            </div>
          `;
        })
        .join("");

      listEl.querySelectorAll("[data-macro-event]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const ev = btn.dataset.macroEvent;
          const group = btn.closest(".macro-group");
          if (group && group.querySelector(".macro-sublist")) {
            const isOpen = group.classList.toggle("expanded");
            btn.setAttribute("aria-expanded", isOpen ? "true" : "false");
          }
          if (ev && ev !== state.macroEvent) {
            state.macroEvent = ev;
            syncMacroControls();
            syncUrlState("push");
            loadMacroReport();
          }
        });
      });
    } catch {
      listEl.innerHTML = `
        <div class="empty-mini">
          <span>Upcoming macro calendar temporarily unavailable.</span>
          <button type="button" class="btn btn-ghost btn-xs macro-upcoming-retry-btn">Retry</button>
        </div>
      `;
      const retryBtn = listEl.querySelector(".macro-upcoming-retry-btn");
      if (retryBtn) {
        retryBtn.addEventListener("click", () => loadMacroUpcoming(mode));
      }
    }
  }

  function syncMacroControls() {
    const isPresetAsset = VALID_MACRO_ASSETS.has(state.macroAsset);
    document.querySelectorAll("#macro-event-pills .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.event === state.macroEvent);
    });
    document.querySelectorAll("#macro-asset-pills .seg-btn:not(#macro-custom-asset-pill)").forEach((b) => {
      b.classList.toggle("active", isPresetAsset && b.dataset.asset === state.macroAsset);
    });

    const customPill = $("macro-custom-asset-pill");
    if (customPill) {
      if (!isPresetAsset && state.macroAsset) {
        customPill.textContent = state.macroAsset;
        customPill.dataset.asset = state.macroAsset;
        customPill.title = `Custom asset: ${state.macroAsset}`;
        customPill.classList.remove("hidden");
        customPill.classList.add("active");
      } else {
        customPill.classList.remove("active");
        customPill.classList.add("hidden");
        customPill.dataset.asset = "";
      }
    }

    const customInput = $("macro-custom-asset-input");
    if (customInput && document.activeElement !== customInput) {
      customInput.value = isPresetAsset ? "" : state.macroAsset;
    }

    document.querySelectorAll("#macro-upcoming-list .macro-group").forEach((grp) => {
      grp.classList.toggle("selected", grp.dataset.macroGroup === state.macroEvent);
    });
    syncTopbarCardActions();
  }

  async function loadMacroReport() {
    if (macroAbortController) {
      macroAbortController.abort();
    }
    macroAbortController = new AbortController();
    const reqId = ++macroRequestSeq;

    state.macroLoading = true;
    state.currentMacroReport = null;
    syncTopbarCardActions();

    $("macro-report").classList.add("hidden");
    $("macro-empty").classList.add("hidden");
    $("macro-loading").classList.remove("hidden");

    const params = new URLSearchParams({ asset: state.macroAsset });
    const vMin = $("macro-vix-min").value.trim();
    const vMax = $("macro-vix-max").value.trim();
    state.macroVixMin = vMin;
    state.macroVixMax = vMax;
    state.lastMacroQueryKey = `${state.macroEvent}|${state.macroAsset}|${vMin}|${vMax}`;
    if (vMin !== "") params.set("vix_min", vMin);
    if (vMax !== "") params.set("vix_max", vMax);

    try {
      const resp = await fetch(`/api/v1/macro/${encodeURIComponent(state.macroEvent)}?${params.toString()}`, {
        signal: macroAbortController.signal,
      });
      if (reqId !== macroRequestSeq) return;
      if (resp.ok) markApiOnline();
      if (!resp.ok) {
        let detail = `HTTP ${resp.status}`;
        try {
          const errJson = await resp.json();
          if (errJson && errJson.detail) detail = errJson.detail;
        } catch {
          // ignore
        }
        const err = new Error(detail);
        err.status = resp.status;
        throw err;
      }
      const data = await resp.json();
      if (reqId !== macroRequestSeq) return;
      state.macroLoading = false;
      state.currentMacroReport = data;
      renderMacroReport(data);
      syncTopbarCardActions();
      $("macro-loading").classList.add("hidden");
      $("macro-report").classList.remove("hidden");
    } catch (err) {
      if (err && err.name === "AbortError") return;
      if (reqId !== macroRequestSeq) return;
      state.macroLoading = false;
      syncTopbarCardActions();
      $("macro-loading").classList.add("hidden");
      const status = err && err.status;
      if (status === 404) {
        $("macro-empty-title").textContent = "Ticker Not Found";
      } else if (status === 400 || status === 422) {
        $("macro-empty-title").textContent = "Invalid Asset or Filter";
      } else {
        $("macro-empty-title").textContent = "Macro Study Unavailable";
      }
      const descEl = $("macro-empty-desc");
      if (descEl) {
        if (status === 404) {
          descEl.textContent = `No market history was found for ${state.macroAsset}. Try another valid symbol or select a preset asset.`;
        } else if (status === 400 || status === 422) {
          descEl.textContent = `Could not run ${state.macroEvent} study for ${state.macroAsset}. ${
            err && err.message ? err.message : "Verify the symbol and T-1 VIX filter range."
          }`;
        } else {
          descEl.textContent = `Could not load ${state.macroEvent} reactions for ${state.macroAsset}. ${
            err && err.message ? err.message : "Please try again."
          }`;
        }
      }
      $("macro-empty").classList.remove("hidden");
      showToast(`Unable to load ${state.macroEvent} study for ${state.macroAsset}`, "error");
    }
  }

  function fmtMacroVal(val, isBps, { signed = true, arrow = false, absPm = false } = {}) {
    if (!isFiniteNum(val)) return "N/A";
    const num = Number(val);
    const dec = isBps ? 1 : 2;
    const unit = isBps ? " bps" : "%";
    if (absPm) return `±${Math.abs(num).toFixed(dec)}${unit}`;
    const sign = signed && num > 0 ? "+" : "";
    const arr = arrow ? (num > 0 ? "▲ " : num < 0 ? "▼ " : "") : "";
    return `${arr}${sign}${num.toFixed(dec)}${unit}`;
  }

  function macroSignClass(val) {
    if (!isFiniteNum(val)) return "";
    const num = Number(val);
    return num > 0 ? "pos" : num < 0 ? "neg" : "";
  }

  function renderMacroReport(data) {
    const s = data.summary || {};
    const events = Array.isArray(data.events) ? data.events : Array.isArray(data.reactions) ? data.reactions : [];
    const isBps = String(data.unit || "").toLowerCase() === "bps" || state.macroAsset === "US10Y";

    $("macro-kpi-count").textContent = String(s.events_analyzed ?? events.length);
    $("macro-kpi-asof").textContent = data.as_of ? `As of ${fmtDateShort(data.as_of)}` : "--";
    const vMin = $("macro-vix-min").value.trim();
    const vMax = $("macro-vix-max").value.trim();
    $("macro-kpi-filter").textContent = vMin || vMax ? `T-1 VIX: ${vMin || "0"}–${vMax || "∞"}` : "All T-1 VIX regimes";

    if ($("macro-kpi-abs-lbl")) $("macro-kpi-abs-lbl").textContent = isBps ? "Avg Abs Yield Δ" : "Avg Abs Move";
    if ($("macro-kpi-abs-tag")) $("macro-kpi-abs-tag").textContent = isBps ? "1D BPS" : "1D MAG";
    if ($("macro-kpi-avg-lbl")) $("macro-kpi-avg-lbl").textContent = isBps ? "Avg Day-1 Yield Δ" : "Avg Day-1 Move";
    if ($("macro-kpi-up-sub")) {
      $("macro-kpi-up-sub").textContent = isBps
        ? "Release-day yield change (bps)"
        : "Release-day close-to-close";
    }
    if ($("macro-kpi-drift-lbl")) $("macro-kpi-drift-lbl").textContent = isBps ? "Avg 5D Yield Δ" : "Avg 5D Drift";
    if ($("macro-th-day1")) $("macro-th-day1").textContent = isBps ? "Day-1 Δ (bps)" : "Day-1 Move";
    if ($("macro-th-drift5")) $("macro-th-drift5").textContent = isBps ? "5D Δ (bps)" : "5D Drift";

    $("macro-kpi-abs").textContent = fmtMacroVal(s.avg_abs_move_pct, isBps, { absPm: true });
    $("macro-kpi-median").textContent = `Median: ${fmtMacroVal(s.median_move_pct, isBps, { signed: true })}`;

    const avgEl = $("macro-kpi-avg");
    avgEl.textContent = fmtMacroVal(s.avg_move_pct, isBps, { signed: true, arrow: true });
    avgEl.className = `metric-val mono ${macroSignClass(s.avg_move_pct, isBps)}`;
    $("macro-kpi-up").textContent = `${isBps ? "Yields Up" : "Up"} ${fmtPctInt(s.up_rate_pct)}`;

    const driftEl = $("macro-kpi-drift");
    driftEl.textContent = fmtMacroVal(s.avg_drift_5d_pct, isBps, { signed: true, arrow: true });
    driftEl.className = `metric-val mono ${macroSignClass(s.avg_drift_5d_pct, isBps)}`;
    $("macro-kpi-asset").textContent = `${state.macroAsset} · ${state.macroEvent}`;

    const fredMap = data.latest_fred_values || {};
    const fredBits = Object.entries(fredMap)
      .filter(([, v]) => isFiniteNum(v))
      .map(([k, v]) => `${k} ${Number(v).toFixed(2)}`);
    $("macro-kpi-fred").textContent = fredBits.length ? fredBits.join(" · ") : "5-trading-day post-event drift";

    $("macro-chart-title").textContent = isBps
      ? `${state.macroEvent} → ${state.macroAsset} Day-1 Yield Change (bps)`
      : `${state.macroEvent} → ${state.macroAsset} Day-1 Reaction (%)`;
    const shownCount = Math.min(events.length, 16);
    const countLabel =
      events.length > shownCount
        ? `Latest ${shownCount} of ${events.length} releases`
        : `${events.length} historical releases`;
    $("macro-chart-sub").textContent = `${countLabel}${
      isBps ? " · 10Y Treasury Yield (bps)" : ""
    }${data.fred_series ? ` · FRED ${data.fred_series}` : ""}`;

    // BoardUI Micro-Charts inside the 4 Macro KPI Cards
    const macroAsc = [...events].reverse().slice(-16);
    const sparkMacroSplit = $("spark-macro-split");
    if (sparkMacroSplit) {
      sparkMacroSplit.innerHTML = renderSplitGaugeBar(s.up_rate_pct);
    }
    const sparkMacroAbs = $("spark-macro-abs");
    if (sparkMacroAbs) {
      const macroAbsSeries = macroAsc.map((e) => Math.abs(Number(e.day1_move_pct))).filter(isFiniteNum);
      sparkMacroAbs.innerHTML = renderSparklineSvg(macroAbsSeries, { stroke: "#E5A93B" });
    }
    const sparkMacroUp = $("spark-macro-up");
    if (sparkMacroUp) {
      const upRate = isFiniteNum(s.up_rate_pct) ? Number(s.up_rate_pct) : null;
      sparkMacroUp.innerHTML = renderGaugeBar(
        upRate ?? 0,
        upRate === null ? "slate" : upRate >= 50 ? "pos" : "neg"
      );
    }
    const sparkMacroDrift = $("spark-macro-drift");
    if (sparkMacroDrift) {
      const driftSeries = macroAsc.map((e) => e.drift_5d_pct).filter(isFiniteNum);
      const driftStroke = isFiniteNum(s.avg_drift_5d_pct) && Number(s.avg_drift_5d_pct) < 0 ? "#F05252" : "#1EC87B";
      sparkMacroDrift.innerHTML = renderSparklineSvg(driftSeries, { stroke: driftStroke, zeroLine: true });
    }

    renderMacroChart(events, isBps);

    const tbody = $("macro-tbody");
    tbody.innerHTML = events.length
      ? events
          .map(
            (ev) => `
          <tr>
            <td class="mono">${escapeHtml(fmtDateShort(ev.event_date))}</td>
            <td class="mono text-secondary">${escapeHtml(fmtDateShort(ev.reaction_date))}</td>
            <td class="num mono cell-strong ${macroSignClass(ev.day1_move_pct, isBps)}">${fmtMacroVal(ev.day1_move_pct, isBps, { signed: true, arrow: true })}</td>
            <td class="num mono ${macroSignClass(ev.drift_5d_pct, isBps)}">${fmtMacroVal(ev.drift_5d_pct, isBps, { signed: true })}</td>
            <td class="num mono">${fmtNum(ev.vix_prior_close, 2)}</td>
            <td class="num mono">${isFiniteNum(ev.fred_value) ? Number(ev.fred_value).toFixed(2) : "—"}</td>
          </tr>
        `
          )
          .join("")
      : '<tr><td colspan="6" class="table-empty-cell">No events match the selected T-1 VIX regime filter.</td></tr>';
  }

  function renderMacroChart(eventsDesc, isBps = false) {
    const container = $("macro-chart-container");
    const allAsc = [...eventsDesc].reverse();
    const startIdx = Math.max(0, allAsc.length - 16);
    const events = allAsc.slice(startIdx).map((ev, idx) => {
      const prevEv = startIdx + idx > 0 ? allAsc[startIdx + idx - 1] : null;
      return {
        ...ev,
        _prev_fred_value: prevEv && isFiniteNum(prevEv.fred_value) ? prevEv.fred_value : null,
      };
    });
    const width = 880;
    const height = 246;
    const padL = isBps ? 52 : 44;
    const padR = 16;
    const padT = 22;
    const padB = 36;
    const plotW = width - padL - padR;
    const plotH = height - padT - padB;

    if (!events.length) {
      container.innerHTML = `<svg viewBox="0 0 ${width} ${height}"><text x="${width / 2}" y="${height / 2}" text-anchor="middle" fill="#5C6470" font-size="12">No macro reaction bars to display.</text></svg>`;
      return;
    }

    const vals = events.map((e) => Number(e.day1_move_pct || 0));
    const maxAbs = Math.max(...vals.map(Math.abs), isBps ? 8 : 2);
    const step = isBps
      ? maxAbs > 25
        ? 10
        : maxAbs > 12
        ? 5
        : 2
      : maxAbs > 4
      ? 2
      : 1;
    const yLim = Math.max(step * 2, (Math.floor(maxAbs / step) + 1) * step);
    const yOf = (v) => padT + ((yLim - v) / (2 * yLim)) * plotH;
    const zeroY = yOf(0);

    const parts = [`<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Macro release Day-1 reaction chart">`];
    for (let t = -yLim; t <= yLim + 0.001; t += step) {
      const yy = yOf(t);
      const isZero = Math.abs(t) < 0.01;
      const tickLabel = isBps
        ? isZero
          ? "0bp"
          : `${t > 0 ? "+" : ""}${t}bp`
        : isZero
        ? "0%"
        : `${t > 0 ? "+" : ""}${t}%`;
      parts.push(
        `<line x1="${padL}" y1="${yy.toFixed(1)}" x2="${width - padR}" y2="${yy.toFixed(1)}" stroke="${
          isZero ? "#323946" : "rgba(255,255,255,0.05)"
        }" stroke-width="${isZero ? 1.2 : 1}" />`
      );
      parts.push(
        `<text x="${padL - 7}" y="${(yy + 3.5).toFixed(1)}" text-anchor="end" fill="#5C6470" font-size="10" font-family="IBM Plex Mono, Consolas, monospace">${tickLabel}</text>`
      );
    }

    parts.push(
      `<line class="chart-crosshair" x1="0" y1="${padT}" x2="0" y2="${(height - padB).toFixed(1)}" />`
    );

    const slotW = plotW / events.length;
    const barW = Math.min(26, Math.max(7, slotW * 0.62));
    events.forEach((ev, i) => {
      const v = Number(ev.day1_move_pct || 0);
      const cx = padL + (i + 0.5) * slotW;
      const yv = yOf(v);
      const by = Math.min(yv, zeroY);
      const bh = Math.max(2, Math.abs(yv - zeroY));
      const isPos = v >= 0;
      const fill = isPos ? "#1EC87B" : "#F05252";
      const animCls = isPos ? "bar-anim-up" : "bar-anim-down";
      const delayMs = i * 28;
      const slotLeft = padL + i * slotW;
      const barAria = `${state.macroEvent} ${fmtDateShort(ev.event_date)} ${state.macroAsset}: ${fmtMacroVal(v, isBps, { signed: true })}`;

      parts.push(
        `<rect class="bar-slot-hit" data-idx="${i}" x="${slotLeft.toFixed(1)}" y="${padT}" width="${slotW.toFixed(1)}" height="${plotH.toFixed(1)}" />`
      );
      parts.push(
        `<rect class="bar-hit ${animCls}" style="--bar-delay:${delayMs}ms" data-idx="${i}" data-cx="${cx.toFixed(1)}" tabindex="0" role="button" aria-label="${escapeHtml(
          barAria
        )}" x="${(cx - barW / 2).toFixed(1)}" y="${by.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="3" fill="${fill}" fill-opacity="0.88" />`
      );

      let lblY = isPos ? by - 6 : by + bh + 12;
      lblY = Math.max(12, Math.min(height - padB + 4, lblY));
      const barLbl = isBps
        ? `${v >= 0 ? "+" : ""}${Math.abs(v) >= 10 ? v.toFixed(0) : v.toFixed(1)} bps`
        : `${v >= 0 ? "+" : ""}${v.toFixed(1)}%`;
      parts.push(
        `<text class="bar-val-anim" x="${cx.toFixed(1)}" y="${lblY.toFixed(1)}" text-anchor="middle" fill="${fill}" font-size="9" font-weight="700" font-family="IBM Plex Mono, Consolas, monospace" style="--bar-delay:${delayMs}ms;paint-order:stroke;stroke:#13161B;stroke-width:3px;stroke-linejoin:round;pointer-events:none;">${barLbl}</text>`
      );

      if (events.length <= 16 || i % 2 === 0) {
        parts.push(
          `<text x="${cx.toFixed(1)}" y="${height - 10}" text-anchor="middle" fill="#848D9C" font-size="9.5" font-family="IBM Plex Sans, Helvetica Neue, Arial, sans-serif">${escapeHtml(shortQuarter(ev.event_date))}</text>`
        );
      }
    });
    parts.push("</svg>");
    container.innerHTML = parts.join("\n");

    const tooltip = $("macro-chart-tooltip");
    const stage = container.parentElement;
    bindChartBarInteractions(container, stage, tooltip, events, (ev) => {
      const actualVal = isFiniteNum(ev.actual) ? ev.actual : isFiniteNum(ev.fred_value) ? ev.fred_value : null;
      const prevVal = isFiniteNum(ev.previous) ? ev.previous : isFiniteNum(ev._prev_fred_value) ? ev._prev_fred_value : null;
      const consVal = isFiniteNum(ev.consensus) ? ev.consensus : null;

      let macroRowHtml = "";
      if (actualVal !== null) {
        const cmpLabel = consVal !== null ? "Actual / Cons" : prevVal !== null ? "Actual / Prev" : "Release Value";
        const cmpRight =
          consVal !== null
            ? `${Number(actualVal).toFixed(2)} / ${Number(consVal).toFixed(2)}`
            : prevVal !== null
            ? `${Number(actualVal).toFixed(2)} / ${Number(prevVal).toFixed(2)}`
            : Number(actualVal).toFixed(2);
        macroRowHtml = `<div class="tt-row"><span>${cmpLabel}</span><span class="mono">${escapeHtml(cmpRight)}</span></div>`;
      }

      const regime = classifyVixRegime(ev.vix_prior_close);
      const vixRowHtml = isFiniteNum(ev.vix_prior_close)
        ? `<div class="tt-row"><span>T-1 VIX</span><span class="mono">${fmtNum(ev.vix_prior_close, 2)}${
            regime ? `<span class="tt-badge ${regime.cls}">${regime.label}</span>` : ""
          }</span></div>`
        : "";

      return `
        <div class="tt-head mono">
          <span>${escapeHtml(fmtDateShort(ev.event_date))}</span>
          <span class="tt-head-sub">${escapeHtml(state.macroEvent)}</span>
        </div>
        <div class="tt-primary">
          <span class="tt-primary-lbl">${escapeHtml(state.macroAsset)} ${isBps ? "Yield Δ" : "Move"}</span>
          <span class="tt-primary-val mono ${macroSignClass(ev.day1_move_pct, isBps)}">${fmtMacroVal(ev.day1_move_pct, isBps, { signed: true })}</span>
        </div>
        <div class="tt-row"><span>${isBps ? "5D Yield Δ" : "5D Drift"}</span><span class="mono ${macroSignClass(ev.drift_5d_pct, isBps)}">${fmtMacroVal(ev.drift_5d_pct, isBps, { signed: true })}</span></div>
        ${macroRowHtml}
        ${vixRowHtml}
      `;
    });
  }

  // --- Catalyst Screener Workspace ---
  let screenerAbortController = null;
  let screenerRequestSeq = 0;

  function hasActiveScreenerFilters() {
    return Boolean(
      (state.screenerFilter && state.screenerFilter !== "all") ||
        state.screenerSearch ||
        state.screenerSector ||
        state.screenerWindow ||
        state.screenerMinImplied ||
        state.screenerMinBeat
    );
  }

  function syncScreenerControls() {
    document.querySelectorAll("#screener-filter-pills .seg-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.filter === state.screenerFilter);
    });

    const facetBindings = [
      { id: "screener-sector-filter", val: state.screenerSector },
      { id: "screener-window-filter", val: state.screenerWindow },
      { id: "screener-implied-filter", val: state.screenerMinImplied },
      { id: "screener-beat-filter", val: state.screenerMinBeat },
    ];
    facetBindings.forEach(({ id, val }) => {
      const el = $(id);
      if (!el) return;
      el.value = val || "";
      el.classList.toggle("is-filtered", Boolean(val));
    });

    const resetBtn = $("screener-reset-filters-btn");
    if (resetBtn) {
      const active = hasActiveScreenerFilters();
      resetBtn.disabled = !active;
      resetBtn.classList.toggle("is-active", active);
    }
  }

  function resetScreenerFilters() {
    state.screenerFilter = "all";
    state.screenerSearch = "";
    state.screenerSector = "";
    state.screenerWindow = "";
    state.screenerMinImplied = "";
    state.screenerMinBeat = "";
    const searchInput = $("screener-search-input");
    if (searchInput) searchInput.value = "";
    syncScreenerControls();
    if (state.screenerItems.length) renderScreenerTable();
    syncUrlState("replace");
  }

  function valuationRank(val) {
    const lower = String(val || "").toLowerCase();
    if (lower === "rich") return 3;
    if (lower === "fair") return 2;
    if (lower === "cheap") return 1;
    return null;
  }

  function getFilteredSortedScreenerItems() {
    const filter = state.screenerFilter;
    const search = state.screenerSearch.trim().toUpperCase();
    const sector = state.screenerSector;
    const maxWindowDays = state.screenerWindow ? Number(state.screenerWindow) : null;
    const minImplied = state.screenerMinImplied ? Number(state.screenerMinImplied) : null;
    const minBeat = state.screenerMinBeat ? Number(state.screenerMinBeat) : null;

    const filtered = state.screenerItems.filter((item) => {
      if (search) {
        const symMatch = String(item.ticker || "").toUpperCase().includes(search);
        const nameMatch = String(item.company_name || "").toUpperCase().includes(search);
        const sectorMatch = String(item.sector || "").toUpperCase().includes(search);
        if (!symMatch && !nameMatch && !sectorMatch) return false;
      }
      if (sector) {
        const itemSector = String(item.sector || "Other");
        if (itemSector !== sector) return false;
      }
      if (maxWindowDays !== null) {
        if (!isFiniteNum(item.days_until_earnings)) return false;
        const d = Number(item.days_until_earnings);
        if (d < 0 || d > maxWindowDays) return false;
      }
      if (minImplied !== null) {
        if (!isFiniteNum(item.implied_move_pct)) return false;
        if (Math.abs(Number(item.implied_move_pct)) < minImplied) return false;
      }
      if (minBeat !== null) {
        if (!isFiniteNum(item.eps_beat_rate_pct)) return false;
        if (Number(item.eps_beat_rate_pct) < minBeat) return false;
      }
      if (filter === "rich" || filter === "fair" || filter === "cheap") {
        return String(item.valuation_vs_history || "").toLowerCase() === filter;
      }
      if (filter === "momentum" || filter === "mean-rev") {
        return String(item.intraday_style || "").toLowerCase() === filter;
      }
      return true;
    });

    const key = state.screenerSortKey;
    const dir = state.screenerSortDir === "desc" ? -1 : 1;

    return [...filtered].sort((a, b) => {
      const symCmp = String(a.ticker || "").localeCompare(String(b.ticker || ""));

      if (key === "ticker") {
        return symCmp * dir;
      }

      if (key === "valuation_vs_history") {
        const ra = valuationRank(a.valuation_vs_history);
        const rb = valuationRank(b.valuation_vs_history);
        if (ra === null && rb === null) return symCmp;
        if (ra === null) return 1;
        if (rb === null) return -1;
        if (ra !== rb) return (ra - rb) * dir;
        return symCmp;
      }

      if (key === "days_until_earnings") {
        const da = isFiniteNum(a.days_until_earnings) ? Number(a.days_until_earnings) : null;
        const db = isFiniteNum(b.days_until_earnings) ? Number(b.days_until_earnings) : null;
        if (da === null && db === null) return symCmp;
        if (da === null) return 1;
        if (db === null) return -1;
        const aUpcoming = da >= 0;
        const bUpcoming = db >= 0;
        if (aUpcoming !== bUpcoming) return aUpcoming ? -1 : 1;
        if (da !== db) return (da - db) * dir;
        return symCmp;
      }

      const va = isFiniteNum(a[key]) ? Number(a[key]) : null;
      const vb = isFiniteNum(b[key]) ? Number(b[key]) : null;
      if (va === null && vb === null) return symCmp;
      if (va === null) return 1;
      if (vb === null) return -1;
      if (va !== vb) return (va - vb) * dir;
      return symCmp;
    });
  }

  function updateScreenerSortHeaders() {
    document.querySelectorAll("#screener-table thead th.sortable").forEach((th) => {
      const active = th.dataset.sort === state.screenerSortKey;
      th.classList.toggle("sort-active", active);
      th.setAttribute("aria-sort", active ? (state.screenerSortDir === "asc" ? "ascending" : "descending") : "none");
      const ind = th.querySelector(".sort-ind");
      if (ind) {
        ind.textContent = active ? (state.screenerSortDir === "asc" ? "▲" : "▼") : "";
      }
    });
  }

  function navigateToTickerFromScreener(sym) {
    const ticker = String(sym || "").trim().toUpperCase();
    if (!ticker) return;
    state.ticker = ticker;
    if ($("ticker-input")) $("ticker-input").value = ticker;
    setTab("earnings", { historyMode: null, autoLoad: false });
    loadEarningsReport(ticker, state.quarters, false);
    syncUrlState("push");
  }

  let screenerAutoRefreshTimer = null;

  function clearScreenerAutoRefresh() {
    if (screenerAutoRefreshTimer) {
      clearTimeout(screenerAutoRefreshTimer);
      screenerAutoRefreshTimer = null;
    }
  }

  function scheduleScreenerAutoRefresh() {
    clearScreenerAutoRefresh();
    const watchlistSize = Number(state.screenerMeta.watchlist_size || 0);
    const cachedCount = Number(state.screenerMeta.cached_count || 0);
    if (state.activeTab !== "screener" || watchlistSize <= 0 || cachedCount >= watchlistSize) {
      return;
    }
    screenerAutoRefreshTimer = setTimeout(() => {
      screenerAutoRefreshTimer = null;
      if (state.activeTab === "screener" && !state.screenerLoading) {
        loadScreener(state.quarters, false);
      }
    }, 8000);
  }

  async function handleScreenerAddTicker(e) {
    if (e && typeof e.preventDefault === "function") {
      e.preventDefault();
    }
    const input = $("screener-add-input");
    const btn = $("screener-add-btn");
    if (!input || !btn || btn.disabled) return;

    const sym = input.value.trim().toUpperCase();
    if (!sym || !isValidStrictTicker(sym)) {
      showToast("Enter a valid US ticker symbol (e.g. RKLB, NVO)", "error");
      input.focus();
      return;
    }

    const originalLabel = btn.textContent.trim() || "+ Add Ticker";
    btn.disabled = true;
    btn.textContent = "Adding...";

    try {
      const url = `/api/v1/earnings/${encodeURIComponent(sym)}?quarters=${encodeURIComponent(state.quarters)}`;
      const resp = await fetch(url);
      if (resp.ok) markApiOnline();
      if (!resp.ok) {
        let msg = `Unable to add ${sym} right now. Please try again.`;
        if (resp.status === 404) {
          msg = `Ticker ${sym} not found.`;
        } else if (resp.status === 400 || resp.status === 422) {
          msg = `Invalid ticker symbol: ${sym}`;
        }
        throw new Error(msg);
      }

      input.value = "";
      await loadScreener(state.quarters, false);
      const visibleNow = getFilteredSortedScreenerItems().some(
        (it) => String(it.ticker || "").toUpperCase() === sym
      );
      showToast(
        visibleNow
          ? `Added ${sym} to Screener`
          : `Added ${sym} to Screener (reset filters to view)`,
        "success"
      );
    } catch (err) {
      showToast(err && err.message ? err.message : `Unable to add ${sym} to Screener`, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = originalLabel;
    }
  }

  async function loadScreener(quarters = state.quarters, notify = false) {
    const q = Number(quarters) || 12;
    if (screenerAbortController) {
      screenerAbortController.abort();
    }
    screenerAbortController = new AbortController();
    const reqId = ++screenerRequestSeq;

    state.screenerLoading = true;
    const showSpinner =
      !state.screenerLoadedOnce ||
      state.screenerLoadedQuarters !== q ||
      state.screenerItems.length === 0;
    $("screener-error").classList.add("hidden");
    if (showSpinner) {
      $("screener-empty").classList.add("hidden");
      $("screener-panel").classList.add("hidden");
      $("screener-loading").classList.remove("hidden");
    }

    const url = `/api/v1/earnings/screener?quarters=${encodeURIComponent(q)}`;
    try {
      const resp = await fetch(url, { signal: screenerAbortController.signal });
      if (reqId !== screenerRequestSeq) return;
      if (resp.ok) markApiOnline();
      if (!resp.ok) {
        let detail = `HTTP ${resp.status}`;
        try {
          const errJson = await resp.json();
          if (errJson && errJson.detail) detail = errJson.detail;
        } catch {
          // ignore parse error
        }
        throw new Error(detail);
      }
      const data = await resp.json();
      if (reqId !== screenerRequestSeq) return;

      const items = Array.isArray(data.items) ? data.items : [];
      state.screenerLoading = false;
      state.screenerLoadedOnce = true;
      state.screenerLoadedQuarters = q;
      state.screenerItems = items;
      state.screenerMeta = {
        as_of: data.as_of || null,
        quarters: data.quarters || q,
        watchlist_size: Number(data.watchlist_size ?? 0),
        cached_count: Number(data.cached_count ?? items.length),
      };

      $("screener-loading").classList.add("hidden");

      if (state.screenerMeta.cached_count === 0 || !items.length) {
        $("screener-panel").classList.add("hidden");
        const target = state.screenerMeta.watchlist_size || 0;
        $("screener-meta-badge").textContent = target > 0
          ? `Showing 0 / ${target} · Warming watchlist...`
          : `Showing 0 / 0 cached tickers`;
        $("screener-empty").classList.remove("hidden");
        scheduleScreenerAutoRefresh();
        return;
      }

      $("screener-empty").classList.add("hidden");
      renderScreenerTable();
      $("screener-panel").classList.remove("hidden");
      scheduleScreenerAutoRefresh();
      if (notify) {
        showToast("Catalyst screener refreshed", "success");
      }
    } catch (err) {
      if (err && err.name === "AbortError") return;
      if (reqId !== screenerRequestSeq) return;
      state.screenerLoading = false;
      $("screener-loading").classList.add("hidden");
      const errBox = $("screener-error");
      const errText = $("screener-error-text");
      const msg = `Unable to load catalyst screener. ${err && err.message ? err.message : "Please try again."}`;
      if (errText) {
        errText.textContent = msg;
      } else {
        errBox.textContent = msg;
      }
      errBox.classList.remove("hidden");
      showToast("Unable to load catalyst screener", "error");
    }
  }

  function renderScreenerTable() {
    const tbody = $("screener-tbody");
    const rows = getFilteredSortedScreenerItems();
    const cachedCount = state.screenerMeta.cached_count;
    const watchlistSize = state.screenerMeta.watchlist_size;
    const warmingSuffix =
      watchlistSize > 0 && cachedCount < watchlistSize ? ` · Loading ${watchlistSize} watchlist...` : "";

    $("screener-meta-badge").textContent = `Showing ${rows.length} / ${cachedCount} tickers${warmingSuffix}`;
    $("screener-table-meta").textContent = `${state.screenerMeta.quarters}Q Study · Watchlist ${
      state.screenerMeta.watchlist_size
    }${state.screenerMeta.as_of ? ` · As of ${fmtDateShort(state.screenerMeta.as_of)}` : ""} · Click row to open Earnings Memory`;

    updateScreenerSortHeaders();

    if (!rows.length) {
      tbody.innerHTML =
        '<tr><td colspan="11" class="table-empty-cell">No cached tickers match the active filter.</td></tr>';
      return;
    }

    tbody.innerHTML = rows
      .map((item) => {
        const sym = String(item.ticker || "");
        const sectorLabel = String(item.sector || "").trim();
        const sectorTag = sectorLabel
          ? `<span class="screener-sector-tag">${escapeHtml(sectorLabel)}</span>`
          : "";
        const staleTag = item.stale
          ? '<span class="stale-tag mono" title="Cached report has passed TTL">STALE</span>'
          : "";

        // Next earnings date + D-N
        let nextEarnHtml = '<span class="text-muted mono">TBD</span>';
        if (item.next_earnings_date) {
          let ddayHtml = "";
          if (isFiniteNum(item.days_until_earnings)) {
            const d = Number(item.days_until_earnings);
            const dCls = d >= 0 && d <= 5 ? "dday-urgent" : d >= 0 && d <= 14 ? "dday-near" : "";
            const dTxt = fmtCountdown(d);
            ddayHtml = `<span class="screener-dday mono ${dCls}">${dTxt}</span>`;
          }
          nextEarnHtml = `<span class="screener-earn-cell"><span class="mono text-secondary">${escapeHtml(
            fmtDateShort(item.next_earnings_date)
          )}</span>${ddayHtml}</span>`;
        }

        // Implied Move (amber)
        const impliedHtml = isFiniteNum(item.implied_move_pct)
          ? `<span class="screener-implied" title="${
              item.is_pure_implied ? "Pure Earnings Implied Move" : "Total Expiry Implied Move"
            }">${fmtAbsPm(item.implied_move_pct, 2)}</span>`
          : '<span class="text-muted">—</span>';

        // Realized Move
        const realizedTitle = isFiniteNum(item.median_realized_move_pct)
          ? `Median realized: ${fmtAbsPm(item.median_realized_move_pct, 2)}`
          : "";
        const realizedHtml = isFiniteNum(item.avg_realized_move_pct)
          ? fmtAbsPm(item.avg_realized_move_pct, 2)
          : '<span class="text-muted">—</span>';

        // Pricing badge
        const valRaw = String(item.valuation_vs_history || "N/A");
        const valLower = valRaw.toLowerCase();
        const valCls =
          valLower === "rich"
            ? "val-rich"
            : valLower === "cheap"
            ? "val-cheap"
            : valLower === "fair"
            ? "val-fair"
            : "val-na";

        // Follow-thru + intraday style tag
        const styleRaw = String(item.intraday_style || "N/A");
        const styleLower = styleRaw.toLowerCase();
        const styleCls =
          styleLower === "momentum"
            ? "val-cheap"
            : styleLower === "mean-rev"
            ? "val-fair"
            : "val-na";
        const ftValHtml = isFiniteNum(item.follow_through_pct)
          ? `<span>${Math.round(Number(item.follow_through_pct))}%</span>`
          : '<span class="text-muted">—</span>';
        const styleTagHtml =
          styleLower !== "n/a" && styleRaw
            ? `<span class="val-tag screener-style-tag mono ${styleCls}">${escapeHtml(styleRaw)}</span>`
            : "";

        // 5D Drift with arrow + semantic color
        const driftHtml = isFiniteNum(item.avg_drift_5d_pct)
          ? fmtArrowSigned(item.avg_drift_5d_pct, 2)
          : '<span class="text-muted">—</span>';

        // Theta Burn (-$X.XX/d)
        const thetaHtml = isFiniteNum(item.straddle_theta_daily)
          ? fmtDollarSigned(item.straddle_theta_daily, 2, "/d")
          : '<span class="text-muted">—</span>';

        return `
          <tr class="screener-row" data-ticker="${escapeHtml(sym)}" tabindex="0" title="Open ${escapeHtml(
            sym
          )} in Earnings Memory">
            <td>
              <div class="screener-ticker-wrap">
                <span class="screener-ticker-cell">
                  <span class="screener-ticker-sym mono">${escapeHtml(sym)}</span>
                  ${sectorTag}
                  ${staleTag}
                </span>
                ${
                  item.company_name
                    ? `<span class="screener-ticker-name" title="${escapeHtml(item.company_name)}">${escapeHtml(
                        item.company_name
                      )}</span>`
                    : ""
                }
              </div>
            </td>
            <td class="num mono">${isFiniteNum(item.spot_price) ? `$${Number(item.spot_price).toFixed(2)}` : "—"}</td>
            <td>${nextEarnHtml}</td>
            <td class="num mono">${impliedHtml}</td>
            <td class="num mono" title="${escapeHtml(realizedTitle)}">${realizedHtml}</td>
            <td><span class="val-tag mono ${valCls}">${escapeHtml(valRaw.toUpperCase())}</span></td>
            <td class="num mono">${
              isFiniteNum(item.eps_beat_rate_pct) ? `${Math.round(Number(item.eps_beat_rate_pct))}%` : '<span class="text-muted">—</span>'
            }</td>
            <td class="num mono">${
              isFiniteNum(item.up_rate_pct) ? `${Math.round(Number(item.up_rate_pct))}%` : '<span class="text-muted">—</span>'
            }</td>
            <td class="num mono"><span class="screener-ft-wrap">${ftValHtml}${styleTagHtml}</span></td>
            <td class="num mono ${signClass(item.avg_drift_5d_pct)}">${driftHtml}</td>
            <td class="num mono ${signClass(item.straddle_theta_daily)}">${thetaHtml}</td>
          </tr>
        `;
      })
      .join("");

    tbody.querySelectorAll(".screener-row").forEach((row) => {
      row.addEventListener("click", () => {
        navigateToTickerFromScreener(row.dataset.ticker);
      });
      row.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          navigateToTickerFromScreener(row.dataset.ticker);
        }
      });
    });
  }

  // --- Event Binding & Keyboard Shortcuts ---
  function init() {
    // Workspace Tabs
    document.querySelectorAll(".mode-tab").forEach((btn) => {
      btn.addEventListener("click", () => setTab(btn.dataset.tab, { historyMode: "push" }));
    });

    // Reliable Export PNG (fetch + Blob download)
    const downloadCardBtn = $("download-card-btn");
    if (downloadCardBtn) {
      downloadCardBtn.addEventListener("click", (e) => handleCardPngDownload(e, downloadCardBtn));
    }
    const modalDownloadLink = $("modal-download-link");
    if (modalDownloadLink) {
      modalDownloadLink.addEventListener("click", (e) => handleCardPngDownload(e, modalDownloadLink));
    }

    // Universal Ticker Search + Instant Autocomplete
    const tickerInput = $("ticker-input");
    const suggestMenu = $("ticker-suggest-menu");
    let suggestItems = [];
    let suggestActiveIdx = -1;
    let suggestLastQuery = "";
    let suggestDebounce = null;
    let suggestAbort = null;

    function closeSuggestMenu() {
      suggestItems = [];
      suggestActiveIdx = -1;
      suggestLastQuery = "";
      if (suggestMenu) {
        suggestMenu.classList.add("hidden");
        suggestMenu.innerHTML = "";
      }
      if (tickerInput) tickerInput.setAttribute("aria-expanded", "false");
    }

    function selectSuggestion(sym) {
      const clean = String(sym || "").trim().toUpperCase();
      if (!clean) return;
      tickerInput.value = clean;
      closeSuggestMenu();
      const q = Number($("quarters-select").value) || 12;
      setTab("earnings", { historyMode: null, autoLoad: false });
      loadEarningsReport(clean, q, false);
      syncUrlState("push");
    }

    function renderSuggestMenu() {
      if (!suggestMenu) return;
      if (!suggestItems.length) {
        closeSuggestMenu();
        return;
      }
      suggestMenu.innerHTML = suggestItems
        .map(
          (item, i) => `
          <button
            type="button"
            class="suggest-item${i === suggestActiveIdx ? " active" : ""}"
            role="option"
            aria-selected="${i === suggestActiveIdx ? "true" : "false"}"
            data-ticker="${escapeHtml(item.ticker)}"
            data-idx="${i}"
          >
            <span class="suggest-sym mono">${escapeHtml(item.ticker)}</span>
            <span class="suggest-name">${escapeHtml(item.company_name || "")}</span>
          </button>
        `
        )
        .join("");
      suggestMenu.classList.remove("hidden");
      if (tickerInput) tickerInput.setAttribute("aria-expanded", "true");

      suggestMenu.querySelectorAll(".suggest-item").forEach((btn) => {
        btn.addEventListener("mousedown", (evt) => {
          evt.preventDefault();
          selectSuggestion(btn.dataset.ticker);
        });
      });
    }

    async function fetchSuggestions(rawQuery) {
      const q = String(rawQuery || "").trim();
      if (!q) {
        closeSuggestMenu();
        return;
      }
      if (suggestAbort) suggestAbort.abort();
      suggestAbort = new AbortController();
      try {
        const resp = await fetch(`/api/v1/earnings/search?q=${encodeURIComponent(q)}&limit=8`, {
          signal: suggestAbort.signal,
        });
        if (!resp.ok) return;
        const data = await resp.json();
        if (tickerInput.value.trim().toUpperCase() !== q.toUpperCase()) return;
        suggestItems = Array.isArray(data.items) ? data.items : [];
        suggestLastQuery = q.toUpperCase();
        suggestActiveIdx = suggestItems.length ? 0 : -1;
        renderSuggestMenu();
      } catch (err) {
        if (err && err.name !== "AbortError") closeSuggestMenu();
      }
    }

    if (tickerInput) {
      tickerInput.addEventListener("input", () => {
        clearTimeout(suggestDebounce);
        const val = tickerInput.value.trim();
        if (!val) {
          closeSuggestMenu();
          return;
        }
        suggestDebounce = setTimeout(() => fetchSuggestions(val), 70);
      });

      tickerInput.addEventListener("keydown", (e) => {
        if (!suggestItems.length) return;
        if (e.key === "ArrowDown") {
          e.preventDefault();
          suggestActiveIdx = (suggestActiveIdx + 1) % suggestItems.length;
          renderSuggestMenu();
        } else if (e.key === "ArrowUp") {
          e.preventDefault();
          suggestActiveIdx = (suggestActiveIdx - 1 + suggestItems.length) % suggestItems.length;
          renderSuggestMenu();
        } else if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          closeSuggestMenu();
        }
      });

      tickerInput.addEventListener("blur", () => {
        setTimeout(closeSuggestMenu, 120);
      });
    }

    document.addEventListener("click", (e) => {
      if (suggestMenu && !suggestMenu.classList.contains("hidden")) {
        const wrap = tickerInput && tickerInput.closest(".search-box-wrap");
        if (wrap && !wrap.contains(e.target)) closeSuggestMenu();
      }
    });

    $("ticker-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      clearTimeout(suggestDebounce);
      const raw = tickerInput.value.trim();
      const rawUp = raw.toUpperCase();
      if (!rawUp) return;

      // Use already-loaded suggestions for this exact query, or resolve company name on submit (<3ms)
      let items = suggestLastQuery === rawUp ? suggestItems : [];
      if (!items.length) {
        try {
          const resp = await fetch(`/api/v1/earnings/search?q=${encodeURIComponent(raw)}&limit=5`);
          if (resp.ok) {
            const data = await resp.json();
            items = Array.isArray(data.items) ? data.items : [];
          }
        } catch {
          items = [];
        }
      }

      if (items.length) {
        const exact = items.find((it) => String(it.ticker || "").toUpperCase() === rawUp);
        if (exact) {
          selectSuggestion(exact.ticker);
          return;
        }
        const chosen =
          suggestLastQuery === rawUp && suggestActiveIdx >= 0 && items[suggestActiveIdx]
            ? items[suggestActiveIdx]
            : items[0];
        if (chosen && chosen.ticker) {
          selectSuggestion(chosen.ticker);
          return;
        }
      }

      if (!isValidTickerSymbol(rawUp)) {
        closeSuggestMenu();
        showToast("Enter a valid ticker symbol (e.g. NVDA, AAPL)", "error");
        return;
      }

      selectSuggestion(rawUp);
    });

    $("quarters-select").addEventListener("change", () => {
      const q = Number($("quarters-select").value) || 12;
      if (state.activeTab === "screener") {
        state.quarters = q;
        loadScreener(q);
        syncUrlState("replace");
        return;
      }
      setTab("earnings", { historyMode: null, autoLoad: false });
      loadEarningsReport(state.ticker, q, false);
      syncUrlState("push");
    });

    $("refresh-btn").addEventListener("click", () => {
      loadEarningsReport($("ticker-input").value || state.ticker, $("quarters-select").value, true);
    });

    // Personal Watchlist (localStorage Pin/Unpin) + Quick Watch Strip
    state.pinnedTickers = loadPinnedTickers();
    renderQuickWatch();

    const watchToggleBtn = $("watch-toggle-btn");
    if (watchToggleBtn) {
      watchToggleBtn.addEventListener("click", () => {
        toggleWatchTicker(state.ticker);
      });
    }

    const shareWatchlistBtn = $("share-watchlist-btn");
    if (shareWatchlistBtn) {
      shareWatchlistBtn.addEventListener("click", shareWatchlistLink);
    }

    // Interactive Post-Earnings IV Crush & Straddle Simulator Controls
    const simSpotSlider = $("sim-spot-slider");
    const simIvSlider = $("sim-iv-slider");
    const simResetBtn = $("sim-reset-btn");
    if (simSpotSlider) {
      simSpotSlider.addEventListener("input", updateScenarioSimulator);
    }
    if (simIvSlider) {
      simIvSlider.addEventListener("input", updateScenarioSimulator);
    }
    if (simResetBtn) {
      simResetBtn.addEventListener("click", () => {
        if (simSpotSlider) simSpotSlider.value = "0";
        if (simIvSlider) simIvSlider.value = "-35";
        updateScenarioSimulator();
      });
    }

    // One-Click CSV Export Buttons
    const exportEarningsBtn = $("export-earnings-csv-btn");
    if (exportEarningsBtn) exportEarningsBtn.addEventListener("click", exportEarningsCsv);
    const exportMacroBtn = $("export-macro-csv-btn");
    if (exportMacroBtn) exportMacroBtn.addEventListener("click", exportMacroCsv);
    const exportScreenerBtn = $("export-screener-csv-btn");
    if (exportScreenerBtn) exportScreenerBtn.addEventListener("click", exportScreenerCsv);

    // Upcoming Window Selector & Manual Refresh
    $("upcoming-days").addEventListener("change", (e) => {
      loadUpcomingEarnings(Number(e.target.value) || 60, false);
    });
    const upcomingRefreshBtn = $("upcoming-refresh-btn");
    if (upcomingRefreshBtn) {
      upcomingRefreshBtn.addEventListener("click", () => {
        loadUpcomingEarnings(Number($("upcoming-days").value) || 60, true);
      });
    }

    // Chart Metric Switcher
    document.querySelectorAll("#workspace-earnings .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.chartMetric = btn.dataset.metric;
        document.querySelectorAll("#workspace-earnings .seg-btn").forEach((b) => {
          b.classList.toggle("active", b === btn);
        });
        if (state.currentReport) renderEarningsChart(state.currentReport);
      });
    });

    // Card Preview Modal
    $("preview-card-btn").addEventListener("click", openCardModal);
    $("modal-close-btn").addEventListener("click", closeCardModal);
    $("modal-backdrop").addEventListener("click", closeCardModal);
    const modalRetryBtn = $("modal-retry-btn");
    if (modalRetryBtn) {
      modalRetryBtn.addEventListener("click", openCardModal);
    }

    // Error Retry Buttons (Earnings, Fundamentals, Screener)
    const earningsRetryBtn = $("earnings-retry-btn");
    if (earningsRetryBtn) {
      earningsRetryBtn.addEventListener("click", () => {
        loadEarningsReport(state.ticker, state.quarters, true);
      });
    }
    const fundamentalsRetryBtn = $("fundamentals-retry-btn");
    if (fundamentalsRetryBtn) {
      fundamentalsRetryBtn.addEventListener("click", () => {
        loadFundamentals(state.ticker, true);
      });
    }
    const screenerErrorRetryBtn = $("screener-error-retry-btn");
    if (screenerErrorRetryBtn) {
      screenerErrorRetryBtn.addEventListener("click", () => {
        loadScreener(state.quarters);
      });
    }

    // Mobile Collapsible Upcoming Rails (<=768px starts collapsed)
    const mobileRailPairs = [
      { section: $("earnings-upcoming-section"), toggle: $("earnings-upcoming-toggle") },
      { section: $("macro-upcoming-section"), toggle: $("macro-upcoming-toggle") },
    ];
    const isMobileViewport = () => window.matchMedia && window.matchMedia("(max-width: 768px)").matches;
    mobileRailPairs.forEach(({ section, toggle }) => {
      if (!section || !toggle) return;
      if (isMobileViewport()) {
        section.classList.add("is-collapsed");
        toggle.setAttribute("aria-expanded", "false");
      } else {
        toggle.setAttribute("aria-expanded", "true");
      }
      toggle.addEventListener("click", () => {
        const collapsed = section.classList.toggle("is-collapsed");
        toggle.setAttribute("aria-expanded", collapsed ? "false" : "true");
      });
    });

    // Keyboard Shortcuts: 1/2/3 switch workspaces, '/' focuses search, Esc closes modal/dropdown/focus
    document.addEventListener("keydown", (e) => {
      const modalOpen = !$("card-modal").classList.contains("hidden");
      if (e.key === "Escape") {
        if (modalOpen) {
          closeCardModal();
          return;
        }
        if (suggestMenu && !suggestMenu.classList.contains("hidden")) {
          closeSuggestMenu();
          return;
        }
        document.querySelectorAll(".chart-tooltip").forEach((tt) => tt.classList.add("hidden"));
        document.querySelectorAll(".bar-hit.is-active").forEach((b) => b.classList.remove("is-active"));
        const active = document.activeElement;
        if (active && (active.tagName === "INPUT" || active.tagName === "SELECT" || active.tagName === "TEXTAREA")) {
          active.blur();
        }
        return;
      }

      if (e.ctrlKey || e.metaKey || e.altKey || modalOpen) return;

      const active = document.activeElement;
      const isTyping =
        active &&
        (active.tagName === "INPUT" ||
          active.tagName === "TEXTAREA" ||
          active.tagName === "SELECT" ||
          active.isContentEditable);
      if (isTyping) return;

      if (e.key === "1") {
        e.preventDefault();
        setTab("earnings", { historyMode: "push" });
      } else if (e.key === "2") {
        e.preventDefault();
        setTab("macro", { historyMode: "push" });
      } else if (e.key === "3") {
        e.preventDefault();
        setTab("screener", { historyMode: "push" });
      } else if (e.key === "/") {
        e.preventDefault();
        const input = state.activeTab === "screener" ? $("screener-search-input") : $("ticker-input");
        if (input) {
          input.focus();
          input.select();
        }
      }
    });

    // Macro Controls
    const macroWindowSel = $("macro-upcoming-window");
    if (macroWindowSel) {
      macroWindowSel.addEventListener("change", () => {
        loadMacroUpcoming(macroWindowSel.value);
      });
    }
    document.querySelectorAll("#macro-event-pills .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.macroEvent = btn.dataset.event;
        syncMacroControls();
        syncUrlState("push");
        loadMacroReport();
      });
    });
    document.querySelectorAll("#macro-asset-pills .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const asset = btn.dataset.asset;
        if (!asset) return;
        state.macroAsset = asset;
        syncMacroControls();
        syncUrlState("push");
        loadMacroReport();
      });
    });

    const macroCustomForm = $("macro-custom-asset-form");
    const macroCustomInput = $("macro-custom-asset-input");
    if (macroCustomForm && macroCustomInput) {
      macroCustomForm.addEventListener("submit", (e) => {
        e.preventDefault();
        const raw = macroCustomInput.value.trim().toUpperCase();
        if (!raw || !isValidCustomMacroAsset(raw)) {
          showToast("Enter a valid ticker symbol (letters, digits, . or -)", "error");
          macroCustomInput.focus();
          return;
        }
        state.macroAsset = raw;
        syncMacroControls();
        syncUrlState("push");
        loadMacroReport();
      });
    }
    $("macro-run-btn").addEventListener("click", () => {
      syncUrlState("push");
      loadMacroReport();
    });
    $("macro-retry-btn").addEventListener("click", () => {
      loadMacroUpcoming();
      loadMacroReport();
    });

    // Allow Enter key in VIX inputs to run Macro study, and keep card export URL synced
    [$("macro-vix-min"), $("macro-vix-max")].forEach((inp) => {
      inp.addEventListener("input", () => {
        syncTopbarCardActions();
        if (state.activeTab === "macro") syncUrlState("replace");
      });
      inp.addEventListener("change", () => {
        syncTopbarCardActions();
        if (state.activeTab === "macro") syncUrlState("replace");
      });
      inp.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          syncUrlState("push");
          loadMacroReport();
        }
      });
    });

    // Screener Controls: Filter Pills, Inline Ticker Filter, Sortable Headers, Refresh
    document.querySelectorAll("#screener-filter-pills .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.screenerFilter = btn.dataset.filter || "all";
        syncScreenerControls();
        if (state.screenerItems.length) renderScreenerTable();
        syncUrlState("replace");
      });
    });

    const screenerSearchInput = $("screener-search-input");
    if (screenerSearchInput) {
      screenerSearchInput.addEventListener("input", () => {
        state.screenerSearch = screenerSearchInput.value.trim().toUpperCase();
        syncScreenerControls();
        if (state.screenerItems.length) renderScreenerTable();
        syncUrlState("replace");
      });
    }

    const screenerFacetControls = [
      { id: "screener-sector-filter", prop: "screenerSector", validSet: VALID_SCREENER_SECTORS },
      { id: "screener-window-filter", prop: "screenerWindow", validSet: VALID_SCREENER_WINDOWS },
      { id: "screener-implied-filter", prop: "screenerMinImplied", validSet: VALID_SCREENER_IMPLIED },
      { id: "screener-beat-filter", prop: "screenerMinBeat", validSet: VALID_SCREENER_BEAT },
    ];
    screenerFacetControls.forEach(({ id, prop, validSet }) => {
      const el = $(id);
      if (!el) return;
      el.addEventListener("change", () => {
        const val = el.value.trim();
        state[prop] = validSet.has(val) ? val : "";
        syncScreenerControls();
        if (state.screenerItems.length) renderScreenerTable();
        syncUrlState("replace");
      });
    });

    const screenerResetBtn = $("screener-reset-filters-btn");
    if (screenerResetBtn) {
      screenerResetBtn.addEventListener("click", resetScreenerFilters);
    }

    const screenerAddForm = $("screener-add-form");
    if (screenerAddForm) {
      screenerAddForm.addEventListener("submit", handleScreenerAddTicker);
    }

    document.querySelectorAll("#screener-table thead th.sortable").forEach((th) => {
      const toggleSort = () => {
        const sortKey = th.dataset.sort;
        if (!sortKey || !VALID_SCREENER_SORT_KEYS.has(sortKey)) return;
        if (state.screenerSortKey === sortKey) {
          state.screenerSortDir = state.screenerSortDir === "asc" ? "desc" : "asc";
        } else {
          state.screenerSortKey = sortKey;
          state.screenerSortDir = SCREENER_DEFAULT_ASC_KEYS.has(sortKey) ? "asc" : "desc";
        }
        if (state.screenerItems.length) renderScreenerTable();
        syncUrlState("replace");
      };
      th.addEventListener("click", toggleSort);
      th.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          toggleSort();
        }
      });
    });

    const screenerRefreshBtn = $("screener-refresh-btn");
    if (screenerRefreshBtn) {
      screenerRefreshBtn.addEventListener("click", () => loadScreener(state.quarters, true));
    }
    const screenerEmptyRetryBtn = $("screener-empty-retry-btn");
    if (screenerEmptyRetryBtn) {
      screenerEmptyRetryBtn.addEventListener("click", () => loadScreener(state.quarters));
    }
    const screenerGotoEarningsBtn = $("screener-goto-earnings-btn");
    if (screenerGotoEarningsBtn) {
      screenerGotoEarningsBtn.addEventListener("click", () => setTab("earnings", { historyMode: "push" }));
    }

    // Browser Back / Forward Deep-Link Restoration
    window.addEventListener("popstate", () => {
      applyUrlState(parseUrlState(window.location.search), { historyMode: null });
    });

    // Initial load from URL deep-link state
    initProMetricsToggle();
    checkHealth();
    setInterval(renderMarketStatusClock, 15000);
    setInterval(() => checkHealth(0), 60000);
    loadUpcomingEarnings(60);
    const initialState = parseUrlState(window.location.search);
    applyUrlState(initialState, { historyMode: "replace" });
  }

  document.addEventListener("DOMContentLoaded", init);
})();
