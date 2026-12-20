/* Catalyst Terminal — Personal Watchlist, Quick Watch Strip & Portable ?watch= Sync */

import { syncAccountWatchlist } from "./auth.js";
import { renderMiniTrendSparkSvg } from "./charts.js";
import { DEFAULT_WATCH_SET, DEFAULT_WATCH_TICKERS, PINNED_STORAGE_KEY, isValidCustomMacroAsset, isValidStrictTicker } from "./constants.js";
import { t } from "./i18n.js";
import { openEarningsTicker } from "./nav.js";
import { $, state } from "./state.js";
import { syncUrlState } from "./url.js";
import { copyTextToClipboard, escapeHtml, fmtSigned, isFiniteNum, logoUrl, showToast, signClass } from "./utils.js";

// --- Personal Watchlist (localStorage) ---
export function loadPinnedTickers() {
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

export function savePinnedTickers() {
  try {
    window.localStorage.setItem(PINNED_STORAGE_KEY, JSON.stringify(state.pinnedTickers));
  } catch {
    // Ignore storage quota or private-mode restrictions
  }
}

export function syncWatchToggleButton() {
  const btn = $("watch-toggle-btn");
  const icon = $("watch-toggle-icon");
  const label = $("watch-toggle-label");
  if (!btn) return;
  const sym = state.ticker;
  const isPinned = state.pinnedTickers.includes(sym);
  btn.classList.toggle("is-pinned", isPinned);
  btn.setAttribute("aria-pressed", isPinned ? "true" : "false");
  btn.title = isPinned ? t("common.watch_unpin", { sym }) : t("common.watch_pin", { sym });
  if (icon) {
    icon.textContent = isPinned ? "★" : "☆";
  }
  if (label) {
    label.textContent = isPinned ? t("common.watching") : t("common.watch");
  }
}

export function syncActiveWatch() {
  document.querySelectorAll("#quick-tickers .watch-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.ticker === state.ticker);
  });
  syncWatchToggleButton();
}

export function renderQuickWatch() {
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

  const wlCountEl = $("screener-univ-wl-count");
  if (wlCountEl) {
    const wlCount = state.pinnedTickers.length > 0 ? state.pinnedTickers.length : DEFAULT_WATCH_TICKERS.length;
    wlCountEl.textContent = String(wlCount);
  }

  const renderWatchCardInner = (sym) => {
    const q = state.tickerQuotes[sym] || null;
    const hasPrice = q && isFiniteNum(q.spot_price);
    const hasChg = q && isFiniteNum(q.change_pct);
    const chgCls = hasChg ? signClass(q.change_pct) : "";
    const priceStr = hasPrice ? `$${Number(q.spot_price).toFixed(2)}` : "";
    const chgStr = hasChg ? fmtSigned(q.change_pct, 2) : "";
    const spark = renderMiniTrendSparkSvg(hasChg ? q.change_pct : 0, sym, 40, 16);
    return `
      <span class="watch-card-id">
        <img class="ticker-logo-sm" src="${escapeHtml(logoUrl(sym))}" alt="" width="22" height="22" loading="lazy" />
        <span class="watch-card-left">
          <span class="watch-card-sym mono">${escapeHtml(sym)}</span>
          ${priceStr ? `<span class="watch-card-price mono">${escapeHtml(priceStr)}</span>` : ""}
        </span>
      </span>
      <span class="watch-card-mid" aria-hidden="true">${spark}</span>
      <span class="watch-card-right">
        ${chgStr ? `<span class="watch-card-chg mono ${chgCls}">${escapeHtml(chgStr)}</span>` : '<span class="watch-card-chg mono text-muted">—</span>'}
      </span>
    `;
  };

  const presetHtml = DEFAULT_WATCH_TICKERS.map((sym) => {
    const activeCls = sym === state.ticker ? " active" : "";
    const starredCls = pinnedSet.has(sym) ? " is-starred" : "";
    const title = pinnedSet.has(sym) ? `${sym} ${t("rail.pinned_suffix")}` : sym;
    return `<button type="button" class="watch-btn watch-card${activeCls}${starredCls}" data-ticker="${escapeHtml(
      sym
    )}" title="${escapeHtml(title)}">${renderWatchCardInner(sym)}</button>`;
  });

  const customHtml = customPinned.map((sym) => {
    const activeCls = sym === state.ticker ? " active" : "";
    const unpinTxt = t("rail.unpin_title", { sym });
    return `
      <div class="watch-cell watch-pinned">
        <button type="button" class="watch-btn watch-card${activeCls}" data-ticker="${escapeHtml(
          sym
        )}" title="${escapeHtml(`${sym} ${t("rail.pinned_suffix")}`)}">${renderWatchCardInner(sym)}</button>
        <button type="button" class="watch-unpin" data-unpin="${escapeHtml(
          sym
        )}" title="${escapeHtml(unpinTxt)}" aria-label="${escapeHtml(unpinTxt)}">&times;</button>
      </div>
    `;
  });

  grid.innerHTML = [...presetHtml, ...customHtml].join("");

  grid.querySelectorAll(".watch-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const sym = btn.dataset.ticker;
      if (sym) {
        openEarningsTicker(sym, $("quarters-select").value, false);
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

export function toggleWatchTicker(rawSym) {
  const sym = String(rawSym || "").trim().toUpperCase();
  if (!sym || !isValidCustomMacroAsset(sym)) return;
  const idx = state.pinnedTickers.indexOf(sym);
  if (idx >= 0) {
    state.pinnedTickers.splice(idx, 1);
    state.watchlistLoadedOnce = false;
    savePinnedTickers();
    syncAccountWatchlist(state.pinnedTickers);
    renderQuickWatch();
    showToast(t("toast.watch_removed", { sym }), "info");
  } else {
    state.pinnedTickers.push(sym);
    state.watchlistLoadedOnce = false;
    savePinnedTickers();
    syncAccountWatchlist(state.pinnedTickers);
    renderQuickWatch();
    showToast(t("toast.watch_pinned", { sym }), "success");
  }
}

export function unpinWatchTicker(rawSym) {
  const sym = String(rawSym || "").trim().toUpperCase();
  const idx = state.pinnedTickers.indexOf(sym);
  if (idx < 0) return;
  state.pinnedTickers.splice(idx, 1);
  state.watchlistLoadedOnce = false;
  savePinnedTickers();
  syncAccountWatchlist(state.pinnedTickers);
  renderQuickWatch();
  showToast(t("toast.watch_removed", { sym }), "info");
}

export function syncWatchlistFromUrl(watchTickers) {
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
  state.watchlistLoadedOnce = false;
  savePinnedTickers();
  syncAccountWatchlist(state.pinnedTickers);
  renderQuickWatch();
  const count = watchTickers.length;
  showToast(
    count === 1 ? t("toast.watch_synced_one") : t("toast.watch_synced_many", { count }),
    "success"
  );
  return count;
}

let shareWatchlistTimer = null;

export async function shareWatchlistLink() {
  const source = state.pinnedTickers.length > 0 ? state.pinnedTickers : DEFAULT_WATCH_TICKERS;
  const validTickers = source.filter((sym) => isValidStrictTicker(sym)).slice(0, 20);
  if (!validTickers.length) return;

  const langSuffix = state.lang && state.lang !== "en" ? `&lang=${encodeURIComponent(state.lang)}` : "";
  const shareUrl = `${window.location.origin}/?watch=${validTickers.join(",")}${langSuffix}`;
  const copied = await copyTextToClipboard(shareUrl);

  const btn = $("share-watchlist-btn");
  if (btn) {
    const labelEl = btn.querySelector("span");
    if (shareWatchlistTimer) clearTimeout(shareWatchlistTimer);
    btn.classList.toggle("copied", copied);
    if (labelEl) labelEl.textContent = copied ? t("rail.copied") : t("rail.failed");
    shareWatchlistTimer = setTimeout(() => {
      btn.classList.remove("copied");
      if (labelEl) labelEl.textContent = t("rail.share");
      shareWatchlistTimer = null;
    }, 1500);
  }

  showToast(
    copied ? t("toast.watch_link_copied") : t("toast.watch_link_err"),
    copied ? "success" : "error"
  );
}
