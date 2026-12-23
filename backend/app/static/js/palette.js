/* Catalyst Terminal v3.0 — Spotlight Command Palette (Cmd+K / Ctrl+K) */

import { DEFAULT_WATCH_TICKERS } from "./constants.js";
import { t } from "./i18n.js";
import { navigateToTab, openEarningsTicker } from "./nav.js";
import { $, state } from "./state.js";
import { syncUrlState } from "./url.js";
import { escapeHtml } from "./utils.js";

let cmdActiveIdx = 0;
let cmdItems = [];
let cmdAbort = null;
let cmdDebounce = null;
let cmdCallbacks = { onToggleTheme: null, onToggleLang: null, onSelectMacro: null };

export function initCommandPalette(callbacks = {}) {
  cmdCallbacks = { ...cmdCallbacks, ...callbacks };
  const modal = $("cmd-palette");
  const backdrop = $("cmd-palette-backdrop");
  const input = $("cmd-palette-input");
  const triggerBtn = $("cmd-palette-trigger");
  if (!modal || !input) return;

  if (triggerBtn) {
    const isMac = /(Mac|iPhone|iPod|iPad)/i.test(navigator.platform || navigator.userAgent || "");
    triggerBtn.textContent = isMac ? "⌘K" : "Ctrl K";
    triggerBtn.addEventListener("click", () => openCommandPalette());
  }
  if (backdrop) {
    backdrop.addEventListener("click", closeCommandPalette);
  }

  input.addEventListener("input", () => {
    clearTimeout(cmdDebounce);
    const q = input.value.trim();
    // Filter static commands & local defaults synchronously so Macro/Action queries respond with 0ms lag
    const statics = buildStaticCommands(q.toLowerCase());
    if (!q) {
      updateCommandResults("");
      return;
    }
    const localTickers = DEFAULT_WATCH_TICKERS.filter((sym) => sym.toLowerCase().includes(q.toLowerCase())).map((sym) => {
      const info = state.tickerQuotes[sym] || {};
      return { group: "tickers", kind: "ticker", value: sym, title: sym, sub: info.company_name || "" };
    });
    cmdItems = [...localTickers, ...statics.macro, ...statics.actions];
    cmdActiveIdx = cmdItems.length ? 0 : -1;
    renderCommandList();
    cmdDebounce = setTimeout(() => updateCommandResults(q), 65);
  });

  input.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      closeCommandPalette();
      return;
    }
    if (!cmdItems.length) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      cmdActiveIdx = (cmdActiveIdx + 1) % cmdItems.length;
      renderCommandList();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      cmdActiveIdx = (cmdActiveIdx - 1 + cmdItems.length) % cmdItems.length;
      renderCommandList();
    } else if (e.key === "Enter") {
      e.preventDefault();
      const chosen = cmdItems[cmdActiveIdx];
      if (chosen) executeCommandItem(chosen);
    }
  });
}

export function isCommandPaletteOpen() {
  const modal = $("cmd-palette");
  return Boolean(modal && !modal.classList.contains("hidden"));
}

export function openCommandPalette() {
  const modal = $("cmd-palette");
  const input = $("cmd-palette-input");
  if (!modal || !input) return;
  modal.classList.remove("hidden");
  input.value = "";
  cmdActiveIdx = 0;
  updateCommandResults("");
  setTimeout(() => input.focus(), 10);
}

export function closeCommandPalette() {
  const modal = $("cmd-palette");
  if (!modal) return;
  modal.classList.add("hidden");
  if (cmdAbort) {
    cmdAbort.abort();
    cmdAbort = null;
  }
}

function buildStaticCommands(queryLower) {
  const macroItems = [
    { group: "macro", kind: "macro", value: "FOMC", title: "FOMC", sub: t("cmd.macro_fomc") },
    { group: "macro", kind: "macro", value: "CPI", title: "CPI", sub: t("cmd.macro_cpi") },
    { group: "macro", kind: "macro", value: "NFP", title: "NFP", sub: t("cmd.macro_nfp") },
    { group: "macro", kind: "macro", value: "PCE", title: "PCE", sub: t("cmd.macro_pce") },
  ];
  const actionItems = [
    { group: "actions", kind: "tab", value: "radar", title: t("cmd.open_radar"), sub: "1" },
    { group: "actions", kind: "tab", value: "watchlist", title: t("cmd.open_watchlist"), sub: "6" },
    { group: "actions", kind: "tab", value: "calendar", title: t("cmd.open_calendar"), sub: "5" },
    { group: "actions", kind: "tab", value: "screener", title: t("cmd.open_screener"), sub: "4" },
    { group: "actions", kind: "tab", value: "macro", title: t("cmd.open_macro"), sub: "3" },
    { group: "actions", kind: "theme", value: "toggle", title: t("cmd.toggle_theme"), sub: "☀ / ☾" },
    { group: "actions", kind: "lang", value: "toggle", title: t("cmd.toggle_lang"), sub: "EN / TR" },
  ];

  const filterFn = (it) =>
    !queryLower ||
    it.title.toLowerCase().includes(queryLower) ||
    it.sub.toLowerCase().includes(queryLower) ||
    String(it.value).toLowerCase().includes(queryLower);

  return {
    macro: macroItems.filter(filterFn),
    actions: actionItems.filter(filterFn),
  };
}

async function updateCommandResults(rawQuery) {
  const q = String(rawQuery || "").trim();
  const qLower = q.toLowerCase();
  const statics = buildStaticCommands(qLower);

  let tickerItems = [];
  if (!q) {
    tickerItems = DEFAULT_WATCH_TICKERS.slice(0, 6).map((sym) => {
      const info = state.tickerQuotes[sym] || {};
      return { group: "tickers", kind: "ticker", value: sym, title: sym, sub: info.company_name || "" };
    });
  } else {
    if (cmdAbort) cmdAbort.abort();
    cmdAbort = new AbortController();
    try {
      const resp = await fetch(`/api/v1/earnings/search?q=${encodeURIComponent(q)}&limit=6`, {
        signal: cmdAbort.signal,
      });
      if (resp.ok) {
        const data = await resp.json();
        const rows = Array.isArray(data.items) ? data.items : [];
        tickerItems = rows.map((r) => ({
          group: "tickers",
          kind: "ticker",
          value: r.ticker,
          title: r.ticker,
          sub: r.company_name || "",
        }));
      }
    } catch (err) {
      if (err && err.name === "AbortError") return;
    }
  }

  cmdItems = [...tickerItems, ...statics.macro, ...statics.actions];
  cmdActiveIdx = cmdItems.length ? 0 : -1;
  renderCommandList();
}

function executeCommandItem(item) {
  closeCommandPalette();
  if (item.kind === "ticker") {
    const q = ($("quarters-select") && $("quarters-select").value) || state.quarters;
    navigateToTab("earnings", { historyMode: null, autoLoad: false });
    openEarningsTicker(item.value, q, false);
    syncUrlState("push");
  } else if (item.kind === "macro") {
    if (typeof cmdCallbacks.onSelectMacro === "function") {
      cmdCallbacks.onSelectMacro(item.value);
    }
  } else if (item.kind === "tab") {
    navigateToTab(item.value, { historyMode: "push" });
  } else if (item.kind === "theme") {
    if (typeof cmdCallbacks.onToggleTheme === "function") cmdCallbacks.onToggleTheme();
  } else if (item.kind === "lang") {
    if (typeof cmdCallbacks.onToggleLang === "function") cmdCallbacks.onToggleLang();
  }
}

function renderCommandList() {
  const listEl = $("cmd-palette-list");
  if (!listEl) return;
  if (!cmdItems.length) {
    listEl.innerHTML = `<div class="cmd-empty">${escapeHtml(t("cmd.empty"))}</div>`;
    return;
  }

  const groupLabels = {
    tickers: t("cmd.group.tickers"),
    macro: t("cmd.group.macro"),
    actions: t("cmd.group.actions"),
  };

  let html = "";
  let lastGroup = "";
  cmdItems.forEach((it, idx) => {
    if (it.group !== lastGroup) {
      lastGroup = it.group;
      html += `<div class="cmd-group-label">${escapeHtml(groupLabels[it.group] || it.group)}</div>`;
    }
    const activeCls = idx === cmdActiveIdx ? " active" : "";
    const badgeCls = it.kind === "ticker" ? "cmd-item-sym mono" : it.kind === "macro" ? "cmd-item-macro mono" : "cmd-item-title";
    html += `
      <button type="button" class="cmd-item${activeCls}" role="option" aria-selected="${idx === cmdActiveIdx ? "true" : "false"}" data-cmd-idx="${idx}">
        <span class="${badgeCls}">${escapeHtml(it.title)}</span>
        <span class="cmd-item-sub">${escapeHtml(it.sub || "")}</span>
      </button>
    `;
  });
  listEl.innerHTML = html;

  listEl.querySelectorAll(".cmd-item").forEach((btn) => {
    btn.addEventListener("mousedown", (e) => {
      e.preventDefault();
      const idx = Number(btn.dataset.cmdIdx);
      if (cmdItems[idx]) executeCommandItem(cmdItems[idx]);
    });
  });
}
