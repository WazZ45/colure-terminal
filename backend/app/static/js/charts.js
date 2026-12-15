/* Catalyst Terminal — Reusable SVG Sparklines, Gauges & Chart Tooltips */

import { isFiniteNum } from "./utils.js";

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
