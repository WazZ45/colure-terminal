/* Catalyst Terminal — Macro Catalysts Workspace */

import { syncTopbarCardActions } from "./cards.js";
import { bindChartBarInteractions, renderGaugeBar, renderSparklineSvg, renderSplitGaugeBar } from "./charts.js";
import { VALID_MACRO_ASSETS } from "./constants.js";
import { markApiOnline } from "./health.js";
import { t, tApiError } from "./i18n.js";
import { $, state } from "./state.js";
import { getChartPalette } from "./theme.js";
import { syncUrlState } from "./url.js";
import { classifyVixRegime, escapeHtml, fmtCountdown, fmtDateShort, fmtNum, fmtPctInt, isFiniteNum, shortQuarter, showToast } from "./utils.js";

// --- Macro Catalysts Workspace ---
let macroAbortController = null;

let macroRequestSeq = 0;

export async function loadMacroUpcoming(windowMode = null) {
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
    state.macroUpcomingCache = { mode, queryDays, isNextOnly, rawItems };
    renderMacroUpcomingFromCache();
  } catch {
    listEl.innerHTML = `
      <div class="empty-mini">
        <span>${escapeHtml(t("rail.unavail_macro"))}</span>
        <button type="button" class="btn btn-ghost btn-xs macro-upcoming-retry-btn">${escapeHtml(t("common.retry"))}</button>
      </div>
    `;
    const retryBtn = listEl.querySelector(".macro-upcoming-retry-btn");
    if (retryBtn) {
      retryBtn.addEventListener("click", () => loadMacroUpcoming(mode));
    }
  }
}

export function renderMacroUpcomingFromCache() {
  const cached = state.macroUpcomingCache;
  if (!cached) return;
  const { queryDays, isNextOnly, rawItems } = cached;
  const listEl = $("macro-upcoming-list");
  if (!listEl) return;

  const groupsByType = new Map();
  rawItems.forEach((item) => {
    const evType = String(item.event_type || item.event || "MACRO").toUpperCase();
    if (!groupsByType.has(evType)) groupsByType.set(evType, []);
    groupsByType.get(evType).push(item);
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

  const modeLbl = isNextOnly ? t("rail.window.next") : t(`rail.window.${queryDays}`) || `${queryDays}D`;
  const totalCount = isNextOnly ? groups.length : rawItems.length;
  $("macro-upcoming-meta").textContent =
    !isNextOnly && groups.length > 0 && totalCount > groups.length
      ? t("macro.upcoming_meta_grouped", { mode: modeLbl, types: groups.length, count: totalCount })
      : t("macro.upcoming_meta", { mode: modeLbl, count: totalCount });
  if (!groups.length) {
    listEl.innerHTML = `<div class="empty-mini">${escapeHtml(t("macro.upcoming_empty", { mode: modeLbl }))}</div>`;
    return;
  }

  listEl.innerHTML = groups
    .map(({ evType, primary, extra }) => {
      const evDateRaw = primary.event_date || primary.date || "";
      const evDate = fmtDateShort(evDateRaw, t("common.tbd"));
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
      }${hasExtra ? t("macro.more_in_window", { count: extra.length }) : ""}`;

      const chevHtml = hasExtra
        ? '<span class="macro-chev" aria-hidden="true"><svg width="12" height="12" viewBox="0 0 12 12" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M3 4.5L6 7.5L9 4.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg></span>'
        : '<span class="macro-chev" aria-hidden="true"></span>';

      const extraHtml = hasExtra
        ? `<div class="macro-sublist">${extra
            .map((ex) => {
              const exDateFmt = fmtDateShort(ex.event_date, t("common.tbd"));
              return `
                <div class="macro-subrow" title="${escapeHtml(
                  `${ex.event_name || evType} · ${exDateFmt} ${ex.release_time_et || ""} ET`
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
}

export function syncMacroControls() {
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
      customPill.title = t("macro.custom_pill_title", { asset: state.macroAsset });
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

export async function loadMacroReport() {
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
      $("macro-empty-title").textContent = t("macro.empty.not_found_title");
    } else if (status === 400 || status === 422) {
      $("macro-empty-title").textContent = t("macro.empty.invalid_title");
    } else {
      $("macro-empty-title").textContent = t("macro.empty.title");
    }
    const descEl = $("macro-empty-desc");
    if (descEl) {
      if (status === 404) {
        descEl.textContent = t("macro.empty.not_found_desc", { asset: state.macroAsset });
      } else if (status === 400 || status === 422) {
        descEl.textContent = t("macro.empty.invalid_desc", {
          event: state.macroEvent,
          asset: state.macroAsset,
          detail: err && err.message ? tApiError(err.message) : t("macro.empty.vix_hint"),
        });
      } else {
        descEl.textContent = t("macro.empty.generic_desc", {
          event: state.macroEvent,
          asset: state.macroAsset,
          detail: err && err.message ? tApiError(err.message) : "",
        });
      }
    }
    $("macro-empty").classList.remove("hidden");
    showToast(t("toast.macro_load_err", { event: state.macroEvent, asset: state.macroAsset }), "error");
  }
}

export function fmtMacroVal(val, isBps, { signed = true, arrow = false, absPm = false } = {}) {
  if (!isFiniteNum(val)) return t("common.na");
  const num = Number(val);
  const dec = isBps ? 1 : 2;
  const unit = isBps ? " bps" : "%";
  if (absPm) return `±${Math.abs(num).toFixed(dec)}${unit}`;
  const sign = signed && num > 0 ? "+" : "";
  const arr = arrow ? (num > 0 ? "▲ " : num < 0 ? "▼ " : "") : "";
  return `${arr}${sign}${num.toFixed(dec)}${unit}`;
}

export function macroSignClass(val) {
  if (!isFiniteNum(val)) return "";
  const num = Number(val);
  return num > 0 ? "pos" : num < 0 ? "neg" : "";
}

export function renderMacroReport(data) {
  const s = data.summary || {};
  const events = Array.isArray(data.events) ? data.events : Array.isArray(data.reactions) ? data.reactions : [];
  const isBps = String(data.unit || "").toLowerCase() === "bps" || state.macroAsset === "US10Y";

  $("macro-kpi-count").textContent = String(s.events_analyzed ?? events.length);
  $("macro-kpi-asof").textContent = data.as_of ? t("common.as_of", { date: fmtDateShort(data.as_of) }) : "--";
  const vMin = $("macro-vix-min").value.trim();
  const vMax = $("macro-vix-max").value.trim();
  $("macro-kpi-filter").textContent = vMin || vMax ? `T-1 VIX: ${vMin || "0"}–${vMax || "∞"}` : t("macro.kpi.all_vix");

  if ($("macro-kpi-abs-lbl")) $("macro-kpi-abs-lbl").textContent = isBps ? t("macro.kpi.abs_yield") : t("macro.kpi.abs_move");
  if ($("macro-kpi-abs-tag")) $("macro-kpi-abs-tag").textContent = isBps ? t("macro.kpi.abs_tag_bps") : t("macro.kpi.abs_tag_move");
  if ($("macro-kpi-avg-lbl")) $("macro-kpi-avg-lbl").textContent = isBps ? t("macro.kpi.avg_yield") : t("macro.kpi.avg_move");
  if ($("macro-kpi-up-sub")) {
    $("macro-kpi-up-sub").textContent = isBps ? t("macro.kpi.sub_yield") : t("macro.kpi.sub_move");
  }
  if ($("macro-kpi-drift-lbl")) $("macro-kpi-drift-lbl").textContent = isBps ? t("macro.kpi.drift_yield") : t("macro.kpi.drift");
  if ($("macro-th-day1-lbl")) $("macro-th-day1-lbl").textContent = isBps ? t("macro.th.day1_bps") : t("macro.th.day1_move");
  if ($("macro-th-drift5-lbl")) $("macro-th-drift5-lbl").textContent = isBps ? t("macro.th.drift5_bps") : t("macro.th.drift5_move");

  $("macro-kpi-abs").textContent = fmtMacroVal(s.avg_abs_move_pct, isBps, { absPm: true });
  $("macro-kpi-median").textContent = t("macro.kpi.median", {
    val: fmtMacroVal(s.median_move_pct, isBps, { signed: true }),
  });

  const avgEl = $("macro-kpi-avg");
  avgEl.textContent = fmtMacroVal(s.avg_move_pct, isBps, { signed: true, arrow: true });
  avgEl.className = `metric-val mono ${macroSignClass(s.avg_move_pct, isBps)}`;
  $("macro-kpi-up").textContent = isBps
    ? t("macro.kpi.yields_up", { val: fmtPctInt(s.up_rate_pct) })
    : t("macro.kpi.up", { val: fmtPctInt(s.up_rate_pct) });

  const driftEl = $("macro-kpi-drift");
  driftEl.textContent = fmtMacroVal(s.avg_drift_5d_pct, isBps, { signed: true, arrow: true });
  driftEl.className = `metric-val mono ${macroSignClass(s.avg_drift_5d_pct, isBps)}`;
  $("macro-kpi-asset").textContent = `${state.macroAsset} · ${state.macroEvent}`;

  const FRED_SHORT_NAMES = {
    CPIAUCSL: "CPI",
    CPILFESL: "Core CPI",
    PCEPI: "PCE",
    PCEPILFE: "Core PCE",
    PAYEMS: "NFP",
    UNRATE: "Unemp",
    DFF: "FFR",
    FEDFUNDS: "FFR",
    DGS10: "10Y",
    DGS2: "2Y",
  };
  const fredMap = data.latest_fred_values || {};
  const fredEntries = Object.entries(fredMap).filter(([, v]) => isFiniteNum(v));
  const fredCompact = fredEntries.slice(0, 3).map(([k, v]) => {
    const num = Number(v);
    const shortK = FRED_SHORT_NAMES[k] || k;
    const dec = Math.abs(num) >= 100 ? 1 : 2;
    return `${shortK} ${num.toFixed(dec)}`;
  });
  const fredFull = fredEntries.map(([k, v]) => `${k} ${Number(v).toFixed(2)}`);
  const fredEl = $("macro-kpi-fred");
  if (fredEl) {
    fredEl.textContent = fredCompact.length ? fredCompact.join(" · ") : t("macro.kpi.drift_sub");
    fredEl.title = fredFull.length ? fredFull.join(" · ") : "";
  }

  $("macro-chart-title").textContent = isBps
    ? t("macro.chart.title_yield", { event: state.macroEvent, asset: state.macroAsset })
    : t("macro.chart.title_move", { event: state.macroEvent, asset: state.macroAsset });
  const shownCount = Math.min(events.length, 16);
  const countLabel =
    events.length > shownCount
      ? t("macro.chart.sub_latest", { shown: shownCount, total: events.length })
      : t("macro.chart.sub_all", { total: events.length });
  $("macro-chart-sub").textContent = `${countLabel}${
    isBps ? t("macro.chart.sub_10y") : ""
  }${data.fred_series ? ` · FRED ${data.fred_series}` : ""}`;

  // BoardUI Micro-Charts inside the 4 Macro KPI Cards
  const pal = getChartPalette();
  const macroAsc = [...events].reverse().slice(-16);
  const sparkMacroSplit = $("spark-macro-split");
  if (sparkMacroSplit) {
    sparkMacroSplit.innerHTML = renderSplitGaugeBar(s.up_rate_pct);
  }
  const sparkMacroAbs = $("spark-macro-abs");
  if (sparkMacroAbs) {
    const macroAbsSeries = macroAsc.map((e) => Math.abs(Number(e.day1_move_pct))).filter(isFiniteNum);
    sparkMacroAbs.innerHTML = renderSparklineSvg(macroAbsSeries, { stroke: pal.amber });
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
    const driftStroke = isFiniteNum(s.avg_drift_5d_pct) && Number(s.avg_drift_5d_pct) < 0 ? pal.neg : pal.pos;
    sparkMacroDrift.innerHTML = renderSparklineSvg(driftSeries, { stroke: driftStroke, zeroLine: true });
  }

  renderMacroChart(events, isBps);
  renderMacroTable(events, isBps);
}

const MACRO_STR_SORT_KEYS = new Set(["event_date", "reaction_date"]);

function sortMacroEvents(events) {
  const key = state.macroTableSortKey || "event_date";
  const dir = state.macroTableSortDir === "asc" ? 1 : -1;
  return [...events].sort((a, b) => {
    const va = a[key];
    const vb = b[key];
    const aEmpty = va === null || va === undefined || va === "";
    const bEmpty = vb === null || vb === undefined || vb === "";
    if (aEmpty && bEmpty) return 0;
    if (aEmpty) return 1;
    if (bEmpty) return -1;
    if (MACRO_STR_SORT_KEYS.has(key)) {
      return String(va).localeCompare(String(vb)) * dir;
    }
    return (Number(va) - Number(vb)) * dir;
  });
}

function updateMacroTableSortHeaders() {
  document.querySelectorAll("#macro-table thead th.sortable").forEach((th) => {
    const active = th.dataset.sort === state.macroTableSortKey;
    th.classList.toggle("sort-active", active);
    th.setAttribute("aria-sort", active ? (state.macroTableSortDir === "asc" ? "ascending" : "descending") : "none");
    const ind = th.querySelector(".sort-ind");
    if (ind) {
      ind.textContent = active ? (state.macroTableSortDir === "asc" ? "▲" : "▼") : "";
    }
  });
}

export function renderMacroTable(events, isBps = false) {
  updateMacroTableSortHeaders();
  const tbody = $("macro-tbody");
  if (!tbody) return;
  const sorted = sortMacroEvents(events);
  tbody.innerHTML = sorted.length
    ? sorted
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
    : `<tr><td colspan="6" class="table-empty-cell">${escapeHtml(t("macro.table.empty"))}</td></tr>`;
}

export function bindMacroTableSort() {
  document.querySelectorAll("#macro-table thead th.sortable").forEach((th) => {
    const toggle = () => {
      const sortKey = th.dataset.sort;
      if (!sortKey) return;
      if (state.macroTableSortKey === sortKey) {
        state.macroTableSortDir = state.macroTableSortDir === "asc" ? "desc" : "asc";
      } else {
        state.macroTableSortKey = sortKey;
        state.macroTableSortDir = "desc";
      }
      const data = state.currentMacroReport;
      if (!data) return;
      const events = Array.isArray(data.events) ? data.events : Array.isArray(data.reactions) ? data.reactions : [];
      const isBps = String(data.unit || "").toLowerCase() === "bps" || state.macroAsset === "US10Y";
      renderMacroTable(events, isBps);
    };
    th.addEventListener("click", toggle);
    th.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        toggle();
      }
    });
  });
}

export function renderMacroChart(eventsDesc, isBps = false) {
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
    container.innerHTML = `<svg viewBox="0 0 ${width} ${height}"><text x="${width / 2}" y="${height / 2}" text-anchor="middle" fill="#5C6470" font-size="12">${escapeHtml(t("macro.chart.empty"))}</text></svg>`;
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

  const pal = getChartPalette();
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
        isZero ? pal.zeroLine : pal.grid
      }" stroke-width="${isZero ? 1.2 : 1}" />`
    );
    parts.push(
      `<text x="${padL - 7}" y="${(yy + 3.5).toFixed(1)}" text-anchor="end" fill="${pal.axisText}" font-size="10" font-family="IBM Plex Mono, Consolas, monospace">${tickLabel}</text>`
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
    const fill = isPos ? pal.pos : pal.neg;
    const animCls = isPos ? "bar-anim-up" : "bar-anim-down";
    const delayMs = Math.min(i * 16, 200);
    const slotLeft = padL + i * slotW;
    const barAria = `${state.macroEvent} ${fmtDateShort(ev.event_date)} ${state.macroAsset}: ${fmtMacroVal(v, isBps, { signed: true })}`;

    parts.push(
      `<rect class="bar-slot-hit" data-idx="${i}" x="${slotLeft.toFixed(1)}" y="${padT}" width="${slotW.toFixed(1)}" height="${plotH.toFixed(1)}" />`
    );
    parts.push(
      `<rect class="bar-hit ${animCls}" style="--bar-delay:${delayMs}ms" data-idx="${i}" data-cx="${cx.toFixed(1)}" tabindex="0" role="button" aria-label="${escapeHtml(
        barAria
      )}" x="${(cx - barW / 2).toFixed(1)}" y="${by.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="5" fill="${fill}" fill-opacity="0.9" />`
    );

    let lblY = isPos ? by - 6 : by + bh + 12;
    lblY = Math.max(12, Math.min(height - padB + 4, lblY));
    const barLbl = isBps
      ? `${v >= 0 ? "+" : ""}${Math.abs(v) >= 10 ? v.toFixed(0) : v.toFixed(1)} bps`
      : `${v >= 0 ? "+" : ""}${v.toFixed(1)}%`;
    parts.push(
      `<text class="bar-val-anim" x="${cx.toFixed(1)}" y="${lblY.toFixed(1)}" text-anchor="middle" fill="${fill}" font-size="9" font-weight="700" font-family="IBM Plex Mono, Consolas, monospace" style="--bar-delay:${delayMs}ms;paint-order:stroke;stroke:${pal.valStroke};stroke-width:3px;stroke-linejoin:round;pointer-events:none;">${barLbl}</text>`
    );

    if (events.length <= 16 || i % 2 === 0) {
      parts.push(
        `<text x="${cx.toFixed(1)}" y="${height - 10}" text-anchor="middle" fill="${pal.xText}" font-size="9.5" font-family="Plus Jakarta Sans, IBM Plex Sans, Helvetica Neue, Arial, sans-serif">${escapeHtml(shortQuarter(ev.event_date))}</text>`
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
      const cmpLabel = consVal !== null ? t("macro.chart.tt_act_cons") : prevVal !== null ? t("macro.chart.tt_act_prev") : t("macro.chart.tt_release_val");
      const cmpRight =
        consVal !== null
          ? `${Number(actualVal).toFixed(2)} / ${Number(consVal).toFixed(2)}`
          : prevVal !== null
          ? `${Number(actualVal).toFixed(2)} / ${Number(prevVal).toFixed(2)}`
          : Number(actualVal).toFixed(2);
      macroRowHtml = `<div class="tt-row"><span>${escapeHtml(cmpLabel)}</span><span class="mono">${escapeHtml(cmpRight)}</span></div>`;
    }

    const regime = classifyVixRegime(ev.vix_prior_close);
    const vixRowHtml = isFiniteNum(ev.vix_prior_close)
      ? `<div class="tt-row"><span>T-1 VIX</span><span class="mono">${fmtNum(ev.vix_prior_close, 2)}${
          regime ? `<span class="tt-badge ${regime.cls}">${escapeHtml(regime.label)}</span>` : ""
        }</span></div>`
      : "";

    return `
      <div class="tt-head mono">
        <span>${escapeHtml(fmtDateShort(ev.event_date))}</span>
        <span class="tt-head-sub">${escapeHtml(state.macroEvent)}</span>
      </div>
      <div class="tt-primary">
        <span class="tt-primary-lbl">${escapeHtml(
          isBps
            ? t("macro.chart.tt_yield", { asset: state.macroAsset })
            : t("macro.chart.tt_move", { asset: state.macroAsset })
        )}</span>
        <span class="tt-primary-val mono ${macroSignClass(ev.day1_move_pct, isBps)}">${fmtMacroVal(ev.day1_move_pct, isBps, { signed: true })}</span>
      </div>
      <div class="tt-row"><span>${escapeHtml(isBps ? t("macro.chart.tt_drift_yield") : t("macro.chart.tt_drift"))}</span><span class="mono ${macroSignClass(ev.drift_5d_pct, isBps)}">${fmtMacroVal(ev.drift_5d_pct, isBps, { signed: true })}</span></div>
      ${macroRowHtml}
      ${vixRowHtml}
    `;
  });
}
