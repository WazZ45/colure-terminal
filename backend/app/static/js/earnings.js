/* Colure — Earnings Memory Workspace (Rail, KPIs, Greeks, Chart & Table) */

import { syncTopbarCardActions } from "./cards.js";
import {
  bindChartBarInteractions,
  renderBellCurveMicroSvg,
  renderCountdownRingSvg,
  renderExpectedRangeConeSvg,
  renderGaugeBar,
  renderSegmentedGauge,
  renderSparklineSvg,
} from "./charts.js";
import { PRO_METRICS_STORAGE_KEY, isValidTickerSymbol } from "./constants.js";
import { loadFundamentals } from "./fundamentals.js";
import { markApiOnline } from "./health.js";
import { t, tApiError, tCountry, tGapBehavior, tOptionsNote, tSector, tStyle, tValuation } from "./i18n.js";
import { resolveReportNextEarnings } from "./ics.js";
import { initScenarioSimulator } from "./simulator.js";
import { $, state } from "./state.js";
import { getChartPalette } from "./theme.js";
import { setQuartersControl, syncUrlState } from "./url.js";
import { escapeHtml, fmtAbsPm, fmtArrowSigned, fmtCompanyName, fmtCountdown, fmtDateShort, fmtDollarSigned, fmtNum, fmtPctFixed, fmtPctInt, fmtSigned, fmtUsdMillionsCompact, fmtVolumeCompact, isFiniteNum, logoUrl, shortQuarter, showToast, signClass } from "./utils.js";
import { syncActiveWatch } from "./watchlist.js";

// --- Upcoming Earnings Left Rail ---
export async function loadUpcomingEarnings(days = 60, refresh = false) {
  const listEl = $("upcoming-list");
  const metaEl = $("upcoming-meta");
  state.upcomingWindowDays = days;
  metaEl.textContent = t("rail.upcoming_syncing", { days });
  listEl.innerHTML =
    '<div class="skeleton-row"></div><div class="skeleton-row"></div><div class="skeleton-row"></div><div class="skeleton-row"></div>';

  try {
    const url = `/api/v1/earnings/upcoming?days=${encodeURIComponent(days)}${refresh ? "&refresh=true" : ""}`;
    const resp = await fetch(url);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    markApiOnline();
    const data = await resp.json();
    state.upcomingItems = Array.isArray(data.items) ? data.items : [];
    state.upcomingWindowDays = data.window_days || days;
    metaEl.textContent = t("rail.upcoming_meta", {
      days: state.upcomingWindowDays,
      count: state.upcomingItems.length,
    });
    renderUpcomingList();
    syncEarningsIcsButton(state.currentReport);
    if (refresh) {
      showToast(t("toast.upcoming_refreshed"), "success");
    }
  } catch (err) {
    metaEl.textContent = t("rail.upcoming_unavail", { days });
    listEl.innerHTML = `
      <div class="empty-mini">
        <span>${escapeHtml(t("rail.unavail_earnings"))}</span>
        <button type="button" class="btn btn-ghost btn-xs upcoming-retry-btn">${escapeHtml(t("common.retry"))}</button>
      </div>
    `;
    const retryBtn = listEl.querySelector(".upcoming-retry-btn");
    if (retryBtn) {
      retryBtn.addEventListener("click", () => loadUpcomingEarnings(days, true));
    }
    if (refresh) {
      showToast(t("toast.upcoming_refresh_err"), "error");
    }
  }
}

function railSessionIconSvg(sess) {
  if (sess === "BMO") {
    return `<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/></svg>`;
  }
  if (sess === "AMC") {
    return `<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>`;
  }
  return "";
}

export function setUpcomingFilter(mode) {
  const next = mode === "watch" ? "watch" : "all";
  state.upcomingFilter = next;
  document.querySelectorAll("#upcoming-filter-group .rail-filter-btn").forEach((btn) => {
    const active = btn.dataset.upcomingFilter === next;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
  });
  renderUpcomingList();
}

export function renderUpcomingList() {
  const listEl = $("upcoming-list");
  const metaEl = $("upcoming-meta");
  const pinnedSet = new Set(Array.isArray(state.pinnedTickers) ? state.pinnedTickers : []);
  const filterMode = state.upcomingFilter === "watch" ? "watch" : "all";
  const items =
    filterMode === "watch"
      ? state.upcomingItems.filter((it) => pinnedSet.has(it.ticker))
      : state.upcomingItems;

  if (metaEl && state.upcomingItems.length) {
    metaEl.textContent = t("rail.upcoming_meta", {
      days: state.upcomingWindowDays || 60,
      count: filterMode === "watch" ? `${items.length}/${state.upcomingItems.length}` : state.upcomingItems.length,
    });
  }
  if (!state.upcomingItems.length) {
    listEl.innerHTML = `<div class="empty-mini">${escapeHtml(t("rail.empty_earnings"))}</div>`;
    return;
  }
  if (!items.length) {
    listEl.innerHTML = `<div class="empty-mini">${escapeHtml(t("rail.empty_earnings_watch"))}</div>`;
    return;
  }

  listEl.innerHTML = items
    .map((item) => {
      const selected = item.ticker === state.ticker ? "selected" : "";
      const isWatched = pinnedSet.has(item.ticker);
      const sess = String(item.session || "").toUpperCase();
      const sessCls = sess === "BMO" ? "is-bmo" : sess === "AMC" ? "is-amc" : "";
      const sessLabel = sess === "BMO" ? t("cal.bmo") : sess === "AMC" ? t("cal.amc") : t("common.tbd");
      const sessIcon = railSessionIconSvg(sess);
      const days = Number(item.days_until);
      const dCls = Number.isFinite(days)
        ? days <= 5
          ? "dday-urgent"
          : days <= 14
          ? "dday-near"
          : ""
        : "";
      const epsTip = isFiniteNum(item.eps_estimate) ? ` · ${t("earnings.th.eps_est")} $${Number(item.eps_estimate).toFixed(2)}` : "";
      const fmtEarnDate = fmtDateShort(item.earnings_date, t("common.tbd"));
      const shortDate = fmtEarnDate.replace(/\s*'\d{2}$/, "");
      const titleTxt = `${item.ticker} (${sessLabel}) · ${fmtEarnDate}${epsTip}`;
      return `
        <button type="button" class="rail-row rail-earn-row ${selected}" data-ticker="${escapeHtml(item.ticker)}" title="${escapeHtml(titleTxt)}">
          <span class="rail-earn-id">
            <img class="ticker-logo-xs" src="${escapeHtml(logoUrl(item.ticker))}" alt="" width="18" height="18" loading="lazy" />
            <span class="rail-sym mono">${escapeHtml(item.ticker)}</span>
            ${isWatched ? '<span class="rail-watch-star" aria-hidden="true">★</span>' : ""}
            ${sessIcon ? `<span class="rail-sess-icon ${sessCls}" title="${escapeHtml(sessLabel)}">${sessIcon}</span>` : ""}
          </span>
          <span class="rail-earn-right">
            <span class="rail-date mono">${escapeHtml(shortDate)}</span>
            <span class="rail-dday mono ${dCls}">${escapeHtml(fmtCountdown(item.days_until))}</span>
          </span>
        </button>
      `;
    })
    .join("");

  listEl.querySelectorAll(".rail-row").forEach((btn) => {
    btn.addEventListener("click", () => {
      const sym = btn.dataset.ticker;
      if (sym) {
        $("ticker-input").value = sym;
        loadEarningsReport(sym, state.quarters, false);
        syncUrlState("push");
      }
    });
  });
}

// --- Earnings Report Fetch & Render (with AbortController) ---
let earningsAbortController = null;

let earningsRequestSeq = 0;

export async function loadEarningsReport(rawTicker, quarters = 12, refresh = false) {
  const ticker = String(rawTicker || "").trim().toUpperCase();
  if (!ticker || !isValidTickerSymbol(ticker)) {
    if (ticker) showToast(t("toast.invalid_ticker"), "error");
    return;
  }

  if (earningsAbortController) {
    earningsAbortController.abort();
  }
  earningsAbortController = new AbortController();
  const reqId = ++earningsRequestSeq;

  const isSameTicker = Boolean(state.currentReport && state.currentReport.ticker === ticker);
  const keepReportVisible = isSameTicker && !$("earnings-report").classList.contains("hidden");

  state.ticker = ticker;
  state.quarters = Number(quarters) || 12;
  state.earningsLoading = true;
  state.earningsLoadedOnce = true;
  state.earningsLoadedQuarters = state.quarters;
  if (!keepReportVisible) {
    state.currentReport = null;
  }
  $("ticker-input").value = ticker;
  setQuartersControl(state.quarters);

  syncActiveWatch();
  renderUpcomingList();
  syncTopbarCardActions();

  // Only fetch Quarterly Financials on new ticker or explicit refresh (not when changing Earnings Q window)
  if (!isSameTicker || refresh) {
    loadFundamentals(ticker, refresh, () => {
      if (state.currentReport && state.currentReport.ticker === ticker) {
        renderHeroContextStrip(state.currentReport);
      }
    });
  }

  $("earnings-error").classList.add("hidden");
  if (keepReportVisible) {
    $("earnings-report").classList.add("is-updating");
    $("hero-sub").textContent = t("earnings.loading_q", { q: state.quarters });
  } else {
    $("earnings-report").classList.add("hidden");
    const loadingTitle = $("earnings-loading-title");
    if (loadingTitle) {
      loadingTitle.textContent = t("earnings.loading_ticker", { ticker });
    }
    $("earnings-loading").classList.remove("hidden");
  }

  const url = `/api/v1/earnings/${encodeURIComponent(ticker)}?quarters=${encodeURIComponent(state.quarters)}${refresh ? "&refresh=true" : ""}`;
  try {
    const resp = await fetch(url, { signal: earningsAbortController.signal });
    if (reqId !== earningsRequestSeq) return;
    if (resp.ok) markApiOnline();
    if (!resp.ok) {
      let detail = `Request failed (${resp.status})`;
      try {
        const errJson = await resp.json();
        if (errJson && errJson.detail) detail = errJson.detail;
      } catch {
        // ignore parse error
      }
      throw new Error(detail);
    }
    const report = await resp.json();
    if (reqId !== earningsRequestSeq) return;
    state.earningsLoading = false;
    state.currentReport = report;
    renderEarningsReport(report);
    syncTopbarCardActions();
    $("earnings-loading").classList.add("hidden");
    $("earnings-report").classList.remove("is-updating");
    $("earnings-report").classList.remove("hidden");
    if (refresh) {
      showToast(t("toast.earnings_refreshed", { ticker: report.ticker }), "success");
    }
  } catch (err) {
    if (err && err.name === "AbortError") return;
    if (reqId !== earningsRequestSeq) return;
    state.earningsLoading = false;
    syncTopbarCardActions();
    $("earnings-loading").classList.add("hidden");
    $("earnings-report").classList.remove("is-updating");
    const errBox = $("earnings-error");
    const errText = $("earnings-error-text");
    const msg = t("earnings.err_for_ticker", {
      ticker,
      detail: err && err.message ? tApiError(err.message) : t("earnings.err_desc"),
    });
    if (errText) {
      errText.textContent = msg;
    } else {
      errBox.textContent = msg;
    }
    errBox.classList.remove("hidden");
    showToast(t("toast.earnings_load_err", { ticker }), "error");
  }
}

export function setProMetricsExpanded(expanded, persist = true) {
  const toggle = $("pro-metrics-toggle");
  const grid = $("pro-metrics-grid");
  const label = $("pro-metrics-toggle-label");
  if (!toggle || !grid) return;
  toggle.setAttribute("aria-expanded", expanded ? "true" : "false");
  grid.classList.toggle("collapsed", !expanded);
  if (label) label.textContent = expanded ? t("common.hide") : t("common.details");
  if (persist) {
    try {
      window.localStorage.setItem(PRO_METRICS_STORAGE_KEY, expanded ? "1" : "0");
    } catch {
      // ignore storage errors
    }
  }
}

export function initProMetricsToggle() {
  const toggle = $("pro-metrics-toggle");
  if (!toggle) return;
  let initialOpen = false;
  try {
    initialOpen = window.localStorage.getItem(PRO_METRICS_STORAGE_KEY) === "1";
  } catch {
    initialOpen = false;
  }
  setProMetricsExpanded(initialOpen, false);
  toggle.addEventListener("click", () => {
    const currentlyOpen = toggle.getAttribute("aria-expanded") === "true";
    setProMetricsExpanded(!currentlyOpen, true);
  });
}

export function renderHeroContextStrip(report) {
  const metaTagsEl = $("hero-meta-tags");
  const stripEl = $("hero-context-strip");
  const metricsEl = $("hero-ctx-metrics");
  const w52El = $("hero-52w-wrap");
  if (!stripEl || !metricsEl || !w52El) return;

  const baseCtx = report && report.context && typeof report.context === "object" ? { ...report.context } : {};

  // Overlay freshest individual 8Q SEC fundamentals if already loaded for this ticker
  const fund =
    state.currentFundamentals && state.currentFundamentals.ticker === report.ticker
      ? state.currentFundamentals
      : null;
  if (fund && fund.summary) {
    if (isFiniteNum(fund.summary.latest_revenue_yoy_pct)) {
      baseCtx.revenue_yoy_pct = Number(fund.summary.latest_revenue_yoy_pct);
    }
    if (isFiniteNum(fund.summary.latest_net_margin_pct)) {
      baseCtx.net_margin_pct = Number(fund.summary.latest_net_margin_pct);
    }
    if (isFiniteNum(fund.summary.latest_gross_margin_pct)) {
      baseCtx.gross_margin_pct = Number(fund.summary.latest_gross_margin_pct);
    }
    if (Array.isArray(fund.quarters) && fund.quarters.length) {
      const latestQ = [...fund.quarters].sort((a, b) =>
        String(b.period_end || "").localeCompare(String(a.period_end || ""))
      )[0];
      if (latestQ && isFiniteNum(latestQ.operating_margin_pct)) {
        baseCtx.operating_margin_pct = Number(latestQ.operating_margin_pct);
      }
    }
  }

  // Identity metadata line (Sector · Country · IPO YYYY)
  if (metaTagsEl) {
    const tags = [];
    if (baseCtx.sector && baseCtx.sector !== "Other") {
      tags.push(tSector(baseCtx.sector));
    } else if (baseCtx.industry) {
      tags.push(baseCtx.industry);
    }
    if (baseCtx.country) {
      tags.push(tCountry(baseCtx.country));
    }
    if (isFiniteNum(baseCtx.ipo_year)) {
      tags.push(t("earnings.ctx.ipo", { year: Math.trunc(Number(baseCtx.ipo_year)) }));
    }
    if (tags.length) {
      metaTagsEl.innerHTML = tags
        .map((txt) => `<span class="hero-meta-tag">${escapeHtml(txt)}</span>`)
        .join('<span class="hero-meta-sep" aria-hidden="true">·</span>');
      metaTagsEl.classList.remove("hidden");
    } else {
      metaTagsEl.innerHTML = "";
      metaTagsEl.classList.add("hidden");
    }
  }

  // Compact hairline valuation & fundamental strip
  const items = [];
  if (isFiniteNum(baseCtx.market_cap_musd) && Number(baseCtx.market_cap_musd) > 0) {
    items.push({ lbl: t("earnings.ctx.mcap"), val: fmtUsdMillionsCompact(baseCtx.market_cap_musd), cls: "", jump: false });
  }
  if (isFiniteNum(baseCtx.pe_ratio) && Number(baseCtx.pe_ratio) > 0) {
    items.push({ lbl: t("earnings.ctx.pe"), val: `${Number(baseCtx.pe_ratio).toFixed(1)}x`, cls: "", jump: false });
  }
  if (isFiniteNum(baseCtx.ps_ratio) && Number(baseCtx.ps_ratio) > 0) {
    items.push({ lbl: t("earnings.ctx.ps"), val: `${Number(baseCtx.ps_ratio).toFixed(1)}x`, cls: "", jump: false });
  }
  if (isFiniteNum(baseCtx.revenue_yoy_pct)) {
    const yoy = Number(baseCtx.revenue_yoy_pct);
    items.push({ lbl: t("earnings.ctx.rev_yoy"), val: fmtSigned(yoy, 1), cls: signClass(yoy), jump: true });
  }
  if (isFiniteNum(baseCtx.net_margin_pct)) {
    const nm = Number(baseCtx.net_margin_pct);
    items.push({ lbl: t("earnings.ctx.net_margin"), val: fmtPctFixed(nm, 1), cls: nm < 0 ? "neg" : "", jump: true });
  }
  if (isFiniteNum(baseCtx.gross_margin_pct)) {
    items.push({ lbl: t("earnings.ctx.gross_margin"), val: fmtPctFixed(baseCtx.gross_margin_pct, 1), cls: "", jump: true });
  }
  if (isFiniteNum(baseCtx.volume) && Number(baseCtx.volume) > 0) {
    items.push({ lbl: t("earnings.ctx.vol"), val: fmtVolumeCompact(baseCtx.volume), cls: "", jump: false });
  }
  if (isFiniteNum(baseCtx.return_1y_pct)) {
    const r1y = Number(baseCtx.return_1y_pct);
    items.push({ lbl: t("earnings.ctx.ret_1y"), val: fmtSigned(r1y, 1), cls: signClass(r1y), jump: false });
  }

  if (items.length) {
    const jumpTitle = escapeHtml(t("earnings.ctx.jump_fin"));
    metricsEl.innerHTML = items
      .map((it) => {
        if (it.jump) {
          return `<button type="button" class="hero-ctx-item hero-ctx-btn" data-jump-fundamentals="1" title="${jumpTitle}">
            <span class="hero-ctx-lbl">${escapeHtml(it.lbl)}</span>
            <span class="hero-ctx-val mono ${it.cls}">${escapeHtml(it.val)}</span>
          </button>`;
        }
        return `<div class="hero-ctx-item">
          <span class="hero-ctx-lbl">${escapeHtml(it.lbl)}</span>
          <span class="hero-ctx-val mono ${it.cls}">${escapeHtml(it.val)}</span>
        </div>`;
      })
      .join("");
    metricsEl.querySelectorAll("[data-jump-fundamentals]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const panel = $("fundamentals-panel");
        if (!panel) return;
        panel.scrollIntoView({ behavior: "smooth", block: "start" });
        panel.classList.remove("is-highlighted");
        void panel.offsetWidth;
        panel.classList.add("is-highlighted");
        setTimeout(() => panel.classList.remove("is-highlighted"), 1300);
      });
    });
  } else {
    metricsEl.innerHTML = "";
  }

  // Mini 52-week range gauge (context for pre-earnings positioning)
  const wLow = isFiniteNum(baseCtx.week52_low) ? Number(baseCtx.week52_low) : null;
  const wHigh = isFiniteNum(baseCtx.week52_high) ? Number(baseCtx.week52_high) : null;
  const spot = isFiniteNum(report.spot_price) ? Number(report.spot_price) : null;
  if (wLow !== null && wHigh !== null && wHigh > wLow && spot !== null) {
    const pctPos = Math.max(0, Math.min(100, ((spot - wLow) / (wHigh - wLow)) * 100));
    const distHigh = isFiniteNum(baseCtx.pct_from_52w_high)
      ? Number(baseCtx.pct_from_52w_high)
      : Math.min(0, ((spot - wHigh) / wHigh) * 100);
    const distText =
      distHigh >= -0.5
        ? t("earnings.ctx.w52_at_high")
        : t("earnings.ctx.w52_from_high", { pct: distHigh.toFixed(1) });
    w52El.innerHTML = `
      <div class="hero-52w-head">
        <span class="hero-ctx-lbl">${escapeHtml(t("earnings.ctx.w52_label"))}</span>
        <span class="hero-52w-dist mono ${distHigh >= -5 ? "is-near-high" : ""}">${escapeHtml(distText)}</span>
      </div>
      <div class="hero-52w-bar-row">
        <span class="hero-52w-bound mono">$${wLow.toFixed(2)}</span>
        <div class="hero-52w-track" aria-hidden="true">
          <span class="hero-52w-fill" style="width:${pctPos.toFixed(1)}%"></span>
          <span class="hero-52w-dot" style="left:${pctPos.toFixed(1)}%"></span>
        </div>
        <span class="hero-52w-bound mono">$${wHigh.toFixed(2)}</span>
      </div>
    `;
    w52El.classList.remove("hidden");
  } else {
    w52El.innerHTML = "";
    w52El.classList.add("hidden");
  }

  const showStrip = items.length > 0 || !w52El.classList.contains("hidden");
  stripEl.classList.toggle("hidden", !showStrip);
}

export function syncEarningsIcsButton(report) {
  const icsBtn = $("earnings-ics-btn");
  if (!icsBtn) return;
  const sched = resolveReportNextEarnings(report);
  const available = Boolean(report && sched && sched.earningsDate);
  icsBtn.classList.toggle("hidden", !available);
  icsBtn.disabled = !available;
  if (available) {
    const label = t("ics.add_earnings_title", {
      ticker: report.ticker,
      date: fmtDateShort(sched.earningsDate),
    });
    icsBtn.title = label;
    icsBtn.setAttribute("aria-label", label);
  }
}

export function renderEarningsReport(report) {
  const s = report.summary || {};
  const opt = report.options_implied || null;
  const events = Array.isArray(report.events) ? report.events : [];

  const pureIv = opt ? opt.pure_earnings_implied_move_pct : null;
  const totalIv = opt ? opt.total_expiry_implied_move_pct : null;
  const displayImplied = isFiniteNum(pureIv)
    ? Number(pureIv)
    : isFiniteNum(totalIv)
    ? Number(totalIv)
    : null;
  const impliedLabel = isFiniteNum(pureIv) ? t("earnings.kpi.pure_implied") : t("earnings.kpi.expiry_implied");

  // Compact Ticker Header
  $("hero-ticker").textContent = report.ticker;
  const heroLogoEl = $("hero-logo-img");
  if (heroLogoEl) {
    delete heroLogoEl.dataset.logoRetry;
    delete heroLogoEl.dataset.logoOrigSym;
    heroLogoEl.src = logoUrl(report.ticker);
    heroLogoEl.alt = report.ticker;
    heroLogoEl.classList.remove("hidden");
  }
  const companyEl = $("hero-company-name");
  if (companyEl) {
    const compName = fmtCompanyName(
      report.company_name ||
      (state.currentFundamentals &&
      state.currentFundamentals.ticker === report.ticker &&
      state.currentFundamentals.company_name) ||
      ""
    );
    companyEl.textContent = compName;
    companyEl.title = compName;
    companyEl.classList.toggle("hidden", !compName);
  }
  $("hero-spot").textContent = `$${Number(report.spot_price || 0).toFixed(2)}`;
  $("hero-asof").textContent = t("common.as_of", { date: fmtDateShort(report.as_of, t("common.na")) });

  const cacheBadge = $("hero-cache-badge");
  cacheBadge.textContent = report.cached ? t("common.cached") : t("common.live");
  cacheBadge.className = `status-tag mono ${report.cached ? "status-cached" : "status-live"}`;

  const nextEarn = opt && opt.next_earnings_date ? fmtDateShort(opt.next_earnings_date, t("common.tbd")) : t("common.tbd");
  $("hero-next-earnings").textContent = t("earnings.next_label", { date: nextEarn });
  $("hero-sub").textContent = t("earnings.study_sub", { q: events.length });
  syncEarningsIcsButton(report);
  if (state.activeTab === "earnings") {
    document.title = t("page.title_earnings", { ticker: report.ticker });
  }

  // v3.0 Hero Countdown Ring + Live Change Badge + Smart Verdict Pill + Expected Price Range Cone
  const chgBadge = $("hero-chg-badge");
  const qInfo = state.tickerQuotes[report.ticker] || null;
  const ctxChg = report.context && isFiniteNum(report.context.change_pct) ? Number(report.context.change_pct) : null;
  const liveChg = qInfo && isFiniteNum(qInfo.change_pct) ? Number(qInfo.change_pct) : ctxChg;
  if (chgBadge) {
    if (liveChg !== null) {
      chgBadge.textContent = fmtSigned(liveChg, 2);
      chgBadge.className = `hero-chg-pill mono ${signClass(liveChg)}`;
      chgBadge.classList.remove("hidden");
    } else {
      chgBadge.classList.add("hidden");
    }
  }

  renderHeroContextStrip(report);

  const ringEl = $("hero-countdown-ring");
  if (ringEl) {
    let daysUntil = null;
    const rawNext = opt && opt.next_earnings_date ? String(opt.next_earnings_date).slice(0, 10) : "";
    if (rawNext && /^\d{4}-\d{2}-\d{2}$/.test(rawNext)) {
      const targetMs = Date.parse(`${rawNext}T00:00:00Z`);
      const nowDate = new Date();
      const todayUtc = Date.UTC(nowDate.getUTCFullYear(), nowDate.getUTCMonth(), nowDate.getUTCDate());
      if (Number.isFinite(targetMs)) {
        const diffDays = Math.round((targetMs - todayUtc) / 86400000);
        if (diffDays >= 0) daysUntil = diffDays;
      }
    }
    const ringLbl =
      daysUntil === 0
        ? t("earnings.ring.today")
        : daysUntil !== null
        ? t("earnings.ring.days", { d: daysUntil })
        : t("earnings.ring.tbd");
    ringEl.innerHTML = renderCountdownRingSvg(daysUntil, ringLbl);
  }

  const valTag = (opt && opt.valuation_vs_history) || "N/A";
  const verdictEl = $("hero-verdict-pill");
  if (verdictEl) {
    const avgReal = isFiniteNum(s.avg_realized_move_pct) ? Math.abs(Number(s.avg_realized_move_pct)) : null;
    let verdictText = "";
    let verdictTone = "verdict-neutral";
    if (displayImplied !== null && avgReal !== null) {
      const vLow = String(valTag).toLowerCase();
      const vars = { imp: displayImplied.toFixed(2), avg: avgReal.toFixed(2) };
      if (vLow === "rich") {
        verdictText = t("earnings.verdict.rich", vars);
        verdictTone = "verdict-rich";
      } else if (vLow === "cheap") {
        verdictText = t("earnings.verdict.cheap", vars);
        verdictTone = "verdict-cheap";
      } else {
        verdictText = t("earnings.verdict.fair", vars);
        verdictTone = "verdict-fair";
      }
    } else if (avgReal !== null) {
      verdictText = t("earnings.verdict.neutral", { q: events.length, avg: avgReal.toFixed(2) });
    }
    if (verdictText) {
      verdictEl.textContent = verdictText;
      verdictEl.className = `hero-verdict-pill ${verdictTone}`;
      verdictEl.classList.remove("hidden");
    } else {
      verdictEl.classList.add("hidden");
    }
  }

  const rangeStrip = $("implied-range-strip");
  const rangeBody = $("implied-range-body");
  if (rangeStrip && rangeBody) {
    const coneHtml = renderExpectedRangeConeSvg(report.spot_price, displayImplied);
    if (coneHtml) {
      rangeBody.innerHTML = coneHtml;
      rangeStrip.classList.remove("hidden");
    } else {
      rangeBody.innerHTML = `<span class="range-cone-empty">${escapeHtml(t("earnings.range.unavail"))}</span>`;
      rangeStrip.classList.remove("hidden");
    }
  }

  // 1. Implied Move & Valuation
  $("kpi-implied-label").textContent = impliedLabel;
  const valEl = $("kpi-val-tag");
  valEl.textContent = tValuation(valTag);
  valEl.className = `val-tag mono ${
    valTag === "Rich" ? "val-rich" : valTag === "Cheap" ? "val-cheap" : valTag === "Fair" ? "val-fair" : "val-na"
  }`;
  $("kpi-implied-val").textContent = fmtAbsPm(displayImplied, 2);
  if (opt && isFiniteNum(opt.straddle_price) && isFiniteNum(opt.straddle_pct)) {
    $("kpi-implied-sub").textContent = `Straddle $${Number(opt.straddle_price).toFixed(2)} (${Number(opt.straddle_pct).toFixed(2)}%)`;
  } else if (opt && opt.selected_expiry) {
    $("kpi-implied-sub").textContent = `${fmtDateShort(opt.selected_expiry)} (${opt.dte_days} ${t("common.dte")})`;
  } else {
    $("kpi-implied-sub").textContent = t("earnings.kpi.options_unavail");
  }

  // 2. Avg / Median Realized Move
  $("kpi-quarters-tag").textContent = `${events.length}${t("common.q_suffix")}`;
  $("kpi-realized-val").textContent = fmtAbsPm(s.avg_realized_move_pct, 2);
  $("kpi-realized-sub").textContent = t("earnings.kpi.median", { val: fmtAbsPm(s.median_realized_move_pct, 2) });

  // 3. Exceedance Rate
  const exceedCount =
    displayImplied !== null
      ? events.filter((e) => Math.abs(Number(e.day1_move_pct)) > displayImplied).length
      : 0;
  const exceedPct = displayImplied !== null && events.length ? Math.round((exceedCount / events.length) * 100) : null;
  $("kpi-exceed-tag").textContent = displayImplied !== null ? `${exceedCount}/${events.length}` : "--";
  $("kpi-exceed-val").textContent = exceedPct !== null ? `${exceedPct}%` : t("common.na");
  $("kpi-exceed-sub").textContent =
    displayImplied !== null
      ? t("earnings.kpi.exceed_sub", { val: displayImplied.toFixed(2) })
      : t("earnings.kpi.no_implied");

  // 4. EPS Beat vs Up-Day %
  const upDays = events.filter((e) => Number(e.day1_move_pct) > 0).length;
  const upPct = events.length ? Math.round((upDays / events.length) * 100) : 0;
  $("kpi-up-tag").textContent = t("earnings.pro.up_tag", { pct: upPct });
  $("kpi-beat-val").textContent = fmtPctInt(s.eps_beat_rate_pct);
  $("kpi-beat-sub").textContent = t("earnings.pro.pos_closes", { up: upDays, total: events.length });

  // 5. Intraday Momentum / Follow-Thru
  const gapEvents = events.filter((e) => e.gap_behavior !== "Flat Open");
  const followThru = gapEvents.filter((e) => String(e.gap_behavior || "").endsWith("& Go")).length;
  const ftPct = gapEvents.length ? Math.round((followThru / gapEvents.length) * 100) : null;
  const styleLabel = ftPct === null ? "N/A" : ftPct >= 55 ? "Momentum" : ftPct <= 45 ? "Mean-Rev" : "Balanced";
  const styleEl = $("kpi-style-tag");
  styleEl.textContent = tStyle(styleLabel);
  styleEl.className = `val-tag mono ${
    styleLabel === "Momentum" ? "val-cheap" : styleLabel === "Mean-Rev" ? "val-fair" : "val-na"
  }`;
  $("kpi-ft-val").textContent = ftPct !== null ? `${ftPct}%` : t("common.na");
  $("kpi-ft-sub").textContent = gapEvents.length
    ? t("earnings.pro.ft_sub", { count: followThru, total: gapEvents.length })
    : t("earnings.pro.no_gaps");

  // 6. Gap-Up Fade / Gap-Dn Bounce
  const upCnt = Number(s.gap_up_count || 0);
  const dnCnt = Number(s.gap_down_count || 0);
  $("kpi-gap-counts").textContent = `${upCnt}↑ / ${dnCnt}↓`;
  $("kpi-fade-bounce-val").textContent = `${fmtPctInt(s.gap_up_fade_rate_pct)} / ${fmtPctInt(s.gap_down_bounce_rate_pct)}`;
  $("kpi-fade-bounce-sub").textContent = t("earnings.pro.gap_fade_sub");

  // 7. 5D / 20D Drift
  const d5El = $("kpi-drift-val");
  d5El.textContent = fmtArrowSigned(s.avg_drift_5d_pct, 2);
  d5El.className = `metric-val mono ${signClass(s.avg_drift_5d_pct)}`;
  $("kpi-drift-sub").textContent = t("earnings.pro.drift_20d", { val: fmtArrowSigned(s.avg_drift_20d_pct, 2) });

  // 8. Options Expiry & BS ATM IV
  const ivSrcMap = {
    black_scholes_solver: t("earnings.kpi.iv_src_bs"),
    market_feed: t("earnings.kpi.iv_src_feed"),
    unavailable: "--",
  };
  $("kpi-iv-src").textContent = opt ? ivSrcMap[opt.iv_source] || "IV" : "--";
  if (opt && isFiniteNum(opt.post_earnings_atm_iv)) {
    $("kpi-iv-val").textContent = `${(Number(opt.post_earnings_atm_iv) * 100).toFixed(1)}%`;
  } else {
    $("kpi-iv-val").textContent = t("common.na");
  }
  if (opt && opt.selected_expiry) {
    const strikePart = isFiniteNum(opt.atm_strike) ? ` · K=$${Number(opt.atm_strike).toFixed(1)}` : "";
    $("kpi-iv-sub").textContent = `${fmtDateShort(opt.selected_expiry)} (${opt.dte_days} ${t("common.dte")})${strikePart}`;
  } else {
    $("kpi-iv-sub").textContent = t("earnings.kpi.options_unavail");
  }

  // Options methodology note
  const noteEl = $("options-note-bar");
  if (opt && opt.note) {
    noteEl.textContent = t("earnings.note_prefix", { note: tOptionsNote(opt.note) });
    noteEl.classList.remove("hidden");
  } else {
    noteEl.classList.add("hidden");
  }

  // BoardUI + v3.0 Micro-Charts inside the 4 Hero KPI Cards
  const pal = getChartPalette();
  const chronologicalEvents = [...events].reverse();
  const absMovesAsc = chronologicalEvents.map((e) => Math.abs(Number(e.day1_move_pct))).filter(isFiniteNum);
  const sparkImpliedEl = $("spark-implied");
  if (sparkImpliedEl) {
    sparkImpliedEl.innerHTML =
      displayImplied !== null
        ? renderBellCurveMicroSvg(pal.amber)
        : renderSparklineSvg(absMovesAsc, { stroke: pal.neutralSpark });
  }
  const sparkRealizedEl = $("spark-realized");
  if (sparkRealizedEl) {
    sparkRealizedEl.innerHTML = renderSparklineSvg(absMovesAsc, {
      stroke: pal.pos,
    });
  }
  const sparkExceedEl = $("spark-exceed");
  if (sparkExceedEl) {
    sparkExceedEl.innerHTML = renderSegmentedGauge(exceedPct ?? 0, 10);
  }
  const sparkIvEl = $("spark-iv");
  if (sparkIvEl) {
    const ivPctVal = opt && isFiniteNum(opt.post_earnings_atm_iv) ? Number(opt.post_earnings_atm_iv) * 100 : null;
    const ivBarPct = ivPctVal !== null ? Math.min(100, (ivPctVal / 150) * 100) : 0;
    const ivTone = ivPctVal === null ? "slate" : ivPctVal >= 85 ? "neg" : ivPctVal >= 45 ? "amber" : "pos";
    sparkIvEl.innerHTML = renderGaugeBar(ivBarPct, ivTone);
  }

  // Progressive Kobra Pro Quant 1-Line Summary Preview
  const proPreview = $("pro-strip-preview");
  if (proPreview) {
    const styleDisplay = styleLabel !== "N/A" ? ` · ${tStyle(styleLabel)}` : "";
    const previewParts = [
      t("earnings.pro.preview_beat", { beat: fmtPctInt(s.eps_beat_rate_pct), up: upPct }),
      `${t("earnings.pro.preview_ft", { ft: ftPct !== null ? `${ftPct}%` : t("common.na") })}${styleDisplay}`,
      t("earnings.pro.preview_gap", {
        fade: fmtPctInt(s.gap_up_fade_rate_pct),
        bounce: fmtPctInt(s.gap_down_bounce_rate_pct),
      }),
      t("earnings.pro.preview_drift", { drift: fmtArrowSigned(s.avg_drift_5d_pct, 2) }),
    ];
    proPreview.textContent = previewParts.join("   ·   ");
  }

  // Chart + ATM Greeks + Scenario Simulator + Table
  renderEarningsChart(report);
  renderAtmGreeks(opt, report.spot_price);
  renderEventsTable(events);
}

// --- ATM Options & Greeks Panel (32% Right Panel) ---
export function renderAtmGreeks(opt, fallbackSpot = null) {
  const body = $("greeks-body");
  const expMeta = $("greeks-expiry-meta");

  if (opt && opt.selected_expiry) {
    expMeta.textContent = `${fmtDateShort(opt.selected_expiry)} · ${opt.dte_days} ${t("common.dte")}`;
  } else {
    expMeta.textContent = t("earnings.kpi.no_expiry");
  }

  const g = opt && opt.atm_greeks ? opt.atm_greeks : null;

  const summaryStripHtml =
    opt && isFiniteNum(opt.atm_strike)
      ? `
        <div class="greeks-summary-strip">
          <div class="greeks-stat">
            <div class="greeks-stat-lbl">${escapeHtml(t("greeks.atm_strike"))}</div>
            <div class="greeks-stat-val mono">$${Number(opt.atm_strike).toFixed(2)}</div>
          </div>
          <div class="greeks-stat">
            <div class="greeks-stat-lbl">${escapeHtml(t("greeks.call_put_mid"))}</div>
            <div class="greeks-stat-val mono">${fmtNum(opt.call_mid, 2, "$")} / ${fmtNum(opt.put_mid, 2, "$")}</div>
          </div>
          <div class="greeks-stat">
            <div class="greeks-stat-lbl">${escapeHtml(t("greeks.straddle"))}</div>
            <div class="greeks-stat-val mono text-amber">${fmtNum(opt.straddle_price, 2, "$")}</div>
          </div>
        </div>
      `
      : "";

  if (!g || !g.call || !g.put) {
    body.innerHTML = `${summaryStripHtml}<div class="greeks-empty">${escapeHtml(t("greeks.unavail"))}</div>`;
    initScenarioSimulator(null, fallbackSpot);
    return;
  }

  const call = g.call;
  const put = g.put;
  const straddleTheta = g.straddle_theta_daily;
  const straddleVega = g.straddle_vega_per_1pct;
  const thetaValCls = isFiniteNum(straddleTheta) && Number(straddleTheta) > 0 ? "pos" : "neg";

  body.innerHTML = `
    ${summaryStripHtml}
    <table class="greeks-table">
      <thead>
        <tr>
          <th>${escapeHtml(t("greeks.col.greek"))}</th>
          <th class="num">${escapeHtml(t("greeks.col.call"))}</th>
          <th class="num">${escapeHtml(t("greeks.col.put"))}</th>
        </tr>
      </thead>
      <tbody>
        <tr>
          <td class="greek-name">${escapeHtml(t("greeks.bs_price"))}</td>
          <td class="num mono">${fmtNum(call.price, 2, "$")}</td>
          <td class="num mono">${fmtNum(put.price, 2, "$")}</td>
        </tr>
        <tr>
          <td class="greek-name">${escapeHtml(t("greeks.delta"))}</td>
          <td class="num mono pos">${fmtSigned(call.delta, 3, "")}</td>
          <td class="num mono neg">${fmtSigned(put.delta, 3, "")}</td>
        </tr>
        <tr>
          <td class="greek-name">${escapeHtml(t("greeks.gamma"))}</td>
          <td class="num mono">${fmtNum(call.gamma, 4)}</td>
          <td class="num mono">${fmtNum(put.gamma, 4)}</td>
        </tr>
        <tr>
          <td class="greek-name">${escapeHtml(t("greeks.vega"))}</td>
          <td class="num mono">${fmtNum(call.vega_per_1pct, 3, "$")}</td>
          <td class="num mono">${fmtNum(put.vega_per_1pct, 3, "$")}</td>
        </tr>
        <tr>
          <td class="greek-name">${escapeHtml(t("greeks.theta"))}</td>
          <td class="num mono ${signClass(call.theta_daily)}">${fmtDollarSigned(call.theta_daily, 3)}</td>
          <td class="num mono ${signClass(put.theta_daily)}">${fmtDollarSigned(put.theta_daily, 3)}</td>
        </tr>
      </tbody>
    </table>
    <div class="theta-burn-box">
      <div>
        <div class="theta-burn-lbl">${escapeHtml(t("greeks.theta_burn"))}</div>
        <div class="theta-burn-sub mono">${escapeHtml(t("greeks.straddle_vega", { val: fmtNum(straddleVega, 3, "$") }))}</div>
      </div>
      <div class="theta-burn-val mono ${thetaValCls}">${fmtDollarSigned(straddleTheta, 2, t("greeks.per_day"))}</div>
    </div>
  `;
  initScenarioSimulator(opt, fallbackSpot);
}

// --- Interactive Inline SVG Bar Chart (Earnings) ---
export function renderEarningsChart(report, { animate = true } = {}) {
  const container = $("earnings-chart-container");
  const events = Array.isArray(report.events) ? [...report.events].reverse() : [];
  const opt = report.options_implied || {};
  const metric = state.chartMetric;

  const pureIv = opt.pure_earnings_implied_move_pct;
  const totalIv = opt.total_expiry_implied_move_pct;
  const rawImplied = isFiniteNum(pureIv) ? Number(pureIv) : isFiniteNum(totalIv) ? Number(totalIv) : null;
  const impliedMove = metric === "day1_move_pct" ? rawImplied : null;

  const metricMeta = {
    day1_move_pct: {
      title: t("earnings.chart.day1_title"),
      sub: t("earnings.chart.day1_sub"),
    },
    gap_pct: {
      title: t("earnings.chart.gap_title"),
      sub: t("earnings.chart.gap_sub"),
    },
    drift_5d_pct: {
      title: t("earnings.chart.drift_title"),
      sub: t("earnings.chart.drift_sub"),
    },
  };
  const info = metricMeta[metric] || metricMeta.day1_move_pct;
  $("chart-title").textContent = info.title;
  $("chart-subtitle").textContent = `${info.sub}${
    impliedMove !== null ? t("earnings.chart.implied_band", { val: impliedMove.toFixed(1) }) : ""
  }`;

  const width = 660;
  const height = 248;
  const padL = 44;
  const padR = impliedMove !== null ? 68 : 16;
  const padT = 22;
  const padB = 34;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  if (!events.length) {
    container.innerHTML = `
      <svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg">
        <text x="${width / 2}" y="${height / 2}" text-anchor="middle" fill="#5C6470" font-size="12" font-family="IBM Plex Sans, Helvetica Neue, Arial, sans-serif">
          ${escapeHtml(t("earnings.chart.empty"))}
        </text>
      </svg>`;
    return;
  }

  const numericValues = events
    .map((e) => e[metric])
    .filter(isFiniteNum)
    .map(Number);

  const maxAbs = Math.max(
    ...numericValues.map((v) => Math.abs(v)),
    impliedMove !== null ? Math.abs(impliedMove) : 0,
    6
  );
  const step = maxAbs > 18 ? 10 : maxAbs > 8 ? 5 : 2;
  const yLim = Math.max(step * 2, (Math.floor(maxAbs / step) + 1) * step);

  const yOf = (v) => padT + ((yLim - v) / (2 * yLim)) * plotH;
  const zeroY = yOf(0);

  const pal = getChartPalette();
  const svgParts = [
    `<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Historical earnings move bar chart">`,
  ];

  // Ultra-subtle theme-aware gridlines
  for (let tick = -yLim; tick <= yLim + 0.001; tick += step) {
    const yy = yOf(tick);
    const isZero = Math.abs(tick) < 0.01;
    const stroke = isZero ? pal.zeroLine : pal.grid;
    const sw = isZero ? "1.2" : "1";
    const label = isZero ? "0%" : `${tick > 0 ? "+" : ""}${Math.round(tick)}%`;
    svgParts.push(
      `<line x1="${padL}" y1="${yy.toFixed(1)}" x2="${width - padR}" y2="${yy.toFixed(1)}" stroke="${stroke}" stroke-width="${sw}" />`
    );
    svgParts.push(
      `<text x="${padL - 7}" y="${(yy + 3.5).toFixed(1)}" text-anchor="end" fill="${pal.axisText}" font-size="10" font-family="IBM Plex Mono, Consolas, monospace">${label}</text>`
    );
  }

  // Amber dashed Implied Band with guaranteed non-overlapping right-side labels
  if (impliedMove !== null && impliedMove > 0) {
    const yTop = yOf(impliedMove);
    const yBot = yOf(-impliedMove);
    svgParts.push(
      `<rect x="${padL}" y="${yTop.toFixed(1)}" width="${plotW}" height="${Math.max(1, yBot - yTop).toFixed(1)}" fill="${pal.amberBandFill}" fill-opacity="${pal.amberBandOpacity}" />`
    );
    svgParts.push(
      `<line x1="${padL}" y1="${yTop.toFixed(1)}" x2="${width - padR}" y2="${yTop.toFixed(1)}" stroke="${pal.amber}" stroke-width="1.2" stroke-dasharray="5,3" />`
    );
    svgParts.push(
      `<line x1="${padL}" y1="${yBot.toFixed(1)}" x2="${width - padR}" y2="${yBot.toFixed(1)}" stroke="${pal.amber}" stroke-width="1.2" stroke-dasharray="5,3" />`
    );

    let topLblY = yTop + 3.5;
    let botLblY = yBot + 3.5;
    const minGap = 14;
    if (botLblY - topLblY < minGap) {
      const mid = (topLblY + botLblY) / 2;
      topLblY = mid - minGap / 2;
      botLblY = mid + minGap / 2;
    }
    topLblY = Math.max(padT + 8, Math.min(height - padB - minGap, topLblY));
    botLblY = Math.max(topLblY + minGap, Math.min(height - padB - 2, botLblY));

    const lblX = width - padR + 6;
    svgParts.push(
      `<text x="${lblX}" y="${topLblY.toFixed(1)}" text-anchor="start" fill="${pal.amber}" font-size="9.5" font-weight="700" font-family="IBM Plex Mono, Consolas, monospace">+${impliedMove.toFixed(1)}% IV</text>`
    );
    svgParts.push(
      `<text x="${lblX}" y="${botLblY.toFixed(1)}" text-anchor="start" fill="${pal.amber}" font-size="9.5" font-weight="700" font-family="IBM Plex Mono, Consolas, monospace">-${impliedMove.toFixed(1)}% IV</text>`
    );
  }

  // Kobra vertical dashed crosshair guide (tracks active hovered/focused bar)
  svgParts.push(
    `<line class="chart-crosshair" x1="0" y1="${padT}" x2="0" y2="${(height - padB).toFixed(1)}" />`
  );

  // Bars
  const slotW = plotW / events.length;
  const barW = Math.min(30, Math.max(8, slotW * 0.56));
  const showAllBarLabels = events.length <= 14;

  events.forEach((ev, idx) => {
    const rawVal = ev[metric];
    const cx = padL + (idx + 0.5) * slotW;
    const qLabel = shortQuarter(ev.earnings_date);

    if (events.length <= 14 || idx % 2 === 0) {
      svgParts.push(
        `<text x="${cx.toFixed(1)}" y="${height - 10}" text-anchor="middle" fill="${pal.xText}" font-size="9.5" font-family="Plus Jakarta Sans, IBM Plex Sans, Helvetica Neue, Arial, sans-serif">${escapeHtml(qLabel)}</text>`
      );
    }

    if (!isFiniteNum(rawVal)) {
      svgParts.push(
        `<text x="${cx.toFixed(1)}" y="${(zeroY - 5).toFixed(1)}" text-anchor="middle" fill="${pal.axisText}" font-size="9">N/A</text>`
      );
      return;
    }

    const v = Number(rawVal);
    const yv = yOf(v);
    const bx = cx - barW / 2;
    const by = Math.min(yv, zeroY);
    const bh = Math.max(2, Math.abs(yv - zeroY));
    const isPos = v >= 0;
    const exceeds = impliedMove !== null && Math.abs(v) > impliedMove;
    const fill = isPos ? pal.pos : pal.neg;
    const opacity = exceeds ? "0.96" : "0.84";
    const animCls = animate ? (isPos ? "bar-anim-up" : "bar-anim-down") : "";
    const valAnimCls = animate ? "bar-val-anim" : "";
    const delayMs = animate ? Math.min(idx * 16, 200) : 0;
    const slotLeft = padL + idx * slotW;
    const barAria = `${fmtDateShort(ev.earnings_date)} ${ev.session || ""} ${info.title}: ${fmtSigned(v, 1)}`;

    svgParts.push(
      `<rect class="bar-slot-hit" data-idx="${idx}" x="${slotLeft.toFixed(1)}" y="${padT}" width="${slotW.toFixed(1)}" height="${plotH.toFixed(1)}" />`
    );
    svgParts.push(
      `<rect class="bar-hit${animCls ? ` ${animCls}` : ""}" style="--bar-delay:${delayMs}ms" data-idx="${idx}" data-cx="${cx.toFixed(1)}" tabindex="0" role="button" aria-label="${escapeHtml(
        barAria
      )}" x="${bx.toFixed(1)}" y="${by.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="5" fill="${fill}" fill-opacity="${opacity}" />`
    );

    if (showAllBarLabels) {
      let lblY = isPos ? by - 5 : by + bh + 11;
      lblY = Math.max(12, Math.min(height - padB + 4, lblY));
      svgParts.push(
        `<text${valAnimCls ? ` class="${valAnimCls}"` : ""} x="${cx.toFixed(1)}" y="${lblY.toFixed(1)}" text-anchor="middle" fill="${fill}" font-size="9" font-weight="700" font-family="IBM Plex Mono, Consolas, monospace" style="--bar-delay:${delayMs}ms;paint-order:stroke;stroke:${pal.valStroke};stroke-width:3px;stroke-linejoin:round;pointer-events:none;">${v >= 0 ? "+" : ""}${v.toFixed(1)}%</text>`
      );
    }
  });

  svgParts.push("</svg>");
  container.innerHTML = svgParts.join("\n");

  const tooltip = $("chart-tooltip");
  const stage = container.parentElement;
  const metricLabels = {
    day1_move_pct: t("earnings.chart.btn_day1"),
    gap_pct: t("earnings.chart.btn_gap"),
    drift_5d_pct: t("earnings.chart.btn_drift"),
  };
  const activeMetricLbl = metricLabels[metric] || t("earnings.chart.btn_day1");

  bindChartBarInteractions(container, stage, tooltip, events, (ev) => {
    const primaryVal = ev[metric];
    const epsParts = [];
    if (isFiniteNum(ev.eps_surprise_pct)) {
      epsParts.push(fmtSigned(ev.eps_surprise_pct, 1));
    }
    if (isFiniteNum(ev.eps_actual) && isFiniteNum(ev.eps_estimate)) {
      epsParts.push(`(${fmtNum(ev.eps_actual, 2, "$")} vs ${fmtNum(ev.eps_estimate, 2, "$")})`);
    }
    const epsRowHtml = epsParts.length
      ? `<div class="tt-row"><span>${escapeHtml(t("earnings.chart.tt_eps"))}</span><span class="mono ${signClass(ev.eps_surprise_pct)}">${escapeHtml(
          epsParts.join(" ")
        )}</span></div>`
      : "";
    return `
      <div class="tt-head mono">
        <span>${escapeHtml(fmtDateShort(ev.earnings_date))}</span>
        <span class="tt-head-sub">${escapeHtml(ev.session || "")}</span>
      </div>
      <div class="tt-primary">
        <span class="tt-primary-lbl">${escapeHtml(activeMetricLbl)}</span>
        <span class="tt-primary-val mono ${signClass(primaryVal)}">${fmtSigned(primaryVal, 1)}</span>
      </div>
      <div class="tt-row"><span>${escapeHtml(t("earnings.chart.btn_day1"))}</span><strong class="mono ${signClass(ev.day1_move_pct)}">${fmtSigned(ev.day1_move_pct, 2)}</strong></div>
      <div class="tt-row"><span>${escapeHtml(t("earnings.chart.btn_gap"))}</span><span class="mono ${signClass(ev.gap_pct)}">${fmtSigned(ev.gap_pct, 2)}</span></div>
      <div class="tt-row"><span>${escapeHtml(t("earnings.chart.btn_drift"))}</span><span class="mono ${signClass(ev.drift_5d_pct)}">${fmtSigned(ev.drift_5d_pct, 2)}</span></div>
      ${epsRowHtml}
      <div class="tt-row"><span>${escapeHtml(t("earnings.chart.tt_behavior"))}</span><span>${escapeHtml(tGapBehavior(ev.gap_behavior) || "—")}</span></div>
    `;
  });
}

// --- Dense 12-Quarter Historical Table (Client-Side Sortable) ---
const EARNINGS_STR_SORT_KEYS = new Set(["earnings_date", "session", "reaction_date", "gap_behavior"]);

function sortEarningsEvents(events) {
  const key = state.earningsTableSortKey || "earnings_date";
  const dir = state.earningsTableSortDir === "asc" ? 1 : -1;
  return [...events].sort((a, b) => {
    const va = a[key];
    const vb = b[key];
    const aEmpty = va === null || va === undefined || va === "";
    const bEmpty = vb === null || vb === undefined || vb === "";
    if (aEmpty && bEmpty) return 0;
    if (aEmpty) return 1;
    if (bEmpty) return -1;
    if (EARNINGS_STR_SORT_KEYS.has(key)) {
      return String(va).localeCompare(String(vb)) * dir;
    }
    return (Number(va) - Number(vb)) * dir;
  });
}

function updateEarningsTableSortHeaders() {
  document.querySelectorAll("#earnings-events-table thead th.sortable").forEach((th) => {
    const active = th.dataset.sort === state.earningsTableSortKey;
    th.classList.toggle("sort-active", active);
    th.setAttribute("aria-sort", active ? (state.earningsTableSortDir === "asc" ? "ascending" : "descending") : "none");
    const ind = th.querySelector(".sort-ind");
    if (ind) {
      ind.textContent = active ? (state.earningsTableSortDir === "asc" ? "▲" : "▼") : "";
    }
  });
}

export function bindEarningsTableSort() {
  document.querySelectorAll("#earnings-events-table thead th.sortable").forEach((th) => {
    const toggle = () => {
      const sortKey = th.dataset.sort;
      if (!sortKey) return;
      if (state.earningsTableSortKey === sortKey) {
        state.earningsTableSortDir = state.earningsTableSortDir === "asc" ? "desc" : "asc";
      } else {
        state.earningsTableSortKey = sortKey;
        state.earningsTableSortDir = sortKey === "session" || sortKey === "gap_behavior" ? "asc" : "desc";
      }
      if (state.currentReport && Array.isArray(state.currentReport.events)) {
        renderEventsTable(state.currentReport.events);
      }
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

export function renderEventsTable(events) {
  const tbody = $("events-tbody");
  $("table-meta").textContent = t("earnings.table.meta", { count: events.length });
  updateEarningsTableSortHeaders();

  if (!events.length) {
    tbody.innerHTML =
      `<tr><td colspan="12" class="table-empty-cell">${escapeHtml(t("earnings.table.empty"))}</td></tr>`;
    return;
  }

  const sorted = sortEarningsEvents(events);
  tbody.innerHTML = sorted
    .map((ev) => {
      const beh = String(ev.gap_behavior || "Flat Open");
      const behCls = beh.endsWith("& Go") ? "beh-go" : beh === "Flat Open" ? "beh-flat" : "beh-fade";
      return `
        <tr>
          <td class="mono">${escapeHtml(fmtDateShort(ev.earnings_date))}</td>
          <td><span class="sess-code mono">${escapeHtml(ev.session)}</span></td>
          <td class="mono text-secondary">${escapeHtml(fmtDateShort(ev.reaction_date))}</td>
          <td class="num mono">${fmtNum(ev.eps_estimate, 2, "$")}</td>
          <td class="num mono">${fmtNum(ev.eps_actual, 2, "$")}</td>
          <td class="num mono ${signClass(ev.eps_surprise_pct)}">${fmtSigned(ev.eps_surprise_pct, 1)}</td>
          <td class="num mono ${signClass(ev.gap_pct)}">${fmtSigned(ev.gap_pct, 2)}</td>
          <td class="num mono ${signClass(ev.intraday_pct)}">${fmtSigned(ev.intraday_pct, 2)}</td>
          <td class="num mono cell-strong ${signClass(ev.day1_move_pct)}">${fmtArrowSigned(ev.day1_move_pct, 2)}</td>
          <td class="num mono ${signClass(ev.drift_5d_pct)}">${fmtSigned(ev.drift_5d_pct, 2)}</td>
          <td class="num mono ${signClass(ev.drift_20d_pct)}">${fmtSigned(ev.drift_20d_pct, 2)}</td>
          <td><span class="beh-text ${behCls}">${escapeHtml(tGapBehavior(beh))}</span></td>
        </tr>
      `;
    })
    .join("");
}
