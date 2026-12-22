/* Colure — Legal, Privacy (KVKK/GDPR), Cookies Modal & Registration Consent Guard */

import { getLang, t } from "./i18n.js";
import { $ } from "./state.js";

const VALID_LEGAL_TABS = new Set(["terms", "privacy", "cookies"]);
let activeLegalTab = "terms";

function syncStandaloneLegalLink(tab = activeLegalTab) {
  const link = $("legal-standalone-link");
  if (!link) return;
  const slug = VALID_LEGAL_TABS.has(tab) ? tab : "terms";
  const lang = getLang() === "tr" ? "tr" : "en";
  link.setAttribute("href", `/${slug}?lang=${lang}`);
}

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

  syncStandaloneLegalLink(next);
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

function bindFooterLegalLink(id, tab) {
  const el = $(id);
  if (!el) return;
  el.addEventListener("click", (evt) => {
    // Allow middle-click or modifier-click (Ctrl/Cmd/Shift/Alt) to open standalone page directly
    if (evt.metaKey || evt.ctrlKey || evt.shiftKey || evt.altKey || evt.button !== 0) {
      return;
    }
    evt.preventDefault();
    openLegalModal(tab);
  });
}

function initRegistrationConsentGuard() {
  const authForm = $("auth-form");
  const consentCheckbox = $("auth-legal-consent");
  if (!authForm || !consentCheckbox) return;

  // Capture-phase submit guard runs before auth.js bubble-phase handler
  authForm.addEventListener(
    "submit",
    (evt) => {
      const legalNotice = $("auth-legal-notice");
      if (!legalNotice) return;
      if (!legalNotice.classList.contains("hidden") && !consentCheckbox.checked) {
        evt.preventDefault();
        evt.stopImmediatePropagation();
        const errEl = $("auth-form-error");
        if (errEl) {
          errEl.textContent = t("auth.err_legal_consent");
          errEl.classList.remove("hidden");
        }
        consentCheckbox.focus();
      }
    },
    true
  );

  consentCheckbox.addEventListener("change", () => {
    if (!consentCheckbox.checked) return;
    const errEl = $("auth-form-error");
    if (errEl && errEl.textContent === t("auth.err_legal_consent")) {
      errEl.textContent = "";
      errEl.classList.add("hidden");
    }
  });

  const resetConsent = () => {
    consentCheckbox.checked = false;
  };
  $("auth-modal-close-btn")?.addEventListener("click", resetConsent);
  $("auth-modal-backdrop")?.addEventListener("click", resetConsent);
  $("auth-tab-login")?.addEventListener("click", resetConsent);
}

export function initLegalModal() {
  $("legal-modal-close-btn")?.addEventListener("click", closeLegalModal);
  $("legal-modal-backdrop")?.addEventListener("click", closeLegalModal);

  document.querySelectorAll("#legal-tabs .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => setLegalTab(btn.dataset.legalTab || "terms"));
  });

  bindFooterLegalLink("footer-legal-terms", "terms");
  bindFooterLegalLink("footer-legal-privacy", "privacy");
  bindFooterLegalLink("footer-legal-cookies", "cookies");

  document.querySelectorAll("#lang-toggle .lang-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      setTimeout(() => syncStandaloneLegalLink(activeLegalTab), 0);
    });
  });

  initRegistrationConsentGuard();
  setLegalTab(activeLegalTab);
}
