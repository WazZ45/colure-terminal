/* Colure — Legal, Privacy (KVKK/GDPR) & Cookies Information Modal */

import { $ } from "./state.js";

const VALID_LEGAL_TABS = new Set(["terms", "privacy", "cookies"]);
let activeLegalTab = "terms";

function setLegalTab(tab) {
  const next = VALID_LEGAL_TABS.has(tab) ? tab : "terms";
  activeLegalTab = next;

  document.querySelectorAll("#legal-tabs .seg-btn").forEach((btn) => {
    const isMatch = btn.dataset.legalTab === next;
    btn.classList.toggle("active", isMatch);
    btn.setAttribute("aria-selected", isMatch ? "true" : "false");
  });

  VALID_LEGAL_TABS.forEach((key) => {
    const panel = $(`legal-panel-${key}`);
    if (panel) {
      panel.classList.toggle("hidden", key !== next);
    }
  });
}

export function isLegalModalOpen() {
  const modal = $("legal-modal");
  return Boolean(modal && !modal.classList.contains("hidden"));
}

export function openLegalModal(tab = "terms") {
  const modal = $("legal-modal");
  if (!modal) return;
  setLegalTab(tab);
  modal.classList.remove("hidden");
  $("legal-modal-close-btn")?.focus();
}

export function closeLegalModal() {
  const modal = $("legal-modal");
  if (!modal) return;
  modal.classList.add("hidden");
}

export function initLegalModal() {
  $("legal-modal-close-btn")?.addEventListener("click", closeLegalModal);
  $("legal-modal-backdrop")?.addEventListener("click", closeLegalModal);

  document.querySelectorAll("#legal-tabs .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => setLegalTab(btn.dataset.legalTab || "terms"));
  });

  $("footer-legal-terms")?.addEventListener("click", () => openLegalModal("terms"));
  $("footer-legal-privacy")?.addEventListener("click", () => openLegalModal("privacy"));
  $("footer-legal-cookies")?.addEventListener("click", () => openLegalModal("cookies"));

  setLegalTab(activeLegalTab);
}
