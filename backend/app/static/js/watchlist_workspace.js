/* Colure — Earnings-Focused Local Quick Watch Workspace */

import { DEFAULT_WATCH_TICKERS, isValidStrictTicker } from "./constants.js";
import { exportWatchlistCsv } from "./csv.js";
import { markApiOnline } from "./health.js";
import { t, tApiError, tSector, tValuation } from "./i18n.js";
import { exportWatchlistIcs } from "./ics.js";
import { navigateToTab, openEarningsTicker } from "./nav.js";
import { $, state } from "./state.js";
import { syncUrlState } from "./url.js";
import {
  escapeHtml,
  fmtAbsPm,
  fmtCompanyName,
  fmtCountdown,
  fmtDateShort,
  fmtPctInt,
  fmtSigned,
  fmtUsdMillionsCompact,
  isFiniteNum,
  logoUrl,
  showToast,
  signClass,
} from "./utils.js";
import { renderQuickWatch, savePinnedTickers } from "./watchlist.js";

const WL_DEFAULT_ASC_KEYS = new Set(["position", "ticker", "days_until_earnings"]);

let wlAbortController = null;
let wlRequestSeq = 0;
let wlSuggestAbort = null;
let wlSuggestDebounce = null;
let wlSuggestItems = [];
let wlSuggestActiveIdx = -1;
let wlSuggestLastQuery = "";
let guestExplicitEmpty = false;

function getGuestTickers() {
  if (state.pinnedTickers.length > 0) {
    return state.pinnedTickers.slice(0, 50);
  }
  if (guestExplicitEmpty) {
    return [];
  }
  return DEFAULT_WATCH_TICKERS.slice();
}

function derivePricingLabel(impliedMove, avgRealized, ratioVal) {
  let ratio = isFiniteNum(ratioVal) ? Number(ratioVal) : null;
  if (ratio === null && isFiniteNum(impliedMove) && isFiniteNum(avgRealized) && Number(avgRealized) > 0) {
    ratio = Number(impliedMove) / Number(avgRealized);
  }
  if (ratio === null || !Number.isFinite(ratio)) {
    return { label: "N/A", cls: "val-na", ratio: null };
  }
  if (ratio >= 1.15) return { label: "Rich", cls: "val-rich", ratio };
  if (ratio <= 0.85) return { label: "Cheap", cls: "val-cheap", ratio };
  return { label: "Fair", cls: "val-fair", ratio };
}

function closeWlSuggestMenu() {
  wlSuggestItems = [];
  wlSuggestActiveIdx = -1;
  wlSuggestLastQuery = "";
  const menu = $("wl-suggest-menu");
  const input = $("wl-add-ticker-input");
  if (menu) {
    menu.classList.add("hidden");
    menu.innerHTML = "";
  }
  if (input) input.setAttribute("aria-expanded", "false");
}

async function apiJson(url, options = {}) {
  const resp = await fetch(url, {
    credentials: "same-origin",
    cache: "no-store",
    ...options,
    headers: {
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...(options.headers || {}),
    },
  });
  let data = null;
  try {
    data = await resp.json();
  } catch {
    data = null;
  }
  if (!resp.ok) {
    const rawDetail = data && typeof data.detail === "string" ? data.detail : `HTTP ${resp.status}`;
    const err = new Error(tApiError(rawDetail) || rawDetail);
    err.status = resp.status;
    throw err;
  }
  markApiOnline();
  return data;
}

function setLoadingState(loading) {
  state.watchlistLoading = Boolean(loading);
  const loadingEl = $("wl-loading");
  const errorEl = $("wl-error");
  const emptyEl = $("wl-empty");
  const panelEl = $("wl-table-panel");
  const metaBadge = $("wl-meta-badge");

  if (loading) {
    if (errorEl) errorEl.classList.add("hidden");
    if (!state.watchlistSummary) {
      if (loadingEl) loadingEl.classList.remove("hidden");
      if (emptyEl) emptyEl.classList.add("hidden");
      if (panelEl) panelEl.classList.add("hidden");
    }
    if (metaBadge) metaBadge.textContent = t("wl.meta_loading");
  } else {
    if (loadingEl) loadingEl.classList.add("hidden");
  }
}

function showErrorState(message) {
  const loadingEl = $("wl-loading");
  const errorEl = $("wl-error");
  const errorTextEl = $("wl-error-text");
  const emptyEl = $("wl-empty");
  const panelEl = $("wl-table-panel");
  if (loadingEl) loadingEl.classList.add("hidden");
  if (emptyEl) emptyEl.classList.add("hidden");
  if (panelEl) panelEl.classList.add("hidden");
  if (errorTextEl) errorTextEl.textContent = message || t("wl.err_desc");
  if (errorEl) errorEl.classList.remove("hidden");
}

function hydrateQuotesFromSummary(summary) {
  const items = summary && Array.isArray(summary.items) ? summary.items : [];
  let updated = false;
  for (const item of items) {
    const sym = String(item.ticker || "").toUpperCase();
    if (!sym) continue;
    if (isFiniteNum(item.spot_price) || isFiniteNum(item.change_pct)) {
      state.tickerQuotes[sym] = {
        ...(state.tickerQuotes[sym] || {}),
        spot_price: isFiniteNum(item.spot_price) ? Number(item.spot_price) : state.tickerQuotes[sym]?.spot_price,
        change_pct: isFiniteNum(item.change_pct) ? Number(item.change_pct) : state.tickerQuotes[sym]?.change_pct,
        company_name: item.company_name || state.tickerQuotes[sym]?.company_name || "",
      };
      updated = true;
    }
  }
  if (updated) {
    renderQuickWatch();
  }
}

export async function loadWatchlistWorkspace(forceRefresh = false, { silent = false } = {}) {
  if (wlAbortController) {
    wlAbortController.abort();
  }
  wlAbortController = new AbortController();
  const signal = wlAbortController.signal;
  const reqSeq = ++wlRequestSeq;

  setLoadingState(true);
  renderHeaderBar();
  renderUpcomingBadge();

  const quarters = Number(state.quarters) || 12;

  try {
    let summaryData = null;
    const guestTickers = getGuestTickers();
    if (!guestTickers.length) {
      summaryData = {
        as_of: null,
        quarters,
        watchlist: null,
        stats: {
          total_tickers: 0,
          upcoming_7d: 0,
          upcoming_30d: 0,
          avg_implied_move_pct: null,
          avg_realized_move_pct: null,
          avg_beat_rate_pct: null,
        },
        items: [],
      };
    } else {
      summaryData = await apiJson(
        `/api/v1/watchlists/guest/summary?tickers=${encodeURIComponent(guestTickers.join(","))}&quarters=${encodeURIComponent(quarters)}`,
        { signal }
      );
      if (reqSeq !== wlRequestSeq) return;
    }

    state.watchlistSummary = summaryData;
    state.watchlistLoadedOnce = true;
    setLoadingState(false);
    hydrateQuotesFromSummary(summaryData);
    renderWatchlistWorkspace();

    if (state.activeTab === "watchlist") {
      syncUrlState("replace");
    }
    if (forceRefresh && !silent) {
      showToast(t("wl.toast_refreshed"), "success");
    }
  } catch (err) {
    if (err && err.name === "AbortError") return;
    if (reqSeq !== wlRequestSeq) return;
    setLoadingState(false);
    showErrorState(err && err.message ? err.message : t("wl.err_desc"));
  }
}

function renderHeaderBar() {
  const tabsEl = $("wl-list-tabs");
  const metaBadge = $("wl-meta-badge");

  if (metaBadge && !state.watchlistLoading) {
    const q = (state.watchlistSummary && state.watchlistSummary.quarters) || state.quarters || 12;
    metaBadge.textContent = t("wl.meta_guest", { q });
  }

  if (!tabsEl) return;

  const count = getGuestTickers().length;
  tabsEl.innerHTML = `
    <button type="button" class="wl-list-pill active" role="tab" aria-selected="true" data-wl-id="guest">
      <span class="wl-list-star" aria-hidden="true">&#x2605;</span>
      <span>${escapeHtml(t("wl.guest_list_name"))}</span>
      <span class="wl-list-count mono">${count}</span>
    </button>
  `;
}

function renderUpcomingBadge() {
  const pillEl = $("wl-upcoming-30d-pill");
  const nextBtn = $("wl-next-catalyst-btn");
  const summary = state.watchlistSummary;
  const stats = (summary && summary.stats) || {};
  const items = summary && Array.isArray(summary.items) ? summary.items : [];

  const up7 = isFiniteNum(stats.upcoming_7d) ? Number(stats.upcoming_7d) : 0;
  const up30 = isFiniteNum(stats.upcoming_30d) ? Number(stats.upcoming_30d) : 0;

  if (pillEl) {
    pillEl.textContent =
      up7 > 0
        ? t("wl.upcoming_30d_pill_7d", { count: up30, soon: up7 })
        : t("wl.upcoming_30d_pill", { count: up30 });
    pillEl.classList.toggle("is-urgent", up7 > 0);
    pillEl.classList.toggle("is-near", up7 === 0 && up30 > 0);
  }

  if (nextBtn) {
    const nextItem = items
      .filter((it) => isFiniteNum(it.days_until_earnings) && Number(it.days_until_earnings) >= 0)
      .sort((a, b) => Number(a.days_until_earnings) - Number(b.days_until_earnings))[0];
    if (nextItem && nextItem.ticker) {
      const sym = String(nextItem.ticker).toUpperCase();
      const days = Math.trunc(Number(nextItem.days_until_earnings));
      const label = t("wl.upcoming_next_chip", {
        ticker: sym,
        when: fmtCountdown(days),
      });
      nextBtn.dataset.ticker = sym;
      nextBtn.title = t("wl.open_earnings_title", { sym });
      nextBtn.setAttribute("aria-label", t("wl.open_earnings_title", { sym }));
      nextBtn.classList.toggle("is-urgent", days <= 7);
      nextBtn.innerHTML = `<span>${escapeHtml(label)}</span><span class="wl-next-chip-arrow" aria-hidden="true">&#x2197;</span>`;
      nextBtn.classList.remove("hidden");
    } else {
      delete nextBtn.dataset.ticker;
      nextBtn.textContent = "";
      nextBtn.classList.remove("is-urgent");
      nextBtn.classList.add("hidden");
    }
  }
}

function getFilteredSortedItems() {
  const items =
    state.watchlistSummary && Array.isArray(state.watchlistSummary.items)
      ? state.watchlistSummary.items.slice()
      : [];

  const q = String(state.watchlistFilterQuery || "").trim().toLowerCase();
  const filtered = q
    ? items.filter((it) => {
        const hay = `${it.ticker || ""} ${it.company_name || ""} ${it.sector || ""}`.toLowerCase();
        return hay.includes(q);
      })
    : items;

  const key = state.watchlistSortKey || "position";
  const dir = state.watchlistSortDir === "desc" ? -1 : 1;

  filtered.sort((a, b) => {
    if (key === "ticker") {
      const av = String(a[key] || "").toLowerCase();
      const bv = String(b[key] || "").toLowerCase();
      if (!av && !bv) return (Number(a.position) || 0) - (Number(b.position) || 0);
      if (!av) return 1;
      if (!bv) return -1;
      const cmp = av.localeCompare(bv);
      return cmp !== 0 ? cmp * dir : String(a.ticker || "").localeCompare(String(b.ticker || ""));
    }
    const aOk = isFiniteNum(a[key]);
    const bOk = isFiniteNum(b[key]);
    if (!aOk && !bOk) return (Number(a.position) || 0) - (Number(b.position) || 0);
    if (!aOk) return 1;
    if (!bOk) return -1;
    const diff = Number(a[key]) - Number(b[key]);
    if (diff !== 0) return diff * dir;
    return String(a.ticker || "").localeCompare(String(b.ticker || ""));
  });

  return { total: items.length, rows: filtered };
}

function syncTableSortHeaders() {
  const table = $("wl-table");
  if (!table) return;
  const key = state.watchlistSortKey || "position";
  const dir = state.watchlistSortDir || "asc";
  table.querySelectorAll("thead th.sortable").forEach((th) => {
    const active = th.dataset.sort === key;
    th.classList.toggle("sort-active", active);
    th.setAttribute("aria-sort", active ? (dir === "asc" ? "ascending" : "descending") : "none");
    const ind = th.querySelector(".sort-ind");
    if (ind) {
      ind.textContent = active ? (dir === "asc" ? "▲" : "▼") : "";
    }
  });
  const customBtn = $("wl-sort-custom-btn");
  if (customBtn) {
    customBtn.classList.toggle("hidden", key === "position" && dir === "asc");
  }
}

function renderWatchlistTable() {
  const errorEl = $("wl-error");
  const emptyEl = $("wl-empty");
  const panelEl = $("wl-table-panel");
  const titleEl = $("wl-table-title");
  const metaEl = $("wl-table-meta");
  const tbody = $("wl-tbody");
  if (!tbody) return;

  if (errorEl) errorEl.classList.add("hidden");
  if (titleEl) titleEl.textContent = t("wl.guest_list_name");

  const { total, rows } = getFilteredSortedItems();
  syncTableSortHeaders();

  if (total === 0) {
    if (panelEl) panelEl.classList.add("hidden");
    if (emptyEl) emptyEl.classList.remove("hidden");
    return;
  }

  if (emptyEl) emptyEl.classList.add("hidden");
  if (panelEl) panelEl.classList.remove("hidden");

  if (metaEl) {
    metaEl.textContent =
      rows.length === total
        ? t("wl.table_meta", { count: total })
        : t("wl.table_meta_filtered", { shown: rows.length, total });
  }

  if (rows.length === 0) {
    tbody.innerHTML = `<tr><td colspan="8" class="table-empty-cell">${escapeHtml(t("wl.table_empty_filter"))}</td></tr>`;
    return;
  }

  tbody.innerHTML = rows
    .map((item) => {
      const sym = String(item.ticker || "").toUpperCase();
      const company = item.company_name ? fmtCompanyName(item.company_name) : "";
      const sector = item.sector ? tSector(item.sector) : "";
      const spotStr = isFiniteNum(item.spot_price) ? `$${Number(item.spot_price).toFixed(2)}` : "—";
      const hasChg = isFiniteNum(item.change_pct);
      const chgCls = hasChg ? signClass(item.change_pct) : "";
      const chgStr = hasChg ? fmtSigned(item.change_pct, 2) : "—";
      const mcapStr = isFiniteNum(item.market_cap_musd) ? fmtUsdMillionsCompact(item.market_cap_musd) : "—";

      const earnDateStr = item.next_earnings_date ? fmtDateShort(item.next_earnings_date, "—") : t("common.tbd");
      const sessStr = item.next_earnings_session || "";
      const days = isFiniteNum(item.days_until_earnings) ? Math.trunc(Number(item.days_until_earnings)) : null;
      const dCls =
        days !== null && days >= 0
          ? days <= 7
            ? "dday-urgent"
            : days <= 21
            ? "dday-near"
            : ""
          : "";
      const countdownHtml =
        days !== null
          ? `<span class="wl-dday-pill mono ${dCls}">${escapeHtml(fmtCountdown(days))}</span>`
          : "";

      const impStr = isFiniteNum(item.implied_move_pct) ? fmtAbsPm(item.implied_move_pct, 1) : "—";
      const realStr = isFiniteNum(item.avg_realized_move_pct) ? fmtAbsPm(item.avg_realized_move_pct, 1) : "—";
      const pricing = derivePricingLabel(
        item.implied_move_pct,
        item.avg_realized_move_pct,
        item.implied_vs_realized_ratio
      );
      const pricingHtml =
        pricing.label !== "N/A"
          ? `<span class="val-tag wl-val-tag ${pricing.cls} mono" title="${escapeHtml(
              t("wl.ratio_title", { ratio: pricing.ratio.toFixed(2) })
            )}">${escapeHtml(tValuation(pricing.label, true))}</span>`
          : "";

      const hasBeat = isFiniteNum(item.beat_rate_pct);
      const beatCls = hasBeat ? (Number(item.beat_rate_pct) >= 75 ? "pos" : Number(item.beat_rate_pct) < 50 ? "neg" : "") : "text-muted";
      const beatStr = hasBeat ? fmtPctInt(item.beat_rate_pct) : "—";

      const hasDrift = isFiniteNum(item.avg_drift_5d_pct);
      const driftCls = hasDrift ? signClass(item.avg_drift_5d_pct) : "text-muted";
      const driftStr = hasDrift ? fmtSigned(item.avg_drift_5d_pct, 1) : "—";

      return `
        <tr class="wl-row" data-ticker="${escapeHtml(sym)}" title="${escapeHtml(t("wl.open_earnings_title", { sym }))}">
          <td>
            <div class="wl-ticker-cell">
              <img class="ticker-logo-sm" src="${escapeHtml(logoUrl(sym))}" alt="" width="22" height="22" loading="lazy" />
              <div class="wl-ticker-copy">
                <div class="wl-ticker-top">
                  <span class="wl-ticker-sym mono">${escapeHtml(sym)}</span>
                  ${sector ? `<span class="screener-sector-tag">${escapeHtml(sector)}</span>` : ""}
                </div>
                ${company ? `<span class="wl-ticker-name">${escapeHtml(company)}</span>` : ""}
              </div>
            </div>
          </td>
          <td class="num">
            <div class="wl-spot-cell">
              <span class="wl-spot-px mono">${escapeHtml(spotStr)}</span>
              <span class="wl-chg-pill mono ${chgCls}">${escapeHtml(chgStr)}</span>
            </div>
          </td>
          <td class="num mono">${escapeHtml(mcapStr)}</td>
          <td>
            <div class="wl-earn-cell">
              <span class="wl-earn-date mono">${escapeHtml(earnDateStr)}</span>
              ${sessStr ? `<span class="sess-code mono">${escapeHtml(sessStr)}</span>` : ""}
              ${countdownHtml}
            </div>
          </td>
          <td class="num">
            <div class="wl-vol-cell">
              <div class="wl-vol-top">
                <span class="wl-imp-val mono">${escapeHtml(impStr)}</span>
                ${pricingHtml}
              </div>
              <span class="wl-real-sub mono">${escapeHtml(t("wl.realized_label"))} ${escapeHtml(realStr)}</span>
            </div>
          </td>
          <td class="num mono cell-strong ${beatCls}">${escapeHtml(beatStr)}</td>
          <td class="num mono cell-strong ${driftCls}">${escapeHtml(driftStr)}</td>
          <td class="num wl-actions-td">
            <div class="wl-row-actions">
              <button
                type="button"
                class="wl-icon-btn wl-open-btn"
                data-open-ticker="${escapeHtml(sym)}"
                title="${escapeHtml(t("wl.open_earnings_title", { sym }))}"
                aria-label="${escapeHtml(t("wl.open_earnings_title", { sym }))}"
              >&#x2197;</button>
              <button
                type="button"
                class="wl-icon-btn wl-remove-btn"
                data-remove-ticker="${escapeHtml(sym)}"
                title="${escapeHtml(t("wl.remove_title", { sym }))}"
                aria-label="${escapeHtml(t("wl.remove_title", { sym }))}"
              >&times;</button>
            </div>
          </td>
        </tr>
      `;
    })
    .join("");

  bindTableRowEvents(tbody);
}

function openTickerInEarnings(sym) {
  const clean = String(sym || "").trim().toUpperCase();
  if (!clean) return;
  const q = ($("quarters-select") && Number($("quarters-select").value)) || state.quarters || 12;
  if ($("ticker-input")) $("ticker-input").value = clean;
  navigateToTab("earnings", { historyMode: null, autoLoad: false });
  openEarningsTicker(clean, q, false);
  syncUrlState("push");
}

function bindTableRowEvents(tbody) {
  tbody.querySelectorAll("tr.wl-row").forEach((tr) => {
    tr.addEventListener("click", (e) => {
      if (e.target.closest("button, input, textarea, a")) return;
      const sym = tr.dataset.ticker;
      if (sym) openTickerInEarnings(sym);
    });
  });

  tbody.querySelectorAll(".wl-open-btn").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const sym = btn.dataset.openTicker;
      if (sym) openTickerInEarnings(sym);
    });
  });

  tbody.querySelectorAll(".wl-remove-btn").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const sym = btn.dataset.removeTicker;
      if (sym) handleRemoveTicker(sym);
    });
  });
}

export function renderWatchlistWorkspace() {
  renderHeaderBar();
  renderUpcomingBadge();
  renderWatchlistTable();
}

async function handleAddTicker(rawSym) {
  const sym = String(rawSym || "").trim().toUpperCase();
  if (!sym || !isValidStrictTicker(sym)) {
    showToast(t("toast.invalid_ticker"), "error");
    return;
  }

  const input = $("wl-add-ticker-input");
  closeWlSuggestMenu();

  const current = getGuestTickers();
  const listName = t("wl.guest_list_name");
  if (current.includes(sym)) {
    showToast(t("wl.toast_ticker_exists", { sym, list: listName }), "info");
    if (input) input.value = "";
    return;
  }
  guestExplicitEmpty = false;
  state.pinnedTickers = [...current, sym].slice(0, 50);
  savePinnedTickers();
  renderQuickWatch();
  if (input) input.value = "";
  showToast(t("wl.toast_ticker_added", { sym, list: listName }), "success");
  await loadWatchlistWorkspace(false, { silent: true });
}

async function handleRemoveTicker(rawSym) {
  const sym = String(rawSym || "").trim().toUpperCase();
  if (!sym) return;

  const current = getGuestTickers();
  const next = current.filter((tkr) => tkr !== sym);
  guestExplicitEmpty = next.length === 0;
  state.pinnedTickers = next;
  savePinnedTickers();
  renderQuickWatch();
  showToast(t("wl.toast_ticker_removed", { sym, list: t("wl.guest_list_name") }), "info");
  await loadWatchlistWorkspace(false, { silent: true });
}

function renderWlSuggestMenu() {
  const menu = $("wl-suggest-menu");
  const input = $("wl-add-ticker-input");
  if (!menu) return;
  if (!wlSuggestItems.length) {
    closeWlSuggestMenu();
    return;
  }
  menu.innerHTML = wlSuggestItems
    .map(
      (item, i) => `
      <button
        type="button"
        class="suggest-item${i === wlSuggestActiveIdx ? " active" : ""}"
        role="option"
        aria-selected="${i === wlSuggestActiveIdx ? "true" : "false"}"
        data-ticker="${escapeHtml(item.ticker)}"
      >
        <span class="suggest-sym mono">${escapeHtml(item.ticker)}</span>
        <span class="suggest-name">${escapeHtml(fmtCompanyName(item.company_name || ""))}</span>
      </button>
    `
    )
    .join("");
  menu.classList.remove("hidden");
  if (input) input.setAttribute("aria-expanded", "true");

  menu.querySelectorAll(".suggest-item").forEach((btn) => {
    btn.addEventListener("mousedown", (evt) => {
      evt.preventDefault();
      handleAddTicker(btn.dataset.ticker);
    });
  });
}

async function fetchWlSuggestions(rawQuery) {
  const q = String(rawQuery || "").trim();
  const input = $("wl-add-ticker-input");
  if (!q) {
    closeWlSuggestMenu();
    return;
  }
  if (wlSuggestAbort) wlSuggestAbort.abort();
  wlSuggestAbort = new AbortController();
  try {
    const resp = await fetch(`/api/v1/earnings/search?q=${encodeURIComponent(q)}&limit=6`, {
      signal: wlSuggestAbort.signal,
    });
    if (!resp.ok) return;
    const data = await resp.json();
    if (!input || input.value.trim().toUpperCase() !== q.toUpperCase()) return;
    wlSuggestItems = Array.isArray(data.items) ? data.items : [];
    wlSuggestLastQuery = q.toUpperCase();
    wlSuggestActiveIdx = wlSuggestItems.length ? 0 : -1;
    renderWlSuggestMenu();
  } catch (err) {
    if (err && err.name !== "AbortError") closeWlSuggestMenu();
  }
}

export function initWatchlistWorkspace() {
  // Next upcoming catalyst quick-jump chip
  $("wl-next-catalyst-btn")?.addEventListener("click", () => {
    const sym = $("wl-next-catalyst-btn")?.dataset.ticker;
    if (sym) openTickerInEarnings(sym);
  });

  // Refresh, Retry, Export CSV & Calendar (.ics)
  $("wl-refresh-btn")?.addEventListener("click", () => loadWatchlistWorkspace(true));
  $("wl-retry-btn")?.addEventListener("click", () => loadWatchlistWorkspace(true));
  $("export-watchlist-csv-btn")?.addEventListener("click", exportWatchlistCsv);
  $("export-watchlist-ics-btn")?.addEventListener("click", () => exportWatchlistIcs(state.watchlistSummary, 90));

  // Quick-add chips in empty state
  document.querySelectorAll("[data-wl-quick-add]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const sym = btn.dataset.wlQuickAdd;
      if (sym) handleAddTicker(sym);
    });
  });

  // Add ticker input + live autocomplete
  const addInput = $("wl-add-ticker-input");
  if (addInput) {
    addInput.addEventListener("input", () => {
      clearTimeout(wlSuggestDebounce);
      const val = addInput.value.trim();
      if (!val) {
        closeWlSuggestMenu();
        return;
      }
      wlSuggestDebounce = setTimeout(() => fetchWlSuggestions(val), 70);
    });

    addInput.addEventListener("keydown", (e) => {
      if (!wlSuggestItems.length) return;
      if (e.key === "ArrowDown") {
        e.preventDefault();
        wlSuggestActiveIdx = (wlSuggestActiveIdx + 1) % wlSuggestItems.length;
        renderWlSuggestMenu();
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        wlSuggestActiveIdx = (wlSuggestActiveIdx - 1 + wlSuggestItems.length) % wlSuggestItems.length;
        renderWlSuggestMenu();
      } else if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        closeWlSuggestMenu();
      }
    });

    addInput.addEventListener("blur", () => {
      setTimeout(closeWlSuggestMenu, 130);
    });
  }

  $("wl-add-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    clearTimeout(wlSuggestDebounce);
    const raw = String(addInput?.value || "").trim();
    const rawUp = raw.toUpperCase();
    if (!rawUp) return;

    let items = wlSuggestLastQuery === rawUp ? wlSuggestItems : [];
    if (!items.length && !isValidStrictTicker(rawUp)) {
      try {
        const resp = await fetch(`/api/v1/earnings/search?q=${encodeURIComponent(raw)}&limit=6`);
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
        await handleAddTicker(exact.ticker);
        return;
      }
      const chosen =
        wlSuggestLastQuery === rawUp && wlSuggestActiveIdx >= 0 && items[wlSuggestActiveIdx]
          ? items[wlSuggestActiveIdx]
          : items[0];
      if (chosen && chosen.ticker) {
        await handleAddTicker(chosen.ticker);
        return;
      }
    }

    await handleAddTicker(rawUp);
  });

  // In-watchlist filter input
  const filterInput = $("wl-filter-input");
  const filterClearBtn = $("wl-filter-clear-btn");
  if (filterInput) {
    filterInput.addEventListener("input", () => {
      state.watchlistFilterQuery = filterInput.value;
      if (filterClearBtn) {
        filterClearBtn.classList.toggle("hidden", !filterInput.value.trim());
      }
      renderWatchlistTable();
    });
  }
  if (filterClearBtn) {
    filterClearBtn.addEventListener("click", () => {
      state.watchlistFilterQuery = "";
      if (filterInput) {
        filterInput.value = "";
        filterInput.focus();
      }
      filterClearBtn.classList.add("hidden");
      renderWatchlistTable();
    });
  }

  // Return to custom order button
  $("wl-sort-custom-btn")?.addEventListener("click", () => {
    state.watchlistSortKey = "position";
    state.watchlistSortDir = "asc";
    renderWatchlistTable();
  });

  // Sortable table headers (click + keyboard Enter/Space)
  const table = $("wl-table");
  if (table) {
    table.querySelectorAll("thead th.sortable").forEach((th) => {
      const toggleSort = () => {
        const nextKey = th.dataset.sort;
        if (!nextKey) return;
        if (state.watchlistSortKey === nextKey) {
          state.watchlistSortDir = state.watchlistSortDir === "asc" ? "desc" : "asc";
        } else {
          state.watchlistSortKey = nextKey;
          state.watchlistSortDir = WL_DEFAULT_ASC_KEYS.has(nextKey) ? "asc" : "desc";
        }
        renderWatchlistTable();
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

  // Close suggest menu on outside click
  document.addEventListener("click", (e) => {
    const menu = $("wl-suggest-menu");
    if (menu && !menu.classList.contains("hidden")) {
      const wrap = addInput && addInput.closest(".wl-add-wrap");
      if (wrap && !wrap.contains(e.target)) closeWlSuggestMenu();
    }
  });
}
