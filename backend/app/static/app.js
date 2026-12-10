/* Catalyst Terminal v2 — Institutional Vanilla JS Frontend (Zero Build) */

(function () {
  "use strict";

  const state = {
    activeTab: "earnings",
    ticker: "NVDA",
    quarters: 12,
    chartMetric: "day1_move_pct",
    currentReport: null,
    earningsLoading: false,
    currentFundamentals: null,
    upcomingItems: [],
    macroEvent: "FOMC",
    macroAsset: "SPY",
    currentMacroReport: null,
    macroLoading: false,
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

  function isFiniteNum(val) {
    return val !== null && val !== undefined && val !== "" && Number.isFinite(Number(val));
  }

  function fmtSigned(val, decimals = 2, suffix = "%") {
    if (!isFiniteNum(val)) return "—";
    const num = Number(val);
    const sign = num > 0 ? "+" : "";
    return `${sign}${num.toFixed(decimals)}${suffix}`;
  }

  function fmtArrowSigned(val, decimals = 2, suffix = "%") {
    if (!isFiniteNum(val)) return "N/A";
    const num = Number(val);
    if (num > 0) return `▲ +${num.toFixed(decimals)}${suffix}`;
    if (num < 0) return `▼ ${num.toFixed(decimals)}${suffix}`;
    return `${num.toFixed(decimals)}${suffix}`;
  }

  function fmtDollarSigned(val, decimals = 2, suffix = "") {
    if (!isFiniteNum(val)) return "—";
    const num = Number(val);
    const absStr = Math.abs(num).toFixed(decimals);
    if (num < 0) return `-$${absStr}${suffix}`;
    if (num > 0) return `+$${absStr}${suffix}`;
    return `$${absStr}${suffix}`;
  }

  function fmtAbsPm(val, decimals = 2) {
    if (!isFiniteNum(val)) return "N/A";
    return `±${Math.abs(Number(val)).toFixed(decimals)}%`;
  }

  function fmtPctInt(val) {
    if (!isFiniteNum(val)) return "N/A";
    return `${Math.round(Number(val))}%`;
  }

  function fmtNum(val, decimals = 2, prefix = "") {
    if (!isFiniteNum(val)) return "—";
    return `${prefix}${Number(val).toFixed(decimals)}`;
  }

  function fmtPctFixed(val, decimals = 1, empty = "—") {
    if (!isFiniteNum(val)) return empty;
    return `${Number(val).toFixed(decimals)}%`;
  }

  function fmtUsdMillions(val, decimalsB = 2, decimalsM = 1, empty = "—") {
    if (!isFiniteNum(val)) return empty;
    const num = Number(val);
    const sign = num < 0 ? "-" : "";
    const abs = Math.abs(num);
    if (abs >= 1_000_000) return `${sign}$${(abs / 1_000_000).toFixed(decimalsB)}T`;
    if (abs >= 1_000) return `${sign}$${(abs / 1_000).toFixed(decimalsB)}B`;
    return `${sign}$${abs.toFixed(decimalsM)}M`;
  }

  function fmtUsdMillionsCompact(val) {
    if (!isFiniteNum(val)) return "";
    const num = Number(val);
    if (Math.abs(num) < 1e-6) return "$0";
    const sign = num < 0 ? "-" : "";
    const abs = Math.abs(num);
    if (abs >= 1_000_000) return `${sign}$${(abs / 1_000_000).toFixed(1)}T`;
    if (abs >= 1_000) {
      const b = abs / 1_000;
      return `${sign}$${b >= 100 ? Math.round(b) : b.toFixed(1)}B`;
    }
    return `${sign}$${Math.round(abs)}M`;
  }

  function niceCeiling(val) {
    if (!Number.isFinite(val) || val <= 0) return 100;
    const exp = Math.floor(Math.log10(val));
    const base = Math.pow(10, exp);
    const frac = val / base;
    const nice =
      frac <= 1
        ? 1
        : frac <= 1.5
        ? 1.5
        : frac <= 2
        ? 2
        : frac <= 2.5
        ? 2.5
        : frac <= 3
        ? 3
        : frac <= 4
        ? 4
        : frac <= 5
        ? 5
        : frac <= 6
        ? 6
        : frac <= 8
        ? 8
        : 10;
    return nice * base;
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
    if (!isFiniteNum(val)) return "";
    const num = Number(val);
    if (num > 0) return "pos";
    if (num < 0) return "neg";
    return "";
  }

  const $ = (id) => document.getElementById(id);

  // --- API & Rust Engine Health Check ---
  async function checkHealth() {
    const dot = $("api-status-dot");
    const txt = $("api-status-text");
    const rustBadge = $("rust-engine-badge");
    try {
      const resp = await fetch("/health");
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      dot.className = "status-dot status-ok";
      txt.textContent = `v${data.version || "0.1"}`;
      if (rustBadge) {
        rustBadge.classList.toggle("hidden", !Boolean(data.rust_engine));
      }
    } catch {
      dot.className = "status-dot status-err";
      txt.textContent = "OFFLINE";
      if (rustBadge) rustBadge.classList.add("hidden");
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
    syncTopbarCardActions();
  }

  // --- Upcoming Earnings Left Rail ---
  async function loadUpcomingEarnings(days = 60) {
    const listEl = $("upcoming-list");
    const metaEl = $("upcoming-meta");
    metaEl.textContent = `${days}D · Loading...`;
    listEl.innerHTML =
      '<div class="skeleton-row"></div><div class="skeleton-row"></div><div class="skeleton-row"></div><div class="skeleton-row"></div>';

    try {
      const resp = await fetch(`/api/v1/earnings/upcoming?days=${encodeURIComponent(days)}`);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      state.upcomingItems = Array.isArray(data.items) ? data.items : [];
      metaEl.textContent = `${data.window_days || days}D · ${state.upcomingItems.length} tracked`;
      renderUpcomingList();
    } catch (err) {
      metaEl.textContent = `${days}D · Unavailable`;
      listEl.innerHTML = `<div class="empty-mini">Upcoming feed unavailable (${escapeHtml(err.message)}).</div>`;
    }
  }

  function renderUpcomingList() {
    const listEl = $("upcoming-list");
    if (!state.upcomingItems.length) {
      listEl.innerHTML = '<div class="empty-mini">No scheduled earnings in window.</div>';
      return;
    }

    listEl.innerHTML = state.upcomingItems
      .map((item) => {
        const selected = item.ticker === state.ticker ? "selected" : "";
        const days = Number(item.days_until);
        const dCls = Number.isFinite(days)
          ? days <= 5
            ? "dday-urgent"
            : days <= 14
            ? "dday-near"
            : ""
          : "";
        const epsTip = isFiniteNum(item.eps_estimate) ? ` · EPS Est $${Number(item.eps_estimate).toFixed(2)}` : "";
        const titleTxt = `${item.ticker} (${item.session || "TBD"}) on ${item.earnings_date}${epsTip}`;
        return `
          <button type="button" class="rail-row ${selected}" data-ticker="${escapeHtml(item.ticker)}" title="${escapeHtml(titleTxt)}">
            <span class="rail-sym-cell">
              <span class="rail-sym mono">${escapeHtml(item.ticker)}</span>
              <span class="rail-sess mono">${escapeHtml(item.session || "")}</span>
            </span>
            <span class="rail-date mono">${escapeHtml(item.earnings_date)}</span>
            <span class="rail-dday mono ${dCls}">D-${escapeHtml(item.days_until)}</span>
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
        }
      });
    });
  }

  // --- Earnings Report Fetch & Render (with AbortController) ---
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
    state.earningsLoading = true;
    state.currentReport = null;
    $("ticker-input").value = ticker;

    syncActiveWatch();
    renderUpcomingList();
    syncTopbarCardActions();

    // Non-blocking parallel SEC EDGAR XBRL fundamentals fetch (never delays main Earnings report)
    loadFundamentals(ticker, refresh);

    $("earnings-error").classList.add("hidden");
    $("earnings-report").classList.add("hidden");
    const loadingTitle = $("earnings-loading-title");
    if (loadingTitle) {
      loadingTitle.textContent = `Loading ${ticker} earnings event study & ATM Greeks...`;
    }
    $("earnings-loading").classList.remove("hidden");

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
      $("earnings-report").classList.remove("hidden");
    } catch (err) {
      if (err && err.name === "AbortError") return;
      if (reqId !== earningsRequestSeq) return;
      state.earningsLoading = false;
      syncTopbarCardActions();
      $("earnings-loading").classList.add("hidden");
      const errBox = $("earnings-error");
      errBox.textContent = `Unable to load earnings report for ${ticker}: ${err.message}`;
      errBox.classList.remove("hidden");
    }
  }

  function syncActiveWatch() {
    document.querySelectorAll("#quick-tickers .watch-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.ticker === state.ticker);
    });
  }

  function buildMacroCardUrl(download = false) {
    const params = new URLSearchParams({ asset: state.macroAsset });
    const vMin = $("macro-vix-min").value.trim();
    const vMax = $("macro-vix-max").value.trim();
    if (vMin !== "") params.set("vix_min", vMin);
    if (vMax !== "") params.set("vix_max", vMax);
    params.set("download", download ? "true" : "false");
    return `/api/v1/macro/${encodeURIComponent(state.macroEvent)}/card.png?${params.toString()}`;
  }

  function syncTopbarCardActions() {
    const dlBtn = $("download-card-btn");
    const prevBtn = $("preview-card-btn");

    if (state.activeTab === "macro") {
      const enabled = Boolean(state.currentMacroReport) && !state.macroLoading;
      const dlUrl = buildMacroCardUrl(true);
      dlBtn.href = dlUrl;
      dlBtn.setAttribute("download", `${state.macroEvent}_${state.macroAsset}_macro_card.png`);
      dlBtn.title = `Download ${state.macroEvent} · ${state.macroAsset} Macro PNG Card`;
      dlBtn.setAttribute("aria-label", `Download ${state.macroEvent} ${state.macroAsset} Macro PNG Card`);
      dlBtn.classList.toggle("disabled", !enabled);
      dlBtn.setAttribute("aria-disabled", enabled ? "false" : "true");
      prevBtn.disabled = !enabled;
      return;
    }

    const ticker = (state.currentReport && state.currentReport.ticker) || state.ticker;
    const enabled = Boolean(state.currentReport) && !state.earningsLoading;
    const safeTicker = encodeURIComponent(ticker);
    const dlUrl = `/api/v1/earnings/${safeTicker}/card.png?download=true&quarters=${encodeURIComponent(state.quarters)}`;
    dlBtn.href = dlUrl;
    dlBtn.setAttribute("download", `${ticker}_earnings_card.png`);
    dlBtn.title = "Download PNG Card";
    dlBtn.setAttribute("aria-label", "Download PNG Card");
    dlBtn.classList.toggle("disabled", !enabled);
    dlBtn.setAttribute("aria-disabled", enabled ? "false" : "true");
    prevBtn.disabled = !enabled;
  }

  function renderEarningsReport(report) {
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
    const impliedLabel = isFiniteNum(pureIv) ? "Pure Implied Move" : "Expiry Implied Move";

    // Compact Ticker Header
    $("hero-ticker").textContent = report.ticker;
    $("hero-spot").textContent = `$${Number(report.spot_price || 0).toFixed(2)}`;
    $("hero-asof").textContent = `As of ${report.as_of || "N/A"}`;

    const cacheBadge = $("hero-cache-badge");
    cacheBadge.textContent = report.cached ? "CACHED" : "LIVE";
    cacheBadge.className = `status-tag mono ${report.cached ? "status-cached" : "status-live"}`;

    const nextEarn = opt && opt.next_earnings_date ? opt.next_earnings_date : "TBD";
    $("hero-next-earnings").textContent = `NEXT EARNINGS: ${nextEarn}`;
    $("hero-sub").textContent = `${events.length}Q BMO/AMC Study`;

    // 1. Implied Move & Valuation
    $("kpi-implied-label").textContent = impliedLabel;
    const valTag = (opt && opt.valuation_vs_history) || "N/A";
    const valEl = $("kpi-val-tag");
    valEl.textContent = valTag;
    valEl.className = `val-tag mono ${
      valTag === "Rich" ? "val-rich" : valTag === "Cheap" ? "val-cheap" : valTag === "Fair" ? "val-fair" : "val-na"
    }`;
    $("kpi-implied-val").textContent = fmtAbsPm(displayImplied, 2);
    if (opt && isFiniteNum(opt.straddle_price) && isFiniteNum(opt.straddle_pct)) {
      $("kpi-implied-sub").textContent = `Straddle $${Number(opt.straddle_price).toFixed(2)} (${Number(opt.straddle_pct).toFixed(2)}%)`;
    } else if (opt && opt.selected_expiry) {
      $("kpi-implied-sub").textContent = `Exp ${opt.selected_expiry} (${opt.dte_days} DTE)`;
    } else {
      $("kpi-implied-sub").textContent = "Options chain unavailable";
    }

    // 2. Avg / Median Realized Move
    $("kpi-quarters-tag").textContent = `${events.length}Q`;
    $("kpi-realized-val").textContent = fmtAbsPm(s.avg_realized_move_pct, 2);
    $("kpi-realized-sub").textContent = `Median ${fmtAbsPm(s.median_realized_move_pct, 2)}`;

    // 3. Exceedance Rate
    const exceedCount =
      displayImplied !== null
        ? events.filter((e) => Math.abs(Number(e.day1_move_pct)) > displayImplied).length
        : 0;
    const exceedPct = displayImplied !== null && events.length ? Math.round((exceedCount / events.length) * 100) : null;
    $("kpi-exceed-tag").textContent = displayImplied !== null ? `${exceedCount}/${events.length}` : "--";
    $("kpi-exceed-val").textContent = exceedPct !== null ? `${exceedPct}%` : "N/A";
    $("kpi-exceed-sub").textContent =
      displayImplied !== null ? `Beat ±${displayImplied.toFixed(2)}% implied` : "No implied benchmark";

    // 4. EPS Beat vs Up-Day %
    const upDays = events.filter((e) => Number(e.day1_move_pct) > 0).length;
    const upPct = events.length ? Math.round((upDays / events.length) * 100) : 0;
    $("kpi-up-tag").textContent = `${upPct}% Up`;
    $("kpi-beat-val").textContent = fmtPctInt(s.eps_beat_rate_pct);
    $("kpi-beat-sub").textContent = `${upDays}/${events.length} positive Day-1 closes`;

    // 5. Intraday Momentum / Follow-Thru
    const gapEvents = events.filter((e) => e.gap_behavior !== "Flat Open");
    const followThru = gapEvents.filter((e) => String(e.gap_behavior || "").endsWith("& Go")).length;
    const ftPct = gapEvents.length ? Math.round((followThru / gapEvents.length) * 100) : null;
    const styleLabel = ftPct === null ? "N/A" : ftPct >= 55 ? "Momentum" : ftPct <= 45 ? "Mean-Rev" : "Balanced";
    const styleEl = $("kpi-style-tag");
    styleEl.textContent = styleLabel;
    styleEl.className = `val-tag mono ${
      styleLabel === "Momentum" ? "val-cheap" : styleLabel === "Mean-Rev" ? "val-fair" : "val-na"
    }`;
    $("kpi-ft-val").textContent = ftPct !== null ? `${ftPct}%` : "N/A";
    $("kpi-ft-sub").textContent = gapEvents.length
      ? `${followThru}/${gapEvents.length} gapped opens continued`
      : "No gapped opens in sample";

    // 6. Gap-Up Fade / Gap-Dn Bounce
    const upCnt = Number(s.gap_up_count || 0);
    const dnCnt = Number(s.gap_down_count || 0);
    $("kpi-gap-counts").textContent = `${upCnt}U / ${dnCnt}D`;
    $("kpi-fade-bounce-val").textContent = `${fmtPctInt(s.gap_up_fade_rate_pct)} / ${fmtPctInt(s.gap_down_bounce_rate_pct)}`;
    $("kpi-fade-bounce-sub").textContent = "Gap-Up Fade · Gap-Dn Bounce";

    // 7. 5D / 20D Drift
    const d5El = $("kpi-drift-val");
    d5El.textContent = fmtArrowSigned(s.avg_drift_5d_pct, 2);
    d5El.className = `metric-val mono ${signClass(s.avg_drift_5d_pct)}`;
    $("kpi-drift-sub").textContent = `20D Avg: ${fmtArrowSigned(s.avg_drift_20d_pct, 2)}`;

    // 8. Options Expiry & BS ATM IV
    const ivSrcMap = {
      black_scholes_solver: "BS SOLVER",
      market_feed: "FEED IV",
      unavailable: "--",
    };
    $("kpi-iv-src").textContent = opt ? ivSrcMap[opt.iv_source] || "IV" : "--";
    if (opt && isFiniteNum(opt.post_earnings_atm_iv)) {
      $("kpi-iv-val").textContent = `${(Number(opt.post_earnings_atm_iv) * 100).toFixed(1)}%`;
    } else {
      $("kpi-iv-val").textContent = "N/A";
    }
    if (opt && opt.selected_expiry) {
      const strikePart = isFiniteNum(opt.atm_strike) ? ` · K=$${Number(opt.atm_strike).toFixed(1)}` : "";
      $("kpi-iv-sub").textContent = `${opt.selected_expiry} (${opt.dte_days} DTE)${strikePart}`;
    } else {
      $("kpi-iv-sub").textContent = "Options chain unavailable";
    }

    // Options methodology note
    const noteEl = $("options-note-bar");
    if (opt && opt.note) {
      noteEl.textContent = `Options Methodology: ${opt.note}`;
      noteEl.classList.remove("hidden");
    } else {
      noteEl.classList.add("hidden");
    }

    // Chart + ATM Greeks + Table
    renderEarningsChart(report);
    renderAtmGreeks(opt);
    renderEventsTable(events);
  }

  // --- ATM Options & Greeks Panel (32% Right Panel) ---
  function renderAtmGreeks(opt) {
    const body = $("greeks-body");
    const expMeta = $("greeks-expiry-meta");
    const engineBadge = $("greeks-engine-badge");

    if (opt && opt.selected_expiry) {
      expMeta.textContent = `${opt.selected_expiry} · ${opt.dte_days} DTE`;
    } else {
      expMeta.textContent = "No expiry";
    }

    const g = opt && opt.atm_greeks ? opt.atm_greeks : null;
    if (g && g.engine) {
      const isRust = String(g.engine).toLowerCase() === "rust";
      engineBadge.textContent = isRust ? "RUST" : "PY";
      engineBadge.className = `engine-badge mono ${isRust ? "engine-rust" : "engine-py"}`;
      engineBadge.title = isRust ? "Computed via Rust Black-Scholes Engine" : "Computed via Python Fallback Engine";
    } else {
      engineBadge.className = "engine-badge mono hidden";
    }

    const summaryStripHtml =
      opt && isFiniteNum(opt.atm_strike)
        ? `
          <div class="greeks-summary-strip">
            <div class="greeks-stat">
              <div class="greeks-stat-lbl">ATM Strike</div>
              <div class="greeks-stat-val mono">$${Number(opt.atm_strike).toFixed(2)}</div>
            </div>
            <div class="greeks-stat">
              <div class="greeks-stat-lbl">Call / Put Mid</div>
              <div class="greeks-stat-val mono">${fmtNum(opt.call_mid, 2, "$")} / ${fmtNum(opt.put_mid, 2, "$")}</div>
            </div>
            <div class="greeks-stat">
              <div class="greeks-stat-lbl">Straddle</div>
              <div class="greeks-stat-val mono text-amber">${fmtNum(opt.straddle_price, 2, "$")}</div>
            </div>
          </div>
        `
        : "";

    if (!g || !g.call || !g.put) {
      body.innerHTML = `${summaryStripHtml}<div class="greeks-empty">Greeks unavailable for this expiry</div>`;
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
            <th>Greek</th>
            <th class="num">ATM Call</th>
            <th class="num">ATM Put</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td class="greek-name">BS Price</td>
            <td class="num mono">${fmtNum(call.price, 2, "$")}</td>
            <td class="num mono">${fmtNum(put.price, 2, "$")}</td>
          </tr>
          <tr>
            <td class="greek-name">Delta (Δ)</td>
            <td class="num mono pos">${fmtSigned(call.delta, 3, "")}</td>
            <td class="num mono neg">${fmtSigned(put.delta, 3, "")}</td>
          </tr>
          <tr>
            <td class="greek-name">Gamma (Γ)</td>
            <td class="num mono">${fmtNum(call.gamma, 4)}</td>
            <td class="num mono">${fmtNum(put.gamma, 4)}</td>
          </tr>
          <tr>
            <td class="greek-name">Vega / 1% IV</td>
            <td class="num mono">${fmtNum(call.vega_per_1pct, 3, "$")}</td>
            <td class="num mono">${fmtNum(put.vega_per_1pct, 3, "$")}</td>
          </tr>
          <tr>
            <td class="greek-name">Daily Theta</td>
            <td class="num mono ${signClass(call.theta_daily)}">${fmtDollarSigned(call.theta_daily, 3)}</td>
            <td class="num mono ${signClass(put.theta_daily)}">${fmtDollarSigned(put.theta_daily, 3)}</td>
          </tr>
        </tbody>
      </table>
      <div class="theta-burn-box">
        <div>
          <div class="theta-burn-lbl">Straddle Daily Theta Burn</div>
          <div class="theta-burn-sub mono">Straddle Vega: ${fmtNum(straddleVega, 3, "$")} / 1% IV</div>
        </div>
        <div class="theta-burn-val mono ${thetaValCls}">${fmtDollarSigned(straddleTheta, 2, "/day")}</div>
      </div>
    `;
  }

  // --- Interactive Inline SVG Bar Chart (Earnings) ---
  function renderEarningsChart(report) {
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
        title: "Historical Day-1 Move (%) vs Options Implied Band",
        sub: "Close-to-Close Reaction",
      },
      gap_pct: {
        title: "Historical Overnight Earnings Open Gap (%)",
        sub: "Prior Close to Reaction Open",
      },
      drift_5d_pct: {
        title: "5-Trading-Day Post-Earnings Drift (%)",
        sub: "T0 Close to T+5 Close",
      },
    };
    const info = metricMeta[metric] || metricMeta.day1_move_pct;
    $("chart-title").textContent = info.title;
    $("chart-subtitle").textContent = `${info.sub}${
      impliedMove !== null ? ` · Implied Band ±${impliedMove.toFixed(1)}%` : ""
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
            No historical earnings events available for this ticker.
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

    const svgParts = [
      `<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Historical earnings move bar chart">`,
    ];

    // Ultra-subtle rgba(255,255,255,0.05) gridlines
    for (let tick = -yLim; tick <= yLim + 0.001; tick += step) {
      const yy = yOf(tick);
      const isZero = Math.abs(tick) < 0.01;
      const stroke = isZero ? "#323946" : "rgba(255,255,255,0.05)";
      const sw = isZero ? "1.2" : "1";
      const label = isZero ? "0%" : `${tick > 0 ? "+" : ""}${Math.round(tick)}%`;
      svgParts.push(
        `<line x1="${padL}" y1="${yy.toFixed(1)}" x2="${width - padR}" y2="${yy.toFixed(1)}" stroke="${stroke}" stroke-width="${sw}" />`
      );
      svgParts.push(
        `<text x="${padL - 7}" y="${(yy + 3.5).toFixed(1)}" text-anchor="end" fill="#5C6470" font-size="10" font-family="IBM Plex Mono, Consolas, monospace">${label}</text>`
      );
    }

    // Amber dashed Implied Band with guaranteed non-overlapping right-side labels
    if (impliedMove !== null && impliedMove > 0) {
      const yTop = yOf(impliedMove);
      const yBot = yOf(-impliedMove);
      svgParts.push(
        `<rect x="${padL}" y="${yTop.toFixed(1)}" width="${plotW}" height="${Math.max(1, yBot - yTop).toFixed(1)}" fill="#E5A93B" fill-opacity="0.07" />`
      );
      svgParts.push(
        `<line x1="${padL}" y1="${yTop.toFixed(1)}" x2="${width - padR}" y2="${yTop.toFixed(1)}" stroke="#E5A93B" stroke-width="1.2" stroke-dasharray="5,3" />`
      );
      svgParts.push(
        `<line x1="${padL}" y1="${yBot.toFixed(1)}" x2="${width - padR}" y2="${yBot.toFixed(1)}" stroke="#E5A93B" stroke-width="1.2" stroke-dasharray="5,3" />`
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
        `<text x="${lblX}" y="${topLblY.toFixed(1)}" text-anchor="start" fill="#E5A93B" font-size="9.5" font-weight="700" font-family="IBM Plex Mono, Consolas, monospace">+${impliedMove.toFixed(1)}% IV</text>`
      );
      svgParts.push(
        `<text x="${lblX}" y="${botLblY.toFixed(1)}" text-anchor="start" fill="#E5A93B" font-size="9.5" font-weight="700" font-family="IBM Plex Mono, Consolas, monospace">-${impliedMove.toFixed(1)}% IV</text>`
      );
    }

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
          `<text x="${cx.toFixed(1)}" y="${height - 10}" text-anchor="middle" fill="#848D9C" font-size="9.5" font-family="IBM Plex Sans, Helvetica Neue, Arial, sans-serif">${escapeHtml(qLabel)}</text>`
        );
      }

      if (!isFiniteNum(rawVal)) {
        svgParts.push(
          `<text x="${cx.toFixed(1)}" y="${(zeroY - 5).toFixed(1)}" text-anchor="middle" fill="#5C6470" font-size="9">N/A</text>`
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
      const fill = isPos ? "#22C55E" : "#EF4444";
      const opacity = exceeds ? "0.94" : "0.78";

      svgParts.push(
        `<rect class="bar-hit" data-idx="${idx}" x="${bx.toFixed(1)}" y="${by.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="1.5" fill="${fill}" fill-opacity="${opacity}" />`
      );

      if (showAllBarLabels) {
        let lblY = isPos ? by - 5 : by + bh + 11;
        lblY = Math.max(12, Math.min(height - padB + 4, lblY));
        svgParts.push(
          `<text x="${cx.toFixed(1)}" y="${lblY.toFixed(1)}" text-anchor="middle" fill="${fill}" font-size="9" font-weight="700" font-family="IBM Plex Mono, Consolas, monospace" style="paint-order:stroke;stroke:#13161B;stroke-width:3px;stroke-linejoin:round;">${v >= 0 ? "+" : ""}${v.toFixed(1)}%</text>`
        );
      }
    });

    svgParts.push("</svg>");
    container.innerHTML = svgParts.join("\n");

    const tooltip = $("chart-tooltip");
    const stage = container.parentElement;
    container.querySelectorAll(".bar-hit").forEach((bar) => {
      bar.addEventListener("mouseenter", (evt) => {
        const ev = events[Number(bar.dataset.idx)];
        if (!ev) return;
        tooltip.innerHTML = `
          <div class="tt-head mono">${escapeHtml(ev.earnings_date)} · ${escapeHtml(ev.session)}</div>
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
    let left = evt.clientX - rect.left + 12;
    let top = evt.clientY - rect.top - 10;
    const ttW = tooltip.offsetWidth || 190;
    const ttH = tooltip.offsetHeight || 126;
    if (left + ttW > rect.width - 6) left = Math.max(6, evt.clientX - rect.left - ttW - 12);
    if (top + ttH > rect.height - 4) top = Math.max(6, rect.height - ttH - 6);
    tooltip.style.left = `${left}px`;
    tooltip.style.top = `${Math.max(6, top)}px`;
  }

  // --- Dense 12-Quarter Historical Table ---
  function renderEventsTable(events) {
    const tbody = $("events-tbody");
    $("table-meta").textContent = `${events.length} quarters · BMO/AMC reaction-day aligned · Most recent first`;

    if (!events.length) {
      tbody.innerHTML =
        '<tr><td colspan="12" style="text-align:center;color:#5C6470;padding:20px;">No historical earnings events found.</td></tr>';
      return;
    }

    tbody.innerHTML = events
      .map((ev) => {
        const beh = String(ev.gap_behavior || "Flat Open");
        const behCls = beh.endsWith("& Go") ? "beh-go" : beh === "Flat Open" ? "beh-flat" : "beh-fade";
        return `
          <tr>
            <td class="mono">${escapeHtml(ev.earnings_date)}</td>
            <td><span class="sess-code mono">${escapeHtml(ev.session)}</span></td>
            <td class="mono text-secondary">${escapeHtml(ev.reaction_date)}</td>
            <td class="num mono">${fmtNum(ev.eps_estimate, 2, "$")}</td>
            <td class="num mono">${fmtNum(ev.eps_actual, 2, "$")}</td>
            <td class="num mono ${signClass(ev.eps_surprise_pct)}">${fmtSigned(ev.eps_surprise_pct, 1)}</td>
            <td class="num mono ${signClass(ev.gap_pct)}">${fmtSigned(ev.gap_pct, 2)}</td>
            <td class="num mono ${signClass(ev.intraday_pct)}">${fmtSigned(ev.intraday_pct, 2)}</td>
            <td class="num mono cell-strong ${signClass(ev.day1_move_pct)}">${fmtArrowSigned(ev.day1_move_pct, 2)}</td>
            <td class="num mono ${signClass(ev.drift_5d_pct)}">${fmtSigned(ev.drift_5d_pct, 2)}</td>
            <td class="num mono ${signClass(ev.drift_20d_pct)}">${fmtSigned(ev.drift_20d_pct, 2)}</td>
            <td><span class="beh-text ${behCls}">${escapeHtml(beh)}</span></td>
          </tr>
        `;
      })
      .join("");
  }

  // --- SEC EDGAR Quarterly Financials (Non-Blocking + AbortController) ---
  let fundamentalsAbortController = null;
  let fundamentalsRequestSeq = 0;

  async function loadFundamentals(ticker, refresh = false) {
    if (fundamentalsAbortController) {
      fundamentalsAbortController.abort();
    }
    fundamentalsAbortController = new AbortController();
    const reqId = ++fundamentalsRequestSeq;
    state.currentFundamentals = null;

    $("fundamentals-meta").textContent = `${ticker} · Fetching SEC EDGAR...`;
    const trendTag = $("fundamentals-trend-tag");
    trendTag.textContent = "--";
    trendTag.className = "val-tag val-na mono hidden";
    $("fundamentals-content").classList.add("hidden");
    $("fundamentals-unavailable").classList.add("hidden");
    const loadingText = $("fundamentals-loading-text");
    if (loadingText) {
      loadingText.textContent = `Fetching ${ticker} SEC EDGAR XBRL quarterly filings...`;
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
        throw new Error(detail);
      }
      const data = await resp.json();
      if (reqId !== fundamentalsRequestSeq) return;
      state.currentFundamentals = data;
      renderFundamentals(data);
    } catch (err) {
      if (err && err.name === "AbortError") return;
      if (reqId !== fundamentalsRequestSeq) return;
      renderFundamentalsUnavailable(ticker, err && err.message ? err.message : "Unavailable");
    }
  }

  function renderFundamentalsUnavailable(ticker, reason) {
    $("fundamentals-loading").classList.add("hidden");
    $("fundamentals-content").classList.add("hidden");
    $("fundamentals-meta").textContent = `${ticker} · Unavailable`;
    const trendTag = $("fundamentals-trend-tag");
    trendTag.className = "val-tag val-na mono hidden";
    const msg =
      reason && !/^HTTP 404$/i.test(reason)
        ? `SEC EDGAR XBRL financials unavailable for ${ticker} (${reason}).`
        : `SEC EDGAR XBRL financials unavailable for ${ticker}.`;
    $("fundamentals-unavailable-text").textContent = msg;
    $("fundamentals-unavailable").classList.remove("hidden");
  }

  function renderFundamentals(data) {
    const summary = data.summary || {};
    const rawQuarters = Array.isArray(data.quarters) ? data.quarters : [];
    const ticker = data.ticker || state.ticker;

    const metaParts = [];
    if (data.company_name) metaParts.push(data.company_name);
    if (data.cik) metaParts.push(`CIK ${data.cik}`);
    if (data.as_of) metaParts.push(`As of ${data.as_of}`);
    $("fundamentals-meta").textContent = metaParts.length ? metaParts.join(" · ") : `${ticker} · SEC XBRL`;

    if (!rawQuarters.length) {
      $("fundamentals-loading").classList.add("hidden");
      $("fundamentals-content").classList.add("hidden");
      $("fundamentals-trend-tag").className = "val-tag val-na mono hidden";
      $("fundamentals-unavailable-text").textContent = `No quarterly SEC EDGAR XBRL filings available for ${ticker}.`;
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
      trendTag.textContent = trendRaw;
      trendTag.className = `val-tag mono ${trendCls}`;
    } else {
      trendTag.className = "val-tag val-na mono hidden";
    }

    // 4-Column Summary Strip
    $("fund-quarters-tag").textContent = `${qCount}Q`;
    const latestRev = isFiniteNum(summary.latest_revenue_musd) ? summary.latest_revenue_musd : latestQ.revenue_musd;
    $("fund-rev-val").textContent = fmtUsdMillions(latestRev, 2, 1, "N/A");
    $("fund-rev-sub").textContent = `${latestQ.fiscal_label || latestQ.period_end || "Latest"}${
      latestQ.form ? ` · ${latestQ.form}` : ""
    }`;

    const yoyVal = isFiniteNum(summary.latest_revenue_yoy_pct) ? summary.latest_revenue_yoy_pct : latestQ.revenue_yoy_pct;
    const yoyEl = $("fund-yoy-val");
    yoyEl.textContent = fmtArrowSigned(yoyVal, 1);
    yoyEl.className = `metric-val mono ${signClass(yoyVal)}`;
    $("fund-yoy-tag").textContent = data.cached ? "CACHED" : "YOY";
    $("fund-yoy-sub").textContent = trendRaw ? `Revenue trend: ${trendRaw}` : "Year-over-year revenue";

    const netMargin = isFiniteNum(summary.latest_net_margin_pct)
      ? summary.latest_net_margin_pct
      : latestQ.net_margin_pct;
    const nmEl = $("fund-net-margin-val");
    nmEl.textContent = fmtPctFixed(netMargin, 1, "N/A");
    nmEl.className = `metric-val mono ${signClass(netMargin)}`;
    $("fund-net-margin-sub").textContent = isFiniteNum(summary.avg_net_margin_pct)
      ? `Avg ${qCount}Q: ${Number(summary.avg_net_margin_pct).toFixed(1)}%`
      : "GAAP Net Income / Rev";

    const grossMargin = isFiniteNum(summary.latest_gross_margin_pct)
      ? summary.latest_gross_margin_pct
      : latestQ.gross_margin_pct;
    $("fund-gross-margin-val").textContent = fmtPctFixed(grossMargin, 1, "N/A");
    $("fund-gross-margin-sub").textContent = isFiniteNum(latestQ.operating_margin_pct)
      ? `Op Margin: ${Number(latestQ.operating_margin_pct).toFixed(1)}%`
      : "GAAP Gross Profit / Rev";

    $("fund-chart-meta").textContent = `${quartersAsc.length}Q Chronological`;

    renderFundamentalsChart(quartersAsc);
    renderFundamentalsTable(quartersDesc);

    $("fundamentals-loading").classList.add("hidden");
    $("fundamentals-unavailable").classList.add("hidden");
    $("fundamentals-content").classList.remove("hidden");
  }

  function renderFundamentalsChart(quartersAsc) {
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
            No quarterly revenue series available.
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

    const svgParts = [
      `<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="SEC EDGAR quarterly revenue bar chart">`,
    ];

    // 4 horizontal gridlines
    const steps = 4;
    for (let i = 0; i <= steps; i++) {
      const val = yMin + (ySpan * i) / steps;
      const yy = yOf(val);
      const isZero = Math.abs(val) < 1e-6;
      svgParts.push(
        `<line x1="${padL}" y1="${yy.toFixed(1)}" x2="${width - padR}" y2="${yy.toFixed(1)}" stroke="${
          isZero ? "#323946" : "rgba(255,255,255,0.05)"
        }" stroke-width="${isZero ? "1.2" : "1"}" />`
      );
      svgParts.push(
        `<text x="${padL - 6}" y="${(yy + 3.5).toFixed(1)}" text-anchor="end" fill="#5C6470" font-size="9.5" font-family="IBM Plex Mono, Consolas, monospace">${escapeHtml(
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
        `<text x="${cx.toFixed(1)}" y="${height - 10}" text-anchor="middle" fill="#848D9C" font-size="9" font-family="IBM Plex Mono, Consolas, monospace">${escapeHtml(
          xLbl
        )}</text>`
      );

      if (!isFiniteNum(q.revenue_musd)) {
        svgParts.push(
          `<text x="${cx.toFixed(1)}" y="${(zeroY - 5).toFixed(1)}" text-anchor="middle" fill="#5C6470" font-size="9">N/A</text>`
        );
        return;
      }

      const v = Number(q.revenue_musd);
      const yv = yOf(v);
      const bx = cx - barW / 2;
      const by = Math.min(yv, zeroY);
      const bh = Math.max(2, Math.abs(yv - zeroY));
      const fill = v >= 0 ? "#E5A93B" : "#EF4444";

      svgParts.push(
        `<rect class="bar-hit" data-idx="${idx}" x="${bx.toFixed(1)}" y="${by.toFixed(1)}" width="${barW.toFixed(
          1
        )}" height="${bh.toFixed(1)}" rx="1.5" fill="${fill}" fill-opacity="0.84" />`
      );

      const lblY = v >= 0 ? Math.max(12, by - 5) : Math.min(height - padB + 4, by + bh + 11);
      svgParts.push(
        `<text x="${cx.toFixed(1)}" y="${lblY.toFixed(
          1
        )}" text-anchor="middle" fill="#E6E8EC" font-size="8.5" font-weight="600" font-family="IBM Plex Mono, Consolas, monospace" style="paint-order:stroke;stroke:#13161B;stroke-width:3px;stroke-linejoin:round;">${escapeHtml(
          fmtUsdMillionsCompact(v)
        )}</text>`
      );
    });

    svgParts.push("</svg>");
    container.innerHTML = svgParts.join("\n");

    const tooltip = $("fundamentals-chart-tooltip");
    const stage = container.parentElement;
    container.querySelectorAll(".bar-hit").forEach((bar) => {
      bar.addEventListener("mouseenter", (evt) => {
        const q = items[Number(bar.dataset.idx)];
        if (!q) return;
        tooltip.innerHTML = `
          <div class="tt-head mono">${escapeHtml(q.fiscal_label || q.period_end)} · ${escapeHtml(q.form || "XBRL")}</div>
          <div class="tt-row"><span>Period End</span><span class="mono">${escapeHtml(q.period_end || "—")}</span></div>
          <div class="tt-row"><span>Revenue</span><strong class="mono text-amber">${escapeHtml(fmtUsdMillions(q.revenue_musd))}</strong></div>
          <div class="tt-row"><span>Rev YoY</span><span class="mono ${signClass(q.revenue_yoy_pct)}">${fmtSigned(q.revenue_yoy_pct, 1)}</span></div>
          <div class="tt-row"><span>Net Income</span><span class="mono ${signClass(q.net_income_musd)}">${escapeHtml(fmtUsdMillions(q.net_income_musd))}</span></div>
          <div class="tt-row"><span>Net / Gross Marg</span><span class="mono">${fmtPctFixed(q.net_margin_pct, 1)} / ${fmtPctFixed(q.gross_margin_pct, 1)}</span></div>
          ${
            isFiniteNum(q.operating_margin_pct)
              ? `<div class="tt-row"><span>Op Margin</span><span class="mono">${fmtPctFixed(q.operating_margin_pct, 1)}</span></div>`
              : ""
          }
        `;
        tooltip.classList.remove("hidden");
        positionTooltip(evt, stage, tooltip);
      });
      bar.addEventListener("mousemove", (evt) => positionTooltip(evt, stage, tooltip));
      bar.addEventListener("mouseleave", () => tooltip.classList.add("hidden"));
    });
  }

  function renderFundamentalsTable(quartersDesc) {
    const tbody = $("fundamentals-tbody");
    const rows = quartersDesc.slice(0, 8);
    if (!rows.length) {
      tbody.innerHTML =
        '<tr><td colspan="7" style="text-align:center;color:#5C6470;padding:18px;">No quarterly financials found.</td></tr>';
      return;
    }

    tbody.innerHTML = rows
      .map(
        (q) => `
          <tr>
            <td class="mono" title="Period ended ${escapeHtml(q.period_end || "")}">${escapeHtml(
              q.fiscal_label || q.period_end || "—"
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

  // --- PNG Card Preview Modal ---
  function openCardModal() {
    let previewUrl;
    let dlUrl;
    let filename;
    let title;
    let imgAlt;

    if (state.activeTab === "macro") {
      if (!state.currentMacroReport) return;
      previewUrl = buildMacroCardUrl(false);
      dlUrl = buildMacroCardUrl(true);
      filename = `${state.macroEvent}_${state.macroAsset}_macro_card.png`;
      title = `${state.macroEvent} · ${state.macroAsset} — Macro Catalyst Card`;
      imgAlt = `${state.macroEvent} ${state.macroAsset} Macro Catalyst PNG Card`;
    } else {
      if (!state.currentReport) return;
      const ticker = state.currentReport.ticker;
      const safeTicker = encodeURIComponent(ticker);
      previewUrl = `/api/v1/earnings/${safeTicker}/card.png?quarters=${encodeURIComponent(state.quarters)}`;
      dlUrl = `/api/v1/earnings/${safeTicker}/card.png?download=true&quarters=${encodeURIComponent(state.quarters)}`;
      filename = `${ticker}_earnings_card.png`;
      title = `${ticker} — Earnings Memory Card (2400×1350 PNG)`;
      imgAlt = `${ticker} Earnings Memory PNG Card`;
    }

    $("modal-title").textContent = title;
    const dlLink = $("modal-download-link");
    dlLink.href = dlUrl;
    dlLink.setAttribute("download", filename);

    const img = $("modal-img");
    const loading = $("modal-loading");
    const errBox = $("modal-error");

    img.alt = imgAlt;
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
      errBox.textContent =
        "PNG preview unavailable. Ensure the /card.png router is mounted and headless Edge/Chrome is installed.";
      errBox.classList.remove("hidden");
    };
    img.src = previewUrl;
  }

  function closeCardModal() {
    $("card-modal").classList.add("hidden");
    $("modal-img").removeAttribute("src");
  }

  // --- Macro Catalysts Workspace ---
  let macroAbortController = null;
  let macroRequestSeq = 0;

  async function loadMacroUpcoming() {
    const listEl = $("macro-upcoming-list");
    listEl.innerHTML = '<div class="skeleton-row"></div><div class="skeleton-row"></div><div class="skeleton-row"></div>';
    try {
      const resp = await fetch("/api/v1/macro/upcoming?days=60");
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      const items = Array.isArray(data.items) ? data.items : Array.isArray(data.events) ? data.events : [];
      $("macro-upcoming-meta").textContent = `${data.window_days || 60}D · ${items.length} releases`;
      if (!items.length) {
        listEl.innerHTML = '<div class="empty-mini">No upcoming macro releases within 60D.</div>';
        return;
      }
      listEl.innerHTML = items
        .map((item) => {
          const evType = item.event_type || item.event || "MACRO";
          const evDate = item.event_date || item.date || "TBD";
          const days = Number(item.days_until);
          const dCls = Number.isFinite(days)
            ? days <= 5
              ? "dday-urgent"
              : days <= 14
              ? "dday-near"
              : ""
            : "";
          const selected = evType === state.macroEvent ? "selected" : "";
          const tip = `${item.event_name || evType} · ${evDate}${item.release_time_et ? ` ${item.release_time_et} ET` : ""}`;
          return `
            <button type="button" class="rail-row ${selected}" data-macro-event="${escapeHtml(evType)}" title="${escapeHtml(tip)}">
              <span class="rail-sym-cell">
                <span class="rail-sym mono">${escapeHtml(evType)}</span>
                <span class="rail-sess mono">${escapeHtml(item.release_time_et || "")}</span>
              </span>
              <span class="rail-date mono">${escapeHtml(evDate)}</span>
              <span class="rail-dday mono ${dCls}">D-${escapeHtml(item.days_until ?? "—")}</span>
            </button>
          `;
        })
        .join("");

      listEl.querySelectorAll("[data-macro-event]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const ev = btn.dataset.macroEvent;
          if (ev) {
            state.macroEvent = ev;
            syncMacroControls();
            loadMacroReport();
          }
        });
      });
    } catch {
      listEl.innerHTML = '<div class="empty-mini">Macro calendar unavailable (/api/v1/macro/upcoming).</div>';
    }
  }

  function syncMacroControls() {
    document.querySelectorAll("#macro-event-pills .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.event === state.macroEvent);
    });
    document.querySelectorAll("#macro-asset-pills .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.asset === state.macroAsset);
    });
    document.querySelectorAll("#macro-upcoming-list .rail-row").forEach((row) => {
      row.classList.toggle("selected", row.dataset.macroEvent === state.macroEvent);
    });
    syncTopbarCardActions();
  }

  async function loadMacroReport() {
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
    if (vMin !== "") params.set("vix_min", vMin);
    if (vMax !== "") params.set("vix_max", vMax);

    try {
      const resp = await fetch(`/api/v1/macro/${encodeURIComponent(state.macroEvent)}?${params.toString()}`, {
        signal: macroAbortController.signal,
      });
      if (reqId !== macroRequestSeq) return;
      if (!resp.ok) {
        let detail = `HTTP ${resp.status}`;
        try {
          const errJson = await resp.json();
          if (errJson && errJson.detail) detail = errJson.detail;
        } catch {
          // ignore
        }
        throw new Error(detail);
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
      $("macro-empty-title").textContent = `Macro Study Unavailable (${err.message})`;
      $("macro-empty").classList.remove("hidden");
    }
  }

  function renderMacroReport(data) {
    const s = data.summary || {};
    const events = Array.isArray(data.events) ? data.events : Array.isArray(data.reactions) ? data.reactions : [];

    $("macro-kpi-count").textContent = String(s.events_analyzed ?? events.length);
    $("macro-kpi-asof").textContent = data.as_of ? `As of ${data.as_of}` : "--";
    const vMin = $("macro-vix-min").value.trim();
    const vMax = $("macro-vix-max").value.trim();
    $("macro-kpi-filter").textContent = vMin || vMax ? `T-1 VIX: ${vMin || "0"}–${vMax || "∞"}` : "All T-1 VIX regimes";

    $("macro-kpi-abs").textContent = fmtAbsPm(s.avg_abs_move_pct, 2);
    $("macro-kpi-median").textContent = `Median: ${fmtSigned(s.median_move_pct, 2)}`;

    const avgEl = $("macro-kpi-avg");
    avgEl.textContent = fmtArrowSigned(s.avg_move_pct, 2);
    avgEl.className = `metric-val mono ${signClass(s.avg_move_pct)}`;
    $("macro-kpi-up").textContent = `Up ${fmtPctInt(s.up_rate_pct)}`;

    const driftEl = $("macro-kpi-drift");
    driftEl.textContent = fmtArrowSigned(s.avg_drift_5d_pct, 2);
    driftEl.className = `metric-val mono ${signClass(s.avg_drift_5d_pct)}`;
    $("macro-kpi-asset").textContent = `${state.macroAsset} · ${state.macroEvent}`;

    const fredMap = data.latest_fred_values || {};
    const fredBits = Object.entries(fredMap)
      .filter(([, v]) => isFiniteNum(v))
      .map(([k, v]) => `${k} ${Number(v).toFixed(2)}`);
    $("macro-kpi-fred").textContent = fredBits.length ? fredBits.join(" · ") : "5-trading-day post-event drift";

    $("macro-chart-title").textContent = `${state.macroEvent} → ${state.macroAsset} Day-1 Reaction (%)`;
    $("macro-chart-sub").textContent = `${events.length} historical release events${
      data.fred_series ? ` · FRED ${data.fred_series}` : ""
    }`;

    renderMacroChart(events);

    const tbody = $("macro-tbody");
    tbody.innerHTML = events.length
      ? events
          .map(
            (ev) => `
          <tr>
            <td class="mono">${escapeHtml(ev.event_date)}</td>
            <td class="mono text-secondary">${escapeHtml(ev.reaction_date)}</td>
            <td class="num mono cell-strong ${signClass(ev.day1_move_pct)}">${fmtArrowSigned(ev.day1_move_pct, 2)}</td>
            <td class="num mono ${signClass(ev.drift_5d_pct)}">${fmtSigned(ev.drift_5d_pct, 2)}</td>
            <td class="num mono">${fmtNum(ev.vix_prior_close, 2)}</td>
            <td class="num mono">${isFiniteNum(ev.fred_value) ? Number(ev.fred_value).toFixed(2) : "—"}</td>
          </tr>
        `
          )
          .join("")
      : '<tr><td colspan="6" style="text-align:center;color:#5C6470;padding:20px;">No events match the selected T-1 VIX regime filter.</td></tr>';
  }

  function renderMacroChart(eventsDesc) {
    const container = $("macro-chart-container");
    const events = [...eventsDesc].reverse().slice(-24);
    const width = 880;
    const height = 236;
    const padL = 44;
    const padR = 16;
    const padT = 18;
    const padB = 34;
    const plotW = width - padL - padR;
    const plotH = height - padT - padB;

    if (!events.length) {
      container.innerHTML = `<svg viewBox="0 0 ${width} ${height}"><text x="${width / 2}" y="${height / 2}" text-anchor="middle" fill="#5C6470" font-size="12">No macro reaction bars to display.</text></svg>`;
      return;
    }

    const vals = events.map((e) => Number(e.day1_move_pct || 0));
    const maxAbs = Math.max(...vals.map(Math.abs), 2);
    const step = maxAbs > 4 ? 2 : 1;
    const yLim = Math.max(step * 2, (Math.floor(maxAbs / step) + 1) * step);
    const yOf = (v) => padT + ((yLim - v) / (2 * yLim)) * plotH;
    const zeroY = yOf(0);

    const parts = [`<svg viewBox="0 0 ${width} ${height}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Macro release Day-1 reaction chart">`];
    for (let t = -yLim; t <= yLim + 0.001; t += step) {
      const yy = yOf(t);
      const isZero = Math.abs(t) < 0.01;
      parts.push(
        `<line x1="${padL}" y1="${yy.toFixed(1)}" x2="${width - padR}" y2="${yy.toFixed(1)}" stroke="${
          isZero ? "#323946" : "rgba(255,255,255,0.05)"
        }" stroke-width="${isZero ? 1.2 : 1}" />`
      );
      parts.push(
        `<text x="${padL - 7}" y="${(yy + 3.5).toFixed(1)}" text-anchor="end" fill="#5C6470" font-size="10" font-family="IBM Plex Mono, Consolas, monospace">${
          isZero ? "0%" : `${t > 0 ? "+" : ""}${t}%`
        }</text>`
      );
    }

    const slotW = plotW / events.length;
    const barW = Math.min(26, Math.max(7, slotW * 0.62));
    events.forEach((ev, i) => {
      const v = Number(ev.day1_move_pct || 0);
      const cx = padL + (i + 0.5) * slotW;
      const yv = yOf(v);
      const by = Math.min(yv, zeroY);
      const bh = Math.max(2, Math.abs(yv - zeroY));
      const fill = v >= 0 ? "#22C55E" : "#EF4444";
      parts.push(
        `<rect class="bar-hit" data-idx="${i}" x="${(cx - barW / 2).toFixed(1)}" y="${by.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="1.5" fill="${fill}" fill-opacity="0.86" />`
      );
      if (events.length <= 16 || i % 2 === 0) {
        parts.push(
          `<text x="${cx.toFixed(1)}" y="${height - 10}" text-anchor="middle" fill="#848D9C" font-size="9.5" font-family="IBM Plex Sans, Helvetica Neue, Arial, sans-serif">${escapeHtml(shortQuarter(ev.event_date))}</text>`
        );
      }
    });
    parts.push("</svg>");
    container.innerHTML = parts.join("\n");

    const tooltip = $("macro-chart-tooltip");
    const stage = container.parentElement;
    container.querySelectorAll(".bar-hit").forEach((bar) => {
      bar.addEventListener("mouseenter", (evt) => {
        const ev = events[Number(bar.dataset.idx)];
        if (!ev) return;
        tooltip.innerHTML = `
          <div class="tt-head mono">${escapeHtml(state.macroEvent)} · ${escapeHtml(ev.event_date)}</div>
          <div class="tt-row"><span>${escapeHtml(state.macroAsset)} Day-1</span><strong class="mono ${signClass(ev.day1_move_pct)}">${fmtSigned(ev.day1_move_pct, 2)}</strong></div>
          <div class="tt-row"><span>5D Drift</span><span class="mono ${signClass(ev.drift_5d_pct)}">${fmtSigned(ev.drift_5d_pct, 2)}</span></div>
          <div class="tt-row"><span>T-1 VIX</span><span class="mono">${fmtNum(ev.vix_prior_close, 2)}</span></div>
          <div class="tt-row"><span>Macro Value</span><span class="mono">${isFiniteNum(ev.fred_value) ? Number(ev.fred_value).toFixed(2) : "—"}</span></div>
        `;
        tooltip.classList.remove("hidden");
        positionTooltip(evt, stage, tooltip);
      });
      bar.addEventListener("mousemove", (evt) => positionTooltip(evt, stage, tooltip));
      bar.addEventListener("mouseleave", () => tooltip.classList.add("hidden"));
    });
  }

  // --- Event Binding & Keyboard Shortcuts ---
  function init() {
    // Workspace Tabs
    document.querySelectorAll(".mode-tab").forEach((btn) => {
      btn.addEventListener("click", () => setTab(btn.dataset.tab));
    });

    // Universal Ticker Search
    $("ticker-form").addEventListener("submit", (e) => {
      e.preventDefault();
      if (state.activeTab !== "earnings") {
        setTab("earnings");
      }
      loadEarningsReport($("ticker-input").value, $("quarters-select").value, false);
    });

    $("quarters-select").addEventListener("change", () => {
      if (state.activeTab !== "earnings") {
        setTab("earnings");
      }
      loadEarningsReport(state.ticker, $("quarters-select").value, false);
    });

    $("refresh-btn").addEventListener("click", () => {
      loadEarningsReport($("ticker-input").value || state.ticker, $("quarters-select").value, true);
    });

    // Quick Watch Strip
    document.querySelectorAll("#quick-tickers .watch-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        loadEarningsReport(btn.dataset.ticker, $("quarters-select").value, false);
      });
    });

    // Upcoming Window Selector
    $("upcoming-days").addEventListener("change", (e) => {
      loadUpcomingEarnings(Number(e.target.value) || 60);
    });

    // Chart Metric Switcher
    document.querySelectorAll("#workspace-earnings .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.chartMetric = btn.dataset.metric;
        document.querySelectorAll("#workspace-earnings .seg-btn").forEach((b) => {
          b.classList.toggle("active", b === btn);
        });
        if (state.currentReport) renderEarningsChart(state.currentReport);
      });
    });

    // Card Preview Modal
    $("preview-card-btn").addEventListener("click", openCardModal);
    $("modal-close-btn").addEventListener("click", closeCardModal);
    $("modal-backdrop").addEventListener("click", closeCardModal);

    // Keyboard Shortcuts: '/' focuses search, Escape blurs search or closes modal
    document.addEventListener("keydown", (e) => {
      const modalOpen = !$("card-modal").classList.contains("hidden");
      if (e.key === "Escape") {
        if (modalOpen) {
          closeCardModal();
          return;
        }
        const active = document.activeElement;
        if (active && (active.tagName === "INPUT" || active.tagName === "SELECT" || active.tagName === "TEXTAREA")) {
          active.blur();
        }
        return;
      }

      if (e.key === "/" && !e.ctrlKey && !e.metaKey && !e.altKey && !modalOpen) {
        const active = document.activeElement;
        const isTyping =
          active &&
          (active.tagName === "INPUT" ||
            active.tagName === "TEXTAREA" ||
            active.tagName === "SELECT" ||
            active.isContentEditable);
        if (!isTyping) {
          e.preventDefault();
          const input = $("ticker-input");
          if (input) {
            input.focus();
            input.select();
          }
        }
      }
    });

    // Macro Controls
    document.querySelectorAll("#macro-event-pills .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.macroEvent = btn.dataset.event;
        syncMacroControls();
        loadMacroReport();
      });
    });
    document.querySelectorAll("#macro-asset-pills .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.macroAsset = btn.dataset.asset;
        syncMacroControls();
        loadMacroReport();
      });
    });
    $("macro-run-btn").addEventListener("click", loadMacroReport);
    $("macro-retry-btn").addEventListener("click", () => {
      loadMacroUpcoming();
      loadMacroReport();
    });

    // Allow Enter key in VIX inputs to run Macro study, and keep card export URL synced
    [$("macro-vix-min"), $("macro-vix-max")].forEach((inp) => {
      inp.addEventListener("input", syncTopbarCardActions);
      inp.addEventListener("change", syncTopbarCardActions);
      inp.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          loadMacroReport();
        }
      });
    });

    // Initial load
    checkHealth();
    loadUpcomingEarnings(60);
    loadEarningsReport("NVDA", 12, false);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
