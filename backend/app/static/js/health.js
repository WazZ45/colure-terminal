/* Colure — US Market Session Clock & API Health Monitor */

import { t } from "./i18n.js";
import { $ } from "./state.js";

// --- Live US Market Session & ET Clock + Silent Health Probe ---
let apiHealthState = { online: true, version: "", rustEngine: false };

export function getUsMarketSessionInfo(now = new Date()) {
  try {
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York",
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
