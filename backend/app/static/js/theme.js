/* Catalyst Terminal v3.0 — Neo-Broker Daylight & Obsidian Craft Theme Engine */

import { THEME_STORAGE_KEY, VALID_THEMES } from "./constants.js";
import { t } from "./i18n.js";
import { $, state } from "./state.js";

export function loadSavedTheme() {
  try {
    const saved = String(window.localStorage.getItem(THEME_STORAGE_KEY) || "").trim().toLowerCase();
    if (VALID_THEMES.has(saved)) return saved;
  } catch {
    // ignore storage errors
  }
  return "light";
}

export function saveTheme(theme) {
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, theme);
  } catch {
    // ignore storage errors
  }
}

export function getTheme() {
  return VALID_THEMES.has(state.theme) ? state.theme : "light";
}

export function getChartPalette() {
  if (getTheme() === "light") {
    return {
      pos: "#059669",
      neg: "#E11D48",
      amber: "#D97706",
      amberBandFill: "#F59E0B",
      amberBandOpacity: "0.08",
      grid: "rgba(15, 23, 42, 0.06)",
      zeroLine: "#CBD5E1",
      axisText: "#64748B",
      xText: "#475569",
      valStroke: "#FFFFFF",
      neutralSpark: "#64748B",
      fundBar: "#D97706",
      fundValText: "#0F172A",
    };
  }
  return {
    pos: "#10B981",
    neg: "#F43F5E",
    amber: "#F59E0B",
    amberBandFill: "#F59E0B",
    amberBandOpacity: "0.09",
    grid: "rgba(148, 163, 184, 0.08)",
    zeroLine: "#32435F",
    axisText: "#7C8FA8",
    xText: "#94A3B8",
    valStroke: "#111827",
    neutralSpark: "#94A3B8",
    fundBar: "#3B82F6",
    fundValText: "#F1F5F9",
  };
}

export function syncThemeToggleButton() {
  const btn = $("theme-toggle-btn");
  if (!btn) return;
  const isDark = getTheme() === "dark";
  const label = isDark ? t("theme.to_light") : t("theme.to_dark");
  btn.setAttribute("aria-pressed", isDark ? "true" : "false");
  btn.title = label;
  btn.setAttribute("aria-label", label);
  const sunIcon = $("theme-icon-sun");
  const moonIcon = $("theme-icon-moon");
  if (sunIcon) sunIcon.classList.toggle("hidden", !isDark);
  if (moonIcon) moonIcon.classList.toggle("hidden", isDark);
}

export function applyTheme(nextTheme, { persist = true } = {}) {
  const theme = VALID_THEMES.has(String(nextTheme || "").toLowerCase())
    ? String(nextTheme).toLowerCase()
    : "light";
  state.theme = theme;
  document.documentElement.dataset.theme = theme;
  document.documentElement.style.colorScheme = theme;
  const metaTheme = $("meta-theme-color");
  if (metaTheme) {
    metaTheme.setAttribute("content", theme === "dark" ? "#0B101B" : "#F6F8FB");
  }
  if (persist) saveTheme(theme);
  syncThemeToggleButton();
  return theme;
}
