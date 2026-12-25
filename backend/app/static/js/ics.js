/* Catalyst Terminal — Client-Side RFC 5545 (.ics) Calendar Export Helper */

import { t } from "./i18n.js";
import { state } from "./state.js";
import { isFiniteNum, showToast } from "./utils.js";

const MACRO_DEFAULT_TIME_ET = {
  FOMC: [14, 0],
  CPI: [8, 30],
  NFP: [8, 30],
  PCE: [8, 30],
};

export function escapeIcsText(value) {
  return String(value ?? "")
    .replace(/\\/g, "\\\\")
    .replace(/\r\n/g, "\\n")
    .replace(/\r/g, "\\n")
    .replace(/\n/g, "\\n")
    .replace(/;/g, "\\;")
    .replace(/,/g, "\\,");
}

export function foldIcsLine(line, maxLen = 75) {
  const str = String(line ?? "");
  if (str.length <= maxLen) return str;
  const out = [];
  let i = 0;
  let limit = maxLen;
  while (i < str.length) {
    const chunk = str.slice(i, i + limit);
    out.push(out.length === 0 ? chunk : ` ${chunk}`);
    i += limit;
    limit = maxLen - 1;
  }
  return out.join("\r\n");
}

function pad2(n) {
  return String(n).padStart(2, "0");
}

function formatUtcStamp(dateObj) {
  return (
    `${dateObj.getUTCFullYear()}${pad2(dateObj.getUTCMonth() + 1)}${pad2(dateObj.getUTCDate())}` +
    `T${pad2(dateObj.getUTCHours())}${pad2(dateObj.getUTCMinutes())}${pad2(dateObj.getUTCSeconds())}Z`
  );
}

function nextIsoDay(isoDate) {
  const [y, m, d] = String(isoDate).slice(0, 10).split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d + 1));
  return `${dt.getUTCFullYear()}${pad2(dt.getUTCMonth() + 1)}${pad2(dt.getUTCDate())}`;
}

function nyWallTimeToUtcDate(isoDate, hour, minute) {
  const [y, m, d] = String(isoDate).slice(0, 10).split("-").map(Number);
  let utcMs = Date.UTC(y, m - 1, d, hour + 5, minute, 0);
  try {
    const fmt = new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
    const parts = Object.fromEntries(fmt.formatToParts(new Date(utcMs)).map((p) => [p.type, p.value]));
    const nyH = Number(parts.hour) % 24;
    const nyM = Number(parts.minute);
    const nyMs = Date.UTC(Number(parts.year), Number(parts.month) - 1, Number(parts.day), nyH, nyM, 0);
    const targetMs = Date.UTC(y, m - 1, d, hour, minute, 0);
    utcMs += targetMs - nyMs;
  } catch {
    // Fallback to EST (-05:00)
  }
  return new Date(utcMs);
}

function parseReleaseTimeEt(rawTime, fallbackPair) {
  const m = String(rawTime || "").trim().match(/^(\d{1,2}):(\d{2})/);
  if (m) {
    const h = Number(m[1]);
    const min = Number(m[2]);
    if (h >= 0 && h <= 23 && min >= 0 && min <= 59) return [h, min];
  }
  return fallbackPair || [8, 30];
}

export function buildEarningsIcsEvent({
  ticker,
  companyName = "",
  earningsDate,
  session = "TBD",
  impliedMovePct = null,
  valuationVsHistory = null,
  avgRealizedMovePct = null,
  epsEstimate = null,
  origin = window.location.origin,
}) {
  const sym = String(ticker || "").trim().toUpperCase();
  const iso = String(earningsDate || "").trim().slice(0, 10);
  if (!sym || !/^\d{4}-\d{2}-\d{2}$/.test(iso)) return null;

  const sess = ["BMO", "AMC"].includes(String(session || "").toUpperCase())
    ? String(session).toUpperCase()
    : "TBD";
  const compact = iso.replaceAll("-", "");
  const pageUrl = `${String(origin || "").replace(/\/+$/, "")}/earnings/${encodeURIComponent(sym)}`;

  let dtstartLine;
  let dtendLine;
  let sessDesc;
  if (sess === "BMO") {
    const startUtc = nyWallTimeToUtcDate(iso, 8, 0);
    const endUtc = new Date(startUtc.getTime() + 30 * 60000);
    dtstartLine = `DTSTART:${formatUtcStamp(startUtc)}`;
    dtendLine = `DTEND:${formatUtcStamp(endUtc)}`;
    sessDesc = "Before Market Open (08:00 ET)";
  } else if (sess === "AMC") {
    const startUtc = nyWallTimeToUtcDate(iso, 16, 5);
    const endUtc = new Date(startUtc.getTime() + 30 * 60000);
    dtstartLine = `DTSTART:${formatUtcStamp(startUtc)}`;
    dtendLine = `DTEND:${formatUtcStamp(endUtc)}`;
    sessDesc = "After Market Close (16:05 ET)";
  } else {
    dtstartLine = `DTSTART;VALUE=DATE:${compact}`;
    dtendLine = `DTEND;VALUE=DATE:${nextIsoDay(iso)}`;
    sessDesc = "Release time TBD";
  }

  const cleanCompany = String(companyName || "").trim();
  const summary = cleanCompany
    ? `${sym} (${cleanCompany}) Earnings Release (${sess})`
    : `${sym} Earnings Release (${sess})`;

  const descParts = [`Scheduled ${sym} earnings release — ${sessDesc}.`];
  if (isFiniteNum(impliedMovePct)) {
    let impNote = `Options Implied Move: ±${Math.abs(Number(impliedMovePct)).toFixed(2)}%`;
    if (valuationVsHistory && valuationVsHistory !== "N/A") {
      impNote += ` (${valuationVsHistory}`;
      if (isFiniteNum(avgRealizedMovePct)) {
        impNote += ` vs ±${Math.abs(Number(avgRealizedMovePct)).toFixed(2)}% historical avg`;
      }
      impNote += ")";
    }
    descParts.push(impNote);
  } else if (isFiniteNum(avgRealizedMovePct)) {
    descParts.push(`Historical Avg Realized Move: ±${Math.abs(Number(avgRealizedMovePct)).toFixed(2)}%`);
  }
  if (isFiniteNum(epsEstimate)) {
    descParts.push(`Consensus EPS Estimate: $${Number(epsEstimate).toFixed(2)}`);
  }
  descParts.push(`Full Earnings Memory & Options Greeks: ${pageUrl}`);

  return {
    uid: `colure-earnings-${sym}-${compact}@colureterminal.com`,
    dtstartLine,
    dtendLine,
    summary,
    description: descParts.join("\n"),
    url: pageUrl,
    categories: "EARNINGS,FINANCE,COLURE",
  };
}

export function buildMacroIcsEvent({
  eventType,
  eventName = "",
  eventDate,
  releaseTimeEt = "",
  origin = window.location.origin,
}) {
  const ev = String(eventType || "").trim().toUpperCase();
  const iso = String(eventDate || "").trim().slice(0, 10);
  if (!ev || !/^\d{4}-\d{2}-\d{2}$/.test(iso)) return null;

  const compact = iso.replaceAll("-", "");
  const [hour, minute] = parseReleaseTimeEt(releaseTimeEt, MACRO_DEFAULT_TIME_ET[ev] || [8, 30]);
  const startUtc = nyWallTimeToUtcDate(iso, hour, minute);
  const endUtc = new Date(startUtc.getTime() + 30 * 60000);
  const pageUrl = `${String(origin || "").replace(/\/+$/, "")}/macro/${encodeURIComponent(ev)}`;
  const title = eventName && String(eventName).trim() ? `${ev} — ${String(eventName).trim()}` : `${ev} Macro Release`;
  const timeStr = `${pad2(hour)}:${pad2(minute)} ET`;

  return {
    uid: `colure-macro-${ev}-${compact}@colureterminal.com`,
    dtstartLine: `DTSTART:${formatUtcStamp(startUtc)}`,
    dtendLine: `DTEND:${formatUtcStamp(endUtc)}`,
    summary: title,
    description: `Scheduled US macroeconomic catalyst release (${timeStr}).\nHistorical asset reaction study: ${pageUrl}`,
    url: pageUrl,
    categories: "MACRO,FINANCE,COLURE",
  };
}

export function buildIcsCalendar(events, calName = "Colure Catalyst Calendar") {
  const stamp = formatUtcStamp(new Date());
  const lines = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//Colure//Earnings & Macro Catalyst Calendar//EN",
    "CALSCALE:GREGORIAN",
    "METHOD:PUBLISH",
    `X-WR-CALNAME:${escapeIcsText(calName)}`,
  ];

  for (const ev of events) {
    if (!ev) continue;
    lines.push("BEGIN:VEVENT");
    lines.push(`UID:${ev.uid}`);
    lines.push(`DTSTAMP:${stamp}`);
    lines.push(ev.dtstartLine);
    lines.push(ev.dtendLine);
    lines.push(`SUMMARY:${escapeIcsText(ev.summary)}`);
    lines.push(`DESCRIPTION:${escapeIcsText(ev.description)}`);
    if (ev.url) lines.push(`URL:${ev.url}`);
    if (ev.categories) lines.push(`CATEGORIES:${ev.categories}`);
    lines.push("END:VEVENT");
  }

  lines.push("END:VCALENDAR");
  return `${lines.map((l) => foldIcsLine(l)).join("\r\n")}\r\n`;
}

export function downloadIcsFile(filename, icsContent) {
  const blob = new Blob([icsContent], { type: "text/calendar;charset=utf-8" });
  const blobUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = blobUrl;
  link.download = filename;
  link.style.display = "none";
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  setTimeout(() => URL.revokeObjectURL(blobUrl), 1500);
}

export function resolveReportNextEarnings(report) {
  if (!report || !report.ticker) return null;
  const sym = String(report.ticker).trim().toUpperCase();
  const opt = report.options_implied || null;
  const upcomingMatch = Array.isArray(state.upcomingItems)
    ? state.upcomingItems.find((it) => String(it.ticker || "").toUpperCase() === sym && /^\d{4}-\d{2}-\d{2}$/.test(String(it.earnings_date || "").slice(0, 10)))
    : null;

  const rawDate =
    (opt && opt.next_earnings_date && /^\d{4}-\d{2}-\d{2}$/.test(String(opt.next_earnings_date).slice(0, 10))
      ? String(opt.next_earnings_date).slice(0, 10)
      : "") ||
    (upcomingMatch ? String(upcomingMatch.earnings_date).slice(0, 10) : "");

  if (!rawDate) return null;
  return {
    earningsDate: rawDate,
    session: (upcomingMatch && upcomingMatch.session) || "TBD",
    epsEstimate: upcomingMatch ? upcomingMatch.eps_estimate : null,
  };
}

export function exportEarningsHeroIcs(report) {
  const sched = resolveReportNextEarnings(report);
  if (!report || !sched) {
    showToast(t("ics.toast_no_date"), "info");
    return false;
  }

  const opt = report.options_implied || null;
  const sum = report.summary || {};
  const imp =
    opt && isFiniteNum(opt.pure_earnings_implied_move_pct)
      ? Number(opt.pure_earnings_implied_move_pct)
      : opt && isFiniteNum(opt.total_expiry_implied_move_pct)
      ? Number(opt.total_expiry_implied_move_pct)
      : null;

  const ev = buildEarningsIcsEvent({
    ticker: report.ticker,
    companyName: report.company_name || "",
    earningsDate: sched.earningsDate,
    session: sched.session,
    impliedMovePct: imp,
    valuationVsHistory: opt ? opt.valuation_vs_history : null,
    avgRealizedMovePct: sum.avg_realized_move_pct,
    epsEstimate: sched.epsEstimate,
  });
  if (!ev) {
    showToast(t("ics.toast_no_date"), "info");
    return false;
  }

  const sym = String(report.ticker).replace(/[^A-Za-z0-9._-]/g, "");
  const ics = buildIcsCalendar([ev], `Colure Earnings — ${sym}`);
  downloadIcsFile(`${sym}_earnings_${sched.earningsDate}.ics`, ics);
  showToast(t("ics.toast_downloaded_single", { label: sym }), "success");
  return true;
}

export function exportCalendarEventIcs(kind, item, isoDate) {
  if (!item) return false;
  if (kind === "macro") {
    const evType = String(item.event_type || item.event || "MACRO").toUpperCase();
    const evDate = String(item.event_date || item.date || isoDate || "").slice(0, 10);
    const ev = buildMacroIcsEvent({
      eventType: evType,
      eventName: item.event_name || "",
      eventDate: evDate,
      releaseTimeEt: item.release_time_et || "",
    });
    if (!ev) {
      showToast(t("ics.toast_no_date"), "info");
      return false;
    }
    const ics = buildIcsCalendar([ev], `Colure Macro — ${evType}`);
    downloadIcsFile(`${evType}_macro_${evDate}.ics`, ics);
    showToast(t("ics.toast_downloaded_single", { label: evType }), "success");
    return true;
  }

  const sym = String(item.ticker || "").trim().toUpperCase();
  const earnDate = String(item.earnings_date || isoDate || "").slice(0, 10);
  const ev = buildEarningsIcsEvent({
    ticker: sym,
    companyName: item.company_name || "",
    earningsDate: earnDate,
    session: item.session || "TBD",
    epsEstimate: item.eps_estimate,
  });
  if (!ev) {
    showToast(t("ics.toast_no_date"), "info");
    return false;
  }
  const safeSym = sym.replace(/[^A-Za-z0-9._-]/g, "");
  const ics = buildIcsCalendar([ev], `Colure Earnings — ${safeSym}`);
  downloadIcsFile(`${safeSym}_earnings_${earnDate}.ics`, ics);
  showToast(t("ics.toast_downloaded_single", { label: safeSym }), "success");
  return true;
}

export function exportWatchlistIcs(summary, maxDays = 90) {
  const items = summary && Array.isArray(summary.items) ? summary.items : [];
  const upcoming = items.filter(
    (it) =>
      it &&
      /^\d{4}-\d{2}-\d{2}$/.test(String(it.next_earnings_date || "").slice(0, 10)) &&
      isFiniteNum(it.days_until_earnings) &&
      Number(it.days_until_earnings) >= 0 &&
      Number(it.days_until_earnings) <= maxDays
  );

  if (!upcoming.length) {
    showToast(t("ics.toast_watchlist_empty", { days: maxDays }), "info");
    return false;
  }

  const events = upcoming
    .map((it) =>
      buildEarningsIcsEvent({
        ticker: it.ticker,
        companyName: it.company_name || "",
        earningsDate: it.next_earnings_date,
        session: it.next_earnings_session || "TBD",
        impliedMovePct: it.implied_move_pct,
        avgRealizedMovePct: it.avg_realized_move_pct,
      })
    )
    .filter(Boolean);

  if (!events.length) {
    showToast(t("ics.toast_watchlist_empty", { days: maxDays }), "info");
    return false;
  }

  const rawName = (summary && summary.watchlist && summary.watchlist.name) || "watchlist";
  const slug = String(rawName)
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "") || "watchlist";

  const ics = buildIcsCalendar(events, `Colure Watchlist (${rawName})`);
  downloadIcsFile(`colure_${slug}_earnings_${maxDays}d.ics`, ics);
  showToast(t("ics.toast_watchlist_exported", { count: events.length, days: maxDays }), "success");
  return true;
}
