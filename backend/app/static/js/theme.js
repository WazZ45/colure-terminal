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
    pos: "#00DC82",
    neg: "#FF5470",
    amber: "#F5B841",
    amberBandFill: "#E5A93B",
    amberBandOpacity: "0.09",
    grid: "rgba(255, 255, 255, 0.055)",
    zeroLine: "#323946",
    axisText: "#6B7689",
    xText: "#8A94A6",
    valStroke: "#13161B",
    neutralSpark: "#8A94A6",
    fundBar: "#F5B841",
    fundValText: "#F1F3F7",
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
  if (persist) saveTheme(theme);
  syncThemeToggleButton();
  return theme;
}
