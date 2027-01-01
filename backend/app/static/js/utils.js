/* Colure — Formatting, Escaping, Clipboard & Toast Utilities */

import { getLang, t, tMonths, tVixRegimeLabel } from "./i18n.js";
import { $ } from "./state.js";

// --- Utilities ---
export function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function logoUrl(ticker) {
  const sym = String(ticker || "").trim().toUpperCase();
  return sym ? `/api/v1/logo/${encodeURIComponent(sym)}?v=2` : "";
}

const LOGO_FALLBACK_PALETTE = [
  ["#0EA5E9", "#E0F2FE"],
  ["#10B981", "#D1FAE5"],
  ["#6366F1", "#E0E7FF"],
  ["#F59E0B", "#FEF3C7"],
  ["#EC4899", "#FCE7F3"],
  ["#14B8A6", "#CCFBF1"],
  ["#8B5CF6", "#EDE9FE"],
  ["#F97316", "#FFEDD5"],
];

function escapeXml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&apos;");
}

export function buildLogoFallbackDataUri(ticker) {
  const sym = String(ticker || "").trim().toUpperCase() || "?";
  let hash = 0;
  for (let i = 0; i < sym.length; i++) {
    hash = (hash * 31 + sym.charCodeAt(i)) >>> 0;
  }
  const [fg, bg] = LOGO_FALLBACK_PALETTE[hash % LOGO_FALLBACK_PALETTE.length];
  const label = escapeXml(sym.slice(0, 4));
  const fontSize = sym.length <= 2 ? 24 : sym.length === 3 ? 19 : 15;
  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">` +
    `<rect width="64" height="64" rx="14" fill="${bg}"/>` +
    `<text x="32" y="38" text-anchor="middle" font-family="system-ui,-apple-system,sans-serif" ` +
    `font-size="${fontSize}" font-weight="800" fill="${fg}">${label}</text></svg>`;
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}

let logoFallbackBound = false;

export function initLogoFallbackHandler() {
  if (logoFallbackBound) return;
  logoFallbackBound = true;
  document.addEventListener(
    "error",
    (evt) => {
      const target = evt.target;
      if (!target || target.tagName !== "IMG") return;
      const rawSrc = target.getAttribute("src") || "";
      const isLogoClass = /\bticker-logo-(xs|sm|md|lg)\b/.test(target.className || "");
      const match = rawSrc.match(/^\/api\/v1\/logo\/([^/?#]+)/i);
      if (!isLogoClass && !match) return;
      const sym = decodeURIComponent((match && match[1]) || target.getAttribute("alt") || "").trim().toUpperCase();
      if (!sym) return;

      const state = target.dataset.logoRetry || "";
      if (state === "done") return;
      if (state !== "1") {
        target.dataset.logoRetry = "1";
        target.dataset.logoOrigSym = sym;
        setTimeout(() => {
          if (!target.isConnected || target.dataset.logoRetry !== "1") return;
          if ((target.dataset.logoOrigSym || "") !== sym) return;
          target.src = `/api/v1/logo/${encodeURIComponent(sym)}?v=2&r=1`;
        }, 1200);
        return;
      }
      target.dataset.logoRetry = "done";
      target.src = buildLogoFallbackDataUri(sym);
    },
    true
  );
}

const COMPANY_LOWER_WORDS = new Set(["of", "and", "the", "in", "for", "de", "du", "la", "van", "von"]);
const COMPANY_UPPER_WORDS = new Set([
  "US", "UK", "USA", "NV", "SA", "AG", "SE", "PLC", "LLC", "LP", "LLP",
  "ETF", "REIT", "AI", "IT", "TV", "IBM", "AMD", "AT&T", "BP", "GE", "GM",
  "HP", "HSBC", "JPM", "KKR", "LVMH", "MGM", "MSCI", "NXP", "P&G", "PPG",
  "RTX", "SAP", "SLB", "UBS", "UPS", "USB", "WPP", "TSMC", "ASML",
]);

function formatCompanySegment(seg, isFirst) {
  const m = seg.match(/^([^A-Za-z0-9&]*)([A-Za-z0-9&'.]+)([^A-Za-z0-9&]*)$/);
  if (!m) return seg;
  const [, lead, core, trail] = m;
  const cleanCore = core.replace(/\.+$/, "");
  const up = cleanCore.toUpperCase();
  if (COMPANY_UPPER_WORDS.has(up)) {
    return `${lead}${up}${core.endsWith(".") ? "." : ""}${trail}`;
  }
  const low = cleanCore.toLowerCase();
  if (!isFirst && COMPANY_LOWER_WORDS.has(low)) {
    return `${lead}${low}${core.slice(cleanCore.length)}${trail}`;
  }
  return `${lead}${low.charAt(0).toUpperCase()}${low.slice(1)}${core.slice(cleanCore.length)}${trail}`;
}

const SEC_COMPANY_SUFFIX_RE =
  /(?:\s*[/\\](?:AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|PR|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|FI|CN|UK|BM|IE|CH|NL|LU|SG|HK|JP|AU|MX|BR|CL|ON|BC|QC|AB|NS|NB|NEW|OLD)[/\\]?)+\s*$/i;

export function fmtCompanyName(raw) {
  const trimmed = String(raw ?? "")
    .trim()
    .replace(SEC_COMPANY_SUFFIX_RE, "")
    .replace(/,\s*$/, "")
    .trim();
  if (!trimmed) return "";
  if (/[a-zçğıöşü]/.test(trimmed)) return trimmed;
  return trimmed
    .split(/\s+/)
    .map((word, idx) =>
      word
        .split(/([-/])/)
        .map((part, pIdx) => (part === "-" || part === "/" ? part : formatCompanySegment(part, idx === 0 && pIdx === 0)))
        .join("")
    )
    .join(" ");
}

export function isFiniteNum(val) {
  return val !== null && val !== undefined && val !== "" && Number.isFinite(Number(val));
}

export function fmtInt(val) {
  if (!isFiniteNum(val)) return "0";
  const locale = getLang() === "tr" ? "tr-TR" : "en-US";
  return Math.trunc(Number(val)).toLocaleString(locale);
}

export function fmtSigned(val, decimals = 2, suffix = "%") {
  if (!isFiniteNum(val)) return "—";
  const num = Number(val);
  const sign = num > 0 ? "+" : "";
  return `${sign}${num.toFixed(decimals)}${suffix}`;
}

export function fmtArrowSigned(val, decimals = 2, suffix = "%") {
  if (!isFiniteNum(val)) return t("common.na");
  const num = Number(val);
  if (num > 0) return `▲ +${num.toFixed(decimals)}${suffix}`;
  if (num < 0) return `▼ ${num.toFixed(decimals)}${suffix}`;
  return `${num.toFixed(decimals)}${suffix}`;
}

export function fmtDollarSigned(val, decimals = 2, suffix = "") {
  if (!isFiniteNum(val)) return "—";
  const num = Number(val);
  const absStr = Math.abs(num).toFixed(decimals);
  if (num < 0) return `-$${absStr}${suffix}`;
  if (num > 0) return `+$${absStr}${suffix}`;
  return `$${absStr}${suffix}`;
}

export function fmtAbsPm(val, decimals = 2) {
  if (!isFiniteNum(val)) return t("common.na");
  return `±${Math.abs(Number(val)).toFixed(decimals)}%`;
}

export function fmtPctInt(val) {
  if (!isFiniteNum(val)) return t("common.na");
  return `${Math.round(Number(val))}%`;
}

export function fmtNum(val, decimals = 2, prefix = "") {
  if (!isFiniteNum(val)) return "—";
  return `${prefix}${Number(val).toFixed(decimals)}`;
}

export function fmtPctFixed(val, decimals = 1, empty = "—") {
  if (!isFiniteNum(val)) return empty;
  return `${Number(val).toFixed(decimals)}%`;
}

export function fmtUsdMillions(val, decimalsB = 2, decimalsM = 1, empty = "—") {
  if (!isFiniteNum(val)) return empty;
  const num = Number(val);
  const sign = num < 0 ? "-" : "";
  const abs = Math.abs(num);
  if (abs >= 1_000_000) return `${sign}$${(abs / 1_000_000).toFixed(decimalsB)}T`;
  if (abs >= 1_000) return `${sign}$${(abs / 1_000).toFixed(decimalsB)}B`;
  return `${sign}$${abs.toFixed(decimalsM)}M`;
}

export function fmtUsdMillionsCompact(val) {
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

export function fmtVolumeCompact(val) {
  if (!isFiniteNum(val) || Number(val) < 0) return "";
  const v = Number(val);
  if (v >= 1_000_000_000) return `${(v / 1_000_000_000).toFixed(2)}B`;
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(1)}M`;
  if (v >= 1_000) return `${Math.round(v / 1_000)}K`;
  return String(Math.round(v));
}

export function niceCeiling(val) {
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

export function shortQuarter(dateStr) {
  if (!dateStr) return "";
  const parts = String(dateStr).split("-");
  if (parts.length !== 3) return String(dateStr);
  const months = tMonths();
  const m = parseInt(parts[1], 10) - 1;
  const yy = parts[0].slice(2);
  return `${months[m] || parts[1]} '${yy}`;
}

export function fmtDateShort(dateStr, fallback = "—") {
  if (!dateStr) return fallback;
  const parts = String(dateStr).slice(0, 10).split("-");
  if (parts.length !== 3) return String(dateStr);
  const months = tMonths();
  const m = parseInt(parts[1], 10) - 1;
  const d = parseInt(parts[2], 10);
  if (m < 0 || m > 11 || !Number.isFinite(d)) return String(dateStr);
  const dd = String(d).padStart(2, "0");
  const yy = parts[0].slice(2);
  return `${months[m]} ${dd} '${yy}`;
}

export function signClass(val) {
  if (!isFiniteNum(val)) return "";
  const num = Number(val);
  if (num > 0) return "pos";
  if (num < 0) return "neg";
  return "";
}

export function fmtCountdown(days) {
  if (!isFiniteNum(days)) return "—";
  const d = Math.trunc(Number(days));
  if (d === 0) return t("common.today");
  if (d > 0) return t("common.days_short", { d });
  return t("common.past");
}

export async function copyTextToClipboard(text) {
  if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // fall through to textarea fallback
    }
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.top = "-9999px";
    ta.style.left = "-9999px";
    document.body.appendChild(ta);
    ta.select();
    const copied = document.execCommand("copy");
    document.body.removeChild(ta);
    return Boolean(copied);
  } catch {
    return false;
  }
}

// --- Restrained Institutional Toast Notifications ---
export function showToast(message, type = "info", durationMs = 3200) {
  const container = $("toast-container");
  if (!container || !message) return;

  while (container.children.length >= 3) {
    container.firstElementChild.remove();
  }

  const toast = document.createElement("div");
  const variant = type === "success" ? "toast-success" : type === "error" ? "toast-error" : "toast-info";
  toast.className = `toast ${variant}`;
  toast.setAttribute("role", type === "error" ? "alert" : "status");
  toast.innerHTML = `
    <span class="toast-msg">${escapeHtml(message)}</span>
    <button type="button" class="toast-close" aria-label="${escapeHtml(t("common.dismiss"))}">&times;</button>
  `;

  let dismissed = false;
  const dismiss = () => {
    if (dismissed) return;
    dismissed = true;
    toast.classList.add("toast-out");
    setTimeout(() => {
      if (toast.parentNode) toast.parentNode.removeChild(toast);
    }, 170);
  };

  const closeBtn = toast.querySelector(".toast-close");
  if (closeBtn) closeBtn.addEventListener("click", dismiss);

  container.appendChild(toast);
  if (durationMs > 0) {
    setTimeout(dismiss, durationMs);
  }
}

export function classifyVixRegime(vix) {
  if (!isFiniteNum(vix)) return null;
  const v = Number(vix);
  if (v < 15) return { label: tVixRegimeLabel("Low"), cls: "tt-badge-low" };
  if (v < 20) return { label: tVixRegimeLabel("Normal"), cls: "" };
  if (v < 30) return { label: tVixRegimeLabel("Elevated"), cls: "tt-badge-elev" };
  return { label: tVixRegimeLabel("High"), cls: "tt-badge-high" };
}
