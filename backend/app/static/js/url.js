/* Catalyst Terminal — Clean URL Deep-Link Parsing & History Sync */

import { SCREENER_DEFAULT_ASC_KEYS, VALID_LANGS, VALID_MACRO_ASSETS, VALID_MACRO_EVENTS, VALID_SCREENER_BEAT, VALID_SCREENER_CHGS, VALID_SCREENER_COUNTRIES, VALID_SCREENER_DRIFT, VALID_SCREENER_FILTERS, VALID_SCREENER_GROSS_MARGINS, VALID_SCREENER_IMPLIED, VALID_SCREENER_IV, VALID_SCREENER_MCAPS, VALID_SCREENER_NET_MARGINS, VALID_SCREENER_OP_MARGINS, VALID_SCREENER_PES, VALID_SCREENER_PRICES, VALID_SCREENER_PSS, VALID_SCREENER_SECTORS, VALID_SCREENER_SORT_KEYS, VALID_SCREENER_TRENDS, VALID_SCREENER_UNIVERSES, VALID_SCREENER_VIEWS, VALID_SCREENER_VOLS, VALID_SCREENER_WINDOWS, VALID_SCREENER_YOY, VALID_TABS, isValidCustomMacroAsset, isValidStrictTicker, isValidTickerSymbol } from "./constants.js";
import { $, state } from "./state.js";
import { isFiniteNum } from "./utils.js";

export function parseWatchParam(rawWatch) {
  if (!rawWatch) return [];
  const seen = new Set();
  const cleaned = [];
  for (const part of String(rawWatch).split(",")) {
    const sym = part.trim().toUpperCase();
    if (sym && isValidStrictTicker(sym) && !seen.has(sym)) {
      seen.add(sym);
      cleaned.push(sym);
      if (cleaned.length >= 20) break;
    }
  }
  return cleaned;
}

function safeDecodeSegment(raw) {
  try {
    return decodeURIComponent(String(raw || "")).trim();
  } catch {
    return String(raw || "").trim();
  }
}

function parsePathnameRoute(pathname) {
  const cleanPath = String(pathname || "/").replace(/\/+$/, "") || "/";
  const segs = cleanPath.split("/").filter(Boolean);
  if (!segs.length) return { pathTab: "", pathTicker: "", pathEvent: "" };

  const head = segs[0].toLowerCase();
  if (head === "earnings") {
    return {
      pathTab: "earnings",
      pathTicker: segs[1] ? safeDecodeSegment(segs[1]).toUpperCase() : "",
      pathEvent: "",
    };
  }
  if (head === "macro") {
    return {
      pathTab: "macro",
      pathTicker: "",
      pathEvent: segs[1] ? safeDecodeSegment(segs[1]).toUpperCase() : "",
    };
  }
  if (head === "radar" || head === "screener" || head === "calendar" || head === "watchlist") {
    return { pathTab: head, pathTicker: "", pathEvent: "" };
  }
  return { pathTab: "", pathTicker: "", pathEvent: "" };
}

// --- URL Deep-Linking & History Sync ---
export function parseUrlState(search = window.location.search, pathname = window.location.pathname) {
  const params = new URLSearchParams(search || "");
  const { pathTab, pathTicker, pathEvent } = parsePathnameRoute(pathname);

  const rawQueryTicker = (params.get("ticker") || "").trim().toUpperCase();
  const rawQueryTab = (params.get("tab") || "").trim().toLowerCase();
  const tab = VALID_TABS.has(pathTab)
    ? pathTab
    : VALID_TABS.has(rawQueryTab)
    ? rawQueryTab
    : pathTicker || rawQueryTicker
    ? "earnings"
    : "radar";

  const rawTicker = pathTicker || rawQueryTicker;
  const ticker = isValidTickerSymbol(rawTicker) ? rawTicker : "NVDA";

  const rawQuarters = parseInt(params.get("quarters") || "", 10);
  const quarters = Number.isInteger(rawQuarters) && rawQuarters >= 1 && rawQuarters <= 20 ? rawQuarters : 12;

  const rawEvent = pathEvent || (params.get("event") || "").trim().toUpperCase();
  const event = VALID_MACRO_EVENTS.has(rawEvent) ? rawEvent : "FOMC";

  const rawAsset = (params.get("asset") || "").trim().toUpperCase();
  const asset =
    VALID_MACRO_ASSETS.has(rawAsset) || isValidCustomMacroAsset(rawAsset) ? rawAsset : "SPY";

  const rawVixMin = (params.get("vix_min") || "").trim();
  const vixMin = rawVixMin !== "" && isFiniteNum(rawVixMin) && Number(rawVixMin) >= 0 ? rawVixMin : "";

  const rawVixMax = (params.get("vix_max") || "").trim();
  const vixMax = rawVixMax !== "" && isFiniteNum(rawVixMax) && Number(rawVixMax) >= 0 ? rawVixMax : "";

  const rawUniverse = (params.get("universe") || "").trim().toLowerCase();
  const universe = VALID_SCREENER_UNIVERSES.has(rawUniverse) ? rawUniverse : "all";

  const rawFilter = (params.get("filter") || "").trim().toLowerCase();
  const filter = VALID_SCREENER_FILTERS.has(rawFilter) ? rawFilter : "all";

  const rawSector = (params.get("sector") || "").trim();
  const sector = VALID_SCREENER_SECTORS.has(rawSector) ? rawSector : "";

  const rawCountry = (params.get("country") || "").trim();
  const country = VALID_SCREENER_COUNTRIES.has(rawCountry) ? rawCountry : "";

  const rawWindow = (params.get("window") || "").trim();
  const windowDays = VALID_SCREENER_WINDOWS.has(rawWindow) ? rawWindow : "";

  const rawMinImplied = (params.get("min_implied") || "").trim();
  const minImplied = VALID_SCREENER_IMPLIED.has(rawMinImplied) ? rawMinImplied : "";

  const rawMinBeat = (params.get("min_beat") || "").trim();
  const minBeat = VALID_SCREENER_BEAT.has(rawMinBeat) ? rawMinBeat : "";

  const rawMcap = (params.get("mcap") || "").trim();
  const mcap = VALID_SCREENER_MCAPS.has(rawMcap) ? rawMcap : "";

  const rawPrice = (params.get("price") || "").trim();
  const price = VALID_SCREENER_PRICES.has(rawPrice) ? rawPrice : "";

  const rawChg = (params.get("chg") || "").trim();
  const chg = VALID_SCREENER_CHGS.has(rawChg) ? rawChg : "";

  const rawVol = (params.get("vol") || "").trim();
  const vol = VALID_SCREENER_VOLS.has(rawVol) ? rawVol : "";

  const rawPe = (params.get("pe") || "").trim();
  const pe = VALID_SCREENER_PES.has(rawPe) ? rawPe : "";

  const rawPs = (params.get("ps") || "").trim();
  const ps = VALID_SCREENER_PSS.has(rawPs) ? rawPs : "";

  const rawYoy = (params.get("yoy") || "").trim();
  const yoy = VALID_SCREENER_YOY.has(rawYoy) ? rawYoy : "";

  const rawNetMargin = (params.get("nm") || "").trim();
  const netMargin = VALID_SCREENER_NET_MARGINS.has(rawNetMargin) ? rawNetMargin : "";

  const rawGrossMargin = (params.get("gm") || "").trim();
  const grossMargin = VALID_SCREENER_GROSS_MARGINS.has(rawGrossMargin) ? rawGrossMargin : "";

  const rawOpMargin = (params.get("om") || "").trim();
  const opMargin = VALID_SCREENER_OP_MARGINS.has(rawOpMargin) ? rawOpMargin : "";

  const rawTrend = (params.get("trend") || "").trim();
  const trend = VALID_SCREENER_TRENDS.has(rawTrend) ? rawTrend : "";

  const rawIv = (params.get("iv") || "").trim();
  const iv = VALID_SCREENER_IV.has(rawIv) ? rawIv : "";

  const rawDrift = (params.get("drift") || "").trim();
  const drift = VALID_SCREENER_DRIFT.has(rawDrift) ? rawDrift : "";

  const rawView = (params.get("view") || "").trim().toLowerCase();
  const view = VALID_SCREENER_VIEWS.has(rawView) ? rawView : "overview";

  const rawPage = parseInt(params.get("page") || "", 10);
  const page = Number.isInteger(rawPage) && rawPage >= 1 ? rawPage : 1;

  const rawSort = (params.get("sort") || "").trim();
  const defaultSort = universe === "catalyst" ? "days_until_earnings" : "market_cap_musd";
  const sort = VALID_SCREENER_SORT_KEYS.has(rawSort) ? rawSort : defaultSort;

  const rawDir = (params.get("dir") || "").trim().toLowerCase();
  const dir =
    rawDir === "asc" || rawDir === "desc"
      ? rawDir
      : SCREENER_DEFAULT_ASC_KEYS.has(sort)
      ? "asc"
      : "desc";

  const searchQ = (params.get("search") || params.get("q") || "").trim().toUpperCase().slice(0, 24);
  const watch = parseWatchParam(params.get("watch"));
  const rawLang = (params.get("lang") || "").trim().toLowerCase();
  const lang = VALID_LANGS.has(rawLang) ? rawLang : null;

  const rawCalMode = (params.get("cal_mode") || "").trim().toLowerCase();
  const calMode = rawCalMode === "month" || rawCalMode === "week" ? rawCalMode : "week";
  const rawCalFilter = (params.get("cal_filter") || "").trim().toLowerCase();
  const calFilter = ["all", "earnings", "macro", "watchlist"].includes(rawCalFilter) ? rawCalFilter : "all";
  const rawCalCap = params.get("cal_cap");
  const parsedCap = rawCalCap !== null && rawCalCap.trim() !== "" ? Number(rawCalCap) : NaN;
  const calCap = Number.isFinite(parsedCap) && parsedCap >= 0 ? parsedCap : 2000;
  const rawCalDate = (params.get("cal_date") || "").trim();
  const calDate = /^\d{4}-\d{2}-\d{2}$/.test(rawCalDate) ? rawCalDate : "";
  const rawWl = (params.get("wl") || "").trim();
  const wlId = /^[A-Za-z0-9_-]{1,64}$/.test(rawWl) ? rawWl : null;
  const rawRadarWin = (params.get("window") || "").trim();
  const radarWindow =
    tab === "radar" && ["0", "7", "14", "30", "60"].includes(rawRadarWin) ? Number(rawRadarWin) : 14;

  return {
    tab,
    ticker,
    quarters,
    event,
    asset,
    vixMin,
    vixMax,
    universe,
    filter,
    sector,
    country,
    mcap,
    price,
    chg,
    vol,
    pe,
    ps,
    windowDays,
    yoy,
    netMargin,
    grossMargin,
    opMargin,
    trend,
    minImplied,
    iv,
    minBeat,
    drift,
    view,
    page,
    sort,
    dir,
    search: searchQ,
    watch,
    lang,
    calMode,
    calFilter,
    calCap,
    calDate,
    wlId,
    radarWindow,
  };
}

export function buildUrlForState() {
  const params = new URLSearchParams();
  let path = `/earnings/${encodeURIComponent(state.ticker || "NVDA")}`;

  if (state.activeTab === "radar") {
    path = "/radar";
    if (state.radarWindowDays !== 14) {
      params.set("window", String(state.radarWindowDays));
    }
  } else if (state.activeTab === "macro") {
    const ev = VALID_MACRO_EVENTS.has(state.macroEvent) ? state.macroEvent : "FOMC";
    path = `/macro/${encodeURIComponent(ev)}`;
    if (state.macroAsset && state.macroAsset !== "SPY") {
      params.set("asset", state.macroAsset);
    }
    const vMin = ($("macro-vix-min") ? $("macro-vix-min").value : state.macroVixMin).trim();
    const vMax = ($("macro-vix-max") ? $("macro-vix-max").value : state.macroVixMax).trim();
    if (vMin !== "") params.set("vix_min", vMin);
    if (vMax !== "") params.set("vix_max", vMax);
  } else if (state.activeTab === "screener") {
    path = "/screener";
    if (state.screenerUniverse && state.screenerUniverse !== "all") {
      params.set("universe", state.screenerUniverse);
    }
    if (state.screenerFilter && state.screenerFilter !== "all") {
      params.set("filter", state.screenerFilter);
    }
    if (state.screenerSector) params.set("sector", state.screenerSector);
    if (state.screenerCountry) params.set("country", state.screenerCountry);
    if (state.screenerMcap) params.set("mcap", state.screenerMcap);
    if (state.screenerPrice) params.set("price", state.screenerPrice);
    if (state.screenerChg) params.set("chg", state.screenerChg);
    if (state.screenerVol) params.set("vol", state.screenerVol);
    if (state.screenerPe) params.set("pe", state.screenerPe);
    if (state.screenerPs) params.set("ps", state.screenerPs);
    if (state.screenerWindow) params.set("window", state.screenerWindow);
    if (state.screenerYoy) params.set("yoy", state.screenerYoy);
    if (state.screenerNetMargin) params.set("nm", state.screenerNetMargin);
    if (state.screenerGrossMargin) params.set("gm", state.screenerGrossMargin);
    if (state.screenerOpMargin) params.set("om", state.screenerOpMargin);
    if (state.screenerTrend) params.set("trend", state.screenerTrend);
    if (state.screenerMinImplied) params.set("min_implied", state.screenerMinImplied);
    if (state.screenerIv) params.set("iv", state.screenerIv);
    if (state.screenerMinBeat) params.set("min_beat", state.screenerMinBeat);
    if (state.screenerDrift) params.set("drift", state.screenerDrift);
    if (state.screenerView && state.screenerView !== "overview") {
      params.set("view", state.screenerView);
    }
    if (state.screenerPage && state.screenerPage > 1) {
      params.set("page", String(state.screenerPage));
    }
    const defaultSort = state.screenerUniverse === "catalyst" ? "days_until_earnings" : "market_cap_musd";
    const defaultDir = SCREENER_DEFAULT_ASC_KEYS.has(state.screenerSortKey) ? "asc" : "desc";
    if (state.screenerSortKey && state.screenerSortKey !== defaultSort) {
      params.set("sort", state.screenerSortKey);
    }
    if (state.screenerSortDir && state.screenerSortDir !== defaultDir) {
      params.set("dir", state.screenerSortDir);
    }
    if (state.quarters !== 12) {
      params.set("quarters", String(state.quarters));
    }
    if (state.screenerSearch) {
      params.set("search", state.screenerSearch);
    }
  } else if (state.activeTab === "calendar") {
    path = "/calendar";
    if (state.calendarMode && state.calendarMode !== "week") {
      params.set("cal_mode", state.calendarMode);
    }
    if (state.calendarFilter && state.calendarFilter !== "all") {
      params.set("cal_filter", state.calendarFilter);
    }
    if (state.calendarMinCap !== 2000 && Number.isFinite(Number(state.calendarMinCap))) {
      params.set("cal_cap", String(state.calendarMinCap));
    }
    if (state.calendarAnchorDate) {
      params.set("cal_date", state.calendarAnchorDate);
    }
  } else if (state.activeTab === "watchlist") {
    path = "/watchlist";
    if (state.authUser && state.activeWatchlistId) {
      params.set("wl", String(state.activeWatchlistId));
    }
    if (state.quarters !== 12) {
      params.set("quarters", String(state.quarters));
    }
  } else {
    const sym = isValidTickerSymbol(state.ticker) ? state.ticker : "NVDA";
    path = `/earnings/${encodeURIComponent(sym)}`;
    if (state.quarters !== 12) {
      params.set("quarters", String(state.quarters));
    }
  }

  if (state.lang && state.lang !== "en") {
    params.set("lang", state.lang);
  }
  const qs = params.toString();
  return qs ? `${path}?${qs}` : path;
}

export function getCanonicalShareUrl() {
  return `${window.location.origin}${buildUrlForState()}`;
}

export function syncUrlState(mode = "push") {
  if (!mode || !window.history || typeof window.history.pushState !== "function") return;
  if (mode === "replace") {
    const curParams = new URLSearchParams(window.location.search || "");
    if (curParams.has("reset_token") || curParams.has("verify_email") || curParams.has("auth_provider") || curParams.has("auth_error")) {
      return;
    }
  }
  const nextUrl = buildUrlForState();
  const currentUrl = `${window.location.pathname}${window.location.search}`;
  if (nextUrl === currentUrl) return;
  const snapshot = { tab: state.activeTab, ticker: state.ticker, quarters: state.quarters };
  if (mode === "replace") {
    window.history.replaceState(snapshot, "", nextUrl);
  } else {
    window.history.pushState(snapshot, "", nextUrl);
  }
}

export function setQuartersControl(quarters) {
  const sel = $("quarters-select");
  if (!sel) return;
  const valStr = String(quarters);
  const hasOpt = Array.from(sel.options).some((opt) => opt.value === valStr);
  if (hasOpt) {
    sel.value = valStr;
  }
}
