/* Catalyst Radar — Daily Options Pricing Anomalies, Streaks, Macro Pulse & Post-Earnings Scorecard */

import { syncTopbarCardActions } from "./cards.js";
import { markApiOnline } from "./health.js";
import { t, tGapBehavior, tSector } from "./i18n.js";
import { loadMacroReport, loadMacroUpcoming, syncMacroControls } from "./macro.js";
import { navigateToTab, openEarningsTicker } from "./nav.js";
import { $, state } from "./state.js";
import { syncUrlState } from "./url.js";
import { escapeHtml, fmtAbsPm, fmtCompanyName, fmtPctInt, fmtSigned, isFiniteNum, logoUrl, showToast, signClass } from "./utils.js";

let radarAbortController = null;
let radarAutoRefreshTimer = null;
let radarAutoRefreshAttempts = 0;
const RADAR_MAX_AUTO_REFRESH = 12;
const RADAR_AUTO_REFRESH_MS = 4000;

export function clearRadarAutoRefresh() {
  if (radarAutoRefreshTimer) {
    clearTimeout(radarAutoRefreshTimer);
    radarAutoRefreshTimer = null;
  }
}

function scheduleRadarAutoRefresh(data) {
  clearRadarAutoRefresh();
  if (!data || state.activeTab !== "radar" || radarAutoRefreshAttempts >= RADAR_MAX_AUTO_REFRESH) {
    return;
  }
  const studied = Number(data.summary?.studied_tickers || 0);
  const warming = Boolean(data.warming_up);
  const needsMacroWhileWarming = Boolean(data.macro_pulse && !data.macro_pulse.has_cached_study && warming);
  if (!warming && studied > 0 && !needsMacroWhileWarming) {
    return;
  }
  radarAutoRefreshAttempts += 1;
  radarAutoRefreshTimer = setTimeout(() => {
    radarAutoRefreshTimer = null;
    if (state.activeTab === "radar" && !state.radarLoading) {
      loadRadar(false, { silent: true });
    }
  }, RADAR_AUTO_REFRESH_MS);
}

function formatDaysChip(daysUntil) {
  if (!isFiniteNum(daysUntil)) return "—";
  const d = Math.round(Number(daysUntil));
  if (d === 0) return t("radar.today");
  if (d < 0) return t("radar.days_ago", { d: Math.abs(d) });
  return t("radar.in_days", { d });
}

function formatShortDate(iso) {
  if (!iso || typeof iso !== "string") return "—";
  const parts = iso.split("-");
  if (parts.length !== 3) return iso;
  return `${parts[1]}/${parts[2]}`;
}

function openTickerStudy(ticker) {
  const sym = String(ticker || "").trim().toUpperCase();
  if (!sym) return;
  state.ticker = sym;
  navigateToTab("earnings", { historyMode: null, autoLoad: false });
  openEarningsTicker(sym, state.quarters, false);
  syncUrlState("push");
}

function openMacroStudy(eventType) {
  const ev = String(eventType || "FOMC").trim().toUpperCase();
  state.macroEvent = ev;
  state.macroAsset = "SPY";
  state.macroVixMin = "";
  state.macroVixMax = "";
  if ($("macro-vix-min")) $("macro-vix-min").value = "";
  if ($("macro-vix-max")) $("macro-vix-max").value = "";
  navigateToTab("macro", { historyMode: null, autoLoad: false });
  if (!state.macroLoadedOnce) {
    state.macroLoadedOnce = true;
    loadMacroUpcoming();
  }
  syncMacroControls();
  loadMacroReport();
  syncUrlState("push");
}

export function setRadarWindow(windowDays) {
  const parsed = Number(windowDays);
  const next = Number.isInteger(parsed) && [0, 7, 14, 30, 60].includes(parsed) ? parsed : 14;
  state.radarWindowDays = next;
  syncRadarControls();
  syncUrlState("replace");
  loadRadar(false);
}

export function setRadarScorecardFilter(filter) {
  const next = ["all", "exceeded", "inline", "contained"].includes(filter) ? filter : "all";
  state.radarScorecardFilter = next;
  syncRadarControls();
  renderScorecardTable();
}

export function syncRadarControls() {
  document.querySelectorAll("#radar-window-group .seg-btn").forEach((btn) => {
    const val = Number(btn.dataset.radarWindow);
    const active = val === state.radarWindowDays;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
  });
  document.querySelectorAll("#radar-scorecard-filters .seg-btn").forEach((btn) => {
    const active = (btn.dataset.scFilter || "all") === state.radarScorecardFilter;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
  });
}

export async function loadRadar(force = false, { silent = false } = {}) {
  clearRadarAutoRefresh();
  if (!silent) {
    radarAutoRefreshAttempts = 0;
  }
  if (radarAbortController) {
    radarAbortController.abort();
  }
  radarAbortController = new AbortController();

  const loadingEl = $("radar-loading");
  const errorEl = $("radar-error");
  const emptyEl = $("radar-empty");
  const contentEl = $("radar-content");
  const metaBadge = $("radar-meta-badge");
  const refreshBtn = $("radar-refresh-btn");

  if (!silent && !state.radarData) {
    if (loadingEl) loadingEl.classList.remove("hidden");
    if (contentEl) contentEl.classList.add("hidden");
  }
  if (!silent && refreshBtn && force) {
    refreshBtn.disabled = true;
    refreshBtn.setAttribute("aria-busy", "true");
  }
  if (!silent) {
    if (errorEl) errorEl.classList.add("hidden");
    if (emptyEl) emptyEl.classList.add("hidden");
    if (metaBadge) metaBadge.textContent = t("radar.meta_loading");
  }
  state.radarLoading = true;

  try {
    const qs = new URLSearchParams({
      window_days: String(state.radarWindowDays),
      quarters: String(state.quarters || 12),
      scorecard_days: "45",
    });
    const resp = await fetch(`/api/v1/radar?${qs.toString()}`, {
      signal: radarAbortController.signal,
    });
    if (!resp.ok) {
      throw new Error(`HTTP ${resp.status}`);
    }
    markApiOnline();
    const data = await resp.json();
    state.radarLoading = false;
    state.radarData = data;
    state.radarLoadedOnce = true;
    renderRadar();
    scheduleRadarAutoRefresh(data);
    if (force && !silent) {
      showToast(t("radar.toast_refreshed"), "success");
    }
  } catch (err) {
    if (err && err.name === "AbortError") return;
    state.radarLoading = false;
    if (!silent) {
      if (loadingEl) loadingEl.classList.add("hidden");
      if (contentEl) contentEl.classList.add("hidden");
      if (errorEl) {
        const msgEl = $("radar-error-text");
        if (msgEl) msgEl.textContent = t("radar.err_desc");
        errorEl.classList.remove("hidden");
      }
      if (metaBadge) metaBadge.textContent = t("radar.meta_error");
    }
  } finally {
    state.radarLoading = false;
    syncTopbarCardActions();
    if (refreshBtn) {
      refreshBtn.disabled = false;
      refreshBtn.removeAttribute("aria-busy");
    }
  }
}

function renderAnomalyRow(item, kind, scaleMax) {
  const imp = Number(item.implied_move_pct) || 0;
  const real = Number(item.avg_realized_move_pct) || 0;
  const maxVal = Math.max(Number(scaleMax) || 0, imp, real, 1);
  const impW = Math.min(100, Math.round((imp / maxVal) * 100));
  const realW = Math.min(100, Math.round((real / maxVal) * 100));
  const prem = Number(item.premium_pct) || 0;
  const premStr = `${prem > 0 ? "+" : ""}${prem.toFixed(0)}%`;
  const isRich = kind === "rich";
  const edgeCls = isRich ? "neg" : "pos";
  const daysChip = item.days_until_earnings !== null && item.days_until_earnings !== undefined
    ? formatDaysChip(item.days_until_earnings)
    : "—";
  const compName = item.company_name ? fmtCompanyName(item.company_name) : tSector(item.sector);
  const exceedStr = isFiniteNum(item.exceed_rate_pct) ? `${Math.round(item.exceed_rate_pct)}%` : "—";
  const ivStr = isFiniteNum(item.atm_iv_pct) ? `${Number(item.atm_iv_pct).toFixed(0)}%` : "—";
  const expNote = item.is_pure_implied ? "" : ` <span class="radar-exp-note" title="${escapeHtml(t("radar.expiry_tag"))}">Exp</span>`;

  return `
    <button type="button" class="radar-edge-row" data-ticker="${escapeHtml(item.ticker)}">
      <div class="radar-edge-id">
        <img class="ticker-logo-sm" src="${escapeHtml(logoUrl(item.ticker))}" alt="" width="22" height="22" loading="lazy" />
        <div class="radar-edge-names">
          <span class="radar-sym mono">${escapeHtml(item.ticker)}${expNote}</span>
          <span class="radar-comp">${escapeHtml(compName)}</span>
        </div>
      </div>
      <div class="radar-earn-cell">
        <span class="radar-earn-date mono">${escapeHtml(item.next_earnings_date ? formatShortDate(item.next_earnings_date) : "—")}</span>
        <span class="radar-earn-days mono">${escapeHtml(daysChip)}</span>
      </div>
      <div class="radar-move-pair">
        <div class="radar-move-nums mono">
          <span class="radar-move-imp">±${imp.toFixed(1)}%</span>
          <span class="radar-move-sep">/</span>
          <span class="radar-move-real">±${real.toFixed(1)}%</span>
        </div>
        <div class="radar-micro-bars">
          <div class="radar-bar-track"><div class="radar-bar-fill ${isRich ? "fill-rich" : "fill-cheap"}" style="width:${impW}%"></div></div>
          <div class="radar-bar-track"><div class="radar-bar-fill fill-ref" style="width:${realW}%"></div></div>
        </div>
      </div>
      <span class="radar-cell-num mono">${escapeHtml(ivStr)}</span>
      <span class="radar-cell-num mono">${escapeHtml(exceedStr)}</span>
      <span class="radar-edge-val mono ${edgeCls}">${escapeHtml(premStr)}</span>
    </button>
  `;
}

function renderAnomalyList(items, kind, scaleMax, windowDays = 0) {
  if (!items.length) {
    const win = Number(windowDays) || 0;
    let expandBtn = "";
    if (win > 0) {
      const nextWin = win < 14 ? 14 : win < 30 ? 30 : win < 60 ? 60 : 0;
      const btnLabel =
        nextWin > 0
          ? t("radar.empty_expand_days", { d: nextWin })
          : t("radar.empty_expand_all");
      expandBtn = `<button type="button" class="radar-btn radar-empty-expand-btn" data-expand-window="${nextWin}">${escapeHtml(btnLabel)}</button>`;
    }
    return `<div class="radar-list-empty"><span>${escapeHtml(t(kind === "rich" ? "radar.rich_empty" : "radar.cheap_empty"))}</span>${expandBtn}</div>`;
  }
  const head = `
    <div class="radar-edge-head">
      <span>${escapeHtml(t("radar.col_ticker"))}</span>
      <span>${escapeHtml(t("radar.col_earnings"))}</span>
      <span>${escapeHtml(t("radar.col_implied_real"))}</span>
      <span class="num">${escapeHtml(t("radar.col_iv"))}</span>
      <span class="num">${escapeHtml(t("radar.col_hit"))}</span>
      <span class="num">${escapeHtml(t("radar.col_edge"))}</span>
    </div>
  `;
  return head + items.map((it) => renderAnomalyRow(it, kind, scaleMax)).join("");
}

function renderMacroPulse(pulse, upcomingList) {
  const card = $("radar-macro-card");
  if (!card) return;
  if (!pulse) {
    card.classList.add("hidden");
    return;
  }
  card.classList.remove("hidden");

  const regimeKey = `radar.regime.${pulse.vix_regime || "unknown"}`;
  const regimeLabel = t(regimeKey);
  const vixInlineHtml = isFiniteNum(pulse.current_vix)
    ? `<span class="radar-vix-chip">${escapeHtml(t("radar.vix_now", { val: Number(pulse.current_vix).toFixed(1) }))} · ${escapeHtml(regimeLabel)}${pulse.vix_regime_range ? ` (${escapeHtml(pulse.vix_regime_range)})` : ""}</span>`
    : "";
  const evName = String(pulse.event_name || "");
  const evType = String(pulse.event_type || "");
  const macroTitle = evName.toLowerCase().includes(evType.toLowerCase()) ? evName : `${evType}: ${evName}`;

  let statsHtml = "";
  if (pulse.has_cached_study && pulse.regime_sample_size > 0) {
    const avgDay1 = fmtSigned(pulse.regime_avg_day1_pct, 2);
    const d1Cls = signClass(pulse.regime_avg_day1_pct);
    const upRate = fmtPctInt(pulse.regime_up_rate_pct);
    const avgAbs = fmtAbsPm(pulse.regime_avg_abs_pct, 2);
    const d5 = isFiniteNum(pulse.regime_avg_drift_5d_pct) ? fmtSigned(pulse.regime_avg_drift_5d_pct, 2) : "—";
    statsHtml = `
      <div class="radar-macro-stats">
        <div class="radar-macro-stat">
          <span class="radar-stat-lbl">${escapeHtml(t("radar.macro_avg_d1"))}</span>
          <span class="radar-stat-val mono ${d1Cls}">${escapeHtml(avgDay1)}</span>
        </div>
        <div class="radar-macro-stat">
          <span class="radar-stat-lbl">${escapeHtml(t("radar.macro_avg_abs"))}</span>
          <span class="radar-stat-val mono">${escapeHtml(avgAbs)}</span>
        </div>
        <div class="radar-macro-stat">
          <span class="radar-stat-lbl">${escapeHtml(t("radar.macro_up_rate"))}</span>
          <span class="radar-stat-val mono">${escapeHtml(upRate)}</span>
        </div>
        <div class="radar-macro-stat">
          <span class="radar-stat-lbl">${escapeHtml(t("radar.macro_drift_5d"))}</span>
          <span class="radar-stat-val mono ${signClass(pulse.regime_avg_drift_5d_pct)}">${escapeHtml(d5)}</span>
        </div>
        <div class="radar-macro-stat">
          <span class="radar-stat-lbl">${escapeHtml(t("radar.macro_sample"))}</span>
          <span class="radar-stat-val mono">${escapeHtml(String(pulse.regime_sample_size))}</span>
        </div>
      </div>
    `;
  } else if (pulse.has_cached_study && pulse.overall_sample_size > 0) {
    statsHtml = `
      <div class="radar-macro-stats">
        <div class="radar-macro-stat">
          <span class="radar-stat-lbl">${escapeHtml(t("radar.macro_avg_abs"))}</span>
          <span class="radar-stat-val mono">${escapeHtml(fmtAbsPm(pulse.overall_avg_abs_pct, 2))}</span>
        </div>
        <div class="radar-macro-stat">
          <span class="radar-stat-lbl">${escapeHtml(t("radar.macro_up_rate"))}</span>
          <span class="radar-stat-val mono">${escapeHtml(fmtPctInt(pulse.overall_up_rate_pct))}</span>
        </div>
        <div class="radar-macro-stat">
          <span class="radar-stat-lbl">${escapeHtml(t("radar.macro_sample"))}</span>
          <span class="radar-stat-val mono">${escapeHtml(String(pulse.overall_sample_size))}</span>
        </div>
      </div>
    `;
  } else {
    statsHtml = `<div class="radar-macro-hint">${escapeHtml(t("radar.macro_load_hint", { event: pulse.event_type }))}</div>`;
  }

  const pillsHtml = (upcomingList || [])
    .map((ev) => {
      const activeCls = ev.event_type === pulse.event_type && ev.release_date === pulse.release_date ? "is-next" : "";
      const imminentCls = isFiniteNum(ev.days_until) && Number(ev.days_until) <= 3 ? "is-imminent" : "";
      return `
        <button type="button" class="radar-macro-pill ${activeCls}" data-macro-event="${escapeHtml(ev.event_type)}">
          <span class="mono radar-macro-pill-ev">${escapeHtml(ev.event_type)}</span>
          <span class="mono radar-macro-pill-dt">${escapeHtml(formatShortDate(ev.release_date))}</span>
          <span class="mono radar-macro-pill-cd ${imminentCls}">${escapeHtml(formatDaysChip(ev.days_until))}</span>
        </button>
      `;
    })
    .join("");

  const pulseImminentCls = isFiniteNum(pulse.days_until) && Number(pulse.days_until) <= 3 ? "is-imminent" : "";

  card.innerHTML = `
    <div class="radar-macro-left">
      <div class="radar-macro-eyebrow">
        <span class="radar-kicker">${escapeHtml(t("radar.macro_kicker"))}</span>
        ${vixInlineHtml}
      </div>
      <div class="radar-macro-head">
        <span class="radar-macro-title">${escapeHtml(macroTitle)}</span>
        <span class="radar-countdown-meta mono ${pulseImminentCls}">${escapeHtml(formatDaysChip(pulse.days_until))}, ${escapeHtml(pulse.release_time_et)}</span>
      </div>
      ${statsHtml}
    </div>
    <div class="radar-macro-right">
      <div class="radar-macro-pills">${pillsHtml}</div>
      <button type="button" class="radar-btn radar-macro-cta" data-macro-event="${escapeHtml(pulse.event_type)}">
        ${escapeHtml(t("radar.macro_cta", { event: pulse.event_type }))}
      </button>
    </div>
  `;

  card.querySelectorAll("[data-macro-event]").forEach((btn) => {
    btn.addEventListener("click", () => openMacroStudy(btn.dataset.macroEvent));
  });
}

function renderStreakCard(st) {
  let badgeText = "";
  let desc = "";
  let toneCls = "tone-neutral";
  const count = Number(st.streak_count) || 0;
  const sample = Number(st.sample_size) || 0;
  const rate = Math.round(Number(st.rate_pct) || 0);

  if (st.streak_type === "gap_fade") {
    badgeText = t("radar.streak.gap_fade_badge", { c: count, n: sample });
    desc = t("radar.streak.gap_fade_desc", { r: rate });
    toneCls = "tone-amber";
  } else if (st.streak_type === "gap_go") {
    badgeText = t("radar.streak.gap_go_badge", { c: count, n: sample });
    desc = t("radar.streak.gap_go_desc", { r: rate });
    toneCls = "tone-pos";
  } else if (st.streak_type === "eps_beat") {
    badgeText = t("radar.streak.eps_beat_badge", { c: count });
    desc = t("radar.streak.eps_beat_desc", { r: rate, n: sample });
    toneCls = "tone-pos";
  } else if (st.streak_type === "green_run") {
    badgeText = t("radar.streak.green_run_badge", { c: count });
    desc = t("radar.streak.green_run_desc", { v: fmtSigned(st.metric_value, 1) });
    toneCls = "tone-pos";
  } else if (st.streak_type === "red_run") {
    badgeText = t("radar.streak.red_run_badge", { c: count });
    desc = t("radar.streak.red_run_desc", { v: fmtSigned(st.metric_value, 1) });
    toneCls = "tone-neg";
  } else if (st.streak_type === "drift_5d") {
    badgeText = t("radar.streak.drift_5d_badge", { v: fmtSigned(st.metric_value, 1) });
    desc = t("radar.streak.drift_5d_desc", { c: count, n: sample, r: rate });
    toneCls = Number(st.metric_value) >= 0 ? "tone-pos" : "tone-neg";
  }

  const upcomingMeta =
    st.days_until_earnings !== null && st.days_until_earnings !== undefined && st.days_until_earnings >= 0
      ? `<span class="radar-streak-days mono">${escapeHtml(formatDaysChip(st.days_until_earnings))}</span>`
      : "";

  return `
    <button type="button" class="radar-streak-card ${toneCls}" data-ticker="${escapeHtml(st.ticker)}">
      <div class="radar-streak-top">
        <div class="radar-edge-id">
          <img class="ticker-logo-sm" src="${escapeHtml(logoUrl(st.ticker))}" alt="" width="20" height="20" loading="lazy" />
          <span class="radar-sym mono">${escapeHtml(st.ticker)}</span>
        </div>
        ${upcomingMeta}
      </div>
      <div class="radar-streak-badge">${escapeHtml(badgeText)}</div>
      <div class="radar-streak-desc">${escapeHtml(desc)}</div>
      <div class="radar-streak-meta">
        <span>${escapeHtml(tSector(st.sector))}</span>
        ${isFiniteNum(st.avg_realized_move_pct) ? `<span class="mono">±${Number(st.avg_realized_move_pct).toFixed(1)}%</span>` : ""}
      </div>
    </button>
  `;
}

function renderScorecardTable() {
  const tbody = $("radar-scorecard-tbody");
  const emptyRowEl = $("radar-scorecard-empty");
  const fallbackNote = $("radar-scorecard-fallback-note");
  if (!tbody) return;

  const data = state.radarData;
  const rawItems = data && Array.isArray(data.recent_scorecard) ? data.recent_scorecard : [];

  if (fallbackNote) {
    if (data && data.scorecard_fallback) {
      fallbackNote.textContent = t("radar.sc_fallback_note", { days: data.scorecard_window_days || 45 });
      fallbackNote.classList.remove("hidden");
    } else {
      fallbackNote.classList.add("hidden");
    }
  }

  const filter = state.radarScorecardFilter || "all";
  const items = filter === "all" ? rawItems : rawItems.filter((it) => it.verdict === filter);

  if (!items.length) {
    tbody.innerHTML = "";
    if (emptyRowEl) emptyRowEl.classList.remove("hidden");
    return;
  }
  if (emptyRowEl) emptyRowEl.classList.add("hidden");

  tbody.innerHTML = items
    .map((it) => {
      const expStr = isFiniteNum(it.expected_move_pct) ? `±${Number(it.expected_move_pct).toFixed(1)}%` : "—";
      const srcTag = it.expected_source === "pre_earnings_options" ? t("radar.src_opt") : t("radar.src_hist");
      const srcCls = it.expected_source === "pre_earnings_options" ? "src-opt" : "src-hist";
      const actStr = fmtSigned(it.actual_move_pct, 1);
      const actCls = signClass(it.actual_move_pct);
      const ratio = isFiniteNum(it.move_ratio) ? Number(it.move_ratio) : null;
      const ratioStr = ratio !== null ? `${ratio.toFixed(2)}×` : "—";
      const barPct = ratio !== null ? Math.min(100, Math.round((ratio / 2.2) * 100)) : 0;
      const verdictCls =
        it.verdict === "exceeded"
          ? "verdict-exceeded"
          : it.verdict === "contained"
          ? "verdict-contained"
          : "verdict-inline";
      const epsStr = isFiniteNum(it.eps_surprise_pct) ? fmtSigned(it.eps_surprise_pct, 1) : "—";
      const d5Str = isFiniteNum(it.drift_5d_pct) ? fmtSigned(it.drift_5d_pct, 1) : "—";

      return `
        <tr class="radar-sc-row" data-ticker="${escapeHtml(it.ticker)}" tabindex="0" role="button">
          <td>
            <div class="radar-sc-ticker">
              <img class="ticker-logo-sm" src="${escapeHtml(logoUrl(it.ticker))}" alt="" width="20" height="20" loading="lazy" />
              <div class="radar-sc-names">
                <span class="radar-sym mono">${escapeHtml(it.ticker)}</span>
                <span class="radar-sc-sub">${escapeHtml(it.company_name ? fmtCompanyName(it.company_name) : tSector(it.sector))}</span>
              </div>
            </div>
          </td>
          <td class="mono num">
            <div>${escapeHtml(formatShortDate(it.reaction_date))}</div>
            <div class="radar-sc-sub">${escapeHtml(it.session)} · ${escapeHtml(formatDaysChip(-it.days_ago))}</div>
          </td>
          <td class="mono num ${signClass(it.eps_surprise_pct)}">${escapeHtml(epsStr)}</td>
          <td class="mono num">
            <span>${escapeHtml(expStr)}</span>
            <span class="radar-src-tag ${srcCls}">${escapeHtml(srcTag)}</span>
          </td>
          <td class="mono num ${actCls}">${escapeHtml(actStr)}</td>
          <td class="radar-ratio-cell">
            <div class="radar-ratio-wrap">
              <div class="radar-ratio-track">
                <div class="radar-ratio-mid" title="1.0× Expected"></div>
                <div class="radar-ratio-fill ${verdictCls}" style="width:${barPct}%"></div>
              </div>
              <span class="mono radar-ratio-num">${escapeHtml(ratioStr)}</span>
            </div>
          </td>
          <td class="radar-sc-behavior">${escapeHtml(tGapBehavior(it.gap_behavior))}</td>
          <td class="mono num ${signClass(it.drift_5d_pct)}">${escapeHtml(d5Str)}</td>
        </tr>
      `;
    })
    .join("");

  tbody.querySelectorAll(".radar-sc-row").forEach((row) => {
    row.addEventListener("click", () => openTickerStudy(row.dataset.ticker));
    row.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        openTickerStudy(row.dataset.ticker);
      }
    });
  });
}

export function renderRadar() {
  const loadingEl = $("radar-loading");
  const errorEl = $("radar-error");
  const emptyEl = $("radar-empty");
  const contentEl = $("radar-content");
  const metaBadge = $("radar-meta-badge");

  if (loadingEl) loadingEl.classList.add("hidden");
  if (errorEl) errorEl.classList.add("hidden");

  const data = state.radarData;
  if (!data) return;

  const s = data.summary || {};
  const hasAnything =
    (s.studied_tickers || 0) > 0 ||
    (data.rich_options && data.rich_options.length > 0) ||
    (data.cheap_options && data.cheap_options.length > 0) ||
    (data.recent_scorecard && data.recent_scorecard.length > 0);

  if (metaBadge) {
    const studiedCount = s.studied_tickers || 0;
    if (data.warming_up) {
      metaBadge.textContent =
        studiedCount > 0
          ? t("radar.meta_warming", { studied: studiedCount })
          : t("radar.meta_warming_empty");
    } else {
      metaBadge.textContent = t("radar.meta_ready", {
        studied: studiedCount,
        asOf: data.as_of || "—",
      });
    }
  }

  if (!hasAnything) {
    if (contentEl) contentEl.classList.add("hidden");
    if (emptyEl) emptyEl.classList.remove("hidden");
    syncTopbarCardActions();
    return;
  }

  if (emptyEl) emptyEl.classList.add("hidden");
  if (contentEl) contentEl.classList.remove("hidden");

  const richItems = Array.isArray(data.rich_options) ? data.rich_options : [];
  const cheapItems = Array.isArray(data.cheap_options) ? data.cheap_options : [];
  const allEdgeItems = [...richItems, ...cheapItems];
  const globalMaxMove = Math.max(
    1,
    ...allEdgeItems.map((it) => Math.max(Number(it.implied_move_pct) || 0, Number(it.avg_realized_move_pct) || 0))
  );

  // KPI strip
  const isExpandedEmptyWindow =
    Boolean(data.window_fallback) && data.window_days > 0 && (s.upcoming_in_window ?? 0) === 0;
  if (isExpandedEmptyWindow) {
    const validDays = allEdgeItems
      .map((it) => (isFiniteNum(it.days_until_earnings) && Number(it.days_until_earnings) >= 0 ? Number(it.days_until_earnings) : null))
      .filter((d) => d !== null);
    const nearestDays = validDays.length ? Math.min(...validDays) : null;
    if ($("radar-kpi-upcoming")) {
      $("radar-kpi-upcoming").textContent = nearestDays !== null ? formatDaysChip(nearestDays) : "0";
    }
    if ($("radar-kpi-upcoming-sub")) {
      $("radar-kpi-upcoming-sub").textContent = t("radar.kpi_upcoming_sub_next", { d: data.window_days });
    }
    if ($("radar-kpi-split-sub")) {
      $("radar-kpi-split-sub").textContent = t("radar.kpi_split_sub_expanded");
    }
  } else {
    if ($("radar-kpi-upcoming")) $("radar-kpi-upcoming").textContent = String(s.upcoming_in_window ?? 0);
    if ($("radar-kpi-upcoming-sub")) {
      $("radar-kpi-upcoming-sub").textContent =
        data.window_days > 0
          ? t("radar.kpi_upcoming_sub_win", { d: data.window_days })
          : t("radar.kpi_upcoming_sub_all");
    }
    if ($("radar-kpi-split-sub")) {
      $("radar-kpi-split-sub").textContent = t("radar.kpi_split_sub");
    }
  }
  if ($("radar-kpi-split")) {
    $("radar-kpi-split").textContent = `${s.rich_count ?? 0} / ${s.cheap_count ?? 0}`;
  }
  if ($("radar-kpi-ratio")) {
    $("radar-kpi-ratio").textContent = isFiniteNum(s.avg_move_ratio) ? `${Number(s.avg_move_ratio).toFixed(2)}×` : "—";
  }
  if ($("radar-kpi-exceed")) {
    $("radar-kpi-exceed").textContent = isFiniteNum(s.exceeded_rate_pct) ? `${Math.round(s.exceeded_rate_pct)}%` : "—";
  }

  // Fallback note for narrow window
  const fbNote = $("radar-window-fallback-note");
  if (fbNote) {
    if (data.window_fallback && data.window_days > 0) {
      fbNote.textContent = t("radar.window_fallback_note", { d: data.window_days });
      fbNote.classList.remove("hidden");
    } else {
      fbNote.classList.add("hidden");
    }
  }

  // Macro Pulse
  renderMacroPulse(data.macro_pulse, data.upcoming_macro);

  // Rich & Cheap Anomalies (shared scale dense tables)
  const richTotal = isFiniteNum(s.rich_count) ? Number(s.rich_count) : richItems.length;
  const cheapTotal = isFiniteNum(s.cheap_count) ? Number(s.cheap_count) : cheapItems.length;
  const activeWin = Number(data.window_days ?? state.radarWindowDays ?? 0);
  if ($("radar-rich-count")) {
    $("radar-rich-count").textContent =
      richTotal > richItems.length ? `${richItems.length} / ${richTotal}` : String(richItems.length);
  }
  if ($("radar-cheap-count")) {
    $("radar-cheap-count").textContent =
      cheapTotal > cheapItems.length ? `${cheapItems.length} / ${cheapTotal}` : String(cheapItems.length);
  }

  const richList = $("radar-rich-list");
  if (richList) {
    richList.innerHTML = renderAnomalyList(richItems, "rich", globalMaxMove, activeWin);
    richList.querySelectorAll(".radar-edge-row").forEach((btn) => {
      btn.addEventListener("click", () => openTickerStudy(btn.dataset.ticker));
    });
    richList.querySelectorAll(".radar-empty-expand-btn").forEach((btn) => {
      btn.addEventListener("click", () => setRadarWindow(Number(btn.dataset.expandWindow)));
    });
  }

  const cheapList = $("radar-cheap-list");
  if (cheapList) {
    cheapList.innerHTML = renderAnomalyList(cheapItems, "cheap", globalMaxMove, activeWin);
    cheapList.querySelectorAll(".radar-edge-row").forEach((btn) => {
      btn.addEventListener("click", () => openTickerStudy(btn.dataset.ticker));
    });
    cheapList.querySelectorAll(".radar-empty-expand-btn").forEach((btn) => {
      btn.addEventListener("click", () => setRadarWindow(Number(btn.dataset.expandWindow)));
    });
  }

  // Streaks
  const streaksSection = $("radar-streaks-section");
  const streaksGrid = $("radar-streaks-grid");
  if (streaksGrid && streaksSection) {
    const streaks = Array.isArray(data.streaks) ? data.streaks : [];
    if (streaks.length) {
      streaksSection.classList.remove("hidden");
      streaksGrid.innerHTML = streaks.map(renderStreakCard).join("");
      streaksGrid.querySelectorAll(".radar-streak-card").forEach((btn) => {
        btn.addEventListener("click", () => openTickerStudy(btn.dataset.ticker));
      });
    } else {
      streaksSection.classList.add("hidden");
      streaksGrid.innerHTML = "";
    }
  }

  // Scorecard
  syncRadarControls();
  renderScorecardTable();
  syncTopbarCardActions();
}
