/* Colure — US Market Session Clock & API Health Monitor */

import { t } from "./i18n.js";
import { $ } from "./state.js";

// --- Live US Market Session & ET Clock + Silent Health Probe ---
let apiHealthState = { online: true, version: "", rustEngine: false };

function nthWeekdayOfMonth(year, month, weekday, nth) {
  const firstDow = new Date(Date.UTC(year, month - 1, 1)).getUTCDay();
  return 1 + ((weekday - firstDow + 7) % 7) + (nth - 1) * 7;
}

function lastWeekdayOfMonth(year, month, weekday) {
  const lastDay = new Date(Date.UTC(year, month, 0)).getUTCDate();
  const lastDow = new Date(Date.UTC(year, month - 1, lastDay)).getUTCDay();
  return lastDay - ((lastDow - weekday + 7) % 7);
}

function easterSundayUtc(year) {
  // Anonymous Gregorian (Meeus/Jones/Butcher) algorithm
  const a = year % 19;
  const b = Math.floor(year / 100);
  const c = year % 100;
  const d = Math.floor(b / 4);
  const e = b % 4;
  const f = Math.floor((b + 8) / 25);
  const g = Math.floor((b - f + 1) / 3);
  const h = (19 * a + b - d - g + 15) % 30;
  const i = Math.floor(c / 4);
  const k = c % 4;
  const l = (32 + 2 * e + 2 * i - h - k) % 7;
  const m = Math.floor((a + 11 * h + 22 * l) / 451);
  const month = Math.floor((h + l - 7 * m + 114) / 31);
  const day = ((h + l - 7 * m + 114) % 31) + 1;
  return new Date(Date.UTC(year, month - 1, day));
}

function observedFixedHoliday(year, month, day) {
  const dt = new Date(Date.UTC(year, month - 1, day));
  const dow = dt.getUTCDay();
  if (dow === 6) dt.setUTCDate(dt.getUTCDate() - 1);
  else if (dow === 0) dt.setUTCDate(dt.getUTCDate() + 1);
  return `${dt.getUTCFullYear()}-${String(dt.getUTCMonth() + 1).padStart(2, "0")}-${String(dt.getUTCDate()).padStart(2, "0")}`;
}

export function isUsMarketHoliday(year, month, day) {
  if (!year || !month || !day) return false;
  const iso = `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
  if (iso === observedFixedHoliday(year, 1, 1)) return true;
  if (iso === observedFixedHoliday(year + 1, 1, 1)) return true; // Dec 31 when Jan 1 is Saturday
  if (iso === observedFixedHoliday(year, 6, 19)) return true;
  if (iso === observedFixedHoliday(year, 7, 4)) return true;
  if (iso === observedFixedHoliday(year, 12, 25)) return true;

  if (month === 1 && day === nthWeekdayOfMonth(year, 1, 1, 3)) return true; // MLK Jr. Day
  if (month === 2 && day === nthWeekdayOfMonth(year, 2, 1, 3)) return true; // Presidents' Day
  if (month === 5 && day === lastWeekdayOfMonth(year, 5, 1)) return true; // Memorial Day
  if (month === 9 && day === nthWeekdayOfMonth(year, 9, 1, 1)) return true; // Labor Day
  if (month === 11 && day === nthWeekdayOfMonth(year, 11, 4, 4)) return true; // Thanksgiving Day

  const easter = easterSundayUtc(year);
  easter.setUTCDate(easter.getUTCDate() - 2); // Good Friday
  const gfIso = `${easter.getUTCFullYear()}-${String(easter.getUTCMonth() + 1).padStart(2, "0")}-${String(easter.getUTCDate()).padStart(2, "0")}`;
  return iso === gfIso;
}

export function getUsMarketSessionInfo(now = new Date()) {
  try {
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      weekday: "short",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).formatToParts(now);

    const map = {};
    parts.forEach((p) => {
      map[p.type] = p.value;
    });
    const wk = map.weekday || "";
    const year = parseInt(map.year || "0", 10);
    const month = parseInt(map.month || "0", 10);
    const day = parseInt(map.day || "0", 10);
    const hh = parseInt(map.hour || "0", 10) % 24;
    const mm = parseInt(map.minute || "0", 10);
    const mins = hh * 60 + mm;
    const timeStr = `${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")} ET`;

    // Official US Equities 23/5 schedule (Sun 21:00 ET -> Fri 20:00 ET, daily 20:00-21:00 ET pause)
    if (wk === "Sat") {
      return { label: t("market.closed"), dotCls: "status-closed", timeStr, desc: t("market.desc.closed") };
    }
    if (wk === "Sun") {
      if (mins >= 1260) {
        return { label: t("market.overnight"), dotCls: "status-night", timeStr, desc: t("market.desc.overnight") };
      }
      return { label: t("market.closed"), dotCls: "status-closed", timeStr, desc: t("market.desc.closed") };
    }
    if (isUsMarketHoliday(year, month, day)) {
      return { label: t("market.closed"), dotCls: "status-closed", timeStr, desc: t("market.desc.holiday") };
    }
    if (wk === "Fri" && mins >= 1200) {
      return { label: t("market.closed"), dotCls: "status-closed", timeStr, desc: t("market.desc.closed") };
    }
    if (mins >= 570 && mins < 960) {
      return { label: t("market.open"), dotCls: "status-ok", timeStr, desc: t("market.desc.open") };
    }
    if (mins >= 240 && mins < 570) {
      return { label: t("market.pre"), dotCls: "status-amber", timeStr, desc: t("market.desc.pre") };
    }
    if (mins >= 960 && mins < 1200) {
      return { label: t("market.after"), dotCls: "status-amber", timeStr, desc: t("market.desc.after") };
    }
    if (mins >= 1200 && mins < 1260) {
      return { label: t("market.pause"), dotCls: "status-closed", timeStr, desc: t("market.desc.pause") };
    }
    return { label: t("market.overnight"), dotCls: "status-night", timeStr, desc: t("market.desc.overnight") };
  } catch {
    return { label: t("market.fallback"), dotCls: "status-closed", timeStr: "ET", desc: t("market.desc.fallback") };
  }
}

export function renderMarketStatusClock() {
  const dot = $("api-status-dot");
  const sessEl = $("market-session-label");
  const clockEl = $("market-clock-et");
  const cluster = $("market-status-cluster");
  if (!dot || !sessEl || !clockEl) return;

  const info = getUsMarketSessionInfo();
  if (!apiHealthState.online) {
    dot.className = "status-dot status-err";
    sessEl.textContent = t("market.offline");
    clockEl.textContent = info.timeStr;
    if (cluster) {
      cluster.title = `${info.desc} · ${t("market.api_offline")}`;
    }
    return;
  }

  dot.className = `status-dot ${info.dotCls}`;
  sessEl.textContent = info.label;
  clockEl.textContent = info.timeStr;
  if (cluster) {
    cluster.title = `${info.desc} · ${t("market.api_online")}`;
  }
}

let healthRetryTimer = null;

export function markApiOnline() {
  if (healthRetryTimer) {
    clearTimeout(healthRetryTimer);
    healthRetryTimer = null;
  }
  if (!apiHealthState.online) {
    apiHealthState.online = true;
    renderMarketStatusClock();
  }
}

export async function checkHealth(retriesLeft = 2) {
  renderMarketStatusClock();
  try {
    const resp = await fetch("/health", { cache: "no-store" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    apiHealthState = {
      online: true,
      version: data.version || "",
      rustEngine: Boolean(data.rust_engine),
    };
    if (healthRetryTimer) {
      clearTimeout(healthRetryTimer);
      healthRetryTimer = null;
    }
  } catch {
    if (retriesLeft > 0) {
      if (!healthRetryTimer) {
        healthRetryTimer = setTimeout(() => {
          healthRetryTimer = null;
          checkHealth(retriesLeft - 1);
        }, 3000);
      }
      return;
    }
    apiHealthState = { online: false, version: "", rustEngine: false };
  }
  renderMarketStatusClock();
}

if (typeof window !== "undefined") {
  window.addEventListener("online", () => checkHealth(1));
  if (typeof document !== "undefined") {
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden && !apiHealthState.online) {
        checkHealth(1);
      }
    });
  }
}
