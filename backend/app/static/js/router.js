/* Colure — Tab Switching & Deep-Link State Orchestration */

import { loadCalendar, renderCalendar } from "./calendar.js";
import { syncOpenCardModal, syncTopbarCardActions } from "./cards.js";
import { VALID_TABS } from "./constants.js";
import { loadEarningsReport, loadUpcomingEarnings, renderEarningsReport, renderUpcomingList, setProMetricsExpanded } from "./earnings.js";
import { renderFundamentals } from "./fundamentals.js";
import { renderMarketStatusClock } from "./health.js";
import { setLang, t } from "./i18n.js";
import { syncLegalModalContent } from "./legal.js";
import { loadMacroReport, loadMacroUpcoming, renderMacroReport, renderMacroUpcomingFromCache, syncMacroControls } from "./macro.js";
import { registerNavHandlers } from "./nav.js";
import { loadRadar, renderRadar, syncRadarControls } from "./radar.js";
import { hydrateLeaderQuotes } from "./ribbon.js";
import { applyScreenerPreset, loadScreener, renderScreenerTable, syncScreenerControls, updateScreenerUniverseCounts } from "./screener.js";
import { $, state } from "./state.js";
import { applyTheme, syncThemeToggleButton } from "./theme.js";
import { setQuartersControl, syncUrlState } from "./url.js";
import { renderQuickWatch, syncActiveWatch, syncWatchlistFromUrl } from "./watchlist.js";
import { loadWatchlistWorkspace, renderWatchlistWorkspace } from "./watchlist_workspace.js";

function ensureEarningsRailLoaded() {
  if (state.earningsRailLoaded) return;
  state.earningsRailLoaded = true;
  hydrateLeaderQuotes();
  loadUpcomingEarnings(state.upcomingWindowDays || 60);
}

export function syncDocumentTitle() {
  if (state.activeTab === "radar") {
    document.title = t("page.title_radar");
  } else if (state.activeTab === "macro") {
    document.title = t("page.title_macro", { event: state.macroEvent, asset: state.macroAsset });
  } else if (state.activeTab === "screener") {
    document.title = t("page.title_screener");
  } else if (state.activeTab === "calendar") {
    document.title = t("page.title_calendar");
  } else if (state.activeTab === "watchlist") {
    document.title = t("page.title_watchlist");
  } else if (state.ticker) {
    document.title = t("page.title_earnings", { ticker: state.ticker });
  } else {
    document.title = t("page.title");
  }
}

export function switchTheme(nextTheme, { persist = true } = {}) {
  applyTheme(nextTheme, { persist });
  syncTopbarCardActions();
  syncOpenCardModal();
  renderQuickWatch();
  if (state.currentReport) {
    renderEarningsReport(state.currentReport);
  }
  if (state.currentFundamentals) {
    renderFundamentals(state.currentFundamentals);
  }
  if (state.currentMacroReport) {
    renderMacroReport(state.currentMacroReport);
  }
}

export function switchLanguage(nextLang, { persist = true, syncUrl = true } = {}) {
  setLang(nextLang, { persist });
  syncThemeToggleButton();
  syncLegalModalContent();
  renderMarketStatusClock();
  syncTopbarCardActions();
  syncOpenCardModal(nextLang);
  renderQuickWatch();
  if (state.upcomingItems.length) {
    renderUpcomingList();
  }
  const proToggle = $("pro-metrics-toggle");
  if (proToggle) {
    setProMetricsExpanded(proToggle.getAttribute("aria-expanded") === "true", false);
  }
  if (state.currentReport) {
    renderEarningsReport(state.currentReport);
  }
  if (state.currentFundamentals) {
    renderFundamentals(state.currentFundamentals);
  }
  if (state.macroUpcomingCache) {
    renderMacroUpcomingFromCache();
  }
  if (state.currentMacroReport) {
    renderMacroReport(state.currentMacroReport);
  }
  if (state.screenerItems.length) {
    updateScreenerUniverseCounts();
    syncScreenerControls();
    renderScreenerTable();
  } else if (state.screenerLoading) {
    const badge = $("screener-meta-badge");
    if (badge) badge.textContent = t("screener.meta_loading");
  }
  if (state.calendarLoadedOnce) {
    renderCalendar();
  }
  if (state.watchlistLoadedOnce || state.watchlistSummary) {
    renderWatchlistWorkspace();
  }
  if (state.radarData) {
    renderRadar();
  }
  if (syncUrl) {
    syncUrlState("replace");
  }
  syncDocumentTitle();
}

export function applyUrlState(parsed, { historyMode = null } = {}) {
  if (parsed.lang && parsed.lang !== state.lang) {
    switchLanguage(parsed.lang, { persist: true, syncUrl: false });
  }
  if (Array.isArray(parsed.watch) && parsed.watch.length > 0) {
    syncWatchlistFromUrl(parsed.watch);
  }

  state.ticker = parsed.ticker;
  state.quarters = parsed.quarters;
  if (typeof parsed.radarWindow === "number") {
    state.radarWindowDays = parsed.radarWindow;
  }
  syncRadarControls();
  state.macroEvent = parsed.event;
  state.macroAsset = parsed.asset;
  state.macroVixMin = parsed.vixMin;
  state.macroVixMax = parsed.vixMax;
  state.screenerUniverse = parsed.universe || "all";
  state.screenerFilter = parsed.filter;
  state.screenerSector = parsed.sector || "";
  state.screenerCountry = parsed.country || "";
  state.screenerMcap = parsed.mcap || "";
  state.screenerPrice = parsed.price || "";
  state.screenerChg = parsed.chg || "";
  state.screenerVol = parsed.vol || "";
  state.screenerPe = parsed.pe || "";
  state.screenerPs = parsed.ps || "";
  state.screenerWindow = parsed.windowDays || "";
  state.screenerYoy = parsed.yoy || "";
  state.screenerNetMargin = parsed.netMargin || "";
  state.screenerGrossMargin = parsed.grossMargin || "";
  state.screenerOpMargin = parsed.opMargin || "";
  state.screenerTrend = parsed.trend || "";
  state.screenerMinImplied = parsed.minImplied || "";
  state.screenerIv = parsed.iv || "";
  state.screenerMinBeat = parsed.minBeat || "";
  state.screenerDrift = parsed.drift || "";
  state.screenerView = parsed.view || "overview";
  state.screenerPage = parsed.page || 1;
  state.screenerSortKey = parsed.sort;
  state.screenerSortDir = parsed.dir;
  state.screenerSearch = parsed.search;
  state.calendarMode = parsed.calMode || "week";
  state.calendarFilter = parsed.calFilter || "all";
  state.calendarMinCap = parsed.calCap ?? 2000;
  if (parsed.calDate) {
    state.calendarAnchorDate = parsed.calDate;
    state.calendarSelectedDate = parsed.calDate;
  }

  if ($("ticker-input")) $("ticker-input").value = parsed.ticker;
  setQuartersControl(parsed.quarters);
  if ($("macro-vix-min")) $("macro-vix-min").value = parsed.vixMin;
  if ($("macro-vix-max")) $("macro-vix-max").value = parsed.vixMax;
  if ($("screener-search-input")) $("screener-search-input").value = parsed.search;

  syncActiveWatch();
  syncMacroControls();
  if (parsed.filter && parsed.filter !== "all") {
    applyScreenerPreset(parsed.filter, { reload: false });
  } else {
    syncScreenerControls();
  }
  setTab(parsed.tab, { historyMode: null, autoLoad: false });

  if (parsed.tab === "radar") {
    loadRadar(false);
  } else if (parsed.tab === "earnings") {
    ensureEarningsRailLoaded();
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
  } else if (parsed.tab === "calendar") {
    loadCalendar(false);
  } else if (parsed.tab === "watchlist") {
    loadWatchlistWorkspace(false, { silent: true });
  }

  syncDocumentTitle();
  if (historyMode) {
    syncUrlState(historyMode);
  }
}

// --- Tab Switching ---
export function setTab(tab, options = {}) {
  const { historyMode = "push", autoLoad = true } = options;
  const nextTab = VALID_TABS.has(tab) ? tab : "radar";
  state.activeTab = nextTab;

  document.querySelectorAll(".mode-tab").forEach((btn) => {
    const active = btn.dataset.tab === nextTab;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", active ? "true" : "false");
  });
  const radarWs = $("workspace-radar");
  const earningsWs = $("workspace-earnings");
  const macroWs = $("workspace-macro");
  const screenerWs = $("workspace-screener");
  const calendarWs = $("workspace-calendar");
  const watchlistWs = $("workspace-watchlist");
  if (radarWs) {
    const active = nextTab === "radar";
    radarWs.classList.toggle("active", active);
    radarWs.hidden = !active;
  }
  if (earningsWs) {
    const active = nextTab === "earnings";
    earningsWs.classList.toggle("active", active);
    earningsWs.hidden = !active;
  }
  if (macroWs) {
    const active = nextTab === "macro";
    macroWs.classList.toggle("active", active);
    macroWs.hidden = !active;
  }
  if (screenerWs) {
    const active = nextTab === "screener";
    screenerWs.classList.toggle("active", active);
    screenerWs.hidden = !active;
  }
  if (calendarWs) {
    const active = nextTab === "calendar";
    calendarWs.classList.toggle("active", active);
    calendarWs.hidden = !active;
  }
  if (watchlistWs) {
    const active = nextTab === "watchlist";
    watchlistWs.classList.toggle("active", active);
    watchlistWs.hidden = !active;
  }

  if (nextTab === "earnings") {
    ensureEarningsRailLoaded();
  }

  if (autoLoad) {
    if (nextTab === "radar") {
      if (!state.radarLoadedOnce) {
        loadRadar(false);
      } else {
        renderRadar();
      }
    } else if (nextTab === "earnings" && !state.earningsLoadedOnce) {
      loadEarningsReport(state.ticker, state.quarters, false);
    } else if (nextTab === "macro" && !state.macroLoadedOnce) {
      state.macroLoadedOnce = true;
      loadMacroUpcoming();
      loadMacroReport();
    } else if (nextTab === "screener") {
      loadScreener(state.quarters);
    } else if (nextTab === "calendar") {
      if (!state.calendarLoadedOnce) {
        loadCalendar(false);
      } else {
        renderCalendar();
      }
    } else if (nextTab === "watchlist") {
      if (!state.watchlistLoadedOnce) {
        loadWatchlistWorkspace(false, { silent: true });
      } else {
        renderWatchlistWorkspace();
      }
    }
  }

  syncTopbarCardActions();
  syncDocumentTitle();
  if (historyMode) {
    syncUrlState(historyMode);
  }
}

registerNavHandlers({ setTab, openTicker: loadEarningsReport });
