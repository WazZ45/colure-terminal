/* Catalyst Terminal — 5,000+ US Equity & Catalyst Screener Workspace */

import {
  DEFAULT_WATCH_TICKERS,
  SCREENER_DEFAULT_ASC_KEYS,
  VALID_SCREENER_BEAT,
  VALID_SCREENER_CATS,
  VALID_SCREENER_CHGS,
  VALID_SCREENER_COUNTRIES,
  VALID_SCREENER_DRIFT,
  VALID_SCREENER_GROSS_MARGINS,
  VALID_SCREENER_IMPLIED,
  VALID_SCREENER_IV,
  VALID_SCREENER_MCAPS,
  VALID_SCREENER_NET_MARGINS,
  VALID_SCREENER_OP_MARGINS,
  VALID_SCREENER_PES,
  VALID_SCREENER_PRICES,
  VALID_SCREENER_PSS,
  VALID_SCREENER_SECTORS,
  VALID_SCREENER_SORT_KEYS,
  VALID_SCREENER_TRENDS,
  VALID_SCREENER_UNIVERSES,
  VALID_SCREENER_VIEWS,
  VALID_SCREENER_VOLS,
  VALID_SCREENER_WINDOWS,
  VALID_SCREENER_YOY,
} from "./constants.js";
import { markApiOnline } from "./health.js";
import { t, tApiError, tCountry, tSector, tStyle, tTrend, tValuation } from "./i18n.js";
import { navigateToTab, openEarningsTicker } from "./nav.js";
import { $, state } from "./state.js";
import { syncUrlState } from "./url.js";
import {
  escapeHtml,
  fmtAbsPm,
  fmtArrowSigned,
  fmtCompanyName,
  fmtCountdown,
  fmtDateShort,
  fmtDollarSigned,
  fmtInt,
  fmtPctFixed,
  fmtSigned,
  fmtUsdMillions,
  isFiniteNum,
  logoUrl,
  showToast,
  signClass,
} from "./utils.js";

// --- Catalyst Screener Workspace ---
let screenerAbortController = null;

let screenerRequestSeq = 0;

let screenerAllUniverseCount = 0;

export function updateScreenerUniverseCounts() {
  const allCountEl = $("screener-univ-all-count");
  const catCountEl = $("screener-univ-cat-count");
  const wlCountEl = $("screener-univ-wl-count");
  if (allCountEl && screenerAllUniverseCount > 0) {
    allCountEl.textContent = fmtInt(screenerAllUniverseCount);
  }
  if (catCountEl && state.screenerMeta.catalyst_count > 0) {
    catCountEl.textContent = fmtInt(state.screenerMeta.catalyst_count);
  }
  if (wlCountEl) {
    const wlCount = state.pinnedTickers.length > 0 ? state.pinnedTickers.length : DEFAULT_WATCH_TICKERS.length;
    wlCountEl.textContent = fmtInt(wlCount);
  }
}

export const SCREENER_FACET_BINDINGS = [
  { id: "screener-mcap-filter", prop: "screenerMcap", param: "mcap", validSet: VALID_SCREENER_MCAPS, labelKey: "screener.facet.mcap" },
  { id: "screener-sector-filter", prop: "screenerSector", param: "sector", validSet: VALID_SCREENER_SECTORS, labelKey: "screener.facet.sector" },
  { id: "screener-country-filter", prop: "screenerCountry", param: "country", validSet: VALID_SCREENER_COUNTRIES, labelKey: "screener.facet.country" },
  { id: "screener-price-filter", prop: "screenerPrice", param: "price", validSet: VALID_SCREENER_PRICES, labelKey: "screener.facet.price" },
  { id: "screener-chg-filter", prop: "screenerChg", param: "chg", validSet: VALID_SCREENER_CHGS, labelKey: "screener.facet.chg" },
  { id: "screener-vol-filter", prop: "screenerVol", param: "vol", validSet: VALID_SCREENER_VOLS, labelKey: "screener.facet.vol" },
  { id: "screener-pe-filter", prop: "screenerPe", param: "pe", validSet: VALID_SCREENER_PES, labelKey: "screener.facet.pe" },
  { id: "screener-ps-filter", prop: "screenerPs", param: "ps", validSet: VALID_SCREENER_PSS, labelKey: "screener.facet.ps" },
  { id: "screener-yoy-filter", prop: "screenerYoy", param: "yoy", validSet: VALID_SCREENER_YOY, labelKey: "screener.facet.rev_yoy" },
  { id: "screener-net-margin-filter", prop: "screenerNetMargin", param: "nm", validSet: VALID_SCREENER_NET_MARGINS, labelKey: "screener.facet.net_margin" },
  { id: "screener-gross-margin-filter", prop: "screenerGrossMargin", param: "gm", validSet: VALID_SCREENER_GROSS_MARGINS, labelKey: "screener.facet.gross_margin" },
  { id: "screener-op-margin-filter", prop: "screenerOpMargin", param: "om", validSet: VALID_SCREENER_OP_MARGINS, labelKey: "screener.facet.op_margin" },
  { id: "screener-trend-filter", prop: "screenerTrend", param: "trend", validSet: VALID_SCREENER_TRENDS, labelKey: "screener.facet.rev_trend" },
  { id: "screener-window-filter", prop: "screenerWindow", param: "window", validSet: VALID_SCREENER_WINDOWS, labelKey: "screener.facet.upcoming" },
  { id: "screener-implied-filter", prop: "screenerMinImplied", param: "min_implied", validSet: VALID_SCREENER_IMPLIED, labelKey: "screener.facet.min_implied" },
  { id: "screener-iv-filter", prop: "screenerIv", param: "iv", validSet: VALID_SCREENER_IV, labelKey: "screener.facet.atm_iv" },
  { id: "screener-beat-filter", prop: "screenerMinBeat", param: "min_beat", validSet: VALID_SCREENER_BEAT, labelKey: "screener.facet.min_beat" },
  { id: "screener-drift-filter", prop: "screenerDrift", param: "drift", validSet: VALID_SCREENER_DRIFT, labelKey: "screener.facet.drift5" },
];

const PRESET_FACET_MAP = {
  mega_cap: { prop: "screenerMcap", val: "mega" },
  high_growth: { prop: "screenerYoy", val: "20" },
  value_pe: { prop: "screenerPe", val: "u20" },
  high_margin: { prop: "screenerNetMargin", val: "20" },
  upcoming_14d: { prop: "screenerWindow", val: "14" },
};

const VALUATION_PRESETS = new Set(["rich", "fair", "cheap"]);
const STYLE_PRESETS = new Set(["momentum", "mean-rev"]);

let lastPresetFacetProp = null;

function resolveActivePresetPill() {
  if (state.screenerFilter && state.screenerFilter !== "all") {
    return state.screenerFilter;
  }
  for (const [presetKey, { prop, val }] of Object.entries(PRESET_FACET_MAP)) {
    if (state[prop] === val) {
      return presetKey;
    }
  }
  return "all";
}

export function applyScreenerPreset(presetKey, { reload = true } = {}) {
  const key = String(presetKey || "all").trim().toLowerCase();

  // Clear previously preset-applied facet when switching presets or clicking All
  if (lastPresetFacetProp && state[lastPresetFacetProp]) {
    const prevEntry = Object.values(PRESET_FACET_MAP).find((e) => e.prop === lastPresetFacetProp);
    if (prevEntry && state[lastPresetFacetProp] === prevEntry.val) {
      state[lastPresetFacetProp] = "";
    }
  }
  lastPresetFacetProp = null;

  if (key === "all") {
    state.screenerFilter = "all";
    for (const { prop, val } of Object.values(PRESET_FACET_MAP)) {
      if (state[prop] === val) state[prop] = "";
    }
  } else if (PRESET_FACET_MAP[key]) {
    const { prop, val } = PRESET_FACET_MAP[key];
    state.screenerFilter = "all";
    state[prop] = val;
    lastPresetFacetProp = prop;
  } else {
    state.screenerFilter = key;
  }

  state.screenerPage = 1;
  syncScreenerControls();
  if (reload) {
    loadScreener(state.quarters, false);
    syncUrlState("replace");
  }
}

export function countActiveScreenerFilters() {
  let count = 0;
  if (state.screenerFilter && state.screenerFilter !== "all") count += 1;
  if (state.screenerSearch) count += 1;
  for (const { prop } of SCREENER_FACET_BINDINGS) {
    if (state[prop]) count += 1;
  }
  return count;
}

export function hasActiveScreenerFilters() {
  return countActiveScreenerFilters() > 0;
}

export function renderScreenerActiveChips() {
  const wrap = $("screener-active-chips");
  if (!wrap) return;

  const chips = [];
  if (state.screenerFilter && state.screenerFilter !== "all") {
    const keyMap = {
      mega_cap: "screener.filter.mega_cap",
      high_growth: "screener.filter.high_growth",
      value_pe: "screener.filter.value_pe",
      high_margin: "screener.filter.high_margin",
      upcoming_14d: "screener.filter.upcoming_14d",
      rich: "screener.filter.rich",
      fair: "screener.filter.fair",
      cheap: "screener.filter.cheap",
      momentum: "screener.filter.momentum",
      "mean-rev": "screener.filter.mean_rev",
    };
    chips.push({
      prop: "screenerFilter",
      key: t("screener.toolbar.filter"),
      val: t(keyMap[state.screenerFilter] || "screener.filter.all"),
    });
  }
  if (state.screenerSearch) {
    chips.push({
      prop: "screenerSearch",
      key: t("screener.col.ticker"),
      val: state.screenerSearch,
    });
  }

  for (const { id, prop, labelKey } of SCREENER_FACET_BINDINGS) {
    const rawVal = state[prop];
    if (!rawVal) continue;
    const sel = $(id);
    let displayVal = rawVal;
    if (sel) {
      const opt = Array.from(sel.options).find((o) => o.value === rawVal);
      if (opt) displayVal = opt.textContent.trim();
    }
    chips.push({
      prop,
      key: t(labelKey),
      val: displayVal,
    });
  }

  if (!chips.length) {
    wrap.classList.add("hidden");
    wrap.innerHTML = "";
    return;
  }

  wrap.innerHTML = chips
    .map(
      (c) => `
      <span class="screener-chip">
        <span class="screener-chip-key">${escapeHtml(c.key)}</span>
        <span class="screener-chip-val mono">${escapeHtml(c.val)}</span>
        <button type="button" class="screener-chip-rm" data-clear-prop="${escapeHtml(c.prop)}" aria-label="${escapeHtml(c.key)}">&times;</button>
      </span>
    `
    )
    .join("");
  wrap.classList.remove("hidden");

  wrap.querySelectorAll(".screener-chip-rm").forEach((btn) => {
    btn.addEventListener("click", () => {
      const prop = btn.dataset.clearProp;
      if (!prop) return;
      if (prop === "screenerFilter") {
        state.screenerFilter = "all";
      } else if (prop === "screenerSearch") {
        state.screenerSearch = "";
        const searchInput = $("screener-search-input");
        if (searchInput) searchInput.value = "";
      } else {
        state[prop] = "";
      }
      state.screenerPage = 1;
      syncScreenerControls();
      loadScreener(state.quarters, false);
      syncUrlState("replace");
    });
  });
}

export function syncScreenerControls() {
  // Universe tabs (All US Stocks / Catalyst Deep / Watchlist)
  const activeUniv = VALID_SCREENER_UNIVERSES.has(state.screenerUniverse) ? state.screenerUniverse : "all";
  document.querySelectorAll("#screener-universe-tabs .screener-univ-tab").forEach((btn) => {
    const active = btn.dataset.universe === activeUniv;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", active ? "true" : "false");
  });

  // Preset strategy pills (synced with both preset state & mapped filter facets)
  const activePresetPill = resolveActivePresetPill();
  document.querySelectorAll("#screener-filter-pills .seg-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.filter === activePresetPill);
  });

  // Category tabs + show/hide facets
  const activeCat = VALID_SCREENER_CATS.has(state.screenerFilterCat) ? state.screenerFilterCat : "all";
  document.querySelectorAll("#screener-cat-tabs .screener-cat-tab").forEach((btn) => {
    const active = btn.dataset.cat === activeCat;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", active ? "true" : "false");
  });
  document.querySelectorAll("#screener-facets-grid .screener-facet").forEach((cell) => {
    const hide = activeCat !== "all" && cell.dataset.cat !== activeCat;
    cell.classList.toggle("is-cat-hidden", hide);
  });

  // Collapsible filter panel
  const panel = $("screener-filter-panel");
  const toggleBtn = $("screener-filters-toggle");
  if (panel && toggleBtn) {
    panel.classList.toggle("collapsed", !state.screenerFiltersOpen);
    toggleBtn.setAttribute("aria-expanded", state.screenerFiltersOpen ? "true" : "false");
  }

  // All facet selects + Options Val / Intraday Style preset selects
  SCREENER_FACET_BINDINGS.forEach(({ id, prop }) => {
    const el = $(id);
    if (!el) return;
    const val = state[prop] || "";
    el.value = val;
    el.classList.toggle("is-filtered", Boolean(val));
  });

  const valSel = $("screener-valuation-filter");
  if (valSel) {
    const vVal = VALUATION_PRESETS.has(state.screenerFilter) ? state.screenerFilter : "";
    valSel.value = vVal;
    valSel.classList.toggle("is-filtered", Boolean(vVal));
  }
  const styleSel = $("screener-style-filter");
  if (styleSel) {
    const sVal = STYLE_PRESETS.has(state.screenerFilter) ? state.screenerFilter : "";
    styleSel.value = sVal;
    styleSel.classList.toggle("is-filtered", Boolean(sVal));
  }

  // Table view tabs (5 views)
  const activeView = VALID_SCREENER_VIEWS.has(state.screenerView) ? state.screenerView : "overview";
  document.querySelectorAll("#screener-view-tabs .screener-view-tab").forEach((btn) => {
    const active = btn.dataset.view === activeView;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", active ? "true" : "false");
  });

  // Page size control
  const pageSizeSel = $("screener-page-size");
  if (pageSizeSel) {
    pageSizeSel.value = String(state.screenerPageSize || 50);
  }

  // Active count badge & reset button
  const activeCount = countActiveScreenerFilters();
  const countBadge = $("screener-active-count");
  if (countBadge) {
    countBadge.textContent = String(activeCount);
    countBadge.classList.toggle("hidden", activeCount === 0);
  }
  if (toggleBtn) {
    toggleBtn.classList.toggle("has-active", activeCount > 0);
  }

  const resetBtn = $("screener-reset-filters-btn");
  if (resetBtn) {
    resetBtn.disabled = activeCount === 0;
    resetBtn.classList.toggle("is-active", activeCount > 0);
  }

  renderScreenerActiveChips();
}

export function resetScreenerFilters() {
  lastPresetFacetProp = null;
  state.screenerFilter = "all";
  state.screenerSearch = "";
  state.screenerPage = 1;
  for (const { prop } of SCREENER_FACET_BINDINGS) {
    state[prop] = "";
  }
  const searchInput = $("screener-search-input");
  if (searchInput) searchInput.value = "";
  syncScreenerControls();
  loadScreener(state.quarters, false);
  syncUrlState("replace");
}

export function valuationRank(val) {
  const lower = String(val || "").toLowerCase();
  if (lower === "rich") return 3;
  if (lower === "fair") return 2;
  if (lower === "cheap") return 1;
  return null;
}

// Returns current page's server-filtered & sorted rows (used by CSV export & add-ticker check)
export function getFilteredSortedScreenerItems() {
  return Array.isArray(state.screenerItems) ? state.screenerItems : [];
}

export function updateScreenerSortHeaders() {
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

export function navigateToTickerFromScreener(sym) {
  const ticker = String(sym || "").trim().toUpperCase();
  if (!ticker) return;
  state.ticker = ticker;
  if ($("ticker-input")) $("ticker-input").value = ticker;
  navigateToTab("earnings", { historyMode: null, autoLoad: false });
  openEarningsTicker(ticker, state.quarters, false);
  syncUrlState("push");
}

let screenerAutoRefreshTimer = null;
let screenerAutoRefreshAttempts = 0;
const SCREENER_MAX_AUTO_REFRESH = 12;

export function clearScreenerAutoRefresh() {
  if (screenerAutoRefreshTimer) {
    clearTimeout(screenerAutoRefreshTimer);
    screenerAutoRefreshTimer = null;
  }
}

export function scheduleScreenerAutoRefresh() {
  clearScreenerAutoRefresh();
  if (state.activeTab !== "screener" || screenerAutoRefreshAttempts >= SCREENER_MAX_AUTO_REFRESH) {
    return;
  }
  const warming = Boolean(state.screenerMeta.warming_up);
  const totalUniverse = Number(state.screenerMeta.total_universe || 0);
  const watchlistSize = Number(state.screenerMeta.watchlist_size || 0);
  const catalystCount = Number(state.screenerMeta.catalyst_count || state.screenerMeta.cached_count || 0);

  let delayMs = 0;
  if (warming || totalUniverse === 0) {
    delayMs = 5000;
  } else if (state.screenerUniverse === "catalyst" && watchlistSize > 0 && catalystCount < watchlistSize) {
    delayMs = 8000;
  } else {
    return;
  }

  screenerAutoRefreshAttempts += 1;
  screenerAutoRefreshTimer = setTimeout(() => {
    screenerAutoRefreshTimer = null;
    if (state.activeTab === "screener" && !state.screenerLoading) {
      loadScreener(state.quarters, false, { silentAuto: true });
    }
  }, delayMs);
}

function buildScreenerApiUrl(quarters) {
  const params = new URLSearchParams();
  const apiUniverse = state.screenerUniverse === "catalyst" ? "catalyst" : "all";
  params.set("universe", apiUniverse);
  params.set("page", String(state.screenerPage || 1));
  params.set("page_size", String(state.screenerPageSize || 50));

  if (state.screenerUniverse === "watchlist") {
    const wl = state.pinnedTickers.length > 0 ? state.pinnedTickers : DEFAULT_WATCH_TICKERS;
    params.set("tickers", wl.join(","));
  }
  if (state.screenerSearch) params.set("search", state.screenerSearch);
  if (state.screenerFilter && state.screenerFilter !== "all") params.set("preset", state.screenerFilter);

  for (const { prop, param } of SCREENER_FACET_BINDINGS) {
    if (state[prop]) params.set(param, state[prop]);
  }
  if (state.screenerSortKey) params.set("sort", state.screenerSortKey);
  if (state.screenerSortDir) params.set("dir", state.screenerSortDir);

  return `/api/v1/earnings/screener?quarters=${encodeURIComponent(quarters)}&${params.toString()}`;
}

export async function loadScreener(quarters = state.quarters, notify = false, { silentAuto = false } = {}) {
  const q = Number(quarters) || 12;
  if (!silentAuto) {
    screenerAutoRefreshAttempts = 0;
  }
  if (screenerAbortController) {
    screenerAbortController.abort();
  }
  screenerAbortController = new AbortController();
  const reqId = ++screenerRequestSeq;

  state.screenerLoading = true;
  const showSpinner = !state.screenerLoadedOnce;
  $("screener-error").classList.add("hidden");
  if (showSpinner) {
    $("screener-empty").classList.add("hidden");
    $("screener-panel").classList.add("hidden");
    $("screener-loading").classList.remove("hidden");
    const badgeEl = $("screener-meta-badge");
    if (badgeEl) badgeEl.textContent = t("screener.meta_loading");
  }

  const url = buildScreenerApiUrl(q);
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
      catalyst_count: Number(data.catalyst_count ?? data.cached_count ?? items.length),
      total_universe: Number(data.total_universe ?? data.cached_count ?? items.length),
      filtered_count: Number(data.filtered_count ?? items.length),
      page: Number(data.page ?? 1),
      page_size: Number(data.page_size ?? state.screenerPageSize ?? 50),
      total_pages: Number(data.total_pages ?? 1),
      warming_up: Boolean(data.warming_up),
    };
    state.screenerPage = state.screenerMeta.page;

    // Update universe tab counters
    if (data.universe === "all" && state.screenerUniverse === "all" && state.screenerMeta.total_universe > 0) {
      screenerAllUniverseCount = state.screenerMeta.total_universe;
    }
    updateScreenerUniverseCounts();

    $("screener-loading").classList.add("hidden");

    if (state.screenerMeta.total_universe === 0 && !hasActiveScreenerFilters()) {
      $("screener-panel").classList.add("hidden");
      const target = state.screenerMeta.watchlist_size || 0;
      $("screener-meta-badge").textContent =
        target > 0 ? t("screener.meta_empty_warming", { target }) : t("screener.meta_empty_zero");
      $("screener-empty").classList.remove("hidden");
      scheduleScreenerAutoRefresh();
      return;
    }

    $("screener-empty").classList.add("hidden");
    renderScreenerTable();
    $("screener-panel").classList.remove("hidden");
    scheduleScreenerAutoRefresh();
    if (notify) {
      showToast(t("toast.screener_refreshed"), "success");
    }
  } catch (err) {
    if (err && err.name === "AbortError") return;
    if (reqId !== screenerRequestSeq) return;
    state.screenerLoading = false;
    $("screener-loading").classList.add("hidden");
    const errBox = $("screener-error");
    const errText = $("screener-error-text");
    const msg = t("screener.err_detail", {
      detail: err && err.message ? tApiError(err.message) : t("screener.err_desc"),
    });
    if (errText) {
      errText.textContent = msg;
    } else {
      errBox.textContent = msg;
    }
    errBox.classList.remove("hidden");
    showToast(t("toast.screener_load_err"), "error");
  }
}

// --- Cell Formatters & 5 Institutional Table Views ---
function fmtMarketCap(mcMusd) {
  if (!isFiniteNum(mcMusd) || Number(mcMusd) <= 0) return '<span class="text-muted">—</span>';
  const mc = Number(mcMusd);
  if (mc >= 1_000_000) return `$${(mc / 1_000_000).toFixed(2)}T`;
  if (mc >= 100_000) return `$${(mc / 1_000).toFixed(0)}B`;
  if (mc >= 1_000) return `$${(mc / 1_000).toFixed(1)}B`;
  return `$${Math.round(mc)}M`;
}

function fmtVolume(vol) {
  if (!isFiniteNum(vol) || Number(vol) < 0) return '<span class="text-muted">—</span>';
  const v = Number(vol);
  if (v >= 1_000_000_000) return `${(v / 1_000_000_000).toFixed(2)}B`;
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(1)}M`;
  if (v >= 1_000) return `${(v / 1_000).toFixed(0)}K`;
  return String(Math.round(v));
}

function fmtRatio(val, suffix = "") {
  if (!isFiniteNum(val) || Number(val) <= 0) return '<span class="text-muted">—</span>';
  return `${Number(val).toFixed(1)}${suffix}`;
}

function renderTickerCell(item) {
  const sym = String(item.ticker || "");
  const sectorLabel = tSector(item.sector);
  const sectorTag = sectorLabel ? `<span class="screener-sector-tag">${escapeHtml(sectorLabel)}</span>` : "";
  const staleTag = item.stale
    ? `<span class="stale-tag mono" title="${escapeHtml(t("common.stale_title"))}">${escapeHtml(t("common.stale"))}</span>`
    : "";
  const formattedName = item.company_name ? fmtCompanyName(item.company_name) : "";
  const subtitle = formattedName || item.industry || "";
  return `
    <td>
      <div class="screener-ticker-row">
        <img class="ticker-logo-sm" src="${escapeHtml(logoUrl(sym))}" alt="" width="22" height="22" loading="lazy" />
        <div class="screener-ticker-wrap">
          <span class="screener-ticker-cell">
            <span class="screener-ticker-sym mono">${escapeHtml(sym)}</span>
            ${sectorTag}
            ${staleTag}
          </span>
          ${
            subtitle
              ? `<span class="screener-ticker-name" title="${escapeHtml(
                  item.industry && formattedName ? `${formattedName} · ${item.industry}` : subtitle
                )}">${escapeHtml(subtitle)}</span>`
              : ""
          }
        </div>
      </div>
    </td>
  `;
}

function renderNextEarnCell(item) {
  if (!item.next_earnings_date) return '<td><span class="text-muted mono">—</span></td>';
  let ddayHtml = "";
  if (isFiniteNum(item.days_until_earnings)) {
    const d = Number(item.days_until_earnings);
    const dCls = d >= 0 && d <= 5 ? "dday-urgent" : d >= 0 && d <= 14 ? "dday-near" : "";
    ddayHtml = `<span class="screener-dday mono ${dCls}">${escapeHtml(fmtCountdown(d))}</span>`;
  }
  return `<td><span class="screener-earn-cell"><span class="mono text-secondary">${escapeHtml(
    fmtDateShort(item.next_earnings_date)
  )}</span>${ddayHtml}</span></td>`;
}

function renderImpliedCell(item) {
  if (!isFiniteNum(item.implied_move_pct)) return '<td class="num mono"><span class="text-muted">—</span></td>';
  return `<td class="num mono"><span class="screener-implied" title="${escapeHtml(
    item.is_pure_implied ? t("screener.implied_pure_title") : t("screener.implied_total_title")
  )}">${fmtAbsPm(item.implied_move_pct, 2)}</span></td>`;
}

function renderRealizedCell(item) {
  const title = isFiniteNum(item.median_realized_move_pct)
    ? t("screener.realized_title", { val: fmtAbsPm(item.median_realized_move_pct, 2) })
    : "";
  const val = isFiniteNum(item.avg_realized_move_pct)
    ? fmtAbsPm(item.avg_realized_move_pct, 2)
    : '<span class="text-muted">—</span>';
  return `<td class="num mono" title="${escapeHtml(title)}">${val}</td>`;
}

function renderPricingCell(item) {
  const valRaw = String(item.valuation_vs_history || "N/A");
  const lower = valRaw.toLowerCase();
  if (lower === "n/a") return '<td><span class="text-muted">—</span></td>';
  const cls = lower === "rich" ? "val-rich" : lower === "cheap" ? "val-cheap" : lower === "fair" ? "val-fair" : "val-na";
  return `<td><span class="val-tag mono ${cls}">${escapeHtml(tValuation(valRaw, true))}</span></td>`;
}

function renderTrendCell(item) {
  const raw = String(item.revenue_trend || "").trim();
  if (!raw) return '<td><span class="text-muted">—</span></td>';
  const lower = raw.toLowerCase();
  const cls = lower === "expanding" ? "val-cheap" : lower === "contracting" ? "val-rich" : lower === "stable" ? "val-fair" : "val-na";
  return `<td><span class="val-tag mono ${cls}">${escapeHtml(tTrend(raw))}</span></td>`;
}

function renderFollowThruCell(item) {
  const styleRaw = String(item.intraday_style || "N/A");
  const styleLower = styleRaw.toLowerCase();
  const styleCls = styleLower === "momentum" ? "val-cheap" : styleLower === "mean-rev" ? "val-fair" : "val-na";
  const ftVal = isFiniteNum(item.follow_through_pct)
    ? `<span>${Math.round(Number(item.follow_through_pct))}%</span>`
    : '<span class="text-muted">—</span>';
  const tag =
    styleLower !== "n/a" && styleRaw
      ? `<span class="val-tag screener-style-tag mono ${styleCls}">${escapeHtml(tStyle(styleRaw))}</span>`
      : "";
  return `<td class="num mono"><span class="screener-ft-wrap">${ftVal}${tag}</span></td>`;
}

const COLUMN_DEFS = {
  ticker: { sort: "ticker", key: "screener.col.ticker", num: false, render: renderTickerCell },
  mcap: { sort: "market_cap_musd", key: "screener.col.mcap", num: true, render: (it) => `<td class="num mono">${fmtMarketCap(it.market_cap_musd)}</td>` },
  spot: {
    sort: "spot_price",
    key: "screener.col.spot",
    num: true,
    render: (it) => `<td class="num mono">${isFiniteNum(it.spot_price) ? `$${Number(it.spot_price).toFixed(2)}` : "—"}</td>`,
  },
  chg: {
    sort: "change_pct",
    key: "screener.col.chg",
    num: true,
    render: (it) =>
      `<td class="num mono ${signClass(it.change_pct)}">${
        isFiniteNum(it.change_pct) ? fmtSigned(it.change_pct, 2) : '<span class="text-muted">—</span>'
      }</td>`,
  },
  vol: {
    sort: "volume",
    key: "screener.col.vol",
    num: true,
    render: (it) => `<td class="num mono text-secondary">${fmtVolume(it.volume)}</td>`,
  },
  pe: {
    sort: "pe_ratio",
    key: "screener.col.pe",
    num: true,
    render: (it) => `<td class="num mono">${fmtRatio(it.pe_ratio)}</td>`,
  },
  ps: {
    sort: "ps_ratio",
    key: "screener.col.ps",
    num: true,
    render: (it) => `<td class="num mono">${fmtRatio(it.ps_ratio, "x")}</td>`,
  },
  net_inc: {
    sort: "net_income_musd",
    key: "screener.col.net_inc",
    num: true,
    render: (it) =>
      `<td class="num mono ${signClass(it.net_income_musd)}">${
        isFiniteNum(it.net_income_musd) ? escapeHtml(fmtUsdMillions(it.net_income_musd, 2, 1)) : '<span class="text-muted">—</span>'
      }</td>`,
  },
  cash: {
    sort: "cash_musd",
    key: "screener.col.cash",
    num: true,
    render: (it) =>
      `<td class="num mono">${
        isFiniteNum(it.cash_musd) ? escapeHtml(fmtUsdMillions(it.cash_musd, 2, 1)) : '<span class="text-muted">—</span>'
      }</td>`,
  },
  country: {
    sort: "ticker",
    key: "screener.col.country",
    num: false,
    render: (it) => `<td class="text-secondary">${escapeHtml(tCountry(it.country) || "—")}</td>`,
  },
  next_earn: { sort: "days_until_earnings", key: "screener.col.next_earn", num: false, render: renderNextEarnCell },
  implied: { sort: "implied_move_pct", key: "screener.col.implied", num: true, render: renderImpliedCell },
  realized: { sort: "avg_realized_move_pct", key: "screener.col.realized", num: true, render: renderRealizedCell },
  pricing: { sort: "valuation_vs_history", key: "screener.col.pricing", num: false, render: renderPricingCell },
  rev_yoy: {
    sort: "revenue_yoy_pct",
    key: "screener.col.rev_yoy",
    num: true,
    render: (it) =>
      `<td class="num mono ${signClass(it.revenue_yoy_pct)}">${
        isFiniteNum(it.revenue_yoy_pct) ? fmtSigned(it.revenue_yoy_pct, 1) : '<span class="text-muted">—</span>'
      }</td>`,
  },
  q_rev: {
    sort: "latest_revenue_musd",
    key: "screener.col.q_rev",
    num: true,
    render: (it) =>
      `<td class="num mono">${
        isFiniteNum(it.latest_revenue_musd) ? escapeHtml(fmtUsdMillions(it.latest_revenue_musd, 2, 1)) : '<span class="text-muted">—</span>'
      }</td>`,
  },
  net_margin: {
    sort: "net_margin_pct",
    key: "screener.col.net_margin",
    num: true,
    render: (it) =>
      `<td class="num mono ${signClass(it.net_margin_pct)}">${
        isFiniteNum(it.net_margin_pct) ? fmtPctFixed(it.net_margin_pct, 1) : '<span class="text-muted">—</span>'
      }</td>`,
  },
  gross_margin: {
    sort: "gross_margin_pct",
    key: "screener.col.gross_margin",
    num: true,
    render: (it) =>
      `<td class="num mono">${
        isFiniteNum(it.gross_margin_pct) ? fmtPctFixed(it.gross_margin_pct, 1) : '<span class="text-muted">—</span>'
      }</td>`,
  },
  op_margin: {
    sort: "operating_margin_pct",
    key: "screener.col.op_margin",
    num: true,
    render: (it) =>
      `<td class="num mono ${signClass(it.operating_margin_pct)}">${
        isFiniteNum(it.operating_margin_pct) ? fmtPctFixed(it.operating_margin_pct, 1) : '<span class="text-muted">—</span>'
      }</td>`,
  },
  trend: { sort: "revenue_trend", key: "screener.col.rev_trend", num: false, render: renderTrendCell },
  exceed: {
    sort: "exceed_rate_pct",
    key: "screener.col.exceed",
    num: true,
    render: (it) =>
      `<td class="num mono">${
        isFiniteNum(it.exceed_rate_pct) ? `${Math.round(Number(it.exceed_rate_pct))}%` : '<span class="text-muted">—</span>'
      }</td>`,
  },
  atm_iv: {
    sort: "atm_iv_pct",
    key: "screener.col.atm_iv",
    num: true,
    render: (it) =>
      `<td class="num mono">${
        isFiniteNum(it.atm_iv_pct) ? `${Number(it.atm_iv_pct).toFixed(1)}%` : '<span class="text-muted">—</span>'
      }</td>`,
  },
  beat: {
    sort: "eps_beat_rate_pct",
    key: "screener.col.beat",
    num: true,
    render: (it) =>
      `<td class="num mono">${
        isFiniteNum(it.eps_beat_rate_pct) ? `${Math.round(Number(it.eps_beat_rate_pct))}%` : '<span class="text-muted">—</span>'
      }</td>`,
  },
  up: {
    sort: "up_rate_pct",
    key: "screener.col.up",
    num: true,
    render: (it) =>
      `<td class="num mono">${
        isFiniteNum(it.up_rate_pct) ? `${Math.round(Number(it.up_rate_pct))}%` : '<span class="text-muted">—</span>'
      }</td>`,
  },
  follow_thru: { sort: "follow_through_pct", key: "screener.col.follow_thru", num: true, render: renderFollowThruCell },
  gap_fade: {
    sort: "gap_up_fade_rate_pct",
    key: "screener.col.gap_fade",
    num: true,
    render: (it) =>
      `<td class="num mono">${
        isFiniteNum(it.gap_up_fade_rate_pct) ? `${Math.round(Number(it.gap_up_fade_rate_pct))}%` : '<span class="text-muted">—</span>'
      }</td>`,
  },
  drift5: {
    sort: "avg_drift_5d_pct",
    key: "screener.col.drift5",
    num: true,
    render: (it) =>
      `<td class="num mono ${signClass(it.avg_drift_5d_pct)}">${
        isFiniteNum(it.avg_drift_5d_pct) ? fmtArrowSigned(it.avg_drift_5d_pct, 2) : '<span class="text-muted">—</span>'
      }</td>`,
  },
  drift20: {
    sort: "avg_drift_20d_pct",
    key: "screener.col.drift20",
    num: true,
    render: (it) =>
      `<td class="num mono ${signClass(it.avg_drift_20d_pct)}">${
        isFiniteNum(it.avg_drift_20d_pct) ? fmtArrowSigned(it.avg_drift_20d_pct, 2) : '<span class="text-muted">—</span>'
      }</td>`,
  },
  theta: {
    sort: "straddle_theta_daily",
    key: "screener.col.theta",
    num: true,
    render: (it) =>
      `<td class="num mono ${signClass(it.straddle_theta_daily)}">${
        isFiniteNum(it.straddle_theta_daily)
          ? fmtDollarSigned(it.straddle_theta_daily, 2, t("greeks.per_d"))
          : '<span class="text-muted">—</span>'
      }</td>`,
  },
};

const VIEW_COLUMNS = {
  overview: ["ticker", "spot", "chg", "vol", "mcap", "pe", "rev_yoy", "net_margin", "implied", "pricing", "next_earn"],
  valuation: ["ticker", "mcap", "spot", "chg", "pe", "ps", "q_rev", "net_inc", "cash", "country"],
  fundamentals: ["ticker", "mcap", "spot", "q_rev", "rev_yoy", "net_margin", "gross_margin", "op_margin", "cash", "trend"],
  options: ["ticker", "mcap", "spot", "next_earn", "implied", "realized", "pricing", "exceed", "atm_iv", "theta"],
  behavior: ["ticker", "spot", "chg", "next_earn", "beat", "up", "follow_thru", "gap_fade", "drift5", "drift20"],
};

function bindScreenerHeaderSort(thead) {
  thead.querySelectorAll("th.sortable").forEach((th) => {
    const toggleSort = () => {
      const sortKey = th.dataset.sort;
      if (!sortKey || !VALID_SCREENER_SORT_KEYS.has(sortKey)) return;
      if (state.screenerSortKey === sortKey) {
        state.screenerSortDir = state.screenerSortDir === "asc" ? "desc" : "asc";
      } else {
        state.screenerSortKey = sortKey;
        state.screenerSortDir = SCREENER_DEFAULT_ASC_KEYS.has(sortKey) ? "asc" : "desc";
      }
      state.screenerPage = 1;
      loadScreener(state.quarters, false);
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
}

function renderPaginationFooter() {
  const pagEl = $("screener-pagination");
  if (!pagEl) return;
  const totalFiltered = state.screenerMeta.filtered_count || 0;
  const page = state.screenerMeta.page || 1;
  const pageSize = state.screenerMeta.page_size || 50;
  const totalPages = state.screenerMeta.total_pages || 1;

  if (totalFiltered <= 0) {
    pagEl.classList.add("hidden");
    return;
  }

  const startIdx = (page - 1) * pageSize + 1;
  const endIdx = Math.min(page * pageSize, totalFiltered);
  const rangeEl = $("screener-page-range");
  const indEl = $("screener-page-indicator");
  const prevBtn = $("screener-prev-btn");
  const nextBtn = $("screener-next-btn");

  if (rangeEl) {
    rangeEl.textContent = `${fmtInt(startIdx)}–${fmtInt(endIdx)} / ${fmtInt(totalFiltered)}`;
  }
  if (indEl) {
    indEl.textContent = `${fmtInt(page)} / ${fmtInt(totalPages)}`;
  }
  if (prevBtn) prevBtn.disabled = page <= 1;
  if (nextBtn) nextBtn.disabled = page >= totalPages;
  pagEl.classList.remove("hidden");
}

export function renderScreenerTable() {
  const thead = $("screener-thead");
  const tbody = $("screener-tbody");
  const view = VALID_SCREENER_VIEWS.has(state.screenerView) ? state.screenerView : "overview";
  const colIds = VIEW_COLUMNS[view] || VIEW_COLUMNS.overview;
  const cols = colIds.map((id) => COLUMN_DEFS[id]);

  if (thead) {
    thead.innerHTML = `<tr>${cols
      .map(
        (c) =>
          `<th class="sortable${c.num ? " num" : ""}" data-sort="${c.sort}" tabindex="0" aria-sort="none">${escapeHtml(
            t(c.key)
          )}<span class="sort-ind mono" aria-hidden="true"></span></th>`
      )
      .join("")}</tr>`;
    bindScreenerHeaderSort(thead);
  }

  const rows = getFilteredSortedScreenerItems();
  const wlCount = state.pinnedTickers.length > 0 ? state.pinnedTickers.length : DEFAULT_WATCH_TICKERS.length;
  const totalUniverse =
    state.screenerUniverse === "watchlist"
      ? wlCount
      : state.screenerMeta.total_universe || state.screenerMeta.cached_count || 0;
  const filteredCount = state.screenerMeta.filtered_count ?? rows.length;
  const asofStr = state.screenerMeta.as_of
    ? ` · ${t("common.as_of", { date: fmtDateShort(state.screenerMeta.as_of) })}`
    : "";

  $("screener-meta-badge").textContent = t("screener.meta_showing", {
    shown: fmtInt(filteredCount),
    total: fmtInt(totalUniverse),
    warming: "",
  });

  if (state.screenerUniverse === "catalyst") {
    $("screener-table-meta").textContent = t("screener.table_meta_catalyst", {
      filtered: fmtInt(filteredCount),
      total: fmtInt(totalUniverse),
      q: state.screenerMeta.quarters || state.quarters,
      asof: asofStr,
    });
  } else if (state.screenerUniverse === "watchlist") {
    $("screener-table-meta").textContent = t("screener.table_meta_watchlist", {
      filtered: fmtInt(filteredCount),
      total: fmtInt(totalUniverse),
      hint: hasActiveScreenerFilters() ? t("screener.watchlist_filtered_hint") : "",
      asof: asofStr,
    });
  } else {
    $("screener-table-meta").textContent = t("screener.table_meta_v2", {
      filtered: fmtInt(filteredCount),
      total: fmtInt(totalUniverse),
      asof: asofStr,
    });
  }

  updateScreenerSortHeaders();
  renderPaginationFooter();

  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="${cols.length}" class="table-empty-cell">${escapeHtml(
      t("screener.table_empty")
    )}</td></tr>`;
    return;
  }

  tbody.innerHTML = rows
    .map((item) => {
      const sym = String(item.ticker || "");
      return `<tr class="screener-row" data-ticker="${escapeHtml(sym)}" tabindex="0" title="${escapeHtml(
        t("screener.row_title", { sym })
      )}">${cols.map((c) => c.render(item)).join("")}</tr>`;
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
