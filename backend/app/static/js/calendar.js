/* Colure — Market-Wide Bento Catalyst Calendar (Month & Week + Day Inspector) */

import { DEFAULT_WATCH_TICKERS } from "./constants.js";
import { markApiOnline } from "./health.js";
import { getLang, t } from "./i18n.js";
import { exportCalendarEventIcs } from "./ics.js";
import { loadMacroReport, loadMacroUpcoming, syncMacroControls } from "./macro.js";
import { navigateToTab, openEarningsTicker } from "./nav.js";
import { $, state } from "./state.js";
import { syncUrlState } from "./url.js";
import { escapeHtml, fmtCompanyName, fmtCountdown, fmtDateShort, fmtUsdMillionsCompact, isFiniteNum, logoUrl, showToast } from "./utils.js";

const FULL_MONTHS = {
  en: ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"],
  tr: ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"],
};

const WEEKDAYS_SHORT = {
  en: ["Mon", "Tue", "Wed", "Thu", "Fri"],
  tr: ["Pzt", "Sal", "Çar", "Per", "Cum"],
};

let calRequestSeq = 0;

function toIsoDate(d) {
  const y = d.getUTCFullYear();
  const m = String(d.getUTCMonth() + 1).padStart(2, "0");
  const day = String(d.getUTCDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function parseIsoDate(iso) {
  if (!iso || !/^\d{4}-\d{2}-\d{2}$/.test(iso)) {
    const now = new Date();
    return new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()));
  }
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d));
}

function getTodayIso() {
  try {
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).formatToParts(new Date());
    const y = parts.find((p) => p.type === "year")?.value;
    const m = parts.find((p) => p.type === "month")?.value;
    const d = parts.find((p) => p.type === "day")?.value;
    if (y && m && d) return `${y}-${m}-${d}`;
  } catch {
    // Fallback to UTC date
  }
  const now = new Date();
  return toIsoDate(new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate())));
}

function getNearestWeekdayIso(iso) {
  const d = parseIsoDate(iso);
  const dow = d.getUTCDay();
  if (dow === 6) return toIsoDate(addDays(d, 2));
  if (dow === 0) return toIsoDate(addDays(d, 1));
  return iso;
}

function getMondayOfWeek(d) {
  const copy = new Date(d.getTime());
  const dow = copy.getUTCDay();
  const diff = dow === 0 ? 1 : dow === 6 ? 2 : 1 - dow;
  copy.setUTCDate(copy.getUTCDate() + diff);
  return copy;
}

function addDays(d, n) {
  const copy = new Date(d.getTime());
  copy.setUTCDate(copy.getUTCDate() + n);
  return copy;
}

function getWatchSet() {
  return new Set(state.pinnedTickers.length > 0 ? state.pinnedTickers : DEFAULT_WATCH_TICKERS);
}

function getVisibleGridSpec(anchorIso, mode) {
  const anchor = parseIsoDate(anchorIso || getTodayIso());
  const days = [];
  let activeMonth = anchor.getUTCMonth();

  if (mode === "week") {
    const mon = getMondayOfWeek(anchor);
    for (let i = 0; i < 5; i += 1) days.push(addDays(mon, i));
  } else {
    const y = anchor.getUTCFullYear();
    const m = anchor.getUTCMonth();
    activeMonth = m;
    const first = new Date(Date.UTC(y, m, 1));
    const last = new Date(Date.UTC(y, m + 1, 0));
    let cur = getMondayOfWeek(first);
    if (first.getUTCDay() === 0) cur = addDays(first, 1);
    else if (first.getUTCDay() === 6) cur = addDays(first, 2);

    while (cur <= last || cur.getUTCDay() !== 1) {
      const dow = cur.getUTCDay();
      if (dow >= 1 && dow <= 5) days.push(new Date(cur.getTime()));
      cur = addDays(cur, 1);
      if (days.length >= 25 && cur > last && cur.getUTCDay() === 1) break;
    }
  }

  return {
    anchor,
    days,
    activeMonth,
    startIso: days.length ? toIsoDate(days[0]) : anchorIso,
    endIso: days.length ? toIsoDate(days[days.length - 1]) : anchorIso,
  };
}

function openCalendarTicker(sym) {
  const clean = String(sym || "").trim().toUpperCase();
  if (!clean) return;
  navigateToTab("earnings", { historyMode: null, autoLoad: false });
  openEarningsTicker(clean, state.quarters, false);
  syncUrlState("push");
}

function openCalendarMacro(evType) {
  const ev = String(evType || "").trim().toUpperCase();
  if (!ev) return;
  state.macroEvent = ev;
  navigateToTab("macro", { historyMode: null, autoLoad: false });
  if (!state.macroLoadedOnce) {
    state.macroLoadedOnce = true;
    loadMacroUpcoming();
  }
  syncMacroControls();
  syncUrlState("push");
  loadMacroReport();
}

export async function loadCalendar(refresh = false) {
  const todayIso = getTodayIso();
  if (!state.calendarAnchorDate) {
    const landingIso = getNearestWeekdayIso(todayIso);
    state.calendarAnchorDate = landingIso;
    state.calendarSelectedDate = landingIso;
  }

  if (refresh) {
    state.calendarRangeCache = {};
  }

  const spec = getVisibleGridSpec(state.calendarAnchorDate, state.calendarMode);
  const rangeKey = `${spec.startIso}:${spec.endIso}`;
  const cachedItems = !refresh ? state.calendarRangeCache[rangeKey] : null;
  const needMacro = refresh || !state.calendarLoadedOnce || state.calendarMacro.length === 0;

  // Instant serve if this month/week range is already cached in memory
  if (Array.isArray(cachedItems) && !needMacro) {
    state.calendarEarnings = cachedItems;
    state.calendarRangeKey = rangeKey;
    state.calendarLoading = false;
    $("calendar-error")?.classList.add("hidden");
    $("calendar-loading")?.classList.add("hidden");
    $("calendar-board")?.classList.remove("hidden");
    renderCalendar();
    return;
  }

  const reqId = ++calRequestSeq;
  state.calendarLoading = true;
  $("calendar-error")?.classList.add("hidden");

  if (!state.calendarLoadedOnce) {
    $("calendar-board")?.classList.add("hidden");
    $("calendar-loading")?.classList.remove("hidden");
  } else {
    // Keep board visible while transitioning months for zero layout jump
    renderCalendar(true);
  }

  try {
    const tasks = [];
    if (!Array.isArray(cachedItems)) {
      const qs = `start=${encodeURIComponent(spec.startIso)}&end=${encodeURIComponent(spec.endIso)}${refresh ? "&refresh=true" : ""}`;
      tasks.push(fetch(`/api/v1/earnings/calendar?${qs}`).then((r) => ({ kind: "earn", res: r })));
    }
    if (needMacro) {
      tasks.push(fetch(`/api/v1/macro/upcoming?days=180${refresh ? "&refresh=true" : ""}`).then((r) => ({ kind: "macro", res: r })));
    }

    const settled = await Promise.allSettled(tasks);
    if (reqId !== calRequestSeq) return; // Superseded by a newer navigation click

    let anyOk = Array.isArray(cachedItems);
    for (const outcome of settled) {
      if (outcome.status !== "fulfilled") continue;
      const { kind, res } = outcome.value;
      if (!res.ok) continue;
      const data = await res.json();
      if (reqId !== calRequestSeq) return;
      if (kind === "earn") {
        const items = Array.isArray(data.items) ? data.items : [];
        state.calendarRangeCache[rangeKey] = items;
        state.calendarEarnings = items;
        state.calendarRangeKey = rangeKey;
        anyOk = true;
      } else if (kind === "macro") {
        state.calendarMacro = Array.isArray(data.items) ? data.items : Array.isArray(data.events) ? data.events : [];
        anyOk = true;
      }
    }

    if (!anyOk) throw new Error("Calendar sources unavailable");

    markApiOnline();
    state.calendarLoadedOnce = true;
    state.calendarLoading = false;

    $("calendar-loading")?.classList.add("hidden");
    $("calendar-board")?.classList.remove("hidden");
    renderCalendar(false);
    if (refresh) showToast(t("toast.upcoming_refreshed"), "success");
  } catch {
    if (reqId !== calRequestSeq) return;
    state.calendarLoading = false;
    $("calendar-loading")?.classList.add("hidden");
    if (!state.calendarLoadedOnce) {
      $("calendar-error")?.classList.remove("hidden");
    } else {
      renderCalendar(false);
      showToast(t("cal.err_title"), "error");
    }
  }
}

export function syncCalendarDrawerUi() {
  const isMonth = state.calendarMode === "month";
  const open = isMonth && Boolean(state.calendarDrawerOpen);
  $("calendar-board")?.classList.toggle("is-month-full", isMonth);
  $("calendar-day-detail")?.classList.toggle("is-drawer-open", open);
  $("calendar-drawer-backdrop")?.classList.toggle("hidden", !open);
}

export function closeCalendarDrawer() {
  if (!state.calendarDrawerOpen) return;
  state.calendarDrawerOpen = false;
  syncCalendarDrawerUi();
}

export function stepCalendarRange(dir) {
  const anchor = parseIsoDate(state.calendarAnchorDate || getTodayIso());
  if (state.calendarMode === "week") {
    state.calendarAnchorDate = toIsoDate(addDays(anchor, dir * 7));
  } else {
    state.calendarAnchorDate = toIsoDate(new Date(Date.UTC(anchor.getUTCFullYear(), anchor.getUTCMonth() + dir, 1)));
  }
  state.calendarSelectedDate = "";
  state.calendarDaySearch = "";
  state.calendarDrawerOpen = false;
  syncUrlState("replace");
  loadCalendar(false);
}

export function jumpCalendarToday() {
  const today = getNearestWeekdayIso(getTodayIso());
  state.calendarAnchorDate = today;
  state.calendarSelectedDate = today;
  state.calendarDaySearch = "";
  state.calendarDrawerOpen = false;
  syncUrlState("replace");
  loadCalendar(false);
}

export function setCalendarMode(mode) {
  state.calendarMode = mode === "week" ? "week" : "month";
  state.calendarDrawerOpen = false;
  syncUrlState("replace");
  loadCalendar(false);
}

export function setCalendarFilter(filter) {
  state.calendarFilter = ["all", "earnings", "macro", "watchlist"].includes(filter) ? filter : "all";
  syncUrlState("replace");
  renderCalendar(false);
}

export function setCalendarMinCap(minCapMusd) {
  const n = Number(minCapMusd);
  state.calendarMinCap = Number.isFinite(n) && n >= 0 ? n : 2000;
  syncUrlState("replace");
  renderCalendar(false);
}

function sessionLabel(sess, compact = false) {
  if (sess === "BMO") return t(compact ? "cal.bmo_short" : "cal.bmo");
  if (sess === "AMC") return t(compact ? "cal.amc_short" : "cal.amc");
  return t(compact ? "cal.tbd_short" : "cal.tbd");
}

function sessionIconSvg(sess, size = 12) {
  if (sess === "BMO") {
    return `<svg class="cal-sess-ico is-bmo" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4" fill="currentColor" /><path d="M12 2.5v2.2M12 19.3v2.2M4.9 4.9l1.6 1.6M17.5 17.5l1.6 1.6M2.5 12h2.2M19.3 12h2.2M4.9 19.1l1.6-1.6M17.5 6.5l1.6-1.6" /></svg>`;
  }
  if (sess === "AMC") {
    return `<svg class="cal-sess-ico is-amc" width="${size}" height="${size}" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M20.354 15.354A9 9 0 0 1 8.646 3.646 9.003 9.003 0 0 0 12 21a9.003 9.003 0 0 0 8.354-5.646z" /></svg>`;
  }
  return '<span class="cal-dot dot-tbd" aria-hidden="true"></span>';
}

function macroAgency(evType) {
  const key = String(evType || "").toUpperCase();
  if (key === "FOMC") return "FED";
  if (key === "CPI" || key === "NFP" || key === "PPI") return "BLS";
  if (key === "PCE" || key === "GDP") return "BEA";
  return "US";
}

function usFlagSvg(size = 22) {
  // Crisp geometric US flag vector (matches real company logos; zero OS emoji drift)
  return `<svg class="cal-us-flag" width="${size}" height="${size}" viewBox="0 0 24 24" aria-hidden="true">
    <rect width="24" height="24" fill="#FFFFFF" />
    <rect y="0" width="24" height="2.4" fill="#C81E32" />
    <rect y="4.8" width="24" height="2.4" fill="#C81E32" />
    <rect y="9.6" width="24" height="2.4" fill="#C81E32" />
    <rect y="14.4" width="24" height="2.4" fill="#C81E32" />
    <rect y="19.2" width="24" height="2.4" fill="#C81E32" />
    <rect width="11.5" height="12" fill="#1E3A6D" />
    <g fill="#FFFFFF">
      <circle cx="2.4" cy="2.4" r="0.8" /><circle cx="5.75" cy="2.4" r="0.8" /><circle cx="9.1" cy="2.4" r="0.8" />
      <circle cx="4.1" cy="4.8" r="0.8" /><circle cx="7.4" cy="4.8" r="0.8" />
      <circle cx="2.4" cy="7.2" r="0.8" /><circle cx="5.75" cy="7.2" r="0.8" /><circle cx="9.1" cy="7.2" r="0.8" />
      <circle cx="4.1" cy="9.6" r="0.8" /><circle cx="7.4" cy="9.6" r="0.8" />
    </g>
  </svg>`;
}

function compareEarningsPriority(a, b) {
  const mcA = isFiniteNum(a.market_cap_musd) ? Number(a.market_cap_musd) : -1;
  const mcB = isFiniteNum(b.market_cap_musd) ? Number(b.market_cap_musd) : -1;
  if (mcB !== mcA) return mcB - mcA;
  return a.ticker.localeCompare(b.ticker);
}

function buildDateMap() {
  const watchSet = getWatchSet();
  const filt = state.calendarFilter || "all";
  const byDate = new Map();

  const ensure = (iso) => {
    if (!byDate.has(iso)) byDate.set(iso, { macro: [], bmo: [], amc: [], tbd: [] });
    return byDate.get(iso);
  };

  if (filt === "all" || filt === "macro") {
    state.calendarMacro.forEach((ev) => {
      const iso = String(ev.event_date || ev.date || "").slice(0, 10);
      if (!iso) return;
      ensure(iso).macro.push(ev);
    });
  }

  if (filt === "all" || filt === "earnings" || filt === "watchlist") {
    const minCap = filt === "watchlist" ? 0 : Number(state.calendarMinCap ?? 2000);
    state.calendarEarnings.forEach((item) => {
      const iso = String(item.earnings_date || "").slice(0, 10);
      const sym = String(item.ticker || "").toUpperCase();
      if (!iso || !sym) return;
      const isWatched = watchSet.has(sym);
      if (filt === "watchlist" && !isWatched) return;
      if (minCap > 0 && !isWatched) {
        const mc = isFiniteNum(item.market_cap_musd) ? Number(item.market_cap_musd) : 0;
        if (mc < minCap) return;
      }
      const bucket = ensure(iso);
      const sess = String(item.session || "TBD").toUpperCase();
      const enriched = { ...item, ticker: sym, session: sess, isWatched };
      if (sess === "BMO") bucket.bmo.push(enriched);
      else if (sess === "AMC") bucket.amc.push(enriched);
      else bucket.tbd.push(enriched);
    });
  }

  byDate.forEach((b) => {
    b.bmo.sort(compareEarningsPriority);
    b.amc.sort(compareEarningsPriority);
    b.tbd.sort(compareEarningsPriority);
  });

  return byDate;
}

export function renderCalendar(isFetchingRange = false) {
  const gridEl = $("calendar-grid");
  const titleEl = $("calendar-range-title");
  const summaryEl = $("calendar-summary-strip");
  if (!gridEl) return;

  document.querySelectorAll("#calendar-mode-group .seg-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.calMode === state.calendarMode);
  });
  document.querySelectorAll("#calendar-filter-group .seg-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.calFilter === state.calendarFilter);
  });
  document.querySelectorAll("#calendar-cap-group .seg-btn").forEach((btn) => {
    btn.classList.toggle("active", Number(btn.dataset.calCap) === Number(state.calendarMinCap ?? 2000));
  });
  const hideCapFilter = state.calendarFilter === "macro" || state.calendarFilter === "watchlist";
  $("calendar-cap-filter")?.classList.toggle("hidden", hideCapFilter);
  syncCalendarDrawerUi();

  const lang = getLang();
  const months = FULL_MONTHS[lang] || FULL_MONTHS.en;
  const wkHeaders = WEEKDAYS_SHORT[lang] || WEEKDAYS_SHORT.en;
  const todayIso = getTodayIso();
  const todayLandingIso = getNearestWeekdayIso(todayIso);
  const todayLandingDate = parseIsoDate(todayLandingIso);
  const spec = getVisibleGridSpec(state.calendarAnchorDate || todayIso, state.calendarMode);
  const { anchor, days, activeMonth } = spec;
  const byDate = buildDateMap();

  const isCurrentPeriod =
    state.calendarMode === "week"
      ? todayLandingIso >= spec.startIso && todayLandingIso <= spec.endIso
      : anchor.getUTCFullYear() === todayLandingDate.getUTCFullYear() &&
        anchor.getUTCMonth() === todayLandingDate.getUTCMonth();
  $("calendar-today-btn")?.classList.toggle("hidden", isCurrentPeriod);

  if (
    !state.calendarSelectedDate ||
    state.calendarSelectedDate < spec.startIso ||
    state.calendarSelectedDate > spec.endIso
  ) {
    const candidateDays =
      state.calendarMode === "month"
        ? days.filter((d) => d.getUTCMonth() === activeMonth)
        : days;
    const firstActive = candidateDays.find((d) => {
      const b = byDate.get(toIsoDate(d));
      return b && b.macro.length + b.bmo.length + b.amc.length + b.tbd.length > 0;
    });
    const fallbackDay = firstActive || candidateDays[0];
    state.calendarSelectedDate = fallbackDay ? toIsoDate(fallbackDay) : spec.startIso;
  }

  if (titleEl) {
    if (state.calendarMode === "week" && days.length >= 5) {
      titleEl.textContent = `${fmtDateShort(toIsoDate(days[0]))} – ${fmtDateShort(toIsoDate(days[4]))}`;
    } else {
      titleEl.textContent = `${months[anchor.getUTCMonth()]} ${anchor.getUTCFullYear()}`;
    }
  }

  let earnTotal = 0;
  let macroTotal = 0;
  days.forEach((d) => {
    if (state.calendarMode === "month" && d.getUTCMonth() !== activeMonth) return;
    const b = byDate.get(toIsoDate(d));
    if (!b) return;
    earnTotal += b.bmo.length + b.amc.length + b.tbd.length;
    macroTotal += b.macro.length;
  });

  if (summaryEl) {
    summaryEl.textContent = isFetchingRange
      ? t("cal.loading_range")
      : t("cal.summary_total", { total: earnTotal + macroTotal });
  }

  const headHtml = `<div class="cal-weekdays">${wkHeaders.map((w) => `<div class="cal-weekday">${escapeHtml(w)}</div>`).join("")}</div>`;

  const cellsHtml = days
    .map((d) => {
      const iso = toIsoDate(d);
      const isToday = iso === todayIso;
      const isSelected = iso === state.calendarSelectedDate;
      const isOutside = state.calendarMode === "month" && d.getUTCMonth() !== activeMonth;
      const bucket = byDate.get(iso) || { macro: [], bmo: [], amc: [], tbd: [] };
      const allEarnings = [...bucket.bmo, ...bucket.amc, ...bucket.tbd].sort(compareEarningsPriority);
      const totalDay = bucket.macro.length + allEarnings.length;
      const dayLabel = state.calendarMode === "week" ? fmtDateShort(iso) : String(d.getUTCDate());

      const renderMacroRow = (m) => {
        const evType = String(m.event_type || m.event || "MACRO").toUpperCase();
        const tm = m.release_time_et ? m.release_time_et : "";
        return `
          <button type="button" class="cal-event-row is-macro" data-cal-macro="${escapeHtml(evType)}" title="${escapeHtml(m.event_name || evType)}">
            <span class="cal-event-left"><span class="cal-macro-flag">${usFlagSvg(22)}</span><span class="cal-event-sym mono">${escapeHtml(evType)}</span></span>
            ${tm ? `<span class="cal-event-tag mono">${escapeHtml(tm)}</span>` : ""}
          </button>
        `;
      };

      const renderEarnRow = (it, sess, inWeek = false) => {
        const sessFull = sessionLabel(sess, false);
        const sessShort = sessionLabel(sess, true);
        const mcCompact = isFiniteNum(it.market_cap_musd) ? fmtUsdMillionsCompact(it.market_cap_musd) : "";
        const rightTag = inWeek && mcCompact ? mcCompact : sessShort;
        const logoPx = inWeek ? 26 : 16;
        const namePart = it.company_name ? ` · ${it.company_name}` : "";
        const mcPart = mcCompact ? ` · ${mcCompact}` : "";
        const epsTip = isFiniteNum(it.eps_estimate) ? ` · ${t("cal.eps_est", { val: `$${Number(it.eps_estimate).toFixed(2)}` })}` : "";
        return `
          <button type="button" class="cal-event-row is-earn${it.isWatched ? " is-watched" : ""}" data-cal-ticker="${escapeHtml(it.ticker)}" title="${escapeHtml(`${it.ticker} (${sessFull})${namePart}${mcPart}${epsTip}`)}">
            <span class="cal-event-left">
              <img class="ticker-logo-xs" src="${escapeHtml(logoUrl(it.ticker))}" alt="" width="${logoPx}" height="${logoPx}" loading="lazy" />
              <span class="cal-event-sym mono">${escapeHtml(it.ticker)}</span>${it.isWatched ? '<span class="cal-star">★</span>' : ""}
            </span>
            <span class="cal-event-right">${sessionIconSvg(sess, 12)}<span class="cal-event-tag mono">${escapeHtml(rightTag)}</span></span>
          </button>
        `;
      };

      const renderMonthChip = (it) => {
        const sess = String(it.session || "TBD").toUpperCase();
        const sessFull = sessionLabel(sess, false);
        const mcCompact = isFiniteNum(it.market_cap_musd) ? fmtUsdMillionsCompact(it.market_cap_musd) : "";
        const namePart = it.company_name ? ` · ${it.company_name}` : "";
        const mcPart = mcCompact ? ` · ${mcCompact}` : "";
        const epsTip = isFiniteNum(it.eps_estimate) ? ` · ${t("cal.eps_est", { val: `$${Number(it.eps_estimate).toFixed(2)}` })}` : "";
        return `
          <button type="button" class="cal-m-chip${it.isWatched ? " is-watched" : ""}" data-cal-ticker="${escapeHtml(it.ticker)}" title="${escapeHtml(`${it.ticker} (${sessFull})${namePart}${mcPart}${epsTip}`)}">
            <img class="cal-m-logo" src="${escapeHtml(logoUrl(it.ticker))}" alt="" width="22" height="22" loading="lazy" />
            <span class="cal-m-sym mono">${escapeHtml(it.ticker)}</span>
            ${sessionIconSvg(sess, 11)}
          </button>
        `;
      };

      const renderMonthMacroBadge = (m) => {
        const evType = String(m.event_type || m.event || "MACRO").toUpperCase();
        return `<button type="button" class="cal-m-macro mono" data-cal-macro="${escapeHtml(evType)}" title="${escapeHtml(m.event_name || evType)}">${escapeHtml(evType)}</button>`;
      };

      let bodyHtml = "";
      let headMacroHtml = "";
      if (state.calendarMode === "week") {
        const parts = [];
        const weekLimit = 18;
        if (bucket.macro.length) {
          parts.push(`<div class="cal-wk-sec"><div class="cal-wk-lbl">${escapeHtml(t("cal.macro_section"))}</div>${bucket.macro.map(renderMacroRow).join("")}</div>`);
        }
        if (bucket.bmo.length) {
          const shown = bucket.bmo.slice(0, weekLimit);
          const extra = bucket.bmo.length - shown.length;
          parts.push(
            `<div class="cal-wk-sec"><div class="cal-wk-lbl">${sessionIconSvg("BMO", 12)}<span>${escapeHtml(t("cal.bmo"))} (${bucket.bmo.length})</span></div>${shown.map((x) => renderEarnRow(x, "BMO", true)).join("")}${extra > 0 ? `<div class="cal-more-pill mono">${escapeHtml(t("cal.more", { n: extra }))}</div>` : ""}</div>`
          );
        }
        if (bucket.amc.length) {
          const shown = bucket.amc.slice(0, weekLimit);
          const extra = bucket.amc.length - shown.length;
          parts.push(
            `<div class="cal-wk-sec"><div class="cal-wk-lbl">${sessionIconSvg("AMC", 12)}<span>${escapeHtml(t("cal.amc"))} (${bucket.amc.length})</span></div>${shown.map((x) => renderEarnRow(x, "AMC", true)).join("")}${extra > 0 ? `<div class="cal-more-pill mono">${escapeHtml(t("cal.more", { n: extra }))}</div>` : ""}</div>`
          );
        }
        if (bucket.tbd.length) {
          const shown = bucket.tbd.slice(0, weekLimit);
          const extra = bucket.tbd.length - shown.length;
          parts.push(
            `<div class="cal-wk-sec"><div class="cal-wk-lbl">${escapeHtml(t("cal.tbd"))} (${bucket.tbd.length})</div>${shown.map((x) => renderEarnRow(x, "TBD", true)).join("")}${extra > 0 ? `<div class="cal-more-pill mono">${escapeHtml(t("cal.more", { n: extra }))}</div>` : ""}</div>`
          );
        }
        bodyHtml = parts.length ? parts.join("") : `<div class="cal-quiet-dot" aria-hidden="true">—</div>`;
      } else {
        headMacroHtml = bucket.macro.length ? bucket.macro.slice(0, 2).map(renderMonthMacroBadge).join("") : "";
        if (allEarnings.length) {
          // Full-width Month view fits 3x2 (6 chips) per day cleanly with zero scroll
          const maxChips = allEarnings.length > 6 ? 5 : 6;
          const visible = allEarnings.slice(0, maxChips).map(renderMonthChip).join("");
          const extra = allEarnings.length - maxChips;
          const moreChip = extra > 0 ? `<div class="cal-m-more mono">${escapeHtml(`+${extra}`)}</div>` : "";
          bodyHtml = `<div class="cal-month-chips">${visible}${moreChip}</div>`;
        } else {
          bodyHtml = "";
        }
      }

      return `
        <div class="cal-cell${isToday ? " is-today" : ""}${isSelected ? " is-selected" : ""}${isOutside ? " is-outside" : ""}${totalDay > 0 ? " has-events" : ""}${state.calendarMode === "week" ? " is-week-cell" : ""}" data-cal-cell="${escapeHtml(iso)}" tabindex="0" role="button" aria-label="${escapeHtml(fmtDateShort(iso))}${totalDay > 0 ? ` (${totalDay})` : ""}">
          <div class="cal-cell-head">
            <span class="cal-cell-head-left">
              <span class="cal-day-badge mono">${escapeHtml(dayLabel)}</span>
              ${headMacroHtml}
            </span>
            ${totalDay > 0 ? `<span class="cal-day-pill mono">${totalDay}</span>` : ""}
          </div>
          <div class="cal-cell-body">${bodyHtml}</div>
        </div>
      `;
    })
    .join("");

  gridEl.classList.toggle("is-loading-range", Boolean(isFetchingRange));
  gridEl.innerHTML = `${headHtml}<div class="cal-days-grid${state.calendarMode === "week" ? " is-week-grid" : ""}">${cellsHtml}</div>`;

  gridEl.querySelectorAll("[data-cal-ticker]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      openCalendarTicker(btn.dataset.calTicker);
    });
  });
  gridEl.querySelectorAll("[data-cal-macro]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      openCalendarMacro(btn.dataset.calMacro);
    });
  });
  gridEl.querySelectorAll("[data-cal-cell]").forEach((cell) => {
    const selectCell = () => {
      state.calendarSelectedDate = cell.dataset.calCell;
      state.calendarAnchorDate = cell.dataset.calCell;
      state.calendarDaySearch = "";
      gridEl.querySelectorAll(".cal-cell.is-selected").forEach((c) => c.classList.remove("is-selected"));
      cell.classList.add("is-selected");
      renderCalendarInspector(byDate);
      syncUrlState("replace");
      if (state.calendarMode === "month") {
        state.calendarDrawerOpen = true;
        syncCalendarDrawerUi();
      }
    };
    cell.addEventListener("click", selectCell);
    cell.addEventListener("keydown", (e) => {
      if (e.target !== cell) return;
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        selectCell();
      }
    });
  });

  renderCalendarInspector(byDate);
}

function renderCalendarInspector(byDate) {
  const titleEl = $("calendar-day-detail-title");
  const badgeEl = $("calendar-day-detail-badge");
  const bodyEl = $("calendar-day-detail-body");
  if (!titleEl || !bodyEl) return;

  const iso = state.calendarSelectedDate || getTodayIso();
  titleEl.textContent = t("cal.day_detail_title", { date: fmtDateShort(iso) });

  const bucket = byDate.get(iso) || { macro: [], bmo: [], amc: [], tbd: [] };
  const totalEarn = bucket.bmo.length + bucket.amc.length + bucket.tbd.length;
  const total = bucket.macro.length + totalEarn;

  if (badgeEl) {
    if (total > 0) {
      badgeEl.textContent = String(total);
      badgeEl.classList.remove("hidden");
    } else {
      badgeEl.classList.add("hidden");
    }
  }

  const icsIconSvg =
    '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/><line x1="12" y1="14" x2="12" y2="18"/><line x1="10" y1="16" x2="14" y2="16"/></svg>';

  const icsPayloadById = new Map();
  let icsRowSeq = 0;

  const renderMacroCard = (m, rowIso = iso) => {
    const evType = String(m.event_type || m.event || "MACRO").toUpperCase();
    const agency = macroAgency(evType);
    const icsId = `m${++icsRowSeq}`;
    icsPayloadById.set(icsId, { kind: "macro", item: m, isoDate: rowIso });
    const icsTip = t("ics.add_row_title", { label: evType });
    return `
      <div class="cal-ins-row">
        <button type="button" class="cal-ins-card is-macro" data-cal-macro="${escapeHtml(evType)}">
          <span class="cal-ins-avatar is-macro">${usFlagSvg(34)}</span>
          <span class="cal-ins-copy">
            <span class="cal-ins-top">
              <span class="cal-ins-title mono">${escapeHtml(evType)}</span>
              <span class="cal-ins-agency mono">${escapeHtml(agency)}</span>
              ${m.release_time_et ? `<span class="cal-ins-mcap mono">${escapeHtml(m.release_time_et)} ET</span>` : ""}
            </span>
            <span class="cal-ins-sub">${escapeHtml(m.event_name || evType)}</span>
          </span>
          <span class="cal-ins-arrow" aria-hidden="true">›</span>
        </button>
        <button type="button" class="cal-ins-ics-btn" data-cal-ics="${icsId}" title="${escapeHtml(icsTip)}" aria-label="${escapeHtml(icsTip)}">${icsIconSvg}</button>
      </div>
    `;
  };

  const renderEarnCard = (it, rowIso = iso) => {
    const q = state.tickerQuotes[it.ticker] || null;
    const sess = String(it.session || "TBD").toUpperCase();
    const sessCls = sess === "AMC" ? "is-amc" : sess === "BMO" ? "is-bmo" : "is-tbd";
    const sessLabel = sessionLabel(sess, false);
    const mcText = isFiniteNum(it.market_cap_musd) ? fmtUsdMillionsCompact(it.market_cap_musd) : "";
    const metaBits = [];
    const compName = fmtCompanyName(it.company_name || (q && q.company_name) || "");
    if (compName) metaBits.push(compName);
    if (isFiniteNum(it.eps_actual)) metaBits.push(t("cal.eps_act", { val: `$${Number(it.eps_actual).toFixed(2)}` }));
    if (isFiniteNum(it.eps_estimate)) metaBits.push(t("cal.eps_est", { val: `$${Number(it.eps_estimate).toFixed(2)}` }));
    if (!metaBits.length && q && isFiniteNum(q.spot_price)) metaBits.push(`$${Number(q.spot_price).toFixed(2)}`);
    const icsId = `e${++icsRowSeq}`;
    icsPayloadById.set(icsId, { kind: "earnings", item: it, isoDate: rowIso });
    const icsTip = t("ics.add_row_title", { label: it.ticker });
    return `
      <div class="cal-ins-row">
        <button type="button" class="cal-ins-card${it.isWatched ? " is-watched" : ""}" data-cal-ticker="${escapeHtml(it.ticker)}">
          <span class="cal-ins-avatar"><img class="ticker-logo-md" src="${escapeHtml(logoUrl(it.ticker))}" alt="${escapeHtml(it.ticker)}" width="34" height="34" loading="lazy" /></span>
          <span class="cal-ins-copy">
            <span class="cal-ins-top">
              <span class="cal-ins-title mono">${it.isWatched ? "★ " : ""}${escapeHtml(it.ticker)}</span>
              <span class="cal-ins-sess mono ${sessCls}">${sess === "BMO" || sess === "AMC" ? sessionIconSvg(sess, 10) : ""}${escapeHtml(sessLabel)}</span>
              ${mcText ? `<span class="cal-ins-mcap mono">${escapeHtml(mcText)}</span>` : ""}
            </span>
            <span class="cal-ins-sub">${escapeHtml(metaBits.join(" · ") || fmtCountdown(it.days_until))}</span>
          </span>
          <span class="cal-ins-arrow" aria-hidden="true">›</span>
        </button>
        <button type="button" class="cal-ins-ics-btn" data-cal-ics="${icsId}" title="${escapeHtml(icsTip)}" aria-label="${escapeHtml(icsTip)}">${icsIconSvg}</button>
      </div>
    `;
  };

  const buildGroupsHtml = () => {
    const qNorm = String(state.calendarDaySearch || "").trim().toLowerCase();
    const matchItem = (it) =>
      !qNorm ||
      it.ticker.toLowerCase().includes(qNorm) ||
      String(it.company_name || "").toLowerCase().includes(qNorm);

    const bmoList = bucket.bmo.filter(matchItem);
    const amcList = bucket.amc.filter(matchItem);
    const tbdList = bucket.tbd.filter(matchItem);
    const macroList = qNorm
      ? bucket.macro.filter((m) => `${m.event_type || ""} ${m.event_name || ""}`.toLowerCase().includes(qNorm))
      : bucket.macro;

    const macroBlock = macroList.length ? `<div class="cal-ins-group"><div class="cal-ins-group-lbl">${escapeHtml(t("cal.macro_section"))} (${macroList.length})</div>${macroList.map((m) => renderMacroCard(m, iso)).join("")}</div>` : "";
    const bmoBlock = bmoList.length ? `<div class="cal-ins-group"><div class="cal-ins-group-lbl">${sessionIconSvg("BMO", 12)}<span>${escapeHtml(t("cal.bmo"))} (${bmoList.length})</span></div>${bmoList.map((it) => renderEarnCard(it, iso)).join("")}</div>` : "";
    const amcBlock = amcList.length ? `<div class="cal-ins-group"><div class="cal-ins-group-lbl">${sessionIconSvg("AMC", 12)}<span>${escapeHtml(t("cal.amc"))} (${amcList.length})</span></div>${amcList.map((it) => renderEarnCard(it, iso)).join("")}</div>` : "";
    const tbdBlock = tbdList.length ? `<div class="cal-ins-group"><div class="cal-ins-group-lbl">${escapeHtml(t("cal.tbd"))} (${tbdList.length})</div>${tbdList.map((it) => renderEarnCard(it, iso)).join("")}</div>` : "";

    return `${macroBlock}${bmoBlock}${amcBlock}${tbdBlock}` || `<div class="cal-ins-quiet"><span>${escapeHtml(t("cal.no_events_day"))}</span></div>`;
  };

  const bindInspectorCardHandlers = (scopeEl) => {
    scopeEl.querySelectorAll("[data-cal-ticker]").forEach((btn) => {
      btn.addEventListener("click", () => openCalendarTicker(btn.dataset.calTicker));
    });
    scopeEl.querySelectorAll("[data-cal-macro]").forEach((btn) => {
      btn.addEventListener("click", () => openCalendarMacro(btn.dataset.calMacro));
    });
    scopeEl.querySelectorAll("[data-cal-ics]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const entry = icsPayloadById.get(btn.dataset.calIcs);
        if (entry) exportCalendarEventIcs(entry.kind, entry.item, entry.isoDate);
      });
    });
    scopeEl.querySelectorAll("[data-jump-date]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.dataset.jumpDate;
        if (!target) return;
        state.calendarAnchorDate = target;
        state.calendarSelectedDate = target;
        state.calendarDaySearch = "";
        loadCalendar(false);
      });
    });
  };

  let html = "";
  if (total > 0) {
    const searchHtml =
      totalEarn > 6
        ? `<div class="cal-ins-search-wrap"><input id="cal-ins-filter" class="cal-ins-search mono" type="search" value="${escapeHtml(state.calendarDaySearch || "")}" placeholder="${escapeHtml(t("cal.filter_day_placeholder", { n: totalEarn }))}" autocomplete="off" /></div>`
        : "";
    html = `${searchHtml}<div id="cal-ins-groups-wrap">${buildGroupsHtml()}</div>`;
  } else {
    const upcomingDates = Array.from(byDate.keys()).sort().filter((d) => d > iso).slice(0, 4);
    const nextCards = [];
    upcomingDates.forEach((dIso) => {
      const b = byDate.get(dIso);
      if (!b) return;
      b.macro.forEach((m) => nextCards.push({ iso: dIso, html: renderMacroCard(m, dIso) }));
      [...b.bmo, ...b.amc, ...b.tbd]
        .sort(compareEarningsPriority)
        .slice(0, 3)
        .forEach((x) => nextCards.push({ iso: dIso, html: renderEarnCard(x, dIso) }));
    });
    const nextJumpIso = upcomingDates[0] || "";
    html = `
      <div class="cal-ins-quiet">
        <span>${escapeHtml(t("cal.day_detail_empty"))}</span>
        ${nextJumpIso ? `<button type="button" class="cal-jump-btn mono" data-jump-date="${escapeHtml(nextJumpIso)}">${escapeHtml(t("cal.jump_next"))}</button>` : ""}
      </div>
      ${
        nextCards.length
          ? `<div class="cal-ins-group"><div class="cal-ins-group-lbl">${escapeHtml(t("cal.next_up_heading"))}</div>${nextCards
              .slice(0, 8)
              .map((c) => `<div class="cal-ins-dated"><span class="cal-ins-date-tag mono">${escapeHtml(fmtDateShort(c.iso))}</span>${c.html}</div>`)
              .join("")}</div>`
          : ""
      }
    `;
  }

  bodyEl.innerHTML = html;

  const filterInput = $("cal-ins-filter");
  const groupsWrap = $("cal-ins-groups-wrap");
  if (filterInput && groupsWrap) {
    filterInput.addEventListener("input", () => {
      state.calendarDaySearch = filterInput.value;
      groupsWrap.innerHTML = buildGroupsHtml();
      bindInspectorCardHandlers(groupsWrap);
    });
  }

  bindInspectorCardHandlers(bodyEl);
}
