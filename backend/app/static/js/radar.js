/* Catalyst Radar — Daily Options Pricing Anomalies, Streaks, Macro Pulse & Post-Earnings Scorecard */

import { t, tGapBehavior, tSector, tValuation } from "./i18n.js";
import { navigateToTab, openEarningsTicker } from "./nav.js";
import { $, state } from "./state.js";
import { syncUrlState } from "./url.js";
import { escapeHtml, fmtAbsPm, fmtPctInt, fmtSigned, isFiniteNum, logoUrl, signClass } from "./utils.js";

let radarAbortController = null;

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
    import("./macro.js").then((mod) => {
      mod.loadMacroUpcoming();
      mod.syncMacroControls();
      mod.loadMacroReport();
    });
  } else {
    import("./macro.js").then((mod) => {
      mod.syncMacroControls();
      mod.loadMacroReport();
    });
  }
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
  document.querySelectorAll("#radar-scorecard-filters .filter-pill").forEach((btn) => {
    const active = (btn.dataset.scFilter || "all") === state.radarScorecardFilter;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
  });
}

export async function loadRadar(force = false) {
  if (radarAbortController) {
    radarAbortController.abort();
  }
  radarAbortController = new AbortController();

  const loadingEl = $("radar-loading");
  const errorEl = $("radar-error");
  const emptyEl = $("radar-empty");
  const contentEl = $("radar-content");
  const metaBadge = $("radar-meta-badge");

  if (!state.radarData || force) {
    if (loadingEl) loadingEl.classList.remove("hidden");
    if (contentEl) contentEl.classList.add("hidden");
  }
  if (errorEl) errorEl.classList.add("hidden");
  if (emptyEl) emptyEl.classList.add("hidden");
  if (metaBadge) metaBadge.textContent = t("radar.meta_loading");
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
    const data = await resp.json();
    state.radarData = data;
    state.radarLoadedOnce = true;
    renderRadar();
  } catch (err) {
    if (err && err.name === "AbortError") return;
    if (loadingEl) loadingEl.classList.add("hidden");
    if (contentEl) contentEl.classList.add("hidden");
    if (errorEl) {
      const msgEl = $("radar-error-text");
      if (msgEl) msgEl.textContent = t("radar.err_desc");
      errorEl.classList.remove("hidden");
    }
    if (metaBadge) metaBadge.textContent = t("radar.meta_error");
  } finally {
    state.radarLoading = false;
  }
}

function renderAnomalyRow(item, kind) {
  const imp = Number(item.implied_move_pct) || 0;
  const real = Number(item.avg_realized_move_pct) || 0;
  const maxVal = Math.max(imp, real, 1);
  const impW = Math.min(100, Math.round((imp / maxVal) * 100));
  const realW = Math.min(100, Math.round((real / maxVal) * 100));
  const prem = Number(item.premium_pct) || 0;
  const premStr = `${prem > 0 ? "+" : ""}${prem.toFixed(0)}%`;
  const isRich = kind === "rich";
  const badgeCls = isRich ? "radar-pill-rich" : "radar-pill-cheap";
  const valLabel = tValuation(item.valuation_vs_history, true);
  const daysChip = item.days_until_earnings !== null && item.days_until_earnings !== undefined
    ? formatDaysChip(item.days_until_earnings)
    : "—";
  const compName = item.company_name ? item.company_name : tSector(item.sector);
  const exceedStr = isFiniteNum(item.exceed_rate_pct) ? `${Math.round(item.exceed_rate_pct)}%` : "—";
  const ivStr = isFiniteNum(item.atm_iv_pct) ? `${Number(item.atm_iv_pct).toFixed(0)}%` : "—";

  return `
    <button type="button" class="radar-edge-row" data-ticker="${escapeHtml(item.ticker)}">
      <div class="radar-edge-top">
        <div class="radar-edge-id">
          <img class="ticker-logo-sm" src="${escapeHtml(logoUrl(item.ticker))}" alt="" width="24" height="24" loading="lazy" />
          <div class="radar-edge-names">
            <div class="radar-edge-sym-line">
              <span class="radar-sym mono">${escapeHtml(item.ticker)}</span>
              <span class="radar-date-chip mono">${escapeHtml(daysChip)}</span>
              ${item.next_earnings_date ? `<span class="radar-sub-date mono">${escapeHtml(formatShortDate(item.next_earnings_date))}</span>` : ""}
            </div>
            <span class="radar-comp">${escapeHtml(compName)}</span>
          </div>
        </div>
        <div class="radar-edge-right">
          <span class="radar-prem-badge mono ${badgeCls}">${escapeHtml(premStr)}</span>
          <span class="radar-val-tag ${badgeCls}">${escapeHtml(valLabel)}</span>
        </div>
      </div>
      <div class="radar-bars">
        <div class="radar-bar-line">
          <span class="radar-bar-lbl">${escapeHtml(t("radar.implied"))}</span>
          <div class="radar-bar-track"><div class="radar-bar-fill ${isRich ? "fill-rich" : "fill-cheap"}" style="width:${impW}%"></div></div>
          <span class="radar-bar-num mono">±${imp.toFixed(1)}%</span>
        </div>
        <div class="radar-bar-line">
          <span class="radar-bar-lbl">${escapeHtml(t("radar.realized"))}</span>
          <div class="radar-bar-track"><div class="radar-bar-fill fill-ref" style="width:${realW}%"></div></div>
          <span class="radar-bar-num mono">±${real.toFixed(1)}%</span>
        </div>
      </div>
      <div class="radar-edge-foot mono">
        <span>${escapeHtml(t("radar.iv_short"))}: ${escapeHtml(ivStr)}</span>
        <span>${escapeHtml(t("radar.exceed_short"))}: ${escapeHtml(exceedStr)}</span>
        <span>${escapeHtml(item.is_pure_implied ? t("radar.pure_tag") : t("radar.expiry_tag"))}</span>
      </div>
    </button>
  `;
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
  const vixBadge = isFiniteNum(pulse.current_vix)
    ? `${t("radar.vix_now", { val: Number(pulse.current_vix).toFixed(1) })} · ${regimeLabel}${pulse.vix_regime_range ? ` (${pulse.vix_regime_range})` : ""}`
    : t("radar.vix_pending");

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
      return `
        <button type="button" class="radar-macro-pill ${activeCls}" data-macro-event="${escapeHtml(ev.event_type)}">
          <span class="mono radar-macro-pill-ev">${escapeHtml(ev.event_type)}</span>
          <span class="mono radar-macro-pill-dt">${escapeHtml(formatShortDate(ev.release_date))}</span>
          <span class="mono radar-macro-pill-cd">${escapeHtml(formatDaysChip(ev.days_until))}</span>
        </button>
      `;
    })
    .join("");

  card.innerHTML = `
    <div class="radar-macro-left">
      <div class="radar-macro-eyebrow">
        <span class="radar-kicker">${escapeHtml(t("radar.macro_kicker"))}</span>
        <span class="radar-vix-chip mono">${escapeHtml(vixBadge)}</span>
      </div>
      <div class="radar-macro-head">
        <span class="radar-macro-title">${escapeHtml(pulse.event_type)} — ${escapeHtml(pulse.event_name)}</span>
        <span class="radar-countdown-pill mono">${escapeHtml(formatDaysChip(pulse.days_until))} · ${escapeHtml(pulse.release_time_et)}</span>
      </div>
      ${statsHtml}
    </div>
    <div class="radar-macro-right">
      <div class="radar-macro-pills">${pillsHtml}</div>
      <button type="button" class="radar-btn radar-macro-cta" data-macro-event="${escapeHtml(pulse.event_type)}">
        ${escapeHtml(t("radar.macro_cta", { event: pulse.event_type }))} →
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

  const upcomingChip =
    st.days_until_earnings !== null && st.days_until_earnings !== undefined && st.days_until_earnings >= 0
      ? `<span class="radar-date-chip mono">${escapeHtml(formatDaysChip(st.days_until_earnings))}</span>`
      : "";

  return `
    <button type="button" class="radar-streak-card ${toneCls}" data-ticker="${escapeHtml(st.ticker)}">
      <div class="radar-streak-top">
        <div class="radar-edge-id">
          <img class="ticker-logo-sm" src="${escapeHtml(logoUrl(st.ticker))}" alt="" width="22" height="22" loading="lazy" />
          <span class="radar-sym mono">${escapeHtml(st.ticker)}</span>
        </div>
        ${upcomingChip}
      </div>
      <div class="radar-streak-badge mono">${escapeHtml(badgeText)}</div>
      <div class="radar-streak-desc">${escapeHtml(desc)}</div>
      <div class="radar-streak-meta mono">
        <span>${escapeHtml(tSector(st.sector))}</span>
        ${isFiniteNum(st.avg_realized_move_pct) ? `<span>±${Number(st.avg_realized_move_pct).toFixed(1)}%</span>` : ""}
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
      const verdictLbl = t(`radar.verdict.${it.verdict || "n_a"}`);
      const epsStr = isFiniteNum(it.eps_surprise_pct) ? fmtSigned(it.eps_surprise_pct, 1) : "—";
      const d5Str = isFiniteNum(it.drift_5d_pct) ? fmtSigned(it.drift_5d_pct, 1) : "—";

      return `
        <tr class="radar-sc-row" data-ticker="${escapeHtml(it.ticker)}" tabindex="0" role="button">
          <td>
            <div class="radar-sc-ticker">
              <img class="ticker-logo-sm" src="${escapeHtml(logoUrl(it.ticker))}" alt="" width="20" height="20" loading="lazy" />
              <div class="radar-sc-names">
                <span class="radar-sym mono">${escapeHtml(it.ticker)}</span>
                <span class="radar-sc-sub">${escapeHtml(it.company_name || tSector(it.sector))}</span>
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
          <td><span class="radar-verdict-badge ${verdictCls}">${escapeHtml(verdictLbl)}</span></td>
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
    metaBadge.textContent = t("radar.meta_ready", {
      studied: s.studied_tickers || 0,
      asOf: data.as_of || "—",
    });
  }

  if (!hasAnything) {
    if (contentEl) contentEl.classList.add("hidden");
    if (emptyEl) emptyEl.classList.remove("hidden");
    return;
  }

  if (emptyEl) emptyEl.classList.add("hidden");
  if (contentEl) contentEl.classList.remove("hidden");

  // KPI strip
  if ($("radar-kpi-upcoming")) $("radar-kpi-upcoming").textContent = String(s.upcoming_in_window ?? 0);
  if ($("radar-kpi-upcoming-sub")) {
    $("radar-kpi-upcoming-sub").textContent =
      data.window_days > 0
        ? t("radar.kpi_upcoming_sub_win", { d: data.window_days })
        : t("radar.kpi_upcoming_sub_all");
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

  // Rich & Cheap Anomalies
  const richList = $("radar-rich-list");
  if (richList) {
    const items = Array.isArray(data.rich_options) ? data.rich_options : [];
    richList.innerHTML = items.length
      ? items.map((it) => renderAnomalyRow(it, "rich")).join("")
      : `<div class="radar-list-empty">${escapeHtml(t("radar.rich_empty"))}</div>`;
    richList.querySelectorAll(".radar-edge-row").forEach((btn) => {
      btn.addEventListener("click", () => openTickerStudy(btn.dataset.ticker));
    });
  }

  const cheapList = $("radar-cheap-list");
  if (cheapList) {
    const items = Array.isArray(data.cheap_options) ? data.cheap_options : [];
    cheapList.innerHTML = items.length
      ? items.map((it) => renderAnomalyRow(it, "cheap")).join("")
      : `<div class="radar-list-empty">${escapeHtml(t("radar.cheap_empty"))}</div>`;
    cheapList.querySelectorAll(".radar-edge-row").forEach((btn) => {
      btn.addEventListener("click", () => openTickerStudy(btn.dataset.ticker));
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
}
