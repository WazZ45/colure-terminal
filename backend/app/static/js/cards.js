/* Catalyst Terminal — PNG Card Export, Topbar Sync & Preview Modal */

import { t } from "./i18n.js";
import { $, state } from "./state.js";
import { showToast } from "./utils.js";

export function buildMacroCardUrl(download = false) {
  const params = new URLSearchParams({ asset: state.macroAsset });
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

export function syncTopbarCardActions() {
  const dlBtn = $("download-card-btn");
  const macroDlBtn = $("macro-download-card-btn");
  const prevBtn = $("preview-card-btn");

  if (dlBtn) {
    const ticker = (state.currentReport && state.currentReport.ticker) || state.ticker;
    const enabled = Boolean(state.currentReport) && !state.earningsLoading;
    const safeTicker = encodeURIComponent(ticker);
    const dlUrl = `/api/v1/earnings/${safeTicker}/card.png?download=true&quarters=${encodeURIComponent(state.quarters)}`;
    if (enabled) {
      dlBtn.href = dlUrl;
      dlBtn.setAttribute("download", `${ticker}_earnings_card.png`);
      dlBtn.removeAttribute("tabindex");
    } else {
      dlBtn.setAttribute("href", "#");
      dlBtn.removeAttribute("download");
      dlBtn.setAttribute("tabindex", "-1");
    }
    dlBtn.title = t("topbar.download_png_title");
    dlBtn.setAttribute("aria-label", t("topbar.download_png_title"));
    dlBtn.classList.toggle("disabled", !enabled);
    dlBtn.setAttribute("aria-disabled", enabled ? "false" : "true");
  }

  if (macroDlBtn) {
    const enabled = Boolean(state.currentMacroReport) && !state.macroLoading;
    const dlUrl = buildMacroCardUrl(true);
    if (enabled) {
      macroDlBtn.href = dlUrl;
      macroDlBtn.setAttribute("download", `${state.macroEvent}_${state.macroAsset}_macro_card.png`);
      macroDlBtn.removeAttribute("tabindex");
    } else {
      macroDlBtn.setAttribute("href", "#");
      macroDlBtn.removeAttribute("download");
      macroDlBtn.setAttribute("tabindex", "-1");
    }
    const dlTitle = t("topbar.macro_png_title", { event: state.macroEvent, asset: state.macroAsset });
    macroDlBtn.title = dlTitle;
    macroDlBtn.setAttribute("aria-label", dlTitle);
    macroDlBtn.classList.toggle("disabled", !enabled);
    macroDlBtn.setAttribute("aria-disabled", enabled ? "false" : "true");
  }

  if (prevBtn) {
    if (state.activeTab === "screener" || state.activeTab === "calendar") {
      prevBtn.disabled = true;
      prevBtn.title = t("topbar.screener_preview_disabled");
    } else if (state.activeTab === "macro") {
      prevBtn.disabled = !(Boolean(state.currentMacroReport) && !state.macroLoading);
      prevBtn.title = t("topbar.macro_preview_title", { event: state.macroEvent, asset: state.macroAsset });
    } else {
      prevBtn.disabled = !(Boolean(state.currentReport) && !state.earningsLoading);
      prevBtn.title = t("topbar.preview_earnings_title");
    }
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

  if (isMacroBtn || (!isEarningsBtn && state.activeTab === "macro")) {
    if (!state.currentMacroReport) return;
    url = buildMacroCardUrl(true);
    filename = `${state.macroEvent}_${state.macroAsset}_macro_card.png`;
  } else if (isEarningsBtn || state.activeTab === "earnings") {
    if (!state.currentReport) return;
    const ticker = String(state.currentReport.ticker || state.ticker).replace(/[^A-Za-z0-9._-]/g, "");
    url = `/api/v1/earnings/${encodeURIComponent(ticker)}/card.png?download=true&quarters=${encodeURIComponent(
      state.quarters
    )}`;
    filename = `${ticker}_earnings_card.png`;
  } else if (!url || url === "#") {
    return;
  }

  if (!filename) {
    filename = "catalyst_card.png";
  }

  const originalText = btnEl.textContent.trim() || t("topbar.export_png");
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

// --- PNG Card Preview Modal ---
export function openCardModal() {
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
    title = t("modal.macro_title", { event: state.macroEvent, asset: state.macroAsset });
    imgAlt = `${state.macroEvent} ${state.macroAsset} Macro Catalyst PNG Card`;
  } else {
    if (!state.currentReport) return;
    const ticker = state.currentReport.ticker;
    const safeTicker = encodeURIComponent(ticker);
    previewUrl = `/api/v1/earnings/${safeTicker}/card.png?quarters=${encodeURIComponent(state.quarters)}`;
    dlUrl = `/api/v1/earnings/${safeTicker}/card.png?download=true&quarters=${encodeURIComponent(state.quarters)}`;
    filename = `${ticker}_earnings_card.png`;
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

export function closeCardModal() {
  $("card-modal").classList.add("hidden");
  $("modal-img").removeAttribute("src");
}
