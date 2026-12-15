/* Catalyst Terminal — Reusable SVG Sparklines, Gauges & Chart Tooltips */

import { t } from "./i18n.js";
import { getChartPalette } from "./theme.js";
import { escapeHtml, isFiniteNum } from "./utils.js";

export function renderSparklineSvg(rawValues, opts = {}) {
  const vals = (Array.isArray(rawValues) ? rawValues : []).filter(isFiniteNum).map(Number);
  if (vals.length < 2) return "";
  const w = 78;
  const h = 30;
  const padX = 3;
  const padY = 4;
  const refLine = isFiniteNum(opts.refLine) ? Number(opts.refLine) : null;
  const zeroLine = Boolean(opts.zeroLine);

  const bounds = [...vals];
  if (refLine !== null) bounds.push(refLine);
  if (zeroLine) bounds.push(0);

  let minV = Math.min(...bounds);
  let maxV = Math.max(...bounds);
  if (Math.abs(maxV - minV) < 1e-6) {
    minV -= 1;
    maxV += 1;
  }

  const xAt = (i) => padX + (i / (vals.length - 1)) * (w - padX * 2);
  const yAt = (v) => padY + ((maxV - v) / (maxV - minV)) * (h - padY * 2);

  const stroke = opts.stroke || "#8A94A6";
  const pts = vals.map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`);
  const baseY = zeroLine ? yAt(0) : h - padY + 2;
  const areaPath = `M ${xAt(0).toFixed(1)},${baseY.toFixed(1)} L ${pts.join(" L ")} L ${xAt(vals.length - 1).toFixed(1)},${baseY.toFixed(1)} Z`;

  const parts = [`<svg viewBox="0 0 ${w} ${h}" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">`];
  if (zeroLine) {
    const zy = yAt(0).toFixed(1);
    parts.push(`<line x1="${padX}" y1="${zy}" x2="${w - padX}" y2="${zy}" stroke="#323946" stroke-width="0.9" stroke-dasharray="2,2" />`);
  }
  if (refLine !== null) {
    const ry = yAt(refLine).toFixed(1);
    parts.push(`<line x1="${padX}" y1="${ry}" x2="${w - padX}" y2="${ry}" stroke="#E5A93B" stroke-width="1" stroke-dasharray="2.5,2" stroke-opacity="0.85" />`);
  }
  parts.push(`<path d="${areaPath}" fill="${stroke}" fill-opacity="0.11" />`);
  parts.push(`<polyline points="${pts.join(" ")}" fill="none" stroke="${stroke}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" />`);
  const lastX = xAt(vals.length - 1).toFixed(1);
  const lastY = yAt(vals[vals.length - 1]).toFixed(1);
  parts.push(`<circle cx="${lastX}" cy="${lastY}" r="2.2" fill="${stroke}" />`);
  parts.push("</svg>");
  return parts.join("");
}

export function renderGaugeBar(rawPct, tone = "amber") {
  const pct = isFiniteNum(rawPct) ? Math.max(0, Math.min(100, Number(rawPct))) : 0;
  const safeTone = ["amber", "pos", "neg", "slate"].includes(tone) ? tone : "amber";
  return `<div class="kpi-gauge-track"><span class="kpi-gauge-fill gauge-${safeTone}" style="width:${pct.toFixed(1)}%"></span></div>`;
}

export function renderSplitGaugeBar(rawUpPct) {
  if (!isFiniteNum(rawUpPct)) {
    return '<div class="kpi-gauge-track"><span class="kpi-gauge-fill gauge-slate" style="width:0%"></span></div>';
  }
  const up = Math.max(0, Math.min(100, Number(rawUpPct)));
  const dn = Math.max(0, 100 - up);
  return `<div class="kpi-gauge-track"><span class="kpi-gauge-fill gauge-pos" style="width:${up.toFixed(1)}%"></span><span class="kpi-gauge-fill gauge-neg" style="width:${dn.toFixed(1)}%"></span></div>`;
}

export function renderBellCurveMicroSvg(strokeColor = null) {
  const pal = getChartPalette();
  const stroke = strokeColor || pal.amber;
  return `
    <svg viewBox="0 0 84 32" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
      <line x1="25" y1="5" x2="25" y2="28" stroke="${stroke}" stroke-width="0.9" stroke-dasharray="2,2" stroke-opacity="0.5" />
      <line x1="59" y1="5" x2="59" y2="28" stroke="${stroke}" stroke-width="0.9" stroke-dasharray="2,2" stroke-opacity="0.5" />
      <path d="M 3,27 C 14,27 21,24 27,16 C 33,8 37,4 42,4 C 47,4 51,8 57,16 C 63,24 70,27 81,27 L 81,29 L 3,29 Z" fill="${stroke}" fill-opacity="0.14" />
      <path d="M 3,27 C 14,27 21,24 27,16 C 33,8 37,4 42,4 C 47,4 51,8 57,16 C 63,24 70,27 81,27" fill="none" stroke="${stroke}" stroke-width="1.8" stroke-linecap="round" />
    </svg>
  `;
}

export function renderSegmentedGauge(rawPct, segments = 10) {
  const pct = isFiniteNum(rawPct) ? Math.max(0, Math.min(100, Number(rawPct))) : 0;
  const filled = Math.round((pct / 100) * segments);
  const cells = [];
  for (let i = 0; i < segments; i += 1) {
    let cls = "seg-pill";
    if (i < filled) {
      cls += i < 4 ? " is-pos" : i < 7 ? " is-amber" : " is-neg";
    }
    cells.push(`<span class="${cls}"></span>`);
  }
  return `<div class="kpi-seg-gauge" aria-hidden="true">${cells.join("")}</div>`;
}

export function renderMiniTrendSparkSvg(changePct, seedStr = "NVDA", width = 46, height = 18) {
  const pal = getChartPalette();
  const chg = isFiniteNum(changePct) ? Number(changePct) : 0;
  const stroke = chg > 0 ? pal.pos : chg < 0 ? pal.neg : pal.neutralSpark;
  let hash = 0;
  for (let i = 0; i < seedStr.length; i += 1) {
    hash = (hash * 31 + seedStr.charCodeAt(i)) % 997;
  }
  const n = 9;
  const raw = [];
  let acc = 0;
  const drift = chg >= 0 ? 0.24 : -0.24;
  for (let i = 0; i < n; i += 1) {
    const wave = Math.sin((hash + i * 1.9) * 0.85) * 0.42 + Math.cos((hash * 0.5 + i) * 1.3) * 0.25;
    acc += drift + wave * 0.38;
    raw.push(acc);
  }
  // Anchor direction cleanly to actual 1D change sign
  if (chg > 0 && raw[n - 1] <= raw[0]) raw[n - 1] = raw[0] + 0.9;
  if (chg < 0 && raw[n - 1] >= raw[0]) raw[n - 1] = raw[0] - 0.9;

  const minV = Math.min(...raw);
  const maxV = Math.max(...raw);
  const span = Math.max(0.001, maxV - minV);
  const pad = 2;
  const pts = raw.map((v, i) => {
    const x = pad + (i / (n - 1)) * (width - pad * 2);
    const y = pad + ((maxV - v) / span) * (height - pad * 2);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  const area = `M ${pad},${height - pad} L ${pts.join(" L ")} L ${width - pad},${height - pad} Z`;
  return `
    <svg class="mini-spark-svg" viewBox="0 0 ${width} ${height}" width="${width}" height="${height}" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
      <path d="${area}" fill="${stroke}" fill-opacity="0.13" />
      <polyline points="${pts.join(" ")}" fill="none" stroke="${stroke}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" />
    </svg>
  `;
}

export function renderCountdownRingSvg(daysUntil, labelText) {
  const pal = getChartPalette();
  const hasDays = isFiniteNum(daysUntil) && Number(daysUntil) >= 0;
  const d = hasDays ? Math.trunc(Number(daysUntil)) : null;
  const frac = d === null ? 0.15 : Math.max(0.08, Math.min(1, 1 - Math.min(d, 90) / 90));
  const r = 16;
  const circ = 2 * Math.PI * r;
  const dash = (circ * frac).toFixed(1);
  const stroke = d !== null && d <= 5 ? pal.neg : d !== null && d <= 14 ? pal.amber : pal.pos;
  return `
    <div class="hero-ring-wrap" aria-hidden="true">
      <svg class="hero-ring-svg" viewBox="0 0 40 40" width="38" height="38">
        <circle cx="20" cy="20" r="${r}" fill="none" stroke="var(--border)" stroke-width="3.2" />
        <circle cx="20" cy="20" r="${r}" fill="none" stroke="${stroke}" stroke-width="3.2"
          stroke-linecap="round" stroke-dasharray="${dash} ${circ.toFixed(1)}"
          transform="rotate(-90 20 20)" />
      </svg>
      <span class="hero-ring-num mono">${escapeHtml(labelText)}</span>
    </div>
  `;
}

export function renderExpectedRangeConeSvg(spot, impliedPct) {
  const pal = getChartPalette();
  if (!isFiniteNum(spot) || Number(spot) <= 0 || !isFiniteNum(impliedPct) || Number(impliedPct) <= 0) {
    return "";
  }
  const s = Number(spot);
  const imp = Math.abs(Number(impliedPct));
  const delta = s * (imp / 100);
  const low1 = Math.max(0, s - delta);
  const high1 = s + delta;
  const low2 = Math.max(0, s - delta * 2);
  const high2 = s + delta * 2;

  const w = 760;
  const h = 152;
  const padL = 46;
  const padR = 24;
  const baseY = 122;
  const peakY = 18;
  const plotW = w - padL - padR;
  const amp = baseY - peakY;

  // Standard normal density peak ~39.89% -> clean 0%..40% Y-axis scale
  const yMaxPct = 40;
  const yOfPct = (pct) => baseY - (pct / yMaxPct) * amp;
  const zMax = 3.1;
  const xOfZ = (z) => padL + ((z + zMax) / (2 * zMax)) * plotW;
  const pdfPct = (z) => (100 / Math.sqrt(2 * Math.PI)) * Math.exp(-0.5 * z * z);
  const yOfZ = (z) => yOfPct(pdfPct(z));

  const curvePts = [];
  const innerPts = [];
  const steps = 80;
  for (let i = 0; i <= steps; i += 1) {
    const z = -zMax + (2 * zMax * i) / steps;
    const pt = `${xOfZ(z).toFixed(1)},${yOfZ(z).toFixed(1)}`;
    curvePts.push(pt);
    if (z >= -1 && z <= 1) innerPts.push(pt);
  }

  const xLow2 = xOfZ(-2);
  const xLow1 = xOfZ(-1);
  const xSpot = xOfZ(0);
  const xHigh1 = xOfZ(1);
  const xHigh2 = xOfZ(2);
  const yAt1 = yOfZ(1);
  const yAtPeak = yOfZ(0);

  const fullArea = `M ${xOfZ(-zMax).toFixed(1)},${baseY} L ${curvePts.join(" L ")} L ${xOfZ(zMax).toFixed(1)},${baseY} Z`;
  const innerArea = `M ${xLow1.toFixed(1)},${baseY} L ${xLow1.toFixed(1)},${yAt1.toFixed(1)} L ${innerPts.join(" L ")} L ${xHigh1.toFixed(1)},${yAt1.toFixed(1)} L ${xHigh1.toFixed(1)},${baseY} Z`;

  const yTicksHtml = [0, 10, 20, 30, 40]
    .map((pct) => {
      const yy = yOfPct(pct);
      const isZero = pct === 0;
      return `
        <line x1="${padL}" y1="${yy.toFixed(1)}" x2="${w - padR}" y2="${yy.toFixed(1)}"
          stroke="${isZero ? pal.zeroLine : pal.grid}" stroke-width="${isZero ? 1.4 : 1}"
          ${isZero ? "" : 'stroke-dasharray="3,4"'} />
        <text x="${padL - 8}" y="${(yy + 3.5).toFixed(1)}" text-anchor="end" fill="${pal.axisText}"
          font-size="10" font-family="IBM Plex Mono, Consolas, monospace">${pct}%</text>
      `;
    })
    .join("");

  return `
    <div class="range-cone-visual">
      <div class="range-cone-stage">
        <svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="xMidYMid meet" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Expected post-earnings probability distribution">
          <defs>
            <linearGradient id="range-inner-grad" x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" stop-color="${pal.neg}" stop-opacity="0.22" />
              <stop offset="50%" stop-color="${pal.pos}" stop-opacity="0.28" />
              <stop offset="100%" stop-color="${pal.pos}" stop-opacity="0.34" />
            </linearGradient>
            <linearGradient id="range-stroke-grad" x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" stop-color="${pal.neg}" />
              <stop offset="48%" stop-color="${pal.amber}" />
              <stop offset="100%" stop-color="${pal.pos}" />
            </linearGradient>
          </defs>

          <!-- Y-axis (%) gridlines & labels -->
          ${yTicksHtml}

          <!-- Outer tail & 1-sigma expected range shaded bell -->
          <path d="${fullArea}" fill="${pal.axisText}" fill-opacity="0.06" />
          <path d="${innerArea}" fill="url(#range-inner-grad)" />
          <polyline points="${curvePts.join(" ")}" fill="none" stroke="url(#range-stroke-grad)" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" />

          <!-- Highlighted 1-sigma range bar on axis -->
          <line x1="${xLow1.toFixed(1)}" y1="${baseY}" x2="${xHigh1.toFixed(1)}" y2="${baseY}" stroke="url(#range-stroke-grad)" stroke-width="4.5" stroke-linecap="round" />

          <!-- Vertical markers (-2σ, -1σ, Spot, +1σ, +2σ) -->
          <line x1="${xLow2.toFixed(1)}" y1="${(baseY - 12).toFixed(1)}" x2="${xLow2.toFixed(1)}" y2="${baseY + 4}" stroke="${pal.axisText}" stroke-width="1" stroke-opacity="0.45" />
          <line x1="${xHigh2.toFixed(1)}" y1="${(baseY - 12).toFixed(1)}" x2="${xHigh2.toFixed(1)}" y2="${baseY + 4}" stroke="${pal.axisText}" stroke-width="1" stroke-opacity="0.45" />

          <line x1="${xLow1.toFixed(1)}" y1="${yAt1.toFixed(1)}" x2="${xLow1.toFixed(1)}" y2="${baseY + 5}" stroke="${pal.neg}" stroke-width="1.5" stroke-dasharray="3,3" />
          <line x1="${xSpot.toFixed(1)}" y1="${yAtPeak.toFixed(1)}" x2="${xSpot.toFixed(1)}" y2="${baseY + 5}" stroke="${pal.axisText}" stroke-width="1.3" stroke-dasharray="3,3" />
          <line x1="${xHigh1.toFixed(1)}" y1="${yAt1.toFixed(1)}" x2="${xHigh1.toFixed(1)}" y2="${baseY + 5}" stroke="${pal.pos}" stroke-width="1.5" stroke-dasharray="3,3" />

          <!-- Key dots -->
          <circle cx="${xLow1.toFixed(1)}" cy="${baseY}" r="4" fill="${pal.neg}" />
          <circle cx="${xSpot.toFixed(1)}" cy="${yAtPeak.toFixed(1)}" r="3.5" fill="${pal.amber}" />
          <circle cx="${xSpot.toFixed(1)}" cy="${baseY}" r="4.5" fill="var(--text-primary)" />
          <circle cx="${xHigh1.toFixed(1)}" cy="${baseY}" r="4" fill="${pal.pos}" />

          <!-- Axis price & % ticks -->
          <text x="${xLow2.toFixed(1)}" y="${h - 9}" text-anchor="middle" fill="${pal.axisText}" font-size="10" font-family="IBM Plex Mono, Consolas, monospace">$${low2.toFixed(2)} (-${(imp * 2).toFixed(1)}%)</text>
          <text x="${xLow1.toFixed(1)}" y="${h - 9}" text-anchor="middle" fill="${pal.neg}" font-size="11" font-weight="700" font-family="IBM Plex Mono, Consolas, monospace">$${low1.toFixed(2)} (-${imp.toFixed(1)}%)</text>
          <text x="${xSpot.toFixed(1)}" y="${h - 9}" text-anchor="middle" fill="var(--text-primary)" font-size="11.5" font-weight="700" font-family="IBM Plex Mono, Consolas, monospace">$${s.toFixed(2)}</text>
          <text x="${xHigh1.toFixed(1)}" y="${h - 9}" text-anchor="middle" fill="${pal.pos}" font-size="11" font-weight="700" font-family="IBM Plex Mono, Consolas, monospace">$${high1.toFixed(2)} (+${imp.toFixed(1)}%)</text>
          <text x="${xHigh2.toFixed(1)}" y="${h - 9}" text-anchor="middle" fill="${pal.axisText}" font-size="10" font-family="IBM Plex Mono, Consolas, monospace">$${high2.toFixed(2)} (+${(imp * 2).toFixed(1)}%)</text>
        </svg>
      </div>
    </div>
  `;
}

export function bindChartBarInteractions(container, stage, tooltip, items, renderHtml) {
  if (!container || !stage || !tooltip) return;
  const barsByIdx = new Map();
  container.querySelectorAll(".bar-hit").forEach((b) => {
    barsByIdx.set(Number(b.dataset.idx), b);
  });
  const crosshair = container.querySelector(".chart-crosshair");

  let activeIdx = null;

  function clearActive() {
    if (activeIdx !== null && barsByIdx.has(activeIdx)) {
      barsByIdx.get(activeIdx).classList.remove("is-active");
    }
    if (crosshair) {
      crosshair.classList.remove("is-visible");
    }
    activeIdx = null;
    tooltip.classList.add("hidden");
  }

  function showForIndex(idx, evtOrEl) {
    const item = items[idx];
    if (!item) return;
    if (activeIdx !== null && activeIdx !== idx && barsByIdx.has(activeIdx)) {
      barsByIdx.get(activeIdx).classList.remove("is-active");
    }
    activeIdx = idx;
    const bar = barsByIdx.get(idx);
    if (bar) {
      bar.classList.add("is-active");
      if (crosshair && bar.dataset.cx) {
        crosshair.setAttribute("x1", bar.dataset.cx);
        crosshair.setAttribute("x2", bar.dataset.cx);
        crosshair.classList.add("is-visible");
      }
    }

    tooltip.innerHTML = renderHtml(item, idx);
    tooltip.classList.remove("hidden");
    positionTooltip(evtOrEl || bar, stage, tooltip);
  }

  container.querySelectorAll(".bar-slot-hit, .bar-hit").forEach((el) => {
    const idx = Number(el.dataset.idx);
    el.addEventListener("mouseenter", (evt) => showForIndex(idx, evt));
    el.addEventListener("mousemove", (evt) => {
      if (activeIdx === idx) positionTooltip(evt, stage, tooltip);
    });
    el.addEventListener("mouseleave", () => clearActive());
  });

  barsByIdx.forEach((bar, idx) => {
    bar.addEventListener("focus", () => showForIndex(idx, bar));
    bar.addEventListener("blur", () => clearActive());
    bar.addEventListener("click", () => {
      if (activeIdx === idx && !tooltip.classList.contains("hidden")) {
        clearActive();
      } else {
        showForIndex(idx, bar);
      }
    });
  });

  const svg = container.querySelector("svg");
  if (svg) {
    svg.addEventListener("mouseleave", () => clearActive(), { passive: true });
  }
}

export function positionTooltip(evtOrEl, stage, tooltip) {
  const rect = stage.getBoundingClientRect();
  const ttW = tooltip.offsetWidth || 204;
  const ttH = tooltip.offsetHeight || 132;
  const pad = 6;

  let anchorX;
  let anchorY;
  if (evtOrEl && typeof evtOrEl.clientX === "number") {
    anchorX = evtOrEl.clientX - rect.left;
    anchorY = evtOrEl.clientY - rect.top;
  } else if (evtOrEl && typeof evtOrEl.getBoundingClientRect === "function") {
    const bRect = evtOrEl.getBoundingClientRect();
    anchorX = bRect.left - rect.left + bRect.width / 2;
    anchorY = bRect.top - rect.top;
  } else {
    anchorX = rect.width / 2;
    anchorY = rect.height / 2;
  }

  let left = anchorX + 12;
  if (left + ttW > rect.width - pad) {
    left = anchorX - ttW - 12;
  }
  left = Math.max(pad, Math.min(rect.width - ttW - pad, left));

  let top = anchorY - 12;
  if (top + ttH > rect.height - pad) {
    top = rect.height - ttH - pad;
  }
  top = Math.max(pad, Math.min(rect.height - ttH - pad, top));

  tooltip.style.left = `${Math.round(left)}px`;
  tooltip.style.top = `${Math.round(top)}px`;
}
