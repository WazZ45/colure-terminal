/* Colure — PNG Card Export, Viral Sharing & Preview Modal */

import { t } from "./i18n.js";
import { $, state } from "./state.js";
import { getCanonicalShareUrl } from "./url.js";
import { copyTextToClipboard, fmtAbsPm, fmtPctInt, fmtSigned, isFiniteNum, showToast } from "./utils.js";

let modalCardLang = null;

function resolveCardLang(override = null) {
  const candidate = override ?? state.lang;
  return String(candidate || "").trim().toLowerCase() === "tr" ? "tr" : "en";
}

function isCardModalOpen() {
  const modal = $("card-modal");
  return Boolean(modal && !modal.classList.contains("hidden"));
}

function syncModalCardLangButtons(lang) {
  const clean = resolveCardLang(lang);
  document.querySelectorAll("#modal-card-lang-toggle .lang-btn").forEach((btn) => {
    const active = btn.dataset.cardLang === clean;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
  });
}

export function buildRadarCardUrl(download = false, langOverride = null) {
  const lang = resolveCardLang(langOverride);
  const params = new URLSearchParams({
    window_days: String(state.radarWindowDays ?? 14),
    quarters: String(state.quarters || 12),
    scorecard_days: "45",
    theme: state.theme === "dark" ? "dark" : "light",
    lang,
    download: download ? "true" : "false",
  });
  return `/api/v1/radar/card.png?${params.toString()}`;
}

function getRadarCardFilename(langOverride = null) {
  const w = Number(state.radarWindowDays ?? 14);
  const label = w === 0 ? "all" : `${w}d`;
  return resolveCardLang(langOverride) === "tr"
    ? `colure_radar_${label}_card_tr.png`
    : `colure_radar_${label}_card.png`;
}

export function buildMacroCardUrl(download = false, langOverride = null) {
  const lang = resolveCardLang(langOverride);
  const params = new URLSearchParams({
    asset: state.macroAsset,
    theme: state.theme === "dark" ? "dark" : "light",
    lang,
  });
  const vMinEl = $("macro-vix-min");
  const vMaxEl = $("macro-vix-max");
  const vMin = vMinEl ? vMinEl.value.trim() : "";
  const vMax = vMaxEl ? vMaxEl.value.trim() : "";
  state.macroVixMin = vMin;
  state.macroVixMax = vMax;
  state.lastMacroQueryKey = `${state.macroEvent}|${state.macroAsset}|${vMin}|${vMax}`;
  if (vMin !== "") params.set("vix_min", vMin);
  if (vMax !== "") params.set("vix_max", vMax);
  params.set("download", download ? "true" : "false");
  return `/api/v1/macro/${encodeURIComponent(state.macroEvent)}/card.png?${params.toString()}`;
}

function getMacroCardFilename(langOverride = null) {
  return resolveCardLang(langOverride) === "tr"
    ? `${state.macroEvent}_${state.macroAsset}_macro_card_tr.png`
    : `${state.macroEvent}_${state.macroAsset}_macro_card.png`;
}

function buildEarningsCardUrl(ticker, download = false, langOverride = null) {
  const safeTicker = encodeURIComponent(String(ticker || "").replace(/[^A-Za-z0-9._-]/g, ""));
  const quartersQ = encodeURIComponent(state.quarters);
  const themeQ = encodeURIComponent(state.theme === "dark" ? "dark" : "light");
  const langQ = encodeURIComponent(resolveCardLang(langOverride));
  if (download) {
    return `/api/v1/earnings/${safeTicker}/card.png?download=true&quarters=${quartersQ}&theme=${themeQ}&lang=${langQ}`;
  }
  return `/api/v1/earnings/${safeTicker}/card.png?quarters=${quartersQ}&theme=${themeQ}&lang=${langQ}`;
}

function getEarningsCardFilename(ticker, langOverride = null) {
  const cleanTicker = String(ticker || "").replace(/[^A-Za-z0-9._-]/g, "");
  return resolveCardLang(langOverride) === "tr"
    ? `${cleanTicker}_earnings_card_tr.png`
    : `${cleanTicker}_earnings_card.png`;
}

export function buildShareSummaryText() {
  if (state.activeTab === "radar" && state.radarData) {
    const s = state.radarData.summary || {};
    const rich = Array.isArray(state.radarData.rich_options) ? state.radarData.rich_options : [];
    const cheap = Array.isArray(state.radarData.cheap_options) ? state.radarData.cheap_options : [];
    const topParts = [];
    if (rich[0]) topParts.push(`${rich[0].ticker} +${Math.round(Number(rich[0].premium_pct) || 0)}%`);
    if (cheap[0]) topParts.push(`${cheap[0].ticker} ${Math.round(Number(cheap[0].premium_pct) || 0)}%`);
    return t("share.x_radar_text", {
      studied: s.studied_tickers ?? 0,
      rich: s.rich_count ?? 0,
      cheap: s.cheap_count ?? 0,
      top: topParts.length ? topParts.join(" · ") : "—",
    });
  }

  if (state.activeTab === "macro" && state.currentMacroReport) {
    const data = state.currentMacroReport;
    const s = data.summary || {};
    const isBps = String(data.unit || "").toLowerCase() === "bps" || state.macroAsset === "US10Y";
    const absMove = isFiniteNum(s.avg_abs_move_pct)
      ? `±${Math.abs(Number(s.avg_abs_move_pct)).toFixed(isBps ? 1 : 2)}${isBps ? " bps" : "%"}`
      : t("common.na");
    const upRate = fmtPctInt(s.up_rate_pct);
    const drift = isFiniteNum(s.avg_drift_5d_pct)
      ? `${Number(s.avg_drift_5d_pct) > 0 ? "+" : ""}${Number(s.avg_drift_5d_pct).toFixed(isBps ? 1 : 2)}${isBps ? " bps" : "%"}`
      : t("common.na");
    return t("share.x_macro_text", {
      event: state.macroEvent,
      asset: state.macroAsset,
      absMove,
      upRate,
      drift,
    });
  }

  const report = state.currentReport;
  if (report) {
    const ticker = String(report.ticker || state.ticker).toUpperCase();
    const s = report.summary || {};
    const opt = report.options_implied || null;
    const impVal =
      opt && isFiniteNum(opt.pure_earnings_implied_move_pct)
        ? Number(opt.pure_earnings_implied_move_pct)
        : opt && isFiniteNum(opt.total_expiry_implied_move_pct)
        ? Number(opt.total_expiry_implied_move_pct)
        : null;
    const avgReal = fmtAbsPm(s.avg_realized_move_pct, 1);
    const beatRate = fmtPctInt(s.eps_beat_rate_pct);
    const q = report.quarters_analyzed || state.quarters || 12;

    if (impVal !== null) {
      return t("share.x_earnings_implied_text", {
        ticker,
        implied: fmtAbsPm(impVal, 1),
        realized: avgReal,
        beat: beatRate,
        q,
      });
    }
    const drift5 = isFiniteNum(s.avg_drift_5d_pct) ? fmtSigned(s.avg_drift_5d_pct, 1) : t("common.na");
    return t("share.x_earnings_basic_text", {
      ticker,
      realized: avgReal,
      beat: beatRate,
      drift: drift5,
      q,
    });
  }

  return t("share.x_default_text");
}

let copyUrlResetTimer = null;

export async function copyShareUrl(btnEl = null) {
  const url = getCanonicalShareUrl();
  const copied = await copyTextToClipboard(url);
  if (btnEl) {
    const labelSpan = btnEl.querySelector("[data-share-label]") || btnEl;
    if (copyUrlResetTimer) clearTimeout(copyUrlResetTimer);
    btnEl.classList.toggle("is-copied", copied);
    labelSpan.textContent = copied ? t("rail.copied") : t("rail.failed");
    copyUrlResetTimer = setTimeout(() => {
      btnEl.classList.remove("is-copied");
      labelSpan.textContent = t("share.copy_link");
      copyUrlResetTimer = null;
    }, 1500);
  }
  showToast(copied ? t("share.toast_link_copied") : t("share.toast_link_err"), copied ? "success" : "error");
  return copied;
}

export function openShareOnX() {
  const url = getCanonicalShareUrl();
  const text = buildShareSummaryText();
  const intent = `https://x.com/intent/tweet?text=${encodeURIComponent(text)}&url=${encodeURIComponent(url)}`;
  window.open(intent, "_blank", "noopener,noreferrer");
}

export async function copyCardPngToClipboard(btnEl = null) {
  if (btnEl && btnEl.dataset.copying === "true") return false;

  const effectiveLang = isCardModalOpen() ? resolveCardLang(modalCardLang) : resolveCardLang(state.lang);
  let cardUrl = "";
  if (state.activeTab === "radar") {
    if (!state.radarData || !Number(state.radarData?.summary?.studied_tickers || 0)) return false;
    cardUrl = buildRadarCardUrl(false, effectiveLang);
  } else if (state.activeTab === "macro") {
    if (!state.currentMacroReport) return false;
    cardUrl = buildMacroCardUrl(false, effectiveLang);
  } else {
    if (!state.currentReport) return false;
    const ticker = state.currentReport.ticker || state.ticker;
    cardUrl = buildEarningsCardUrl(ticker, false, effectiveLang);
  }

  const labelEl = btnEl ? btnEl.querySelector("[data-share-label]") || btnEl : null;
  if (btnEl) {
    btnEl.dataset.copying = "true";
    btnEl.disabled = true;
    btnEl.setAttribute("aria-busy", "true");
    if (labelEl) labelEl.textContent = t("share.copying_png");
  }

  try {
    const canWriteImage =
      typeof navigator !== "undefined" &&
      navigator.clipboard &&
      typeof navigator.clipboard.write === "function" &&
      typeof window.ClipboardItem === "function";

    if (!canWriteImage) {
      showToast(t("share.toast_png_copy_fallback"), "info");
      return false;
    }

    const resp = await fetch(cardUrl, { cache: "no-store" });
    if (!resp.ok) {
      throw new Error(t("toast.png_unavail"));
    }
    const contentType = (resp.headers.get("content-type") || "").toLowerCase();
    if (!contentType.includes("image/png")) {
      throw new Error(t("toast.png_err"));
    }
    const blob = await resp.blob();
    await navigator.clipboard.write([new window.ClipboardItem({ "image/png": blob })]);
    showToast(t("share.toast_png_copied"), "success");
    return true;
  } catch {
    showToast(t("share.toast_png_copy_fallback"), "info");
    return false;
  } finally {
    if (btnEl) {
      delete btnEl.dataset.copying;
      btnEl.disabled = false;
      btnEl.removeAttribute("aria-busy");
      if (labelEl) labelEl.textContent = t("share.copy_png");
    }
  }
}

export function syncTopbarCardActions() {
  const dlBtn = $("download-card-btn");
  const macroDlBtn = $("macro-download-card-btn");
  const earningsShareBtn = $("earnings-share-btn");
  const macroShareBtn = $("macro-share-btn");
  const radarDlBtn = $("radar-download-card-btn");
  const radarShareBtn = $("radar-share-btn");

  const earningsEnabled = Boolean(state.currentReport) && !state.earningsLoading;
  const macroEnabled = Boolean(state.currentMacroReport) && !state.macroLoading;
  const radarEnabled =
    Boolean(state.radarData) &&
    !state.radarLoading &&
    Number(state.radarData?.summary?.studied_tickers || 0) > 0;

  if (radarDlBtn) {
    if (radarEnabled) {
      radarDlBtn.href = buildRadarCardUrl(true);
      radarDlBtn.setAttribute("download", getRadarCardFilename());
      radarDlBtn.removeAttribute("tabindex");
    } else {
      radarDlBtn.setAttribute("href", "#");
      radarDlBtn.removeAttribute("download");
      radarDlBtn.setAttribute("tabindex", "-1");
    }
    const rTitle = t("topbar.radar_png_title");
    radarDlBtn.title = rTitle;
    radarDlBtn.setAttribute("aria-label", rTitle);
    radarDlBtn.classList.toggle("disabled", !radarEnabled);
    radarDlBtn.setAttribute("aria-disabled", radarEnabled ? "false" : "true");
  }

  if (radarShareBtn) {
    radarShareBtn.disabled = !radarEnabled;
    const rShareTitle = t("share.open_radar_title");
    radarShareBtn.title = rShareTitle;
    radarShareBtn.setAttribute("aria-label", rShareTitle);
  }

  if (dlBtn) {
    const ticker = (state.currentReport && state.currentReport.ticker) || state.ticker;
    const dlUrl = buildEarningsCardUrl(ticker, true, state.lang);
    if (earningsEnabled) {
      dlBtn.href = dlUrl;
      dlBtn.setAttribute("download", getEarningsCardFilename(ticker, state.lang));
      dlBtn.removeAttribute("tabindex");
    } else {
      dlBtn.setAttribute("href", "#");
      dlBtn.removeAttribute("download");
      dlBtn.setAttribute("tabindex", "-1");
    }
    dlBtn.title = t("topbar.download_png_title");
    dlBtn.setAttribute("aria-label", t("topbar.download_png_title"));
    dlBtn.classList.toggle("disabled", !earningsEnabled);
    dlBtn.setAttribute("aria-disabled", earningsEnabled ? "false" : "true");
  }

  if (earningsShareBtn) {
    earningsShareBtn.disabled = !earningsEnabled;
    earningsShareBtn.title = t("share.open_earnings_title");
    earningsShareBtn.setAttribute("aria-label", t("share.open_earnings_title"));
  }

  if (macroDlBtn) {
    const dlUrl = buildMacroCardUrl(true, state.lang);
    if (macroEnabled) {
      macroDlBtn.href = dlUrl;
      macroDlBtn.setAttribute("download", getMacroCardFilename(state.lang));
      macroDlBtn.removeAttribute("tabindex");
    } else {
      macroDlBtn.setAttribute("href", "#");
      macroDlBtn.removeAttribute("download");
      macroDlBtn.setAttribute("tabindex", "-1");
    }
    const dlTitle = t("topbar.macro_png_title", { event: state.macroEvent, asset: state.macroAsset });
    macroDlBtn.title = dlTitle;
    macroDlBtn.setAttribute("aria-label", dlTitle);
    macroDlBtn.classList.toggle("disabled", !macroEnabled);
    macroDlBtn.setAttribute("aria-disabled", macroEnabled ? "false" : "true");
  }

  if (macroShareBtn) {
    macroShareBtn.disabled = !macroEnabled;
    const shareTitle = t("share.open_macro_title", { event: state.macroEvent, asset: state.macroAsset });
    macroShareBtn.title = shareTitle;
    macroShareBtn.setAttribute("aria-label", shareTitle);
  }
}

// --- Reliable Card PNG Fetch + Blob Download ---
export async function handleCardPngDownload(e, btnEl) {
  if (e && typeof e.preventDefault === "function") {
    e.preventDefault();
  }
  if (!btnEl) return;
  if (
    btnEl.classList.contains("disabled") ||
    btnEl.getAttribute("aria-disabled") === "true" ||
    btnEl.dataset.exporting === "true"
  ) {
    return;
  }

  let url = btnEl.getAttribute("href") || "";
  let filename = btnEl.getAttribute("download") || "";

  const isMacroBtn = btnEl.id === "macro-download-card-btn";
  const isEarningsBtn = btnEl.id === "download-card-btn";
  const isRadarBtn = btnEl.id === "radar-download-card-btn";
  const isModalBtn = btnEl.id === "modal-download-link";
  const targetLang = isModalBtn ? resolveCardLang(modalCardLang) : resolveCardLang(state.lang);

  if (isRadarBtn || (!isMacroBtn && !isEarningsBtn && state.activeTab === "radar")) {
    if (!state.radarData || !Number(state.radarData?.summary?.studied_tickers || 0)) return;
    url = buildRadarCardUrl(true, targetLang);
    filename = getRadarCardFilename(targetLang);
  } else if (isMacroBtn || (!isEarningsBtn && state.activeTab === "macro")) {
    if (!state.currentMacroReport) return;
    url = buildMacroCardUrl(true, targetLang);
    filename = getMacroCardFilename(targetLang);
  } else if (isEarningsBtn || state.activeTab === "earnings") {
    if (!state.currentReport) return;
    const ticker = state.currentReport.ticker || state.ticker;
    url = buildEarningsCardUrl(ticker, true, targetLang);
    filename = getEarningsCardFilename(ticker, targetLang);
  } else if (!url || url === "#") {
    return;
  }

  if (!filename) {
    filename = "colure_card.png";
  }

  btnEl.dataset.exporting = "true";
  btnEl.classList.add("is-exporting");
  btnEl.setAttribute("aria-busy", "true");
  btnEl.textContent = t("topbar.exporting");

  try {
    const resp = await fetch(url, { cache: "no-store" });
    if (!resp.ok) {
      let friendlyErr = t("toast.png_unavail");
      if (resp.status === 429) {
        friendlyErr = t("toast.png_rate_limit");
      } else if (resp.status === 404) {
        friendlyErr = t("toast.png_not_found");
      } else if (resp.status === 400 || resp.status === 422) {
        friendlyErr = t("toast.png_invalid");
      }
      throw new Error(friendlyErr);
    }

    const contentType = (resp.headers.get("content-type") || "").toLowerCase();
    if (!contentType.includes("image/png")) {
      throw new Error(t("toast.png_err"));
    }

    const blob = await resp.blob();
    const blobUrl = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = blobUrl;
    link.download = filename;
    link.style.display = "none";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    setTimeout(() => URL.revokeObjectURL(blobUrl), 1500);

    showToast(t("toast.png_downloaded"), "success");
  } catch (err) {
    const msg =
      err && err.message && !/^failed to fetch$/i.test(err.message)
        ? err.message
        : t("toast.png_err");
    showToast(msg, "error");
  } finally {
    delete btnEl.dataset.exporting;
    btnEl.classList.remove("is-exporting");
    btnEl.removeAttribute("aria-busy");
    btnEl.textContent = t("topbar.export_png");
  }
}

// --- PNG Card Preview & Viral Share Modal ---
function renderCardModalWithLang(cardLang) {
  const cleanLang = resolveCardLang(cardLang);
  modalCardLang = cleanLang;
  syncModalCardLangButtons(cleanLang);

  let previewUrl;
  let dlUrl;
  let filename;
  let title;
  let imgAlt;

  if (state.activeTab === "radar") {
    if (!state.radarData || !Number(state.radarData?.summary?.studied_tickers || 0)) return;
    previewUrl = buildRadarCardUrl(false, cleanLang);
    dlUrl = buildRadarCardUrl(true, cleanLang);
    filename = getRadarCardFilename(cleanLang);
    title = t("modal.radar_title");
    imgAlt = "Catalyst Radar PNG Card";
  } else if (state.activeTab === "macro") {
    if (!state.currentMacroReport) return;
    previewUrl = buildMacroCardUrl(false, cleanLang);
    dlUrl = buildMacroCardUrl(true, cleanLang);
    filename = getMacroCardFilename(cleanLang);
    title = t("modal.macro_title", { event: state.macroEvent, asset: state.macroAsset });
    imgAlt = `${state.macroEvent} ${state.macroAsset} Macro Catalyst PNG Card`;
  } else {
    if (!state.currentReport) return;
    const ticker = state.currentReport.ticker;
    previewUrl = buildEarningsCardUrl(ticker, false, cleanLang);
    dlUrl = buildEarningsCardUrl(ticker, true, cleanLang);
    filename = getEarningsCardFilename(ticker, cleanLang);
    title = t("modal.earnings_title", { ticker });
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
    const errText = $("modal-error-text");
    const msg = t("modal.err_desc");
    if (errText) {
      errText.textContent = msg;
    } else {
      errBox.textContent = msg;
    }
    errBox.classList.remove("hidden");
  };
  img.src = previewUrl;
}

export function openCardModal() {
  renderCardModalWithLang(resolveCardLang(state.lang));
}

export function retryCardModal() {
  renderCardModalWithLang(resolveCardLang(modalCardLang ?? state.lang));
}

export function setModalCardLang(nextLang) {
  const clean = resolveCardLang(nextLang);
  if (clean === modalCardLang && isCardModalOpen()) return;
  if (!isCardModalOpen()) {
    modalCardLang = clean;
    syncModalCardLangButtons(clean);
    return;
  }
  renderCardModalWithLang(clean);
}

export function syncOpenCardModal(langOverride = null) {
  if (!isCardModalOpen()) return;
  renderCardModalWithLang(resolveCardLang(langOverride ?? modalCardLang ?? state.lang));
}

export function closeCardModal() {
  modalCardLang = null;
  $("card-modal").classList.add("hidden");
  $("modal-img").removeAttribute("src");
}
