/* Catalyst Terminal v2 — Modular Vanilla ES Entry Point (Zero Build) */

import { closeAuthModal, closeDeleteAccountModal, closeUserMenu, initAuth, isAuthModalOpen, isDeleteAccountModalOpen } from "./js/auth.js";
import { closeCalendarDrawer, jumpCalendarToday, loadCalendar, setCalendarFilter, setCalendarMinCap, setCalendarMode, stepCalendarRange } from "./js/calendar.js";
import { closeCardModal, copyCardPngToClipboard, copyShareUrl, handleCardPngDownload, openCardModal, openShareOnX, syncTopbarCardActions } from "./js/cards.js";
import { VALID_SCREENER_CATS, VALID_SCREENER_UNIVERSES, VALID_SCREENER_VIEWS, isValidCustomMacroAsset, isValidTickerSymbol } from "./js/constants.js";
import { exportEarningsCsv, exportMacroCsv, exportScreenerCsv } from "./js/csv.js";
import { bindEarningsTableSort, initProMetricsToggle, loadEarningsReport, loadUpcomingEarnings, renderEarningsChart, renderUpcomingList, setUpcomingFilter } from "./js/earnings.js";
import { bindFundamentalsTableSort, loadFundamentals } from "./js/fundamentals.js";
import { checkHealth, renderMarketStatusClock } from "./js/health.js";
import { loadSavedLang, setLang, t } from "./js/i18n.js";
import { closeLegalModal, initLegalModal, isLegalModalOpen, syncLegalModalContent } from "./js/legal.js";
import { bindMacroTableSort, loadMacroReport, loadMacroUpcoming, syncMacroControls } from "./js/macro.js";
import { closeCommandPalette, initCommandPalette, isCommandPaletteOpen, openCommandPalette } from "./js/palette.js";
import { loadRadar, setRadarScorecardFilter, setRadarWindow } from "./js/radar.js";
import { hydrateLeaderQuotes } from "./js/ribbon.js";
import { applyUrlState, setTab, switchLanguage, switchTheme } from "./js/router.js";
import { SCREENER_FACET_BINDINGS, applyScreenerPreset, loadScreener, renderScreenerTable, resetScreenerFilters, syncScreenerControls } from "./js/screener.js";
import { updateScenarioSimulator } from "./js/simulator.js";
import { $, state } from "./js/state.js";
import { applyTheme, getTheme, loadSavedTheme } from "./js/theme.js";
import { parseUrlState, syncUrlState } from "./js/url.js";
import { escapeHtml, showToast } from "./js/utils.js";
import { loadPinnedTickers, renderQuickWatch, savePinnedTickers, shareWatchlistLink, toggleWatchTicker } from "./js/watchlist.js";
import { handleAccountsFlagResolved, handleWatchlistAuthChanged, initWatchlistWorkspace } from "./js/watchlist_workspace.js";

// --- Event Binding & Keyboard Shortcuts ---
function init() {
  // Initialize persisted language & Daylight/Obsidian theme before rendering UI
  setLang(loadSavedLang(), { persist: false });
  applyTheme(loadSavedTheme(), { persist: false });

  // Daylight / Obsidian Theme Switcher
  const themeToggleBtn = $("theme-toggle-btn");
  if (themeToggleBtn) {
    themeToggleBtn.addEventListener("click", () => {
      switchTheme(getTheme() === "dark" ? "light" : "dark", { persist: true });
    });
  }

  // Spotlight Command Palette (Cmd+K / Ctrl+K)
  initCommandPalette({
    onToggleTheme: () => switchTheme(getTheme() === "dark" ? "light" : "dark", { persist: true }),
    onToggleLang: () => switchLanguage(state.lang === "tr" ? "en" : "tr", { persist: true, syncUrl: true }),
    onSelectMacro: (evType) => {
      state.macroEvent = evType;
      setTab("macro", { historyMode: null, autoLoad: false });
      if (!state.macroLoadedOnce) {
        state.macroLoadedOnce = true;
        loadMacroUpcoming();
      }
      syncMacroControls();
      syncUrlState("push");
      loadMacroReport();
    },
  });

  // EN / TR Language Switcher
  document.querySelectorAll("#lang-toggle .lang-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const nextLang = btn.dataset.lang;
      if (nextLang && nextLang !== state.lang) {
        switchLanguage(nextLang, { persist: true, syncUrl: true });
      }
    });
  });

  // Workspace Tabs
  document.querySelectorAll(".mode-tab").forEach((btn) => {
    btn.addEventListener("click", () => setTab(btn.dataset.tab, { historyMode: "push" }));
  });

  // Reliable Export PNG (fetch + Blob download)
  const downloadCardBtn = $("download-card-btn");
  if (downloadCardBtn) {
    downloadCardBtn.addEventListener("click", (e) => handleCardPngDownload(e, downloadCardBtn));
  }
  const macroDownloadCardBtn = $("macro-download-card-btn");
  if (macroDownloadCardBtn) {
    macroDownloadCardBtn.addEventListener("click", (e) => handleCardPngDownload(e, macroDownloadCardBtn));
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
      showToast(t("toast.invalid_ticker"), "error");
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

  // Interactive Quick Watch (i) Info Popover (click/tap & keyboard accessible)
  const watchHintBtn = $("watch-storage-hint");
  const watchHintPopover = $("watch-storage-popover");
  if (watchHintBtn && watchHintPopover) {
    const closeWatchPopover = () => {
      watchHintPopover.classList.add("hidden");
      watchHintBtn.setAttribute("aria-expanded", "false");
    };
    watchHintBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      const willOpen = watchHintPopover.classList.contains("hidden");
      watchHintPopover.classList.toggle("hidden", !willOpen);
      watchHintBtn.setAttribute("aria-expanded", willOpen ? "true" : "false");
    });
    document.addEventListener("click", (e) => {
      if (!watchHintPopover.classList.contains("hidden") && !watchHintPopover.contains(e.target) && e.target !== watchHintBtn) {
        closeWatchPopover();
      }
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !watchHintPopover.classList.contains("hidden")) {
        closeWatchPopover();
      }
    });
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
      if (state.currentReport) renderEarningsChart(state.currentReport, { animate: false });
    });
  });

  // Card Preview & Viral Share Modal
  $("earnings-share-btn")?.addEventListener("click", openCardModal);
  $("macro-share-btn")?.addEventListener("click", openCardModal);
  $("modal-copy-url-btn")?.addEventListener("click", () => copyShareUrl($("modal-copy-url-btn")));
  $("modal-copy-png-btn")?.addEventListener("click", () => copyCardPngToClipboard($("modal-copy-png-btn")));
  $("modal-share-x-btn")?.addEventListener("click", openShareOnX);
  $("modal-close-btn")?.addEventListener("click", closeCardModal);
  $("modal-backdrop")?.addEventListener("click", closeCardModal);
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

  // Keyboard Shortcuts: Cmd/Ctrl+K command palette, 1/2/3 switch workspaces, '/' focuses search, Esc closes overlays
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && String(e.key || "").toLowerCase() === "k") {
      e.preventDefault();
      if (isCommandPaletteOpen()) {
        closeCommandPalette();
      } else {
        openCommandPalette();
      }
      return;
    }

    const modalOpen = !$("card-modal").classList.contains("hidden");
    const authOpen = isAuthModalOpen();
    const cmdOpen = isCommandPaletteOpen();
    if (e.key === "Escape") {
      if (cmdOpen) {
        closeCommandPalette();
        return;
      }
      if (isLegalModalOpen()) {
        closeLegalModal();
        return;
      }
      if (isDeleteAccountModalOpen()) {
        closeDeleteAccountModal();
        return;
      }
      if (authOpen) {
        closeAuthModal();
        return;
      }
      if (modalOpen) {
        closeCardModal();
        return;
      }
      if (state.calendarDrawerOpen) {
        closeCalendarDrawer();
        return;
      }
      if (suggestMenu && !suggestMenu.classList.contains("hidden")) {
        closeSuggestMenu();
        return;
      }
      const userMenu = $("auth-user-menu");
      if (userMenu && !userMenu.classList.contains("hidden")) {
        closeUserMenu();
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

    if (e.ctrlKey || e.metaKey || e.altKey || modalOpen || authOpen || cmdOpen || isLegalModalOpen() || isDeleteAccountModalOpen()) return;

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
      setTab("radar", { historyMode: "push" });
    } else if (e.key === "2") {
      e.preventDefault();
      setTab("earnings", { historyMode: "push" });
    } else if (e.key === "3") {
      e.preventDefault();
      setTab("macro", { historyMode: "push" });
    } else if (e.key === "4") {
      e.preventDefault();
      setTab("screener", { historyMode: "push" });
    } else if (e.key === "5") {
      e.preventDefault();
      setTab("calendar", { historyMode: "push" });
    } else if (e.key === "6") {
      e.preventDefault();
      setTab("watchlist", { historyMode: "push" });
    } else if (e.key === "/") {
      e.preventDefault();
      const input =
        state.activeTab === "screener"
          ? $("screener-search-input")
          : state.activeTab === "watchlist"
          ? $("wl-add-ticker-input")
          : $("ticker-input");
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
        showToast(t("toast.invalid_macro_ticker"), "error");
        macroCustomInput.focus();
        return;
      }
      state.macroAsset = raw;
      syncMacroControls();
      syncUrlState("push");
      loadMacroReport();
    });
  }
  const macroRunBtn = $("macro-run-btn");
  if (macroRunBtn) {
    macroRunBtn.addEventListener("click", () => {
      syncUrlState("push");
      loadMacroReport();
    });
  }
  const macroRetryBtn = $("macro-retry-btn");
  if (macroRetryBtn) {
    macroRetryBtn.addEventListener("click", () => {
      loadMacroUpcoming();
      loadMacroReport();
    });
  }

  [$("macro-vix-min"), $("macro-vix-max")].filter(Boolean).forEach((inp) => {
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

  // Screener Controls: Universe Tabs, Presets, Debounced Search, 18 Facets, Views & Pagination
  document.querySelectorAll("#screener-universe-tabs .screener-univ-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      const nextUniv = btn.dataset.universe;
      if (!nextUniv || !VALID_SCREENER_UNIVERSES.has(nextUniv)) return;
      state.screenerUniverse = nextUniv;
      state.screenerPage = 1;
      if (nextUniv === "catalyst" && state.screenerSortKey === "market_cap_musd") {
        state.screenerSortKey = "days_until_earnings";
        state.screenerSortDir = "asc";
      } else if (nextUniv !== "catalyst" && state.screenerSortKey === "days_until_earnings") {
        state.screenerSortKey = "market_cap_musd";
        state.screenerSortDir = "desc";
      }
      syncScreenerControls();
      loadScreener(state.quarters, false);
      syncUrlState("replace");
    });
  });

  document.querySelectorAll("#screener-filter-pills .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      applyScreenerPreset(btn.dataset.filter || "all");
    });
  });

  const screenerSearchInput = $("screener-search-input");
  let screenerSearchTimer = null;
  if (screenerSearchInput) {
    screenerSearchInput.addEventListener("input", () => {
      state.screenerSearch = screenerSearchInput.value.trim().toUpperCase();
      state.screenerPage = 1;
      syncScreenerControls();
      clearTimeout(screenerSearchTimer);
      screenerSearchTimer = setTimeout(() => {
        loadScreener(state.quarters, false);
        syncUrlState("replace");
      }, 150);
    });
  }

  SCREENER_FACET_BINDINGS.forEach(({ id, prop, validSet }) => {
    const el = $(id);
    if (!el) return;
    el.addEventListener("change", () => {
      const val = el.value.trim();
      state[prop] = validSet.has(val) ? val : "";
      state.screenerPage = 1;
      syncScreenerControls();
      loadScreener(state.quarters, false);
      syncUrlState("replace");
    });
  });

  const valSel = $("screener-valuation-filter");
  if (valSel) {
    valSel.addEventListener("change", () => {
      const val = valSel.value.trim().toLowerCase();
      state.screenerFilter = val || "all";
      state.screenerPage = 1;
      syncScreenerControls();
      loadScreener(state.quarters, false);
      syncUrlState("replace");
    });
  }
  const styleSel = $("screener-style-filter");
  if (styleSel) {
    styleSel.addEventListener("change", () => {
      const val = styleSel.value.trim().toLowerCase();
      state.screenerFilter = val || "all";
      state.screenerPage = 1;
      syncScreenerControls();
      loadScreener(state.quarters, false);
      syncUrlState("replace");
    });
  }

  // Screener Category Tabs
  document.querySelectorAll("#screener-cat-tabs .screener-cat-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      const cat = btn.dataset.cat;
      if (!cat || !VALID_SCREENER_CATS.has(cat)) return;
      state.screenerFilterCat = cat;
      syncScreenerControls();
    });
  });

  // Collapsible Filters Panel Toggle
  const screenerFiltersToggle = $("screener-filters-toggle");
  if (screenerFiltersToggle) {
    screenerFiltersToggle.addEventListener("click", () => {
      state.screenerFiltersOpen = !state.screenerFiltersOpen;
      syncScreenerControls();
    });
  }

  // Table View Switcher Tabs (5 views)
  document.querySelectorAll("#screener-view-tabs .screener-view-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      const view = btn.dataset.view;
      if (!view || !VALID_SCREENER_VIEWS.has(view)) return;
      state.screenerView = view;
      syncScreenerControls();
      if (state.screenerItems.length) renderScreenerTable();
      syncUrlState("replace");
    });
  });

  // Pagination Controls
  const prevBtn = $("screener-prev-btn");
  if (prevBtn) {
    prevBtn.addEventListener("click", () => {
      if (state.screenerPage > 1) {
        state.screenerPage -= 1;
        loadScreener(state.quarters, false);
        syncUrlState("replace");
      }
    });
  }
  const nextBtn = $("screener-next-btn");
  if (nextBtn) {
    nextBtn.addEventListener("click", () => {
      if (state.screenerPage < (state.screenerMeta.total_pages || 1)) {
        state.screenerPage += 1;
        loadScreener(state.quarters, false);
        syncUrlState("replace");
      }
    });
  }
  const pageSizeSel = $("screener-page-size");
  if (pageSizeSel) {
    pageSizeSel.addEventListener("change", () => {
      const n = Number(pageSizeSel.value);
      if (n === 50 || n === 100 || n === 200) {
        state.screenerPageSize = n;
        state.screenerPage = 1;
        loadScreener(state.quarters, false);
      }
    });
  }

  const screenerResetBtn = $("screener-reset-filters-btn");
  if (screenerResetBtn) {
    screenerResetBtn.addEventListener("click", resetScreenerFilters);
  }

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

  // Catalyst Radar Controls
  document.querySelectorAll("#radar-window-group .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => setRadarWindow(btn.dataset.radarWindow));
  });
  document.querySelectorAll("#radar-scorecard-filters .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => setRadarScorecardFilter(btn.dataset.scFilter));
  });
  $("radar-refresh-btn")?.addEventListener("click", () => loadRadar(true));
  $("radar-share-btn")?.addEventListener("click", openCardModal);
  const radarDownloadCardBtn = $("radar-download-card-btn");
  if (radarDownloadCardBtn) {
    radarDownloadCardBtn.addEventListener("click", (e) => handleCardPngDownload(e, radarDownloadCardBtn));
  }
  $("radar-retry-btn")?.addEventListener("click", () => loadRadar(true));
  $("radar-goto-screener-btn")?.addEventListener("click", () => setTab("screener", { historyMode: "push" }));

  // Visual Catalyst Calendar Controls
  $("calendar-prev-btn")?.addEventListener("click", () => stepCalendarRange(-1));
  $("calendar-next-btn")?.addEventListener("click", () => stepCalendarRange(1));
  $("calendar-today-btn")?.addEventListener("click", jumpCalendarToday);
  $("calendar-refresh-btn")?.addEventListener("click", () => loadCalendar(true));
  $("calendar-retry-btn")?.addEventListener("click", () => loadCalendar(true));
  $("calendar-inspector-close-btn")?.addEventListener("click", closeCalendarDrawer);
  $("calendar-drawer-backdrop")?.addEventListener("click", closeCalendarDrawer);
  document.querySelectorAll("#calendar-mode-group .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => setCalendarMode(btn.dataset.calMode));
  });
  document.querySelectorAll("#calendar-filter-group .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => setCalendarFilter(btn.dataset.calFilter));
  });
  document.querySelectorAll("#calendar-cap-group .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => setCalendarMinCap(btn.dataset.calCap));
  });

  // Browser Back / Forward Deep-Link Restoration
  window.addEventListener("popstate", () => {
    applyUrlState(parseUrlState(window.location.search, window.location.pathname), { historyMode: null });
  });

  // Initial load from URL deep-link state
  initLegalModal();
  initWatchlistWorkspace();
  document.querySelectorAll("#upcoming-filter-group .rail-filter-btn").forEach((btn) => {
    btn.addEventListener("click", () => setUpcomingFilter(btn.dataset.upcomingFilter || "all"));
  });
  $("upcoming-open-calendar-btn")?.addEventListener("click", () => setTab("calendar", { historyMode: "push" }));
  bindEarningsTableSort();
  bindFundamentalsTableSort();
  bindMacroTableSort();
  initProMetricsToggle();
  hydrateLeaderQuotes();
  checkHealth();
  setInterval(renderMarketStatusClock, 15000);
  setInterval(() => checkHealth(0), 60000);
  loadUpcomingEarnings(60);
  const initialState = parseUrlState(window.location.search, window.location.pathname);
  applyUrlState(initialState, { historyMode: "replace" });

  // Account & Cross-Device Sync (non-blocking guest-first bootstrap)
  initAuth({
    onSessionApplied: (data) => {
      if (Array.isArray(data?.pinned_tickers)) {
        state.pinnedTickers = data.pinned_tickers.slice(0, 50);
        savePinnedTickers();
        renderQuickWatch();
        if (state.upcomingItems.length) renderUpcomingList();
      }
      const prefs = data?.preferences;
      if (prefs) {
        if (prefs.theme && prefs.theme !== state.theme) {
          switchTheme(prefs.theme, { persist: true, syncAccount: false });
        }
        const urlHasLang = new URLSearchParams(window.location.search).has("lang");
        if (prefs.lang && prefs.lang !== state.lang && !urlHasLang) {
          switchLanguage(prefs.lang, { persist: true, syncUrl: false, syncAccount: false });
        }
      }
      handleWatchlistAuthChanged();
    },
    onSessionCleared: () => {
      renderQuickWatch();
      if (state.upcomingItems.length) renderUpcomingList();
      handleWatchlistAuthChanged();
    },
    onBootstrapped: () => {
      handleAccountsFlagResolved();
      syncLegalModalContent();
    },
  });
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}

if ("serviceWorker" in navigator && window.location.protocol !== "file:") {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {
      // Non-blocking PWA registration
    });
  });
}
