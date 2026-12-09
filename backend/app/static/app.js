/* Catalyst Terminal — Vanilla JS Frontend (Zero Build) */

(function () {
  "use strict";

  const state = {
    activeTab: "earnings",
    ticker: "NVDA",
    quarters: 12,
    chartMetric: "day1_move_pct",
    currentReport: null,
    upcomingItems: [],
    macroEvent: "FOMC",
    macroAsset: "SPY",
    macroLoadedOnce: false,
  };

  // --- Utilities ---
  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function fmtSigned(val, decimals = 1, suffix = "%") {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "N/A";
    const num = Number(val);
    const sign = num > 0 ? "+" : "";
    return `${sign}${num.toFixed(decimals)}${suffix}`;
  }

  function fmtAbsPm(val, decimals = 2) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "N/A";
    return `±${Math.abs(Number(val)).toFixed(decimals)}%`;
  }

  function fmtPctInt(val) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "N/A";
    return `${Math.round(Number(val))}%`;
  }

  function fmtNum(val, decimals = 2, prefix = "") {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
    return `${prefix}${Number(val).toFixed(decimals)}`;
  }

  function shortQuarter(dateStr) {
    if (!dateStr) return "";
    const parts = String(dateStr).split("-");
    if (parts.length !== 3) return String(dateStr);
    const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    const m = parseInt(parts[1], 10) - 1;
    const yy = parts[0].slice(2);
    return `${months[m] || parts[1]} '${yy}`;
  }

  function signClass(val) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "";
    return Number(val) >= 0 ? "pos" : "neg";
  }

  // --- DOM Helpers ---
  const $ = (id) => document.getElementById(id);

  // --- API Health Check ---
  async function checkHealth() {
    const dot = $("api-status-dot");
    const txt = $("api-status-text");
    try {
      const resp = await fetch("/health");
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      dot.className = "status-dot status-ok";
      txt.textContent = `API v${data.version || "0.1"}`;
    } catch {
      dot.className = "status-dot status-err";
      txt.textContent = "API OFFLINE";
    }
  }

  // --- Tab Switching ---
  function setTab(tab) {
    state.activeTab = tab;
    document.querySelectorAll(".mode-tab").forEach((btn) => {
      const active = btn.dataset.tab === tab;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    $("workspace-earnings").classList.toggle("active", tab === "earnings");
    $("workspace-macro").classList.toggle("active", tab === "macro");

    if (tab === "macro" && !state.macroLoadedOnce) {
      state.macroLoadedOnce = true;
      loadMacroUpcoming();
      loadMacroReport();
    }
  }

  // --- Upcoming Earnings Sidebar ---
  async function loadUpcomingEarnings(days = 60) {
    const listEl = $("upcoming-list");
    const metaEl = $("upcoming-meta");
    metaEl.textContent = `Next ${days} days · Loading...`;
    listEl.innerHTML =
      '<div class="skeleton-row"></div><div class="skeleton-row"></div><div class="skeleton-row"></div>';

    try {
      const resp = await fetch(`/api/v1/earnings/upcoming?days=${encodeURIComponent(days)}`);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      state.upcomingItems = Array.isArray(data.items) ? data.items : [];
      metaEl.textContent = `Next ${data.window_days || days} days · ${state.upcomingItems.length} scheduled`;
      renderUpcomingList();
    } catch (err) {
      metaEl.textContent = `Next ${days} days · Unavailable`;
      listEl.innerHTML = `<div class="empty-mini">Could not load upcoming catalysts (${escapeHtml(err.message)}).</div>`;
    }
  }

  function renderUpcomingList() {
    const listEl = $("upcoming-list");
    if (!state.upcomingItems.length) {
      listEl.innerHTML = '<div class="empty-mini">No tracked earnings scheduled in this window.</div>';
      return;
    }

    listEl.innerHTML = state.upcomingItems
      .map((item) => {
        const selected = item.ticker === state.ticker ? "selected" : "";
        const soonClass = item.days_until <= 5 ? "d-badge-soon" : "";
        const epsTxt = item.eps_estimate !== null && item.eps_estimate !== undefined
          ? `Est $${Number(item.eps_estimate).toFixed(2)}`
          : "Est —";
        return `
          <button type="button" class="upcoming-item ${selected}" data-ticker="${escapeHtml(item.ticker)}">
            <div>
              <div class="up-ticker">
                <span class="mono">${escapeHtml(item.ticker)}</span>
                <span class="session-pill">${escapeHtml(item.session || "TBD")}</span>
              </div>
              <div class="up-date mono">${escapeHtml(item.earnings_date)}</div>
            </div>
            <div class="up-right">
              <span class="d-badge mono ${soonClass}">D-${escapeHtml(item.days_until)}</span>
              <div class="up-eps mono">${escapeHtml(epsTxt)}</div>
            </div>
          </button>
        `;
      })
      .join("");

    listEl.querySelectorAll(".upcoming-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        const sym = btn.dataset.ticker;
        if (sym) {
          $("ticker-input").value = sym;
          loadEarningsReport(sym, state.quarters, false);
        }
      });
    });
  }

  // --- Earnings Report Fetch & Render ---
  let earningsAbortController = null;
  let earningsRequestSeq = 0;

  async function loadEarningsReport(rawTicker, quarters = 12, refresh = false) {
    const ticker = String(rawTicker || "").trim().toUpperCase();
    if (!ticker) return;

    if (earningsAbortController) {
      earningsAbortController.abort();
    }
    earningsAbortController = new AbortController();
    const reqId = ++earningsRequestSeq;

    state.ticker = ticker;
    state.quarters = Number(quarters) || 12;
    $("ticker-input").value = ticker;

    syncActiveChips();
    renderUpcomingList();
    updateCardActionLinks(ticker, state.quarters, false);

    $("earnings-error").classList.add("hidden");
    $("earnings-report").classList.add("hidden");
    const loadingEl = $("earnings-loading");
    const loadingText = loadingEl.querySelector("span");
    if (loadingText) {
      loadingText.textContent = `Loading ${ticker} earnings & options data (first uncached load can take ~10–15s)...`;
    }
    loadingEl.classList.remove("hidden");

    const url = `/api/v1/earnings/${encodeURIComponent(ticker)}?quarters=${encodeURIComponent(state.quarters)}${refresh ? "&refresh=true" : ""}`;
    try {
      const resp = await fetch(url, { signal: earningsAbortController.signal });
      if (reqId !== earningsRequestSeq) return;
      if (!resp.ok) {
        let detail = `Request failed (${resp.status})`;
        try {
          const errJson = await resp.json();
          if (errJson && errJson.detail) detail = errJson.detail;
        } catch {
          // ignore JSON parse error
        }
        throw new Error(detail);
      }
      const report = await resp.json();
      if (reqId !== earningsRequestSeq) return;
      state.currentReport = report;
      renderEarningsReport(report);
      updateCardActionLinks(report.ticker, state.quarters, true);
      loadingEl.classList.add("hidden");
      $("earnings-report").classList.remove("hidden");
    } catch (err) {
      if (err && err.name === "AbortError") return;
      if (reqId !== earningsRequestSeq) return;
      loadingEl.classList.add("hidden");
      const errBox = $("earnings-error");
      errBox.textContent = `Unable to load earnings report for ${ticker}: ${err.message}`;
      errBox.classList.remove("hidden");
    }
  }

  function syncActiveChips() {
    document.querySelectorAll("#quick-tickers .chip").forEach((chip) => {
      chip.classList.toggle("active", chip.dataset.ticker === state.ticker);
    });
  }

  function updateCardActionLinks(ticker, quarters, enabled) {
    const dlBtn = $("download-card-btn");
    const prevBtn = $("preview-card-btn");
    const safeTicker = encodeURIComponent(ticker);
    const dlUrl = `/api/v1/earnings/${safeTicker}/card.png?download=true&quarters=${encodeURIComponent(quarters)}`;
    dlBtn.href = dlUrl;
    dlBtn.setAttribute("download", `${ticker}_earnings_card.png`);
    dlBtn.classList.toggle("disabled", !enabled);
    dlBtn.setAttribute("aria-disabled", enabled ? "false" : "true");
    prevBtn.disabled = !enabled;
  }

  function renderEarningsReport(report) {
    const s = report.summary || {};
    const opt = report.options_implied || {};
    const events = Array.isArray(report.events) ? report.events : [];

    const pureIv = opt.pure_earnings_implied_move_pct;
    const totalIv = opt.total_expiry_implied_move_pct;
    const displayImplied = pureIv !== null && pureIv !== undefined ? Number(pureIv) : (totalIv !== null && totalIv !== undefined ? Number(totalIv) : null);
    const impliedLabel = pureIv !== null && pureIv !== undefined ? "Pure Implied Move" : "Expiry Implied Move";

    // Hero
    $("hero-ticker").textContent = report.ticker;
    $("hero-spot").textContent = `$${Number(report.spot_price || 0).toFixed(2)}`;
    $("hero-asof").textContent = `Close as of ${report.as_of || "N/A"}`;

    const cacheBadge = $("hero-cache-badge");
    cacheBadge.textContent = report.cached ? "CACHED" : "LIVE";
    cacheBadge.className = `badge ${report.cached ? "badge-muted" : "badge-live"}`;

    const nextEarn = opt.next_earnings_date || "TBD";
    $("hero-next-earnings").textContent = `NEXT EARNINGS: ${nextEarn}`;

    const expPart = opt.selected_expiry ? ` · Options Exp ${opt.selected_expiry} (${opt.dte_days} DTE)` : "";
    $("hero-sub").textContent = `Last ${events.length} quarters BMO/AMC event study${expPart}`;

    // KPI 1: Implied Move
    $("kpi-implied-label").textContent = impliedLabel;
    const valTag = opt.valuation_vs_history || "N/A";
    const valEl = $("kpi-val-tag");
    valEl.textContent = valTag;
    valEl.className = `tag ${valTag === "Rich" ? "tag-rich" : valTag === "Cheap" ? "tag-cheap" : valTag === "Fair" ? "tag-fair" : "tag-na"}`;
    $("kpi-implied-val").textContent = fmtAbsPm(displayImplied, 2);

    if (opt.atm_strike !== undefined && opt.straddle_price !== undefined && opt.post_earnings_atm_iv !== null && opt.post_earnings_atm_iv !== undefined) {
      const ivSrc = opt.iv_source === "black_scholes_solver" ? "BS IV" : "IV";
      $("kpi-implied-sub").textContent = `ATM $${Number(opt.atm_strike).toFixed(1)} Straddle $${Number(opt.straddle_price).toFixed(2)} · ${ivSrc} ${(Number(opt.post_earnings_atm_iv) * 100).toFixed(1)}%`;
    } else if (opt.selected_expiry) {
      $("kpi-implied-sub").textContent = `Expiry ${opt.selected_expiry} (${opt.dte_days} DTE)`;
    } else {
      $("kpi-implied-sub").textContent = "Options chain unavailable";
    }

    // KPI 2: Realized Move
    const exceedCount = displayImplied !== null
      ? events.filter((e) => Math.abs(Number(e.day1_move_pct)) > displayImplied).length
      : 0;
    const exceedPct = events.length ? Math.round((exceedCount / events.length) * 100) : 0;
    $("kpi-realized-val").textContent = fmtAbsPm(s.avg_realized_move_pct, 2);
    $("kpi-exceed-tag").textContent = displayImplied !== null ? `${exceedPct}% Exceed` : `${events.length}Q`;
    $("kpi-realized-sub").textContent = displayImplied !== null
      ? `Median ${fmtAbsPm(s.median_realized_move_pct, 2)} · Beat implied ${exceedCount}/${events.length}`
      : `Median ${fmtAbsPm(s.median_realized_move_pct, 2)}`;

    // KPI 3: EPS Beat vs Day-1
    const upDays = events.filter((e) => Number(e.day1_move_pct) > 0).length;
    const upPct = events.length ? Math.round((upDays / events.length) * 100) : 0;
    $("kpi-beat-val").textContent = fmtPctInt(s.eps_beat_rate_pct);
    $("kpi-up-tag").textContent = `${upPct}% Up`;
    $("kpi-beat-sub").textContent = `${upDays}/${events.length} positive Day-1 closes`;

    // KPI 4: Intraday Profile
    const gapEvents = events.filter((e) => e.gap_behavior !== "Flat Open");
    const followThru = gapEvents.filter((e) => String(e.gap_behavior || "").endsWith("& Go")).length;
    const ftPct = gapEvents.length ? Math.round((followThru / gapEvents.length) * 100) : null;
    const styleLabel = ftPct === null ? "N/A" : ftPct >= 55 ? "Momentum" : ftPct <= 45 ? "Mean-Rev" : "Balanced";
    $("kpi-style-tag").textContent = styleLabel;
    $("kpi-ft-val").textContent = ftPct !== null ? `${ftPct}%` : "N/A";
    $("kpi-ft-sub").textContent = `Gap-Up Fade ${fmtPctInt(s.gap_up_fade_rate_pct)} · Gap-Dn Bnc ${fmtPctInt(s.gap_down_bounce_rate_pct)}`;

    // KPI 5: Drift
    const d5El = $("kpi-drift-val");
    d5El.textContent = fmtSigned(s.avg_drift_5d_pct, 2);
    d5El.className = `kpi-val mono ${signClass(s.avg_drift_5d_pct)}`;
    $("kpi-drift-sub").textContent = `20D Avg Drift: ${fmtSigned(s.avg_drift_20d_pct, 2)}`;

    // Options Note
    const noteEl = $("options-note-bar");
    if (opt.note) {
      noteEl.textContent = `Options Methodology: ${opt.note}`;
      noteEl.classList.remove("hidden");
    } else {
      noteEl.classList.add("hidden");
    }

    // Chart + Table
    renderEarningsChart(report);
    renderEventsTable(events);
  }

  // --- Interactive Inline SVG Bar Chart ---
  function renderEarningsChart(report) {
    const container = $("earnings-chart-container");
    const events = Array.isArray(report.events) ? [...report.events].reverse() : [];
    const opt = report.options_implied || {};
    const metric = state.chartMetric;

    const pureIv = opt.pure_earnings_implied_move_pct;
    const totalIv = opt.total_expiry_implied_move_pct;
    const rawImplied = pureIv !== null && pureIv !== undefined ? Number(pureIv) : (totalIv !== null && totalIv !== undefined ? Number(totalIv) : null);
    const impliedMove = metric === "day1_move_pct" ? rawImplied : null;

    const metricLabels = {
      day1_move_pct: "Close-to-Close Day-1 Earnings Reaction",
      gap_pct: "Overnight Earnings Open Gap",
      drift_5d_pct: "5-Trading-Day Post-Earnings Drift",
    };
    $("chart-subtitle").textContent =
      `${metricLabels[metric] || "Reaction"}${impliedMove !== null ? ` · Dashed Amber Band = ±${impliedMove.toFixed(1)}% Implied` : ""}`;

    const width = 920;
    const height = 300;
    const padL = 52;
    const padR = impliedMove !== null ? 92 : 24;
    const padT = 26;
    const padB = 42;
    const plotW = width - padL - padR;
    const plotH = height - padT - padB;

    if (!events.length) {
      container.innerHTML = `
        <svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg">
          <text x="${width / 2}" y="${height / 2}" text-anchor="middle" fill="#64748b" font-size="14">
            No historical earnings events available for this ticker.
          </text>
        </svg>`;
      return;
    }

    const numericValues = events
      .map((e) => e[metric])
      .filter((v) => v !== null && v !== undefined && !Number.isNaN(Number(v)))
      .map(Number);

    const maxAbs = Math.max(
      ...numericValues.map((v) => Math.abs(v)),
      impliedMove !== null ? Math.abs(impliedMove) : 0,
      6
    );
    const step = maxAbs > 16 ? 10 : maxAbs > 8 ? 5 : 2;
    const yLim = Math.max(step * 2, (Math.floor(maxAbs / step) + 1) * step);

    const yOf = (v) => padT + ((yLim - v) / (2 * yLim)) * plotH;
    const zeroY = yOf(0);

    const svgParts = [
      `<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Historical earnings move bar chart">`,
    ];

    // Grid lines
    for (let tick = -yLim; tick <= yLim + 0.001; tick += step) {
      const yy = yOf(tick);
      const isZero = Math.abs(tick) < 0.01;
      const stroke = isZero ? "#475569" : "#1e293b";
      const sw = isZero ? "1.5" : "1";
      const label = isZero ? "0%" : `${tick > 0 ? "+" : ""}${Math.round(tick)}%`;
      svgParts.push(
        `<line x1="${padL}" y1="${yy.toFixed(1)}" x2="${width - padR}" y2="${yy.toFixed(1)}" stroke="${stroke}" stroke-width="${sw}" />`
      );
      svgParts.push(
        `<text x="${padL - 9}" y="${(yy + 4).toFixed(1)}" text-anchor="end" fill="#64748b" font-size="11" font-family="Cascadia Code, Consolas, monospace">${label}</text>`
      );
    }

    // Implied Move Shaded Band
    if (impliedMove !== null && impliedMove > 0) {
      const yTop = yOf(impliedMove);
      const yBot = yOf(-impliedMove);
      svgParts.push(
        `<rect x="${padL}" y="${yTop.toFixed(1)}" width="${plotW}" height="${(yBot - yTop).toFixed(1)}" fill="#f59e0b" fill-opacity="0.08" />`
      );
      svgParts.push(
        `<line x1="${padL}" y1="${yTop.toFixed(1)}" x2="${width - padR}" y2="${yTop.toFixed(1)}" stroke="#f59e0b" stroke-width="1.5" stroke-dasharray="6,4" />`
      );
      svgParts.push(
        `<line x1="${padL}" y1="${yBot.toFixed(1)}" x2="${width - padR}" y2="${yBot.toFixed(1)}" stroke="#f59e0b" stroke-width="1.5" stroke-dasharray="6,4" />`
      );
      const lblX = width - padR + 8;
      svgParts.push(
        `<text x="${lblX}" y="${(yTop + 4).toFixed(1)}" text-anchor="start" fill="#fbbf24" font-size="11" font-weight="700" font-family="Cascadia Code, Consolas, monospace">+${impliedMove.toFixed(1)}% IV</text>`
      );
      svgParts.push(
        `<text x="${lblX}" y="${(yBot + 4).toFixed(1)}" text-anchor="start" fill="#fbbf24" font-size="11" font-weight="700" font-family="Cascadia Code, Consolas, monospace">-${impliedMove.toFixed(1)}% IV</text>`
      );
    }

    // Bars
    const slotW = plotW / events.length;
    const barW = Math.min(40, slotW * 0.6);

    events.forEach((ev, idx) => {
      const rawVal = ev[metric];
      const cx = padL + (idx + 0.5) * slotW;
      const qLabel = shortQuarter(ev.earnings_date);

      svgParts.push(
        `<text x="${cx.toFixed(1)}" y="${height - 14}" text-anchor="middle" fill="#94a3b8" font-size="11" font-family="Segoe UI, sans-serif">${escapeHtml(qLabel)}</text>`
      );

      if (rawVal === null || rawVal === undefined || Number.isNaN(Number(rawVal))) {
        svgParts.push(
          `<text x="${cx.toFixed(1)}" y="${(zeroY - 6).toFixed(1)}" text-anchor="middle" fill="#64748b" font-size="10">N/A</text>`
        );
        return;
      }

      const v = Number(rawVal);
      const yv = yOf(v);
      const bx = cx - barW / 2;
      const by = Math.min(yv, zeroY);
      const bh = Math.max(2.5, Math.abs(yv - zeroY));
      const isPos = v >= 0;
      const exceeds = impliedMove !== null && Math.abs(v) > impliedMove;
      const fill = isPos ? "#10b981" : "#ef4444";
      const opacity = exceeds ? "0.95" : "0.78";
      const lblY = isPos ? by - 6 : by + bh + 13;
      const lblColor = isPos ? "#34d399" : "#f87171";

      svgParts.push(
        `<rect class="bar-hit" data-idx="${idx}" x="${bx.toFixed(1)}" y="${by.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="3.5" fill="${fill}" fill-opacity="${opacity}" />`
      );
      svgParts.push(
        `<text x="${cx.toFixed(1)}" y="${lblY.toFixed(1)}" text-anchor="middle" fill="${lblColor}" font-size="10.5" font-weight="700" font-family="Cascadia Code, Consolas, monospace">${v >= 0 ? "+" : ""}${v.toFixed(1)}%</text>`
      );
    });

    svgParts.push("</svg>");
    container.innerHTML = svgParts.join("\n");

    // Attach hover tooltip listeners
    const tooltip = $("chart-tooltip");
    const stage = container.parentElement;
    container.querySelectorAll(".bar-hit").forEach((bar) => {
      bar.addEventListener("mouseenter", (evt) => {
        const ev = events[Number(bar.dataset.idx)];
        if (!ev) return;
        tooltip.innerHTML = `
          <div class="tt-head mono">${escapeHtml(ev.earnings_date)} (${escapeHtml(ev.session)})</div>
          <div class="tt-row"><span>Day-1 Move</span><strong class="mono ${signClass(ev.day1_move_pct)}">${fmtSigned(ev.day1_move_pct, 2)}</strong></div>
          <div class="tt-row"><span>Overnight Gap</span><span class="mono ${signClass(ev.gap_pct)}">${fmtSigned(ev.gap_pct, 2)}</span></div>
          <div class="tt-row"><span>Intraday</span><span class="mono ${signClass(ev.intraday_pct)}">${fmtSigned(ev.intraday_pct, 2)}</span></div>
          <div class="tt-row"><span>5D / 20D Drift</span><span class="mono">${fmtSigned(ev.drift_5d_pct, 1)} / ${fmtSigned(ev.drift_20d_pct, 1)}</span></div>
          <div class="tt-row"><span>EPS Surprise</span><span class="mono ${signClass(ev.eps_surprise_pct)}">${fmtSigned(ev.eps_surprise_pct, 1)}</span></div>
          <div class="tt-row"><span>Behavior</span><span>${escapeHtml(ev.gap_behavior)}</span></div>
        `;
        tooltip.classList.remove("hidden");
        positionTooltip(evt, stage, tooltip);
      });
      bar.addEventListener("mousemove", (evt) => positionTooltip(evt, stage, tooltip));
      bar.addEventListener("mouseleave", () => tooltip.classList.add("hidden"));
    });
  }

  function positionTooltip(evt, stage, tooltip) {
    const rect = stage.getBoundingClientRect();
    let left = evt.clientX - rect.left + 14;
    let top = evt.clientY - rect.top - 10;
    const ttW = tooltip.offsetWidth || 200;
    const ttH = tooltip.offsetHeight || 130;
    if (left + ttW > rect.width - 8) left = Math.max(8, evt.clientX - rect.left - ttW - 14);
    if (top + ttH > rect.height) top = Math.max(8, rect.height - ttH - 8);
    tooltip.style.left = `${left}px`;
    tooltip.style.top = `${Math.max(6, top)}px`;
  }

  // --- Events Table ---
  function renderEventsTable(events) {
    const tbody = $("events-tbody");
    $("table-meta").textContent = `${events.length} historical quarters · BMO/AMC reaction-day aligned`;

    if (!events.length) {
      tbody.innerHTML = '<tr><td colspan="12" style="text-align:center;color:#64748b;padding:24px;">No historical events found.</td></tr>';
      return;
    }

    tbody.innerHTML = events
      .map((ev) => {
        const beh = String(ev.gap_behavior || "Flat Open");
        const behCls = beh.endsWith("& Go") ? "beh-go" : beh === "Flat Open" ? "beh-flat" : "beh-fade";
        return `
          <tr>
            <td class="mono">${escapeHtml(ev.earnings_date)}</td>
            <td><span class="session-pill">${escapeHtml(ev.session)}</span></td>
            <td class="mono text-muted">${escapeHtml(ev.reaction_date)}</td>
            <td class="num mono">${fmtNum(ev.eps_estimate, 2, "$")}</td>
            <td class="num mono">${fmtNum(ev.eps_actual, 2, "$")}</td>
            <td class="num mono ${signClass(ev.eps_surprise_pct)}">${fmtSigned(ev.eps_surprise_pct, 1)}</td>
            <td class="num mono ${signClass(ev.gap_pct)}">${fmtSigned(ev.gap_pct, 2)}</td>
            <td class="num mono ${signClass(ev.intraday_pct)}">${fmtSigned(ev.intraday_pct, 2)}</td>
            <td class="num mono ${signClass(ev.day1_move_pct)}" style="font-weight:700;">${fmtSigned(ev.day1_move_pct, 2)}</td>
            <td class="num mono ${signClass(ev.drift_5d_pct)}">${fmtSigned(ev.drift_5d_pct, 2)}</td>
            <td class="num mono ${signClass(ev.drift_20d_pct)}">${fmtSigned(ev.drift_20d_pct, 2)}</td>
            <td><span class="beh ${behCls}">${escapeHtml(beh)}</span></td>
          </tr>
        `;
      })
      .join("");
  }

  // --- PNG Card Preview Modal ---
  function openCardModal() {
    if (!state.currentReport) return;
    const ticker = state.currentReport.ticker;
    const safeTicker = encodeURIComponent(ticker);
    const previewUrl = `/api/v1/earnings/${safeTicker}/card.png?quarters=${encodeURIComponent(state.quarters)}`;
    const dlUrl = `${previewUrl}&download=true`;

    $("modal-title").textContent = `${ticker} — Earnings Memory Card (2400×1350 PNG)`;
    const dlLink = $("modal-download-link");
    dlLink.href = dlUrl;
    dlLink.setAttribute("download", `${ticker}_earnings_card.png`);

    const img = $("modal-img");
    const loading = $("modal-loading");
    const errBox = $("modal-error");

    img.classList.add("hidden");
    errBox.classList.add("hidden");
    loading.classList.remove("hidden");
    $("card-modal").classList.remove("hidden");

    img.onload = () => {
      loading.classList.add("hidden");
      img.classList.remove("hidden");
    };
    img.onerror = () => {
      loading.classList.add("hidden");
      errBox.textContent = "PNG preview unavailable. Ensure the /card.png router is mounted and headless Edge/Chrome is installed on the server.";
      errBox.classList.remove("hidden");
    };
    img.src = previewUrl;
  }

  function closeCardModal() {
    $("card-modal").classList.add("hidden");
    $("modal-img").removeAttribute("src");
  }

  // --- Macro Catalysts Tab (Graceful Integration Ready) ---
  async function loadMacroUpcoming() {
    const listEl = $("macro-upcoming-list");
    listEl.innerHTML = '<div class="skeleton-row"></div><div class="skeleton-row"></div>';
    try {
      const resp = await fetch("/api/v1/macro/upcoming?days=60");
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      const items = Array.isArray(data.items) ? data.items : (Array.isArray(data.events) ? data.events : []);
      if (!items.length) {
        listEl.innerHTML = '<div class="empty-mini">No upcoming macro events within 60 days.</div>';
        return;
      }
      listEl.innerHTML = items
        .map((item) => {
          const evType = item.event_type || item.event || "MACRO";
          const evDate = item.event_date || item.date || "TBD";
          const days = item.days_until ?? "—";
          return `
            <button type="button" class="upcoming-item" data-macro-event="${escapeHtml(evType)}">
              <div>
                <div class="up-ticker mono">${escapeHtml(evType)}</div>
                <div class="up-date mono">${escapeHtml(evDate)}</div>
              </div>
              <div class="up-right">
                <span class="d-badge mono">D-${escapeHtml(days)}</span>
              </div>
            </button>
          `;
        })
        .join("");

      listEl.querySelectorAll("[data-macro-event]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const ev = btn.dataset.macroEvent;
          if (ev) {
            state.macroEvent = ev;
            syncMacroPills();
            loadMacroReport();
          }
        });
      });
    } catch {
      listEl.innerHTML = '<div class="empty-mini">Macro calendar pending backend wiring (/api/v1/macro/upcoming).</div>';
    }
  }

  function syncMacroPills() {
    document.querySelectorAll("#macro-event-pills .chip").forEach((c) => {
      c.classList.toggle("active", c.dataset.event === state.macroEvent);
    });
    document.querySelectorAll("#macro-asset-pills .chip").forEach((c) => {
      c.classList.toggle("active", c.dataset.asset === state.macroAsset);
    });
  }

  async function loadMacroReport() {
    $("macro-report").classList.add("hidden");
    $("macro-empty").classList.add("hidden");
    $("macro-loading").classList.remove("hidden");

    const params = new URLSearchParams({ asset: state.macroAsset });
    const vMin = $("macro-vix-min").value.trim();
    const vMax = $("macro-vix-max").value.trim();
    if (vMin !== "") params.set("vix_min", vMin);
    if (vMax !== "") params.set("vix_max", vMax);

    try {
      const resp = await fetch(`/api/v1/macro/${encodeURIComponent(state.macroEvent)}?${params.toString()}`);
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}`);
      }
      const data = await resp.json();
      renderMacroReport(data);
      $("macro-loading").classList.add("hidden");
      $("macro-report").classList.remove("hidden");
    } catch (err) {
      $("macro-loading").classList.add("hidden");
      $("macro-empty-title").textContent =
        err.message === "HTTP 404" ? "Macro Catalyst API Pending Wiring" : `Macro Study Unavailable (${err.message})`;
      $("macro-empty").classList.remove("hidden");
    }
  }

  function renderMacroReport(data) {
    const s = data.summary || {};
    const events = Array.isArray(data.events) ? data.events : (Array.isArray(data.reactions) ? data.reactions : []);

    $("macro-kpi-count").textContent = String(s.events_analyzed ?? events.length);
    const vMin = $("macro-vix-min").value.trim();
    const vMax = $("macro-vix-max").value.trim();
    $("macro-kpi-filter").textContent = vMin || vMax ? `Prior VIX: ${vMin || "0"}–${vMax || "∞"}` : "All VIX regimes";

    $("macro-kpi-abs").textContent = fmtAbsPm(s.avg_abs_move_pct, 2);
    $("macro-kpi-median").textContent = `Median Move: ${fmtSigned(s.median_move_pct, 2)}`;

    const avgEl = $("macro-kpi-avg");
    avgEl.textContent = fmtSigned(s.avg_move_pct, 2);
    avgEl.className = `kpi-val mono ${signClass(s.avg_move_pct)}`;
    $("macro-kpi-up").textContent = `Up Rate: ${fmtPctInt(s.up_rate_pct)}`;

    const driftEl = $("macro-kpi-drift");
    driftEl.textContent = fmtSigned(s.avg_drift_5d_pct, 2);
    driftEl.className = `kpi-val mono ${signClass(s.avg_drift_5d_pct)}`;
    $("macro-kpi-asset").textContent = `${state.macroAsset} on ${state.macroEvent}`;

    $("macro-chart-title").textContent = `${state.macroEvent} → ${state.macroAsset} Day-1 Reaction (%)`;
    $("macro-chart-sub").textContent = `${events.length} historical release events`;

    renderMacroChart(events);
    const tbody = $("macro-tbody");
    tbody.innerHTML = events.length
      ? events
          .map(
            (ev) => `
          <tr>
            <td class="mono">${escapeHtml(ev.event_date)}</td>
            <td class="mono text-muted">${escapeHtml(ev.reaction_date)}</td>
            <td class="num mono ${signClass(ev.day1_move_pct)}" style="font-weight:700;">${fmtSigned(ev.day1_move_pct, 2)}</td>
            <td class="num mono ${signClass(ev.drift_5d_pct)}">${fmtSigned(ev.drift_5d_pct, 2)}</td>
            <td class="num mono">${fmtNum(ev.vix_prior_close, 2)}</td>
            <td class="num mono">${ev.fred_value !== null && ev.fred_value !== undefined ? escapeHtml(ev.fred_value) : "—"}</td>
          </tr>
        `
          )
          .join("")
      : '<tr><td colspan="6" style="text-align:center;color:#64748b;padding:20px;">No events match the selected VIX regime filter.</td></tr>';
  }

  function renderMacroChart(eventsDesc) {
    const container = $("macro-chart-container");
    const events = [...eventsDesc].reverse().slice(-24);
    const width = 920;
    const height = 260;
    const padL = 50;
    const padR = 20;
    const padT = 22;
    const padB = 36;
    const plotW = width - padL - padR;
    const plotH = height - padT - padB;

    if (!events.length) {
      container.innerHTML = `<svg viewBox="0 0 ${width} ${height}"><text x="${width / 2}" y="${height / 2}" text-anchor="middle" fill="#64748b" font-size="13">No macro reaction bars to display.</text></svg>`;
      return;
    }

    const vals = events.map((e) => Number(e.day1_move_pct || 0));
    const maxAbs = Math.max(...vals.map(Math.abs), 2);
    const step = maxAbs > 4 ? 2 : 1;
    const yLim = Math.max(step * 2, (Math.floor(maxAbs / step) + 1) * step);
    const yOf = (v) => padT + ((yLim - v) / (2 * yLim)) * plotH;
    const zeroY = yOf(0);

    const parts = [`<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg">`];
    for (let t = -yLim; t <= yLim + 0.001; t += step) {
      const yy = yOf(t);
      const isZero = Math.abs(t) < 0.01;
      parts.push(`<line x1="${padL}" y1="${yy.toFixed(1)}" x2="${width - padR}" y2="${yy.toFixed(1)}" stroke="${isZero ? "#475569" : "#1e293b"}" stroke-width="${isZero ? 1.5 : 1}" />`);
      parts.push(`<text x="${padL - 8}" y="${(yy + 4).toFixed(1)}" text-anchor="end" fill="#64748b" font-size="10.5" font-family="Cascadia Code, Consolas, monospace">${isZero ? "0%" : `${t > 0 ? "+" : ""}${t}%`}</text>`);
    }

    const slotW = plotW / events.length;
    const barW = Math.min(28, slotW * 0.65);
    events.forEach((ev, i) => {
      const v = Number(ev.day1_move_pct || 0);
      const cx = padL + (i + 0.5) * slotW;
      const yv = yOf(v);
      const by = Math.min(yv, zeroY);
      const bh = Math.max(2, Math.abs(yv - zeroY));
      const fill = v >= 0 ? "#10b981" : "#ef4444";
      parts.push(`<rect x="${(cx - barW / 2).toFixed(1)}" y="${by.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="3" fill="${fill}" fill-opacity="0.86"><title>${escapeHtml(ev.event_date)}: ${fmtSigned(v, 2)}</title></rect>`);
      if (events.length <= 16 || i % 2 === 0) {
        parts.push(`<text x="${cx.toFixed(1)}" y="${height - 12}" text-anchor="middle" fill="#94a3b8" font-size="9.5">${escapeHtml(shortQuarter(ev.event_date))}</text>`);
      }
    });
    parts.push("</svg>");
    container.innerHTML = parts.join("\n");
  }

  // --- Event Binding & Init ---
  function init() {
    // Tabs
    document.querySelectorAll(".mode-tab").forEach((btn) => {
      btn.addEventListener("click", () => setTab(btn.dataset.tab));
    });

    // Earnings search
    $("ticker-form").addEventListener("submit", (e) => {
      e.preventDefault();
      loadEarningsReport($("ticker-input").value, $("quarters-select").value, false);
    });

    $("quarters-select").addEventListener("change", () => {
      loadEarningsReport(state.ticker, $("quarters-select").value, false);
    });

    $("refresh-btn").addEventListener("click", () => {
      loadEarningsReport($("ticker-input").value || state.ticker, $("quarters-select").value, true);
    });

    // Quick tickers
    document.querySelectorAll("#quick-tickers .chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        loadEarningsReport(chip.dataset.ticker, $("quarters-select").value, false);
      });
    });

    // Upcoming days selector
    $("upcoming-days").addEventListener("change", (e) => {
      loadUpcomingEarnings(Number(e.target.value) || 60);
    });

    // Chart metric switcher
    document.querySelectorAll(".seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.chartMetric = btn.dataset.metric;
        document.querySelectorAll(".seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
        if (state.currentReport) renderEarningsChart(state.currentReport);
      });
    });

    // Card Preview Modal
    $("preview-card-btn").addEventListener("click", openCardModal);
    $("modal-close-btn").addEventListener("click", closeCardModal);
    $("modal-backdrop").addEventListener("click", closeCardModal);
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !$("card-modal").classList.contains("hidden")) {
        closeCardModal();
      }
    });

    // Macro Controls
    document.querySelectorAll("#macro-event-pills .chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        state.macroEvent = chip.dataset.event;
        syncMacroPills();
        loadMacroReport();
      });
    });
    document.querySelectorAll("#macro-asset-pills .chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        state.macroAsset = chip.dataset.asset;
        syncMacroPills();
        loadMacroReport();
      });
    });
    $("macro-run-btn").addEventListener("click", loadMacroReport);
    $("macro-retry-btn").addEventListener("click", () => {
      loadMacroUpcoming();
      loadMacroReport();
    });

    // Initial load
    checkHealth();
    loadUpcomingEarnings(60);
    loadEarningsReport("NVDA", 12, false);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
