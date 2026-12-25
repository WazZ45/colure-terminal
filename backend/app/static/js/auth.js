/* Catalyst Terminal — Cookie-Session Auth Modal, User Menu & Live Sync */

import { t } from "./i18n.js";
import { openLegalModal } from "./legal.js";
import { $, state } from "./state.js";
import { showToast } from "./utils.js";

const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

let authMode = "login";
let authSubmitting = false;
let deleteSubmitting = false;
let resetMode = "forgot";
let resetSubmitting = false;
let changePwdSubmitting = false;
let watchlistSyncTimer = null;
let googleOauthEnabled = false;
let authCallbacks = {
  onSessionApplied: null,
  onSessionCleared: null,
  onBootstrapped: null,
};

function getInitials(user) {
  const source = String(user?.display_name || user?.email || "?").trim();
  if (!source) return "?";
  const parts = source.split(/\s+/).filter(Boolean);
  if (parts.length >= 2) {
    return (parts[0][0] + parts[1][0]).toUpperCase();
  }
  return source.slice(0, 2).toUpperCase();
}

function setFormError(message) {
  const errEl = $("auth-form-error");
  if (!errEl) return;
  if (!message) {
    errEl.textContent = "";
    errEl.classList.add("hidden");
    return;
  }
  errEl.textContent = message;
  errEl.classList.remove("hidden");
}

function setSubmitting(next) {
  authSubmitting = Boolean(next);
  const submitBtn = $("auth-submit-btn");
  if (!submitBtn) return;
  submitBtn.disabled = authSubmitting;
  if (authSubmitting) {
    submitBtn.textContent = t("auth.submitting");
  } else {
    submitBtn.textContent = authMode === "register" ? t("auth.create_account") : t("auth.sign_in");
  }
}

export function closeUserMenu() {
  const menu = $("auth-user-menu");
  const btn = $("auth-user-btn");
  if (menu) menu.classList.add("hidden");
  if (btn) btn.setAttribute("aria-expanded", "false");
}

function resetPasswordVisibility() {
  const pwdInput = $("auth-password-input");
  const toggleBtn = $("auth-pwd-toggle");
  if (pwdInput) pwdInput.type = "password";
  if (toggleBtn) {
    toggleBtn.setAttribute("aria-pressed", "false");
    toggleBtn.textContent = t("auth.show_pwd");
  }
}

function togglePasswordVisibility() {
  const pwdInput = $("auth-password-input");
  const toggleBtn = $("auth-pwd-toggle");
  if (!pwdInput || !toggleBtn) return;
  const show = pwdInput.type === "password";
  pwdInput.type = show ? "text" : "password";
  toggleBtn.setAttribute("aria-pressed", show ? "true" : "false");
  toggleBtn.textContent = show ? t("auth.hide_pwd") : t("auth.show_pwd");
}

function setDeleteError(message) {
  const errEl = $("delete-account-error");
  if (!errEl) return;
  if (!message) {
    errEl.textContent = "";
    errEl.classList.add("hidden");
    return;
  }
  errEl.textContent = message;
  errEl.classList.remove("hidden");
}

function setDeleteSubmitting(next) {
  deleteSubmitting = Boolean(next);
  const btn = $("delete-account-confirm-btn");
  if (!btn) return;
  btn.disabled = deleteSubmitting;
  btn.textContent = deleteSubmitting ? t("auth.submitting") : t("auth.delete_confirm_btn");
}

function applyAuthMode(nextMode, { preserveState = false } = {}) {
  authMode = nextMode === "register" ? "register" : "login";
  const isReg = authMode === "register";

  const titleEl = $("auth-modal-title");
  if (titleEl) {
    titleEl.textContent = isReg ? t("auth.modal_title_register") : t("auth.modal_title_login");
  }

  const loginTab = $("auth-tab-login");
  const regTab = $("auth-tab-register");
  if (loginTab) {
    loginTab.classList.toggle("active", !isReg);
    loginTab.setAttribute("aria-pressed", !isReg ? "true" : "false");
  }
  if (regTab) {
    regTab.classList.toggle("active", isReg);
    regTab.setAttribute("aria-pressed", isReg ? "true" : "false");
  }

  const nameGroup = $("auth-name-group");
  if (nameGroup) nameGroup.classList.toggle("hidden", !isReg);

  const pwdInput = $("auth-password-input");
  if (pwdInput) pwdInput.setAttribute("autocomplete", isReg ? "new-password" : "current-password");

  const pwdHint = $("auth-password-hint");
  if (pwdHint) pwdHint.classList.toggle("hidden", !isReg);

  const forgotRow = $("auth-forgot-row");
  if (forgotRow) forgotRow.classList.toggle("hidden", isReg);

  const legalNotice = $("auth-legal-notice");
  if (legalNotice) legalNotice.classList.toggle("hidden", !isReg);

  if (preserveState) {
    const toggleBtn = $("auth-pwd-toggle");
    if (pwdInput && toggleBtn) {
      toggleBtn.textContent = pwdInput.type === "text" ? t("auth.hide_pwd") : t("auth.show_pwd");
    }
    setSubmitting(authSubmitting);
    return;
  }

  resetPasswordVisibility();
  setSubmitting(authSubmitting);
  setFormError("");
}

function isPasswordlessAccount() {
  return Boolean(state.authUser && state.authUser.has_password === false);
}

function syncChangePasswordModalCopy() {
  const isSetMode = isPasswordlessAccount();
  const titleEl = $("change-password-title");
  if (titleEl) {
    titleEl.textContent = isSetMode ? t("auth.set_pwd_title") : t("auth.change_pwd_title");
  }
  const descEl = $("change-password-desc");
  if (descEl) {
    descEl.textContent = isSetMode ? t("auth.set_pwd_desc") : t("auth.change_pwd_desc");
  }
  const currentGroup = $("change-current-password-group");
  if (currentGroup) {
    currentGroup.classList.toggle("hidden", isSetMode);
  }
  const submitBtn = $("change-password-submit-btn");
  if (submitBtn && !changePwdSubmitting) {
    submitBtn.textContent = isSetMode ? t("auth.set_pwd_submit") : t("auth.change_pwd_submit");
  }
}

export function refreshAuthUi() {
  const authSlot = $("auth-slot");
  const triggerBtn = $("auth-trigger-btn");
  const signupBtn = $("auth-signup-btn");
  const userWrap = $("auth-user-wrap");
  const avatarEl = $("auth-user-avatar");
  const nameEl = $("auth-user-name");
  const menuNameEl = $("auth-menu-name");
  const menuEmailEl = $("auth-menu-email");
  const verifyBadge = $("auth-verify-badge");
  const resendVerifyBtn = $("auth-resend-verify-btn");
  const changePwdOpenBtn = $("auth-change-pwd-open-btn");
  const accountsEnabled = Boolean(state.accountsEnabled);
  const signedIn = Boolean(accountsEnabled && state.authUser);

  if (authSlot) authSlot.classList.toggle("hidden", !accountsEnabled);
  if (triggerBtn) triggerBtn.classList.toggle("hidden", !accountsEnabled || signedIn);
  if (signupBtn) signupBtn.classList.toggle("hidden", !accountsEnabled || signedIn);
  if (userWrap) userWrap.classList.toggle("hidden", !signedIn);
  const googleSection = $("auth-google-section");
  if (googleSection) googleSection.classList.toggle("hidden", !accountsEnabled || !googleOauthEnabled);

  if (signedIn && state.authUser) {
    const displayName = state.authUser.display_name || state.authUser.email || "";
    if (avatarEl) avatarEl.textContent = getInitials(state.authUser);
    if (nameEl) nameEl.textContent = displayName;
    if (menuNameEl) menuNameEl.textContent = displayName;
    if (menuEmailEl) menuEmailEl.textContent = state.authUser.email || "";

    const isVerified = Boolean(state.authUser.email_verified);
    if (verifyBadge) {
      verifyBadge.classList.remove("hidden");
      verifyBadge.classList.toggle("is-verified", isVerified);
      verifyBadge.classList.toggle("is-unverified", !isVerified);
      verifyBadge.textContent = isVerified ? t("auth.verified_badge") : t("auth.unverified_badge");
    }
    if (resendVerifyBtn) {
      resendVerifyBtn.classList.toggle("hidden", state.authUser.email_verified !== false);
    }
    if (changePwdOpenBtn) {
      changePwdOpenBtn.textContent =
        state.authUser.has_password === false ? t("auth.set_password") : t("auth.change_password");
    }
  } else {
    if (verifyBadge) {
      verifyBadge.classList.add("hidden");
      verifyBadge.classList.remove("is-verified", "is-unverified");
      verifyBadge.textContent = "";
    }
    if (resendVerifyBtn) {
      resendVerifyBtn.classList.add("hidden");
    }
    if (changePwdOpenBtn) {
      changePwdOpenBtn.textContent = t("auth.change_password");
    }
    closeUserMenu();
  }

  const hintKey = signedIn ? "rail.watch_hint_synced" : "rail.watch_hint";
  const hintText = t(hintKey);
  const hintBtn = $("watch-storage-hint");
  const hintPopover = $("watch-storage-popover");
  if (hintBtn) {
    hintBtn.title = hintText;
    hintBtn.setAttribute("aria-label", hintText);
  }
  if (hintPopover) {
    hintPopover.textContent = hintText;
  }

  if (isChangePasswordModalOpen()) {
    syncChangePasswordModalCopy();
  }
  applyAuthMode(authMode, { preserveState: true });
}

export function isAuthModalOpen() {
  const modal = $("auth-modal");
  return Boolean(modal && !modal.classList.contains("hidden"));
}

export function openAuthModal(mode = "login") {
  if (!state.accountsEnabled) return;
  const modal = $("auth-modal");
  if (!modal) return;
  closeUserMenu();
  applyAuthMode(mode);
  modal.classList.remove("hidden");
  const targetInput =
    mode === "register" ? $("auth-name-input") || $("auth-email-input") : $("auth-email-input");
  if (targetInput) {
    setTimeout(() => targetInput.focus(), 20);
  }
}

export function closeAuthModal() {
  const modal = $("auth-modal");
  if (!modal) return;
  modal.classList.add("hidden");
  resetPasswordVisibility();
  setFormError("");
  setSubmitting(false);
}

export function isDeleteAccountModalOpen() {
  const modal = $("delete-account-modal");
  return Boolean(modal && !modal.classList.contains("hidden"));
}

export function openDeleteAccountModal() {
  const modal = $("delete-account-modal");
  if (!modal || !state.authUser) return;
  closeUserMenu();
  const useEmail = isPasswordlessAccount();
  const pwdGroup = $("delete-account-password-group");
  const emailGroup = $("delete-account-email-group");
  const pwdInput = $("delete-account-password");
  const emailInput = $("delete-account-email");
  if (pwdGroup) pwdGroup.classList.toggle("hidden", useEmail);
  if (emailGroup) emailGroup.classList.toggle("hidden", !useEmail);
  if (pwdInput) pwdInput.value = "";
  if (emailInput) emailInput.value = "";
  setDeleteError("");
  setDeleteSubmitting(false);
  modal.classList.remove("hidden");
  setTimeout(() => (useEmail ? emailInput : pwdInput)?.focus(), 20);
}

export function closeDeleteAccountModal() {
  const modal = $("delete-account-modal");
  if (!modal) return;
  modal.classList.add("hidden");
  const pwdInput = $("delete-account-password");
  const emailInput = $("delete-account-email");
  if (pwdInput) pwdInput.value = "";
  if (emailInput) emailInput.value = "";
  setDeleteError("");
  setDeleteSubmitting(false);
}

/* Auth Security: Password Reset, Change Password & Sign Out All Devices */

function setBoxMessage(elId, message) {
  const el = $(elId);
  if (!el) return;
  if (!message) {
    el.textContent = "";
    el.classList.add("hidden");
    return;
  }
  el.textContent = message;
  el.classList.remove("hidden");
}

function setResetSubmitting(next) {
  resetSubmitting = Boolean(next);
  const forgotBtn = $("forgot-password-submit-btn");
  const resetBtn = $("reset-password-submit-btn");
  if (forgotBtn) {
    forgotBtn.disabled = resetSubmitting;
    forgotBtn.textContent = resetSubmitting ? t("auth.submitting") : t("auth.forgot_submit");
  }
  if (resetBtn) {
    resetBtn.disabled = resetSubmitting;
    resetBtn.textContent = resetSubmitting ? t("auth.submitting") : t("auth.reset_submit");
  }
}

function setChangePwdSubmitting(next) {
  changePwdSubmitting = Boolean(next);
  const btn = $("change-password-submit-btn");
  if (!btn) return;
  btn.disabled = changePwdSubmitting;
  const idleLabel = isPasswordlessAccount() ? t("auth.set_pwd_submit") : t("auth.change_pwd_submit");
  btn.textContent = changePwdSubmitting ? t("auth.submitting") : idleLabel;
}

export function isPasswordResetModalOpen() {
  const modal = $("password-reset-modal");
  return Boolean(modal && !modal.classList.contains("hidden"));
}

export function openPasswordResetModal(mode = "forgot", { token = "" } = {}) {
  if (!state.accountsEnabled) return;
  const modal = $("password-reset-modal");
  if (!modal) return;
  closeUserMenu();
  closeAuthModal();
  resetMode = mode === "reset" ? "reset" : "forgot";

  const titleEl = $("password-reset-title");
  if (titleEl) {
    titleEl.textContent = resetMode === "reset" ? t("auth.reset_title") : t("auth.forgot_title");
  }
  $("forgot-password-form")?.classList.toggle("hidden", resetMode !== "forgot");
  $("reset-password-form")?.classList.toggle("hidden", resetMode !== "reset");

  setBoxMessage("forgot-password-error", "");
  setBoxMessage("forgot-password-success", "");
  setBoxMessage("reset-password-error", "");
  setResetSubmitting(false);

  if (resetMode === "reset") {
    const tokenEl = $("reset-token-input");
    if (tokenEl) tokenEl.value = String(token || "").trim();
    if ($("reset-new-password-input")) $("reset-new-password-input").value = "";
    if ($("reset-confirm-password-input")) $("reset-confirm-password-input").value = "";
  } else {
    const loginEmail = String($("auth-email-input")?.value || "").trim();
    const forgotEmail = $("forgot-email-input");
    if (forgotEmail && loginEmail && !forgotEmail.value) {
      forgotEmail.value = loginEmail;
    }
  }

  modal.classList.remove("hidden");
  const target =
    resetMode === "reset" ? $("reset-new-password-input") : $("forgot-email-input");
  setTimeout(() => target?.focus(), 20);
}

export function closePasswordResetModal() {
  const modal = $("password-reset-modal");
  if (!modal) return;
  modal.classList.add("hidden");
  setBoxMessage("forgot-password-error", "");
  setBoxMessage("forgot-password-success", "");
  setBoxMessage("reset-password-error", "");
  if ($("reset-new-password-input")) $("reset-new-password-input").value = "";
  if ($("reset-confirm-password-input")) $("reset-confirm-password-input").value = "";
  setResetSubmitting(false);
}

export function isChangePasswordModalOpen() {
  const modal = $("change-password-modal");
  return Boolean(modal && !modal.classList.contains("hidden"));
}

export function openChangePasswordModal() {
  const modal = $("change-password-modal");
  if (!modal || !state.authUser) return;
  closeUserMenu();
  const isSetMode = isPasswordlessAccount();
  if ($("change-current-password")) $("change-current-password").value = "";
  if ($("change-new-password")) $("change-new-password").value = "";
  if ($("change-confirm-password")) $("change-confirm-password").value = "";
  setBoxMessage("change-password-error", "");
  setChangePwdSubmitting(false);
  syncChangePasswordModalCopy();
  modal.classList.remove("hidden");
  setTimeout(
    () => (isSetMode ? $("change-new-password") : $("change-current-password"))?.focus(),
    20
  );
}

export function closeChangePasswordModal() {
  const modal = $("change-password-modal");
  if (!modal) return;
  modal.classList.add("hidden");
  if ($("change-current-password")) $("change-current-password").value = "";
  if ($("change-new-password")) $("change-new-password").value = "";
  if ($("change-confirm-password")) $("change-confirm-password").value = "";
  setBoxMessage("change-password-error", "");
  setChangePwdSubmitting(false);
}

async function handleForgotPasswordSubmit(evt) {
  evt.preventDefault();
  if (resetSubmitting) return;
  const email = String($("forgot-email-input")?.value || "").trim().toLowerCase();
  if (!email || !EMAIL_RE.test(email)) {
    setBoxMessage("forgot-password-error", t("auth.err_email"));
    $("forgot-email-input")?.focus();
    return;
  }
  setBoxMessage("forgot-password-error", "");
  setBoxMessage("forgot-password-success", "");
  setResetSubmitting(true);
  try {
    const resp = await fetch("/api/v1/auth/forgot-password", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email }),
    });
    let data = null;
    try {
      data = await resp.json();
    } catch {
      data = null;
    }
    if (!resp.ok) {
      setBoxMessage(
        "forgot-password-error",
        (data && typeof data.detail === "string" && data.detail) || t("auth.err_generic")
      );
      return;
    }
    setBoxMessage("forgot-password-success", t("auth.forgot_sent"));
  } catch {
    setBoxMessage("forgot-password-error", t("auth.err_network"));
  } finally {
    setResetSubmitting(false);
  }
}

async function handleResetPasswordSubmit(evt) {
  evt.preventDefault();
  if (resetSubmitting) return;
  const token = String($("reset-token-input")?.value || "").trim();
  const newPassword = String($("reset-new-password-input")?.value || "");
  const confirmPassword = String($("reset-confirm-password-input")?.value || "");
  if (!token) {
    setBoxMessage("reset-password-error", t("auth.reset_err_token"));
    return;
  }
  if (newPassword.length < 8) {
    setBoxMessage("reset-password-error", t("auth.err_password_short"));
    $("reset-new-password-input")?.focus();
    return;
  }
  if (newPassword !== confirmPassword) {
    setBoxMessage("reset-password-error", t("auth.reset_err_mismatch"));
    $("reset-confirm-password-input")?.focus();
    return;
  }
  setBoxMessage("reset-password-error", "");
  setResetSubmitting(true);
  try {
    const resp = await fetch("/api/v1/auth/reset-password", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token, new_password: newPassword }),
    });
    let data = null;
    try {
      data = await resp.json();
    } catch {
      data = null;
    }
    if (!resp.ok) {
      setBoxMessage(
        "reset-password-error",
        (data && typeof data.detail === "string" && data.detail) || t("auth.err_generic")
      );
      return;
    }
    state.authUser = null;
    state.authLoaded = true;
    closePasswordResetModal();
    refreshAuthUi();
    showToast(t("auth.toast_password_reset"), "success");
    openAuthModal("login");
  } catch {
    setBoxMessage("reset-password-error", t("auth.err_network"));
  } finally {
    setResetSubmitting(false);
  }
}

async function handleChangePasswordSubmit(evt) {
  evt.preventDefault();
  if (changePwdSubmitting) return;
  const isSetMode = isPasswordlessAccount();
  const currentPassword = String($("change-current-password")?.value || "");
  const newPassword = String($("change-new-password")?.value || "");
  const confirmPassword = String($("change-confirm-password")?.value || "");

  if (!isSetMode && !currentPassword) {
    setBoxMessage("change-password-error", t("auth.change_err_current"));
    $("change-current-password")?.focus();
    return;
  }
  if (newPassword.length < 8) {
    setBoxMessage("change-password-error", t("auth.err_password_short"));
    $("change-new-password")?.focus();
    return;
  }
  if (newPassword !== confirmPassword) {
    setBoxMessage("change-password-error", t("auth.reset_err_mismatch"));
    $("change-confirm-password")?.focus();
    return;
  }

  setBoxMessage("change-password-error", "");
  setChangePwdSubmitting(true);
  try {
    const resp = await fetch("/api/v1/auth/change-password", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        current_password: isSetMode ? "" : currentPassword,
        new_password: newPassword,
      }),
    });
    let data = null;
    try {
      data = await resp.json();
    } catch {
      data = null;
    }
    if (!resp.ok) {
      setBoxMessage(
        "change-password-error",
        (data && typeof data.detail === "string" && data.detail) || t("auth.err_generic")
      );
      return;
    }
    if (isSetMode && state.authUser) {
      state.authUser.has_password = true;
      refreshAuthUi();
    }
    closeChangePasswordModal();
    showToast(
      isSetMode ? t("auth.toast_password_set") : t("auth.toast_password_changed"),
      "success"
    );
  } catch {
    setBoxMessage("change-password-error", t("auth.err_network"));
  } finally {
    setChangePwdSubmitting(false);
  }
}

async function handleLogoutAll() {
  closeUserMenu();
  try {
    await fetch("/api/v1/auth/logout-all", {
      method: "POST",
      credentials: "same-origin",
    });
  } catch {
    // Still clear local session view if network drops
  }
  if (watchlistSyncTimer) {
    clearTimeout(watchlistSyncTimer);
    watchlistSyncTimer = null;
  }
  state.authUser = null;
  state.authLoaded = true;
  refreshAuthUi();
  showToast(t("auth.toast_signed_out_all"), "info");
  if (typeof authCallbacks.onSessionCleared === "function") {
    authCallbacks.onSessionCleared();
  }
}

function checkUrlOauthResult() {
  try {
    const url = new URL(window.location.href);
    const provider = (url.searchParams.get("auth_provider") || "").trim().toLowerCase();
    const errCode = (url.searchParams.get("auth_error") || "").trim().toLowerCase();
    if (!provider && !errCode) return;

    url.searchParams.delete("auth_provider");
    url.searchParams.delete("auth_error");
    const cleanUrl = `${url.pathname}${url.search}${url.hash}`;
    window.history.replaceState(window.history.state, "", cleanUrl || "/");

    if (provider === "google") {
      showToast(t("auth.toast_google_signed_in"), "success");
      return;
    }
    if (errCode === "google_consent_required") {
      openAuthModal("register");
      setFormError(t("auth.err_google_consent_required"));
      showToast(t("auth.err_google_consent_required"), "error");
      setTimeout(() => $("auth-legal-consent")?.focus(), 40);
      return;
    }
    const errKeyMap = {
      google_cancelled: "auth.err_google_cancelled",
      google_state: "auth.err_google_state",
      google_unconfigured: "auth.err_google_unconfigured",
      google_consent_required: "auth.err_google_consent_required",
    };
    showToast(t(errKeyMap[errCode] || "auth.err_google_failed"), "error");
  } catch {
    // Ignore malformed URLs
  }
}

function checkUrlResetToken() {
  try {
    const url = new URL(window.location.href);
    const token = (url.searchParams.get("reset_token") || "").trim();
    if (!token) return;
    url.searchParams.delete("reset_token");
    const cleanUrl = `${url.pathname}${url.search}${url.hash}`;
    window.history.replaceState(window.history.state, "", cleanUrl || "/");
    openPasswordResetModal("reset", { token });
  } catch {
    // Ignore malformed URLs
  }
}

async function handleExportAccountData() {
  closeUserMenu();
  if (!state.authUser) return;
  try {
    const resp = await fetch("/api/v1/auth/export", {
      method: "GET",
      credentials: "same-origin",
      cache: "no-store",
    });
    if (!resp.ok) {
      showToast(t("auth.toast_export_err"), "error");
      return;
    }
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "colure-account-data.json";
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    showToast(t("auth.toast_exported"), "success");
  } catch {
    showToast(t("auth.toast_export_err"), "error");
  }
}

async function handleResendVerification() {
  closeUserMenu();
  if (!state.authUser) return;
  try {
    const resp = await fetch("/api/v1/auth/resend-verification", {
      method: "POST",
      credentials: "same-origin",
    });
    if (resp.ok) {
      showToast(t("auth.toast_verify_sent"), "success");
      return;
    }
    let data = null;
    try {
      data = await resp.json();
    } catch {
      data = null;
    }
    showToast(
      (data && typeof data.detail === "string" && data.detail) || t("auth.err_generic"),
      "error"
    );
  } catch {
    showToast(t("auth.err_network"), "error");
  }
}

async function checkUrlVerifyEmailToken() {
  let token = "";
  try {
    const url = new URL(window.location.href);
    token = (url.searchParams.get("verify_email") || "").trim();
    if (!token) return;
    url.searchParams.delete("verify_email");
    const cleanUrl = `${url.pathname}${url.search}${url.hash}`;
    window.history.replaceState(window.history.state, "", cleanUrl || "/");
  } catch {
    return;
  }
  try {
    const resp = await fetch("/api/v1/auth/verify-email", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
    });
    if (!resp.ok) {
      showToast(t("auth.err_verify_failed"), "error");
      return;
    }
    showToast(t("auth.toast_email_verified"), "success");
    await bootstrapSession();
  } catch {
    showToast(t("auth.err_verify_failed"), "error");
  }
}

async function handleDeleteAccountSubmit(evt) {
  evt.preventDefault();
  if (deleteSubmitting) return;
  const useEmail = isPasswordlessAccount();
  let bodyPayload;
  if (useEmail) {
    const confirmEmail = String($("delete-account-email")?.value || "").trim().toLowerCase();
    const accountEmail = String(state.authUser?.email || "").trim().toLowerCase();
    if (!confirmEmail || !accountEmail || confirmEmail !== accountEmail) {
      setDeleteError(t("auth.delete_err_email"));
      $("delete-account-email")?.focus();
      return;
    }
    bodyPayload = { confirm_email: confirmEmail };
  } else {
    const pwd = String($("delete-account-password")?.value || "");
    if (!pwd) {
      setDeleteError(t("auth.delete_err_pwd"));
      $("delete-account-password")?.focus();
      return;
    }
    bodyPayload = { password: pwd };
  }
  setDeleteError("");
  setDeleteSubmitting(true);
  try {
    const resp = await fetch("/api/v1/auth/delete-account", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(bodyPayload),
    });
    let data = null;
    try {
      data = await resp.json();
    } catch {
      data = null;
    }
    if (!resp.ok) {
      setDeleteError((data && typeof data.detail === "string" && data.detail) || t("auth.err_generic"));
      return;
    }
    if (watchlistSyncTimer) {
      clearTimeout(watchlistSyncTimer);
      watchlistSyncTimer = null;
    }
    state.authUser = null;
    state.authLoaded = true;
    closeDeleteAccountModal();
    refreshAuthUi();
    showToast(t("auth.toast_deleted"), "info");
    if (typeof authCallbacks.onSessionCleared === "function") {
      authCallbacks.onSessionCleared();
    }
  } catch {
    setDeleteError(t("auth.err_network"));
  } finally {
    setDeleteSubmitting(false);
  }
}

async function handleAuthSubmit(evt) {
  evt.preventDefault();
  if (authSubmitting) return;

  const email = String($("auth-email-input")?.value || "").trim().toLowerCase();
  const password = String($("auth-password-input")?.value || "");
  const displayName = String($("auth-name-input")?.value || "").trim();

  if (!email || !EMAIL_RE.test(email)) {
    setFormError(t("auth.err_email"));
    $("auth-email-input")?.focus();
    return;
  }
  if (password.length < 8) {
    setFormError(t("auth.err_password_short"));
    $("auth-password-input")?.focus();
    return;
  }

  setFormError("");
  setSubmitting(true);

  const isReg = authMode === "register";
  const endpoint = isReg ? "/api/v1/auth/register" : "/api/v1/auth/login";
  const payload = isReg
    ? {
        email,
        password,
        display_name: displayName,
        guest_tickers: Array.isArray(state.pinnedTickers) ? state.pinnedTickers : [],
        lang: state.lang === "tr" ? "tr" : "en",
        theme: state.theme === "dark" ? "dark" : "light",
        terms_accepted: Boolean($("auth-legal-consent")?.checked),
      }
    : {
        email,
        password,
        guest_tickers: Array.isArray(state.pinnedTickers) ? state.pinnedTickers : [],
      };

  try {
    const resp = await fetch(endpoint, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    let data = null;
    try {
      data = await resp.json();
    } catch {
      data = null;
    }

    if (!resp.ok) {
      const msg = (data && typeof data.detail === "string" && data.detail) || t("auth.err_generic");
      setFormError(msg);
      return;
    }

    if (data && data.authenticated && data.user) {
      state.authUser = data.user;
      state.authLoaded = true;
      if ($("auth-password-input")) $("auth-password-input").value = "";
      refreshAuthUi();
      closeAuthModal();
      const name = data.user.display_name || data.user.email;
      showToast(
        isReg ? t("auth.toast_registered", { name }) : t("auth.toast_signed_in", { name }),
        "success"
      );
      if (typeof authCallbacks.onSessionApplied === "function") {
        authCallbacks.onSessionApplied(data, { isExplicitAuth: true });
      }
    } else {
      setFormError(t("auth.err_generic"));
    }
  } catch {
    setFormError(t("auth.err_network"));
  } finally {
    setSubmitting(false);
  }
}

async function handleLogout() {
  closeUserMenu();
  try {
    await fetch("/api/v1/auth/logout", {
      method: "POST",
      credentials: "same-origin",
    });
  } catch {
    // Still clear local session view if network drops
  }
  if (watchlistSyncTimer) {
    clearTimeout(watchlistSyncTimer);
    watchlistSyncTimer = null;
  }
  state.authUser = null;
  state.authLoaded = true;
  refreshAuthUi();
  showToast(t("auth.toast_signed_out"), "info");
  if (typeof authCallbacks.onSessionCleared === "function") {
    authCallbacks.onSessionCleared();
  }
}

async function bootstrapSession() {
  try {
    const resp = await fetch("/api/v1/auth/me", {
      method: "GET",
      credentials: "same-origin",
      cache: "no-store",
    });
    if (!resp.ok) {
      state.accountsEnabled = false;
      state.authUser = null;
      state.authLoaded = true;
      refreshAuthUi();
      return false;
    }
    const data = await resp.json();
    state.accountsEnabled = data?.accounts_enabled !== false;
    googleOauthEnabled = Boolean(state.accountsEnabled && data?.google_oauth_enabled);
    if (state.accountsEnabled && data && data.authenticated && data.user) {
      state.authUser = data.user;
      state.authLoaded = true;
      refreshAuthUi();
      if (typeof authCallbacks.onSessionApplied === "function") {
        authCallbacks.onSessionApplied(data, { isExplicitAuth: false });
      }
    } else {
      state.authUser = null;
      state.authLoaded = true;
      refreshAuthUi();
    }
    return state.accountsEnabled;
  } catch {
    state.accountsEnabled = false;
    state.authUser = null;
    state.authLoaded = true;
    refreshAuthUi();
    return false;
  }
}

export function syncAccountWatchlist(tickers) {
  if (!state.accountsEnabled || !state.authUser) return;
  const snapshot = Array.isArray(tickers) ? tickers.slice(0, 50) : [];
  if (watchlistSyncTimer) clearTimeout(watchlistSyncTimer);
  watchlistSyncTimer = setTimeout(() => {
    watchlistSyncTimer = null;
    if (!state.accountsEnabled || !state.authUser) return;
    fetch("/api/v1/auth/watchlist", {
      method: "PUT",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tickers: snapshot }),
    }).catch(() => {
      // Non-blocking background sync
    });
  }, 250);
}

export function syncAccountPreferences(patch) {
  if (!state.accountsEnabled || !state.authUser || !patch || typeof patch !== "object") return;
  fetch("/api/v1/auth/preferences", {
    method: "PUT",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  }).catch(() => {
    // Non-blocking background sync
  });
}

export function initAuth({ onSessionApplied = null, onSessionCleared = null, onBootstrapped = null } = {}) {
  authCallbacks = { onSessionApplied, onSessionCleared, onBootstrapped };

  $("auth-trigger-btn")?.addEventListener("click", () => openAuthModal("login"));
  $("auth-signup-btn")?.addEventListener("click", () => openAuthModal("register"));
  $("auth-modal-close-btn")?.addEventListener("click", closeAuthModal);
  $("auth-modal-backdrop")?.addEventListener("click", closeAuthModal);
  $("auth-tab-login")?.addEventListener("click", () => applyAuthMode("login"));
  $("auth-tab-register")?.addEventListener("click", () => applyAuthMode("register"));
  $("auth-google-btn")?.addEventListener("click", () => {
    if (authMode === "register") {
      const consent = $("auth-legal-consent");
      if (!consent || !consent.checked) {
        setFormError(t("auth.err_legal_consent"));
        consent?.focus();
        return;
      }
    }
    const nextPath = `${window.location.pathname || "/"}${window.location.search || ""}`;
    const qs = new URLSearchParams({
      next: nextPath,
      lang: state.lang || "en",
      theme: state.theme || "light",
    });
    if (authMode === "register") {
      qs.set("terms_accepted", "1");
    }
    window.location.assign(`/api/v1/auth/google/start?${qs.toString()}`);
  });
  $("auth-form")?.addEventListener("submit", handleAuthSubmit);
  $("auth-pwd-toggle")?.addEventListener("click", togglePasswordVisibility);
  $("auth-open-terms-btn")?.addEventListener("click", () => openLegalModal("terms"));
  $("auth-open-privacy-btn")?.addEventListener("click", () => openLegalModal("privacy"));
  $("auth-resend-verify-btn")?.addEventListener("click", handleResendVerification);
  $("auth-export-btn")?.addEventListener("click", handleExportAccountData);
  $("auth-delete-open-btn")?.addEventListener("click", openDeleteAccountModal);
  $("delete-account-close-btn")?.addEventListener("click", closeDeleteAccountModal);
  $("delete-account-cancel-btn")?.addEventListener("click", closeDeleteAccountModal);
  $("delete-account-backdrop")?.addEventListener("click", closeDeleteAccountModal);
  $("delete-account-form")?.addEventListener("submit", handleDeleteAccountSubmit);
  $("auth-logout-btn")?.addEventListener("click", handleLogout);
  $("auth-logout-all-btn")?.addEventListener("click", handleLogoutAll);
  $("auth-change-pwd-open-btn")?.addEventListener("click", openChangePasswordModal);
  $("change-password-close-btn")?.addEventListener("click", closeChangePasswordModal);
  $("change-password-cancel-btn")?.addEventListener("click", closeChangePasswordModal);
  $("change-password-backdrop")?.addEventListener("click", closeChangePasswordModal);
  $("change-password-form")?.addEventListener("submit", handleChangePasswordSubmit);
  $("auth-forgot-open-btn")?.addEventListener("click", () => openPasswordResetModal("forgot"));
  $("forgot-back-login-btn")?.addEventListener("click", () => {
    closePasswordResetModal();
    openAuthModal("login");
  });
  $("password-reset-close-btn")?.addEventListener("click", closePasswordResetModal);
  $("password-reset-backdrop")?.addEventListener("click", closePasswordResetModal);
  $("forgot-password-form")?.addEventListener("submit", handleForgotPasswordSubmit);
  $("reset-password-form")?.addEventListener("submit", handleResetPasswordSubmit);

  document.addEventListener("keydown", (evt) => {
    if (evt.key !== "Escape") return;
    if (isChangePasswordModalOpen()) {
      closeChangePasswordModal();
    } else if (isPasswordResetModalOpen()) {
      closePasswordResetModal();
    }
  });

  $("auth-user-btn")?.addEventListener("click", (evt) => {
    evt.stopPropagation();
    const menu = $("auth-user-menu");
    const btn = $("auth-user-btn");
    if (!menu || !btn) return;
    const isHidden = menu.classList.contains("hidden");
    menu.classList.toggle("hidden", !isHidden);
    btn.setAttribute("aria-expanded", isHidden ? "true" : "false");
  });

  document.addEventListener("click", (evt) => {
    const wrap = $("auth-user-wrap");
    if (wrap && !wrap.contains(evt.target)) {
      closeUserMenu();
    }
  });

  refreshAuthUi();
  bootstrapSession().then((accountsEnabled) => {
    if (typeof authCallbacks.onBootstrapped === "function") {
      authCallbacks.onBootstrapped(accountsEnabled);
    }
    if (accountsEnabled) {
      checkUrlVerifyEmailToken();
      checkUrlResetToken();
      checkUrlOauthResult();
    } else {
      // Silently strip stale auth callback/token params when accounts are disabled
      try {
        const url = new URL(window.location.href);
        let dirty = false;
        for (const key of ["verify_email", "reset_token", "auth_provider", "auth_error"]) {
          if (url.searchParams.has(key)) {
            url.searchParams.delete(key);
            dirty = true;
          }
        }
        if (dirty) {
          const cleanUrl = `${url.pathname}${url.search}${url.hash}`;
          window.history.replaceState(window.history.state, "", cleanUrl || "/");
        }
      } catch {
        // Ignore malformed URLs
      }
    }
  });
}
