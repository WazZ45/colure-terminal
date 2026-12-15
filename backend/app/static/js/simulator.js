/* Catalyst Terminal — Post-Earnings IV Crush & ATM Straddle Black-Scholes Simulator */

import { SIM_RISK_FREE_RATE } from "./constants.js";
import { t } from "./i18n.js";
import { $, state } from "./state.js";
import { fmtDollarSigned, fmtSigned, isFiniteNum, signClass } from "./utils.js";

// --- Client-Side European Black-Scholes IV Crush & Straddle Simulator ---
export function normCdf(x) {
  const sign = x < 0 ? -1 : 1;
  const z = Math.abs(x) / Math.SQRT2;
  const t = 1 / (1 + 0.3275911 * z);
  const y =
    1 -
    (((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t) *
      Math.exp(-z * z);
  return 0.5 * (1 + sign * y);
}

export function bsOptionPrices(S, K, T, r, sigma) {
  if (S <= 0 || K <= 0) return { call: 0, put: 0 };
  if (T <= 0 || sigma <= 0) {
    return { call: Math.max(0, S - K), put: Math.max(0, K - S) };
  }
  const sqrtT = Math.sqrt(T);
  const volSqrtT = sigma * sqrtT;
  const d1 = (Math.log(S / K) + (r + 0.5 * sigma * sigma) * T) / volSqrtT;
  const d2 = d1 - volSqrtT;
  const discK = K * Math.exp(-r * T);
  const call = Math.max(0, S * normCdf(d1) - discK * normCdf(d2));
  const put = Math.max(0, discK * normCdf(-d2) - S * normCdf(-d1));
  return { call, put };
}

export function initScenarioSimulator(opt, fallbackSpot) {
  const simEl = $("iv-simulator");
  if (!simEl) return;

  const g = opt && opt.atm_greeks ? opt.atm_greeks : null;
  const spot = isFiniteNum(opt && opt.spot_price)
    ? Number(opt.spot_price)
    : isFiniteNum(fallbackSpot)
    ? Number(fallbackSpot)
    : 0;
  const strike = isFiniteNum(opt && opt.atm_strike) ? Number(opt.atm_strike) : spot;
  const iv = isFiniteNum(opt && opt.post_earnings_atm_iv) ? Number(opt.post_earnings_atm_iv) : 0;
  const dteDays = isFiniteNum(opt && opt.dte_days) ? Math.max(1, Number(opt.dte_days)) : 1;

  if (!g || !g.call || !g.put || spot <= 0 || strike <= 0 || iv <= 0) {
    state.simParams = null;
    simEl.classList.add("hidden");
    return;
  }

  const callEntry =
    isFiniteNum(opt.call_mid) && Number(opt.call_mid) > 0
      ? Number(opt.call_mid)
      : isFiniteNum(g.call.price)
      ? Number(g.call.price)
      : 0;
  const putEntry =
    isFiniteNum(opt.put_mid) && Number(opt.put_mid) > 0
      ? Number(opt.put_mid)
      : isFiniteNum(g.put.price)
      ? Number(g.put.price)
      : 0;
  const straddleEntry =
    isFiniteNum(opt.straddle_price) && Number(opt.straddle_price) > 0
      ? Number(opt.straddle_price)
      : callEntry + putEntry;

  if (callEntry <= 0 || putEntry <= 0 || straddleEntry <= 0) {
    state.simParams = null;
    simEl.classList.add("hidden");
    return;
  }

  state.simParams = { spot, strike, iv, dteDays, callEntry, putEntry, straddleEntry };

  const spotSlider = $("sim-spot-slider");
  const ivSlider = $("sim-iv-slider");
  if (spotSlider) spotSlider.value = "0";
  if (ivSlider) ivSlider.value = "-35";

  simEl.classList.remove("hidden");
  updateScenarioSimulator();
}

export function updateScenarioSimulator() {
  const p = state.simParams;
  if (!p) return;

  const spotSlider = $("sim-spot-slider");
  const ivSlider = $("sim-iv-slider");
  if (!spotSlider || !ivSlider) return;

  const spotMovePct = Number(spotSlider.value) || 0;
  const ivCrushPct = Number(ivSlider.value) || 0;

  const postSpot = p.spot * (1 + spotMovePct / 100);
  const postIv = Math.max(0.01, p.iv * (1 + ivCrushPct / 100));
  const postDte = Math.max(p.dteDays - 1, 1);
  const T = postDte / 365;

  const post = bsOptionPrices(postSpot, p.strike, T, SIM_RISK_FREE_RATE, postIv);
  const straddlePost = post.call + post.put;

  const callPnl = post.call - p.callEntry;
  const putPnl = post.put - p.putEntry;
  const straddlePnl = straddlePost - p.straddleEntry;

  const callRet = (callPnl / p.callEntry) * 100;
  const putRet = (putPnl / p.putEntry) * 100;
  const straddleRet = (straddlePnl / p.straddleEntry) * 100;

  const spotBadge = $("sim-spot-badge");
  if (spotBadge) {
    spotBadge.textContent = `${spotMovePct >= 0 ? "+" : ""}${spotMovePct.toFixed(1)}%`;
    spotBadge.className = `sim-badge mono ${spotMovePct > 0 ? "pos" : spotMovePct < 0 ? "neg" : ""}`;
  }

  const ivBadge = $("sim-iv-badge");
  if (ivBadge) {
    ivBadge.textContent = `${ivCrushPct}%`;
  }

  const metaEl = $("sim-params-meta");
  if (metaEl) {
    metaEl.textContent = t("sim.params_meta", {
      spot: postSpot.toFixed(2),
      iv: (postIv * 100).toFixed(1),
      dte: postDte,
    });
  }

  const setRow = (prefix, price, pnl, ret) => {
    const tileEl = $(`sim-tile-${prefix}`);
    const priceEl = $(`sim-${prefix}-price`);
    const pnlEl = $(`sim-${prefix}-pnl`);
    const retEl = $(`sim-${prefix}-ret`);
    const cls = signClass(pnl);
    if (tileEl) {
      tileEl.classList.toggle("is-pos", cls === "pos");
      tileEl.classList.toggle("is-neg", cls === "neg");
    }
    if (priceEl) priceEl.textContent = `$${price.toFixed(2)}`;
    if (pnlEl) {
      pnlEl.textContent = fmtDollarSigned(pnl, 2);
      pnlEl.className = `sim-tile-pnl mono ${cls}`;
    }
    if (retEl) {
      retEl.textContent = fmtSigned(ret, 1);
      retEl.className = `sim-tile-ret mono ${cls}`;
    }
  };

  setRow("call", post.call, callPnl, callRet);
  setRow("put", post.put, putPnl, putRet);
  setRow("straddle", straddlePost, straddlePnl, straddleRet);

  // Tactile slider track fill percentage
  const spotFillPct = ((spotMovePct - Number(spotSlider.min || -15)) / (Number(spotSlider.max || 15) - Number(spotSlider.min || -15))) * 100;
  const ivFillPct = ((ivCrushPct - Number(ivSlider.min || -60)) / (Number(ivSlider.max || 0) - Number(ivSlider.min || -60))) * 100;
  spotSlider.style.setProperty("--fill-pct", `${Math.max(0, Math.min(100, spotFillPct)).toFixed(1)}%`);
  ivSlider.style.setProperty("--fill-pct", `${Math.max(0, Math.min(100, ivFillPct)).toFixed(1)}%`);

  const beEl = $("sim-breakeven-val");
  const beMarker = $("sim-be-marker");
  const beLowLbl = $("sim-be-low-lbl");
  const beHighLbl = $("sim-be-high-lbl");
  const beDown = Math.max(0, p.strike - p.straddleEntry);
  const beUp = p.strike + p.straddleEntry;
  const bePct = (p.straddleEntry / p.spot) * 100;
  if (beEl) {
    beEl.textContent = `$${beDown.toFixed(2)} — $${beUp.toFixed(2)} (±${bePct.toFixed(1)}%)`;
  }
  if (beLowLbl) beLowLbl.textContent = `$${beDown.toFixed(2)}`;
  if (beHighLbl) beHighLbl.textContent = `$${beUp.toFixed(2)}`;
  if (beMarker) {
    const span = Math.max(0.01, (beUp - beDown) * 1.6);
    const minPx = p.strike - span / 2;
    const posPct = Math.max(4, Math.min(96, ((postSpot - minPx) / span) * 100));
    beMarker.style.left = `${posPct.toFixed(1)}%`;
    const isProfitable = postSpot <= beDown || postSpot >= beUp;
    beMarker.classList.toggle("is-profit", isProfitable);
  }
}
