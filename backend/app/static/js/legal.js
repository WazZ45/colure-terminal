/* Colure — Legal, Privacy (KVKK/GDPR), Cookies Modal & Registration Consent Guard */

import { getLang, t } from "./i18n.js";
import { $, state } from "./state.js";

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

function setText(id, text) {
  const el = $(id);
  if (el) el.textContent = text;
}

export function syncLegalModalContent() {
  const modal = $("legal-modal");
  if (!modal) return;

  const accountsEnabled = state.authLoaded
    ? Boolean(state.accountsEnabled)
    : modal.dataset.accountsEnabled !== "0";
  const controller = (modal.dataset.controllerName || "").trim() || t("legal.default_controller");
  const email = (modal.dataset.contactEmail || "").trim() || "contact@colureterminal.com";

  setText("legal-privacy-h0", t("legal.privacy_h0"));
  setText("legal-privacy-p0", t("legal.privacy_p0", { controller, email }));

  const transferSec = $("legal-privacy-sec-transfer");
  if (!accountsEnabled) {
    setText("legal-privacy-h1", t("legal.privacy_guest_h1"));
    setText("legal-privacy-p1", t("legal.privacy_guest_p1"));
    setText("legal-privacy-h2", t("legal.privacy_guest_h2"));
    setText("legal-privacy-p2", t("legal.privacy_guest_p2"));
    if (transferSec) transferSec.classList.add("hidden");
    setText("legal-privacy-h3", t("legal.privacy_guest_h3"));
    setText("legal-privacy-p3", t("legal.privacy_guest_p3", { email }));

    setText("legal-cookies-h1", t("legal.cookies_guest_h1"));
    setText("legal-cookies-p1", t("legal.cookies_guest_p1"));
  } else {
    setText("legal-privacy-h1", t("legal.privacy_h1"));
    setText("legal-privacy-p1", t("legal.privacy_p1"));
    setText("legal-privacy-h2", t("legal.privacy_h2"));
    setText("legal-privacy-p2", t("legal.privacy_p2"));
    if (transferSec) transferSec.classList.remove("hidden");
    setText("legal-privacy-h4", t("legal.privacy_h4"));
    setText("legal-privacy-p4", t("legal.privacy_p4"));
    setText("legal-privacy-h3", t("legal.privacy_h3"));
    setText("legal-privacy-p3", t("legal.privacy_p3", { email }));

    setText("legal-cookies-h1", t("legal.cookies_h1"));
    setText("legal-cookies-p1", t("legal.cookies_p1"));
  }

  setText("legal-cookies-h2", t("legal.cookies_h2"));
  setText("legal-cookies-p2", t("legal.cookies_p2"));
  setText("legal-cookies-h3", t("legal.cookies_h3"));
  setText("legal-cookies-p3", t("legal.cookies_p3"));

  syncStandaloneLegalLink(activeLegalTab);
}

export function openLegalModal(tab = "terms") {
  const modal = $("legal-modal");
  if (!modal) return;
  syncLegalModalContent();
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
      setTimeout(() => syncLegalModalContent(), 0);
    });
  });

  initRegistrationConsentGuard();
  syncLegalModalContent();
  setLegalTab(activeLegalTab);
}
