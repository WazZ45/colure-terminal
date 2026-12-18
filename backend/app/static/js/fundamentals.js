/* Catalyst Terminal — Quarterly Financials Panel, Chart & Table */

import { bindChartBarInteractions, renderGaugeBar, renderSparklineSvg } from "./charts.js";
import { t, tTrend } from "./i18n.js";
import { $, state } from "./state.js";
import { getChartPalette } from "./theme.js";
import { escapeHtml, fmtArrowSigned, fmtDateShort, fmtPctFixed, fmtSigned, fmtUsdMillions, fmtUsdMillionsCompact, isFiniteNum, niceCeiling, shortQuarter, signClass } from "./utils.js";

// --- SEC EDGAR Quarterly Financials (Non-Blocking + AbortController) ---
let fundamentalsAbortController = null;

let fundamentalsRequestSeq = 0;

export async function loadFundamentals(ticker, refresh = false, onLoaded = null) {
  if (fundamentalsAbortController) {
    fundamentalsAbortController.abort();
  }
  fundamentalsAbortController = new AbortController();
  const reqId = ++fundamentalsRequestSeq;
  state.currentFundamentals = null;

  $("fundamentals-meta").textContent = t("fund.syncing", { ticker });
  const trendTag = $("fundamentals-trend-tag");
  trendTag.textContent = "--";
  trendTag.className = "val-tag val-na mono hidden";
  $("fundamentals-content").classList.add("hidden");
  $("fundamentals-unavailable").classList.add("hidden");
  const loadingText = $("fundamentals-loading-text");
  if (loadingText) {
    loadingText.textContent = t("fund.loading_sr", { ticker });
  }
  $("fundamentals-loading").classList.remove("hidden");

  const url = `/api/v1/fundamentals/${encodeURIComponent(ticker)}?quarters=8${refresh ? "&refresh=true" : ""}`;
  try {
    const resp = await fetch(url, { signal: fundamentalsAbortController.signal });
    if (reqId !== fundamentalsRequestSeq) return;
    if (!resp.ok) {
      let detail = `HTTP ${resp.status}`;
      try {
        const errJson = await resp.json();
        if (errJson && errJson.detail) detail = errJson.detail;
      } catch {
        // ignore parse error
      }
      const err = new Error(detail);
      err.status = resp.status;
      throw err;
    }
    const data = await resp.json();
    if (reqId !== fundamentalsRequestSeq) return;
    state.currentFundamentals = data;
    renderFundamentals(data);
    if (typeof onLoaded === "function") onLoaded(data);
  } catch (err) {
    if (err && err.name === "AbortError") return;
    if (reqId !== fundamentalsRequestSeq) return;
    const retryable = !err || err.status !== 404;
    renderFundamentalsUnavailable(ticker, err && err.message ? err.message : "Unavailable", retryable);
  }
}

export function renderFundamentalsUnavailable(ticker, reason, retryable = false) {
  $("fundamentals-loading").classList.add("hidden");
  $("fundamentals-content").classList.add("hidden");
  $("fundamentals-meta").textContent = t("fund.unavail_meta", { ticker });
  const trendTag = $("fundamentals-trend-tag");
  trendTag.className = "val-tag val-na mono hidden";
  const isNotFound = !retryable || /^HTTP 404$/i.test(String(reason || ""));
  const msg = isNotFound
    ? t("fund.unavail_404", { ticker })
    : t("fund.unavail_err", { ticker });
  $("fundamentals-unavailable-text").textContent = msg;
  const retryBtn = $("fundamentals-retry-btn");
  if (retryBtn) {
    retryBtn.classList.toggle("hidden", isNotFound);
  }
  $("fundamentals-unavailable").classList.remove("hidden");
}

export function renderFundamentals(data) {
  const summary = data.summary || {};
  const rawQuarters = Array.isArray(data.quarters) ? data.quarters : [];
  const ticker = data.ticker || state.ticker;
  const companyEl = $("hero-company-name");
  if (companyEl && data.company_name && ticker === state.ticker && !companyEl.textContent.trim()) {
    companyEl.textContent = data.company_name;
    companyEl.title = data.company_name;
    companyEl.classList.remove("hidden");
  }

  const metaParts = [];
  if (data.company_name) metaParts.push(data.company_name);
  if (data.as_of) metaParts.push(t("common.as_of", { date: fmtDateShort(data.as_of) }));
  $("fundamentals-meta").textContent = metaParts.length ? metaParts.join(" · ") : t("fund.sec_filings", { ticker });

  if (!rawQuarters.length) {
    $("fundamentals-loading").classList.add("hidden");
    $("fundamentals-content").classList.add("hidden");
    $("fundamentals-trend-tag").className = "val-tag val-na mono hidden";
    $("fundamentals-unavailable-text").textContent = t("fund.unavail_empty", { ticker });
    $("fundamentals-unavailable").classList.remove("hidden");
    return;
  }

  // Sort most-recent-first for table, chronological ascending for bar chart
  const quartersDesc = [...rawQuarters].sort((a, b) =>
    String(b.period_end || "").localeCompare(String(a.period_end || ""))
  );
  const quartersAsc = [...quartersDesc].reverse();
  const latestQ = quartersDesc[0] || {};
  const qCount = summary.quarters_available ?? quartersDesc.length;

  // Trend semantic badge: Expanding / Stable / Contracting
  const trendRaw = summary.revenue_trend ? String(summary.revenue_trend) : "";
  const trendTag = $("fundamentals-trend-tag");
  if (trendRaw) {
    const lower = trendRaw.toLowerCase();
    const trendCls =
      lower === "expanding"
        ? "val-cheap"
        : lower === "contracting"
        ? "val-rich"
        : lower === "stable"
        ? "val-fair"
        : "val-na";
    trendTag.textContent = tTrend(trendRaw);
    trendTag.className = `val-tag mono ${trendCls}`;
  } else {
    trendTag.className = "val-tag val-na mono hidden";
  }

  // 4-Column Summary Strip
  $("fund-quarters-tag").textContent = `${qCount}${t("common.q_suffix")}`;
  const latestRev = isFiniteNum(summary.latest_revenue_musd) ? summary.latest_revenue_musd : latestQ.revenue_musd;
  $("fund-rev-val").textContent = fmtUsdMillions(latestRev, 2, 1, t("common.na"));
  $("fund-rev-sub").textContent = `${latestQ.fiscal_label || latestQ.period_end || t("fund.kpi.latest_tag")}${
    latestQ.form ? ` · ${latestQ.form}` : ""
  }`;

  const yoyVal = isFiniteNum(summary.latest_revenue_yoy_pct) ? summary.latest_revenue_yoy_pct : latestQ.revenue_yoy_pct;
  const yoyEl = $("fund-yoy-val");
  yoyEl.textContent = fmtArrowSigned(yoyVal, 1);
  yoyEl.className = `metric-val mono ${signClass(yoyVal)}`;
  $("fund-yoy-tag").textContent = data.cached ? t("common.cached") : t("fund.kpi.yoy_tag");
  $("fund-yoy-sub").textContent = trendRaw ? t("fund.kpi.trend_sub", { trend: tTrend(trendRaw) }) : t("fund.kpi.yoy_sub");

  const netMargin = isFiniteNum(summary.latest_net_margin_pct)
    ? summary.latest_net_margin_pct
    : latestQ.net_margin_pct;
  const nmEl = $("fund-net-margin-val");
  nmEl.textContent = fmtPctFixed(netMargin, 1, t("common.na"));
  nmEl.className = `metric-val mono ${signClass(netMargin)}`;
  $("fund-net-margin-sub").textContent = isFiniteNum(summary.avg_net_margin_pct)
    ? t("fund.kpi.avg_q", { q: qCount, val: Number(summary.avg_net_margin_pct).toFixed(1) })
    : t("fund.kpi.net_margin_fallback");

  const grossMargin = isFiniteNum(summary.latest_gross_margin_pct)
    ? summary.latest_gross_margin_pct
    : latestQ.gross_margin_pct;
  $("fund-gross-margin-val").textContent = fmtPctFixed(grossMargin, 1, t("common.na"));
  $("fund-gross-margin-sub").textContent = isFiniteNum(latestQ.operating_margin_pct)
    ? t("fund.kpi.op_margin", { val: Number(latestQ.operating_margin_pct).toFixed(1) })
    : t("fund.kpi.gross_margin_fallback");

  $("fund-chart-meta").textContent = t("fund.chart.meta", { q: quartersAsc.length });

  // BoardUI Micro-Charts inside the 4 Fundamentals Cards
  const pal = getChartPalette();
  const revSeries = quartersAsc.map((q) => q.revenue_musd).filter(isFiniteNum);
  const sparkFundRev = $("spark-fund-rev");
  if (sparkFundRev) {
    sparkFundRev.innerHTML = renderSparklineSvg(revSeries, { stroke: pal.amber });
  }
  const yoySeries = quartersAsc.map((q) => q.revenue_yoy_pct).filter(isFiniteNum);
  const sparkFundYoy = $("spark-fund-yoy");
  if (sparkFundYoy) {
    const yoyStroke = isFiniteNum(yoyVal) && Number(yoyVal) < 0 ? pal.neg : pal.pos;
    sparkFundYoy.innerHTML = renderSparklineSvg(yoySeries, { stroke: yoyStroke, zeroLine: true });
  }
  const sparkFundNm = $("spark-fund-nm");
  if (sparkFundNm) {
    const nmVal = isFiniteNum(netMargin) ? Number(netMargin) : null;
    sparkFundNm.innerHTML = renderGaugeBar(
      nmVal !== null ? Math.min(100, Math.max(0, Math.abs(nmVal))) : 0,
      nmVal === null ? "slate" : nmVal >= 0 ? "pos" : "neg"
    );
  }
  const sparkFundGm = $("spark-fund-gm");
  if (sparkFundGm) {
    const gmVal = isFiniteNum(grossMargin) ? Number(grossMargin) : null;
    sparkFundGm.innerHTML = renderGaugeBar(
      gmVal !== null ? Math.min(100, Math.max(0, gmVal)) : 0,
      gmVal === null ? "slate" : gmVal >= 40 ? "pos" : "amber"
    );
  }

  renderFundamentalsChart(quartersAsc);
  renderFundamentalsTable(quartersDesc);

  $("fundamentals-loading").classList.add("hidden");
  $("fundamentals-unavailable").classList.add("hidden");
  $("fundamentals-content").classList.remove("hidden");
}

export function renderFundamentalsChart(quartersAsc) {
  const container = $("fundamentals-chart-container");
  const items = quartersAsc.slice(-8);
  const width = 420;
  const height = 228;
  const padL = 48;
  const padR = 12;
  const padT = 22;
  const padB = 34;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  const numericRevs = items.map((q) => q.revenue_musd).filter(isFiniteNum).map(Number);
  if (!items.length || !numericRevs.length) {
    container.innerHTML = `
      <svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg">
        <text x="${width / 2}" y="${height / 2}" text-anchor="middle" fill="#5C6470" font-size="11.5" font-family="IBM Plex Sans, Helvetica Neue, Arial, sans-serif">
          ${escapeHtml(t("fund.chart.empty"))}
        </text>
      </svg>`;
    return;
  }

  const rawMax = Math.max(...numericRevs, 0);
  const rawMin = Math.min(...numericRevs, 0);
  const yMax = niceCeiling(Math.max(rawMax * 1.12, 1));
  const yMin = rawMin < 0 ? -niceCeiling(Math.abs(rawMin) * 1.12) : 0;
  const ySpan = Math.max(yMax - yMin, 1);
  const yOf = (v) => padT + ((yMax - v) / ySpan) * plotH;
  const zeroY = yOf(0);

  const pal = getChartPalette();
  const svgParts = [
    `<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Quarterly revenue bar chart">`,
  ];

  // 4 horizontal gridlines
  const steps = 4;
  for (let i = 0; i <= steps; i++) {
    const val = yMin + (ySpan * i) / steps;
    const yy = yOf(val);
    const isZero = Math.abs(val) < 1e-6;
    svgParts.push(
      `<line x1="${padL}" y1="${yy.toFixed(1)}" x2="${width - padR}" y2="${yy.toFixed(1)}" stroke="${
        isZero ? pal.zeroLine : pal.grid
      }" stroke-width="${isZero ? "1.2" : "1"}" />`
    );
    svgParts.push(
      `<text x="${padL - 6}" y="${(yy + 3.5).toFixed(1)}" text-anchor="end" fill="${pal.axisText}" font-size="9.5" font-family="IBM Plex Mono, Consolas, monospace">${escapeHtml(
        fmtUsdMillionsCompact(val)
      )}</text>`
    );
  }

  const slotW = plotW / items.length;
  const barW = Math.min(34, Math.max(12, slotW * 0.56));

  items.forEach((q, idx) => {
    const cx = padL + (idx + 0.5) * slotW;
    const xLbl = q.fiscal_label || shortQuarter(q.period_end);
    svgParts.push(
      `<text x="${cx.toFixed(1)}" y="${height - 10}" text-anchor="middle" fill="${pal.xText}" font-size="9" font-family="IBM Plex Mono, Consolas, monospace">${escapeHtml(
        xLbl
      )}</text>`
    );

    if (!isFiniteNum(q.revenue_musd)) {
      svgParts.push(
        `<text x="${cx.toFixed(1)}" y="${(zeroY - 5).toFixed(1)}" text-anchor="middle" fill="${pal.axisText}" font-size="9">N/A</text>`
      );
      return;
    }

    const v = Number(q.revenue_musd);
    const yv = yOf(v);
    const bx = cx - barW / 2;
    const by = Math.min(yv, zeroY);
    const bh = Math.max(2, Math.abs(yv - zeroY));
    const fill = v >= 0 ? pal.fundBar : pal.neg;
    const animCls = v >= 0 ? "bar-anim-up" : "bar-anim-down";
    const delayMs = Math.min(idx * 20, 160);
    const slotLeft = padL + idx * slotW;
    const barAria = `${xLbl} revenue ${fmtUsdMillions(v)}`;

    svgParts.push(
      `<rect class="bar-slot-hit" data-idx="${idx}" x="${slotLeft.toFixed(1)}" y="${padT}" width="${slotW.toFixed(1)}" height="${plotH.toFixed(1)}" />`
    );
    svgParts.push(
      `<rect class="bar-hit ${animCls}" style="--bar-delay:${delayMs}ms" data-idx="${idx}" tabindex="0" role="button" aria-label="${escapeHtml(
        barAria
      )}" x="${bx.toFixed(1)}" y="${by.toFixed(1)}" width="${barW.toFixed(
        1
      )}" height="${bh.toFixed(1)}" rx="4" fill="${fill}" fill-opacity="0.88" />`
    );

    const lblY = v >= 0 ? Math.max(12, by - 5) : Math.min(height - padB + 4, by + bh + 11);
    svgParts.push(
      `<text class="bar-val-anim" x="${cx.toFixed(1)}" y="${lblY.toFixed(
        1
      )}" text-anchor="middle" fill="${pal.fundValText}" font-size="8.5" font-weight="600" font-family="IBM Plex Mono, Consolas, monospace" style="--bar-delay:${delayMs}ms;paint-order:stroke;stroke:${pal.valStroke};stroke-width:3px;stroke-linejoin:round;pointer-events:none;">${escapeHtml(
        fmtUsdMillionsCompact(v)
      )}</text>`
    );
  });

  svgParts.push("</svg>");
  container.innerHTML = svgParts.join("\n");

  const tooltip = $("fundamentals-chart-tooltip");
  const stage = container.parentElement;
  bindChartBarInteractions(container, stage, tooltip, items, (q) => `
    <div class="tt-head mono">
      <span>${escapeHtml(q.fiscal_label || q.period_end)}</span>
      <span class="tt-head-sub">${escapeHtml(q.form || t("fund.chart.filing"))}</span>
    </div>
    <div class="tt-primary">
      <span class="tt-primary-lbl">${escapeHtml(t("fund.chart.tt_rev"))}</span>
      <span class="tt-primary-val mono text-amber">${escapeHtml(fmtUsdMillions(q.revenue_musd))}</span>
    </div>
    <div class="tt-row"><span>${escapeHtml(t("fund.chart.tt_period_end"))}</span><span class="mono">${escapeHtml(fmtDateShort(q.period_end, "—"))}</span></div>
    <div class="tt-row"><span>${escapeHtml(t("fund.chart.tt_yoy"))}</span><span class="mono ${signClass(q.revenue_yoy_pct)}">${fmtSigned(q.revenue_yoy_pct, 1)}</span></div>
    <div class="tt-row"><span>${escapeHtml(t("fund.chart.tt_net_inc"))}</span><span class="mono ${signClass(q.net_income_musd)}">${escapeHtml(fmtUsdMillions(q.net_income_musd))}</span></div>
    <div class="tt-row"><span>${escapeHtml(t("fund.chart.tt_margins"))}</span><span class="mono">${fmtPctFixed(q.net_margin_pct, 1)} / ${fmtPctFixed(q.gross_margin_pct, 1)}</span></div>
    ${
      isFiniteNum(q.operating_margin_pct)
        ? `<div class="tt-row"><span>${escapeHtml(t("fund.chart.tt_op_margin"))}</span><span class="mono">${fmtPctFixed(q.operating_margin_pct, 1)}</span></div>`
        : ""
    }
  `);
}

const FUND_STR_SORT_KEYS = new Set(["period_end", "form"]);

function sortFundQuarters(rows) {
  const key = state.fundTableSortKey || "period_end";
  const dir = state.fundTableSortDir === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => {
    const va = a[key];
    const vb = b[key];
    const aEmpty = va === null || va === undefined || va === "";
    const bEmpty = vb === null || vb === undefined || vb === "";
    if (aEmpty && bEmpty) return 0;
    if (aEmpty) return 1;
    if (bEmpty) return -1;
    if (FUND_STR_SORT_KEYS.has(key)) {
      return String(va).localeCompare(String(vb)) * dir;
    }
    return (Number(va) - Number(vb)) * dir;
  });
}

function updateFundamentalsTableSortHeaders() {
  document.querySelectorAll("#fundamentals-table thead th.sortable").forEach((th) => {
    const active = th.dataset.sort === state.fundTableSortKey;
    th.classList.toggle("sort-active", active);
    th.setAttribute("aria-sort", active ? (state.fundTableSortDir === "asc" ? "ascending" : "descending") : "none");
    const ind = th.querySelector(".sort-ind");
    if (ind) {
      ind.textContent = active ? (state.fundTableSortDir === "asc" ? "▲" : "▼") : "";
    }
  });
}

export function bindFundamentalsTableSort() {
  document.querySelectorAll("#fundamentals-table thead th.sortable").forEach((th) => {
    const toggle = () => {
      const sortKey = th.dataset.sort;
      if (!sortKey) return;
      if (state.fundTableSortKey === sortKey) {
        state.fundTableSortDir = state.fundTableSortDir === "asc" ? "desc" : "asc";
      } else {
        state.fundTableSortKey = sortKey;
        state.fundTableSortDir = sortKey === "form" ? "asc" : "desc";
      }
      if (state.currentFundamentals && Array.isArray(state.currentFundamentals.quarters)) {
        const desc = [...state.currentFundamentals.quarters].sort((a, b) =>
          String(b.period_end || "").localeCompare(String(a.period_end || ""))
        );
        renderFundamentalsTable(desc);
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

export function renderFundamentalsTable(quartersDesc) {
  const tbody = $("fundamentals-tbody");
  updateFundamentalsTableSortHeaders();
  const rows = sortFundQuarters(quartersDesc.slice(0, 8));
  if (!rows.length) {
    tbody.innerHTML =
      `<tr><td colspan="7" class="table-empty-cell">${escapeHtml(t("fund.table.empty"))}</td></tr>`;
    return;
  }

  tbody.innerHTML = rows
    .map(
      (q) => `
        <tr>
          <td class="mono" title="${escapeHtml(t("fund.period_ended", { date: fmtDateShort(q.period_end, "") }))}">${escapeHtml(
            q.fiscal_label || fmtDateShort(q.period_end, "—")
          )}</td>
          <td><span class="sess-code mono">${escapeHtml(q.form || "—")}</span></td>
          <td class="num mono cell-strong">${escapeHtml(fmtUsdMillions(q.revenue_musd))}</td>
          <td class="num mono ${signClass(q.revenue_yoy_pct)}">${fmtSigned(q.revenue_yoy_pct, 1)}</td>
          <td class="num mono ${signClass(q.net_income_musd)}">${escapeHtml(fmtUsdMillions(q.net_income_musd))}</td>
          <td class="num mono ${signClass(q.net_margin_pct)}">${fmtPctFixed(q.net_margin_pct, 1)}</td>
          <td class="num mono">${fmtPctFixed(q.gross_margin_pct, 1)}</td>
        </tr>
      `
    )
    .join("");
}
