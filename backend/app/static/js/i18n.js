/* Catalyst Terminal — Bilingual EN/TR Internationalization (i18n) Engine */

import { LANG_STORAGE_KEY, VALID_LANGS } from "./constants.js";
import { $, state } from "./state.js";

const MONTHS = {
  en: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
  tr: ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"],
};

export const MESSAGES = {
  en: {
    "page.title": "Catalyst Terminal — Institutional Earnings & Macro Analytics",

    // Topbar & Search
    "search.placeholder": "Ticker or company...",
    "search.aria": "Universal ticker search",
    "search.kbd_title": "Press / to focus search",
    "search.go": "Go",
    "nav.aria": "Analytics Workspace",
    "tab.earnings": "Earnings Memory",
    "tab.earnings_title": "Earnings Memory (1)",
    "tab.macro": "Macro Catalysts",
    "tab.macro_title": "Macro Catalysts (2)",
    "tab.screener": "Screener",
    "tab.screener_title": "Screener (3)",
    "topbar.preview_card": "Preview Card",
    "topbar.export_png": "Export PNG",
    "topbar.download_png_title": "Download PNG Card",
    "topbar.preview_earnings_title": "Preview Earnings Memory PNG Card",
    "topbar.screener_png_disabled": "Open a ticker or macro study to export PNG Card",
    "topbar.screener_preview_disabled": "Open a ticker or macro study to preview PNG Card",
    "topbar.macro_png_title": "Download {event} · {asset} Macro PNG Card",
    "topbar.macro_preview_title": "Preview {event} · {asset} Macro PNG Card",
    "topbar.exporting": "Exporting...",
    "lang.toggle_aria": "Language switcher",
    "lang.en_title": "Switch interface to English",
    "lang.tr_title": "Arayüzü Türkçeye çevir",
    "theme.to_dark": "Switch to Obsidian Dark theme",
    "theme.to_light": "Switch to Daylight Light theme",
    "theme.aria": "Toggle color theme",
    "ribbon.aria": "Featured US leaders",
    "ribbon.label": "LEADERS",
    "cmd.placeholder": "Jump to any stock, macro event, or action...",
    "cmd.aria": "Command palette",
    "cmd.group.tickers": "STOCKS & EARNINGS",
    "cmd.group.macro": "MACRO CATALYSTS",
    "cmd.group.actions": "QUICK ACTIONS",
    "cmd.empty": "No matching symbols or commands.",
    "cmd.hint": "↑↓ Navigate · Enter Open · Esc Close",
    "cmd.open_macro": "Open Macro Catalysts",
    "cmd.open_screener": "Open 5,700+ US Stock Screener",
    "cmd.toggle_theme": "Switch Daylight / Obsidian Theme",
    "cmd.toggle_lang": "Switch Language (EN / TR)",
    "earnings.range.title": "Expected Post-Earnings Range",
    "earnings.range.unavail": "Expected range unavailable — options chain missing",
    "earnings.range.downside": "Downside Bound (-1σ)",
    "earnings.range.spot": "Current Spot",
    "earnings.range.upside": "Upside Bound (+1σ)",
    "earnings.range.band_meta": "Options-Implied ±{imp}% Range (±${delta})",
    "earnings.verdict.rich": "Options Priced Rich · ±{imp}% Implied vs ±{avg}% Avg",
    "earnings.verdict.cheap": "Options Priced Cheap · ±{imp}% Implied vs ±{avg}% Avg",
    "earnings.verdict.fair": "Options Fairly Priced · ±{imp}% Implied vs ±{avg}% Avg",
    "earnings.verdict.neutral": "{q}Q Event Study · ±{avg}% Avg Historical Move",
    "earnings.ring.days": "{d}D",
    "earnings.ring.today": "TODAY",
    "earnings.ring.tbd": "TBD",
    "sim.be_spot_label": "Sim Spot",

    // Market Clock & Health
    "market.open": "US OPEN",
    "market.pre": "PRE-MKT",
    "market.after": "AFTER-HRS",
    "market.pause": "PAUSE",
    "market.overnight": "OVERNIGHT",
    "market.closed": "CLOSED",
    "market.offline": "OFFLINE",
    "market.fallback": "US MKT",
    "market.desc.open": "Regular Session (09:30–16:00 ET)",
    "market.desc.pre": "Pre-Market (04:00–09:30 ET)",
    "market.desc.after": "After-Hours (16:00–20:00 ET)",
    "market.desc.pause": "Daily 23/5 Maintenance Pause (20:00–21:00 ET)",
    "market.desc.overnight": "23/5 Overnight Session (21:00–04:00 ET)",
    "market.desc.closed": "Weekend Closed (Reopens Sun 21:00 ET)",
    "market.desc.fallback": "US Eastern Time",
    "market.api_online": "Data feed connected",
    "market.api_offline": "Data feed offline — retrying",

    // Left Rail — Quick Watch & Upcoming
    "rail.quick_watch": "Quick Watch",
    "rail.watch_hint": "Saved locally in this browser — share link to sync across devices",
    "rail.pinned_badge_title": "Pinned custom tickers",
    "rail.share": "Share",
    "rail.share_title": "Copy shareable Quick Watch link to sync across devices",
    "rail.copied": "Copied",
    "rail.failed": "Failed",
    "rail.upcoming_catalysts": "Upcoming Catalysts",
    "rail.upcoming_window": "{days}D window",
    "rail.upcoming_syncing": "{days}D · Syncing ET...",
    "rail.upcoming_meta": "{days}D · {count} tracked · ET",
    "rail.upcoming_unavail": "{days}D · Unavailable",
    "rail.upcoming_refresh_title": "Refresh upcoming calendar (US Eastern Time)",
    "rail.col.ticker": "TICKER",
    "rail.col.date": "DATE",
    "rail.col.left": "LEFT",
    "rail.col.left_title": "Days remaining (US Eastern Time)",
    "rail.col.event": "EVENT",
    "rail.empty_earnings": "No scheduled earnings in window.",
    "rail.unavail_earnings": "Upcoming calendar temporarily unavailable.",
    "rail.unavail_macro": "Upcoming macro calendar temporarily unavailable.",
    "rail.pinned_suffix": "(Pinned)",
    "rail.unpin_title": "Unpin {sym}",
    "rail.window.30": "30D",
    "rail.window.60": "60D",
    "rail.window.90": "90D",
    "rail.window.next": "Next",

    // Common Buttons & States
    "common.retry": "Retry",
    "common.refresh": "Refresh",
    "common.refresh_title": "Bypass cache and fetch fresh data",
    "common.reset": "Reset",
    "common.close": "Close",
    "common.apply": "Apply",
    "common.export_csv": "Export CSV",
    "common.live": "LIVE",
    "common.cached": "CACHED",
    "common.stale": "STALE",
    "common.stale_title": "Cached report has passed TTL",
    "common.na": "N/A",
    "common.tbd": "TBD",
    "common.q_suffix": "Q",
    "common.dte": "DTE",
    "common.q_opt.4": "4Q",
    "common.q_opt.8": "8Q",
    "common.q_opt.12": "12Q",
    "common.q_opt.16": "16Q",
    "common.q_opt.20": "20Q",
    "common.today": "TODAY",
    "common.past": "PAST",
    "common.days_short": "{d}d",
    "common.as_of": "As of {date}",
    "common.details": "Details",
    "common.hide": "Hide",
    "common.watch": "Watch",
    "common.watching": "Watching",
    "common.watch_pin": "Pin {sym} to Quick Watch",
    "common.watch_unpin": "Unpin {sym} from Quick Watch",
    "common.watch_title": "Pin or unpin ticker in Quick Watch",
    "common.dismiss": "Dismiss notification",

    // Accessibility Labels
    "aria.upcoming_refresh": "Refresh upcoming calendar",
    "aria.upcoming_window": "Upcoming window days",
    "aria.upcoming_toggle": "Toggle upcoming catalysts",
    "aria.macro_window": "Macro upcoming window",
    "aria.macro_toggle": "Toggle upcoming macro calendar",
    "aria.quarters_select": "Quarters to analyze",
    "aria.quarters_title": "Number of historical quarters",
    "aria.chart_metric": "Chart metric selector",
    "aria.sim_spot": "Simulated post-earnings spot move percentage",
    "aria.sim_iv": "Simulated post-earnings implied volatility crush percentage",
    "aria.macro_custom": "Custom macro asset ticker",
    "aria.vix_min": "Prior VIX minimum",
    "aria.vix_max": "Prior VIX maximum",
    "aria.screener_universe": "Screener stock universe",
    "aria.screener_search": "Filter screener by ticker symbol",
    "aria.screener_views": "Screener table views",
    "aria.rows_per_page": "Rows per page",
    "aria.close_preview": "Close preview",
    "aria.notifications": "Notifications",

    // Earnings Workspace
    "earnings.err_title": "Unable to Load Earnings Study",
    "earnings.err_desc": "Could not retrieve earnings analytics right now. Please try again.",
    "earnings.err_for_ticker": "Unable to load earnings analytics for {ticker}. {detail}",
    "earnings.loading_sr": "Loading earnings event study and ATM Greeks",
    "earnings.loading_ticker": "Loading {ticker} earnings event study & ATM Greeks...",
    "earnings.loading_q": "Loading {q}Q...",
    "earnings.next_label": "NEXT EARNINGS: {date}",
    "earnings.study_sub": "{q}Q BMO/AMC Study",
    "earnings.kpi.implied": "Implied Move",
    "earnings.kpi.pure_implied": "Pure Implied Move",
    "earnings.kpi.expiry_implied": "Expiry Implied Move",
    "earnings.kpi.options_unavail": "Options chain unavailable",
    "earnings.kpi.realized": "Avg / Med Realized",
    "earnings.kpi.median": "Median {val}",
    "earnings.kpi.exceed": "Exceedance Rate",
    "earnings.kpi.exceed_sub_default": "Realized > implied",
    "earnings.kpi.exceed_sub": "Beat ±{val}% implied",
    "earnings.kpi.no_implied": "No implied benchmark",
    "earnings.kpi.iv": "Expiry & BS ATM IV",
    "earnings.kpi.iv_src_bs": "BS SOLVER",
    "earnings.kpi.iv_src_feed": "FEED IV",
    "earnings.kpi.no_expiry_selected": "No expiry selected",
    "earnings.kpi.no_expiry": "No expiry",
    "earnings.pro.badge": "PRO QUANT",
    "earnings.pro.post_t0": "POST-T0",
    "earnings.pro.loading": "Loading behavioral signals...",
    "earnings.pro.beat_vs_up": "EPS Beat vs Up-Day",
    "earnings.pro.up_tag": "{pct}% Up",
    "earnings.pro.pos_closes": "{up}/{total} positive Day-1 closes",
    "earnings.pro.follow_thru": "Intraday Follow-Thru",
    "earnings.pro.ft_sub_default": "Momentum vs mean-reversion",
    "earnings.pro.ft_sub": "{count}/{total} gapped opens continued",
    "earnings.pro.no_gaps": "No gapped opens in sample",
    "earnings.pro.gap_fade_bounce": "Gap Fade / Bounce",
    "earnings.pro.gap_fade_sub": "Gap-Up Fade · Gap-Dn Bounce",
    "earnings.pro.drift": "5D / 20D Drift",
    "earnings.pro.drift_20d": "20D Avg: {val}",
    "earnings.pro.preview_beat": "Beat→Up {beat} ({up}% Up)",
    "earnings.pro.preview_ft": "Follow-Thru {ft}",
    "earnings.pro.preview_gap": "Gap Fade/Bn {fade} / {bounce}",
    "earnings.pro.preview_drift": "5D Drift {drift}",
    "earnings.note_prefix": "Options Methodology: {note}",

    // Earnings Chart & Table
    "earnings.chart.day1_title": "Historical Day-1 Move (%) vs Options Implied Band",
    "earnings.chart.day1_sub": "Close-to-Close Reaction",
    "earnings.chart.gap_title": "Historical Overnight Earnings Open Gap (%)",
    "earnings.chart.gap_sub": "Prior Close to Reaction Open",
    "earnings.chart.drift_title": "5-Trading-Day Post-Earnings Drift (%)",
    "earnings.chart.drift_sub": "T0 Close to T+5 Close",
    "earnings.chart.implied_band": " · Implied Band ±{val}%",
    "earnings.chart.btn_day1": "Day-1 Move",
    "earnings.chart.btn_gap": "Overnight Gap",
    "earnings.chart.btn_drift": "5D Drift",
    "earnings.chart.empty": "No historical earnings events available for this ticker.",
    "earnings.chart.tt_eps": "EPS Surprise",
    "earnings.chart.tt_behavior": "Behavior",
    "earnings.table.title": "Historical Earnings Breakdown",
    "earnings.table.meta": "{count} quarters · BMO/AMC reaction-day aligned · Most recent first",
    "earnings.table.csv_title": "Download historical earnings table as CSV",
    "earnings.table.empty": "No historical earnings events found.",
    "earnings.th.date": "Earnings Date",
    "earnings.th.sess": "Sess",
    "earnings.th.reaction": "Reaction Day",
    "earnings.th.eps_est": "EPS Est",
    "earnings.th.eps_act": "EPS Act",
    "earnings.th.surprise": "Surprise",
    "earnings.th.gap": "Gap %",
    "earnings.th.intraday": "Intraday %",
    "earnings.th.day1": "Day-1 %",
    "earnings.th.drift5": "5D Drift",
    "earnings.th.drift20": "20D Drift",
    "earnings.th.behavior": "Gap Behavior",

    // ATM Greeks & IV Crush Simulator
    "greeks.title": "ATM Options & Greeks",
    "greeks.unavail": "Greeks unavailable for this expiry",
    "greeks.atm_strike": "ATM Strike",
    "greeks.call_put_mid": "Call / Put Mid",
    "greeks.straddle": "Straddle",
    "greeks.col.greek": "Greek",
    "greeks.col.call": "ATM Call",
    "greeks.col.put": "ATM Put",
    "greeks.bs_price": "BS Price",
    "greeks.delta": "Delta (Δ)",
    "greeks.gamma": "Gamma (Γ)",
    "greeks.vega": "Vega / 1% IV",
    "greeks.theta": "Daily Theta",
    "greeks.theta_burn": "Straddle Daily Theta Burn",
    "greeks.straddle_vega": "Straddle Vega: {val} / 1% IV",
    "greeks.per_day": "/day",
    "greeks.per_d": "/d",
    "sim.title": "Scenario Simulator",
    "sim.reset_title": "Reset simulator sliders",
    "sim.spot_move": "Spot Move",
    "sim.iv_crush": "IV Crush",
    "sim.col.position": "Position",
    "sim.col.theo": "Theo",
    "sim.col.pnl": "P&L",
    "sim.col.ret": "Ret %",
    "sim.pos.call": "ATM Call",
    "sim.pos.put": "ATM Put",
    "sim.pos.straddle": "Long Straddle",
    "sim.breakevens": "Straddle Breakevens",
    "sim.params_meta": "Sim Spot ${spot} · Post IV {iv}% · {dte} DTE",

    // Fundamentals Panel
    "fund.title": "QUARTERLY FINANCIALS",
    "fund.syncing": "{ticker} · Syncing filings...",
    "fund.loading_sr": "Loading {ticker} quarterly financials",
    "fund.unavail_meta": "{ticker} · Unavailable",
    "fund.unavail_404": "Quarterly financials unavailable for {ticker}.",
    "fund.unavail_err": "Could not load quarterly financials for {ticker}.",
    "fund.unavail_empty": "No quarterly financial filings available for {ticker}.",
    "fund.sec_filings": "{ticker} · SEC Filings",
    "fund.kpi.rev": "Latest Rev",
    "fund.kpi.yoy": "Rev YoY %",
    "fund.kpi.yoy_tag": "YOY",
    "fund.kpi.yoy_sub": "Year-over-year revenue",
    "fund.kpi.trend_sub": "Revenue trend: {trend}",
    "fund.kpi.net_margin": "Net Margin %",
    "fund.kpi.latest_tag": "LATEST",
    "fund.kpi.avg_q": "Avg {q}Q: {val}%",
    "fund.kpi.net_margin_fallback": "GAAP Net Income / Rev",
    "fund.kpi.gross_margin": "Gross Margin %",
    "fund.kpi.op_margin": "Op Margin: {val}%",
    "fund.kpi.gross_margin_fallback": "GAAP Gross Profit / Rev",
    "fund.chart.title": "Quarterly Revenue ($B / $M)",
    "fund.chart.meta": "{q}Q Chronological",
    "fund.chart.empty": "No quarterly revenue series available.",
    "fund.chart.tt_rev": "Revenue",
    "fund.chart.filing": "FILING",
    "fund.chart.tt_period_end": "Period End",
    "fund.chart.tt_yoy": "Rev YoY",
    "fund.chart.tt_net_inc": "Net Income",
    "fund.chart.tt_margins": "Net / Gross Marg",
    "fund.chart.tt_op_margin": "Op Margin",
    "fund.period_ended": "Period ended {date}",
    "fund.table.empty": "No quarterly financials found.",
    "fund.th.period": "PERIOD",
    "fund.th.form": "FORM",
    "fund.th.revenue": "REVENUE",
    "fund.th.yoy": "REV YOY",
    "fund.th.net_inc": "NET INC",
    "fund.th.net_marg": "NET MARG",
    "fund.th.gross_marg": "GROSS MARG",

    // Macro Workspace
    "macro.upcoming_title": "Upcoming Macro",
    "macro.upcoming_meta": "{mode} · {count} releases · ET",
    "macro.upcoming_meta_grouped": "{mode} · {types} types · {count} releases · ET",
    "macro.upcoming_empty": "No upcoming macro releases in {mode} window.",
    "macro.more_in_window": " (+{count} more in window)",
    "macro.custom_pill_title": "Custom asset: {asset}",
    "macro.toolbar.event": "Event",
    "macro.toolbar.asset": "Asset",
    "macro.toolbar.custom_placeholder": "Custom ticker...",
    "macro.toolbar.vix_min": "Min",
    "macro.toolbar.vix_max": "Max",
    "macro.toolbar.run": "Run Study",
    "macro.empty.title": "Macro Study Unavailable",
    "macro.empty.not_found_title": "Ticker Not Found",
    "macro.empty.invalid_title": "Invalid Asset or Filter",
    "macro.empty.not_found_desc": "No market history was found for {asset}. Try another valid symbol or select a preset asset.",
    "macro.empty.invalid_desc": "Could not run {event} study for {asset}. {detail}",
    "macro.empty.generic_desc": "Could not load {event} reactions for {asset}. {detail}",
    "macro.empty.vix_hint": "Verify the symbol and T-1 VIX filter range.",
    "macro.kpi.events": "Events Analyzed",
    "macro.kpi.all_vix": "All T-1 VIX regimes",
    "macro.kpi.abs_move": "Avg Abs Move",
    "macro.kpi.abs_yield": "Avg Abs Yield Δ",
    "macro.kpi.abs_tag_move": "1D MAG",
    "macro.kpi.abs_tag_bps": "1D BPS",
    "macro.kpi.median": "Median: {val}",
    "macro.kpi.avg_move": "Avg Day-1 Move",
    "macro.kpi.avg_yield": "Avg Day-1 Yield Δ",
    "macro.kpi.up": "Up {val}",
    "macro.kpi.yields_up": "Yields Up {val}",
    "macro.kpi.sub_move": "Release-day close-to-close",
    "macro.kpi.sub_yield": "Release-day yield change (bps)",
    "macro.kpi.drift": "Avg 5D Drift",
    "macro.kpi.drift_yield": "Avg 5D Yield Δ",
    "macro.kpi.drift_sub": "5-trading-day post-event drift",
    "macro.chart.title_move": "{event} → {asset} Day-1 Reaction (%)",
    "macro.chart.title_yield": "{event} → {asset} Day-1 Yield Change (bps)",
    "macro.chart.sub_latest": "Latest {shown} of {total} releases",
    "macro.chart.sub_all": "{total} historical releases",
    "macro.chart.sub_10y": " · 10Y Treasury Yield (bps)",
    "macro.chart.empty": "No macro reaction bars to display.",
    "macro.chart.tt_move": "{asset} Move",
    "macro.chart.tt_yield": "{asset} Yield Δ",
    "macro.chart.tt_drift": "5D Drift",
    "macro.chart.tt_drift_yield": "5D Yield Δ",
    "macro.chart.tt_act_cons": "Actual / Cons",
    "macro.chart.tt_act_prev": "Actual / Prev",
    "macro.chart.tt_release_val": "Release Value",
    "macro.table.title": "Historical Release Reactions",
    "macro.table.meta": "T-1 prior-close VIX prevents look-ahead bias · Most recent first",
    "macro.table.csv_title": "Download macro release reactions as CSV",
    "macro.table.empty": "No events match the selected T-1 VIX regime filter.",
    "macro.th.event_date": "Event Date",
    "macro.th.reaction_date": "Reaction Date",
    "macro.th.day1_move": "Day-1 Move",
    "macro.th.day1_bps": "Day-1 Δ (bps)",
    "macro.th.drift5_move": "5D Drift",
    "macro.th.drift5_bps": "5D Δ (bps)",
    "macro.th.vix": "T-1 VIX",
    "macro.th.value": "Macro Value",

    // Screener Workspace
    "screener.univ.all": "All US Stocks",
    "screener.univ.catalyst": "Catalyst Deep",
    "screener.univ.watchlist": "Watchlist",
    "screener.toolbar.filter": "Filter",
    "screener.filter.all": "All",
    "screener.filter.mega_cap": "Mega Cap",
    "screener.filter.high_growth": "High Growth",
    "screener.filter.value_pe": "Value P/E",
    "screener.filter.high_margin": "High Margin",
    "screener.filter.upcoming_14d": "Next 14D",
    "screener.filter.rich": "Rich",
    "screener.filter.fair": "Fair",
    "screener.filter.cheap": "Cheap",
    "screener.filter.momentum": "Momentum",
    "screener.filter.mean_rev": "Mean-Rev",
    "screener.search_placeholder": "Filter ticker...",
    "screener.filters_btn": "Filters",
    "screener.refresh_title": "Reload cached screener table",
    "screener.cat.all": "All Filters",
    "screener.cat.profile": "Market Profile",
    "screener.cat.fundamentals": "Valuation & Fundamentals",
    "screener.cat.catalyst": "Options & Earnings",
    "screener.opt.any": "Any",
    "screener.facet.mcap": "Market Cap",
    "screener.mcap.mega": "Mega (>$200B)",
    "screener.mcap.large": "Large ($10B–$200B)",
    "screener.mcap.mid": "Mid ($2B–$10B)",
    "screener.mcap.small": "Small (<$2B)",
    "screener.mcap.gt50": "> $50B",
    "screener.mcap.gt100": "> $100B",
    "screener.facet.sector": "Sector",
    "screener.facet.all_sectors": "All Sectors",
    "screener.facet.country": "Country",
    "screener.country.us": "United States",
    "screener.country.non_us": "Foreign (Non-US)",
    "screener.country.china": "China",
    "screener.country.canada": "Canada",
    "screener.country.israel": "Israel",
    "screener.country.uk": "United Kingdom",
    "screener.facet.price": "Price ($)",
    "screener.price.u20": "Under $20",
    "screener.price.u50": "Under $50",
    "screener.price.50_200": "$50 – $200",
    "screener.price.o100": "Over $100",
    "screener.price.o200": "Over $200",
    "screener.price.o500": "Over $500",
    "screener.facet.chg": "1D Chg %",
    "screener.chg.up": "Up (>0%)",
    "screener.chg.up3": "Up ≥ 3%",
    "screener.chg.up5": "Up ≥ 5%",
    "screener.chg.dn": "Down (<0%)",
    "screener.chg.dn3": "Down ≤ -3%",
    "screener.chg.dn5": "Down ≤ -5%",
    "screener.facet.vol": "Volume",
    "screener.facet.pe": "P/E Ratio",
    "screener.pe.u15": "Low (<15)",
    "screener.pe.u25": "Under 25",
    "screener.pe.o30": "Over 30",
    "screener.pe.o50": "Over 50",
    "screener.facet.ps": "P/S Ratio",
    "screener.facet.op_margin": "Op Margin",
    "screener.facet.upcoming": "Upcoming",
    "screener.facet.any_window": "Any Window",
    "screener.facet.next_7": "Next 7D",
    "screener.facet.next_14": "Next 14D",
    "screener.facet.next_30": "Next 30D",
    "screener.facet.next_60": "Next 60D",
    "screener.facet.rev_yoy": "Rev YoY %",
    "screener.yoy.pos": "Positive (>0%)",
    "screener.yoy.neg": "Negative (<0%)",
    "screener.facet.net_margin": "Net Margin",
    "screener.nm.pos": "Profitable (>0%)",
    "screener.nm.neg": "Loss (<0%)",
    "screener.facet.gross_margin": "Gross Margin",
    "screener.facet.rev_trend": "Rev Trend",
    "screener.trend.expanding": "Expanding",
    "screener.trend.stable": "Stable",
    "screener.trend.contracting": "Contracting",
    "screener.facet.min_implied": "Min Implied",
    "screener.facet.any_implied": "Any Implied",
    "screener.facet.atm_iv": "ATM IV",
    "screener.iv.low": "Low (<35%)",
    "screener.iv.mid": "Moderate (35–60%)",
    "screener.iv.high": "High (≥60%)",
    "screener.iv.extreme": "Extreme (≥80%)",
    "screener.facet.min_beat": "Min Beat %",
    "screener.facet.any_beat": "Any Beat",
    "screener.facet.drift5": "5D Drift",
    "screener.drift.pos": "Positive (>0%)",
    "screener.drift.strong": "Strong (≥+2%)",
    "screener.drift.neg": "Negative (<0%)",
    "screener.view.overview": "Overview",
    "screener.view.valuation": "Valuation",
    "screener.view.fundamentals": "Fundamentals",
    "screener.view.options": "Options & Vol",
    "screener.view.behavior": "Earnings Behavior",
    "screener.rows_per_page": "Rows",
    "screener.prev_page": "Prev",
    "screener.next_page": "Next",
    "screener.reset_filters": "Reset Filters",
    "screener.reset_filters_title": "Reset all active screener filters",
    "screener.err_title": "Unable to Load Catalyst Screener",
    "screener.err_desc": "Could not retrieve screener data right now. Please try again.",
    "screener.err_detail": "Unable to load catalyst screener. {detail}",
    "screener.empty_title": "No Cached Tickers Available",
    "screener.empty_body": "The Screener compares pre-computed earnings studies, implied vs realized moves, and daily theta burn across tracked tickers. Open any ticker in <strong>Earnings Memory</strong> to add it to the screener.",
    "screener.empty_goto": "Open Earnings Memory",
    "screener.panel.title": "CATALYST SCREENER",
    "screener.meta_showing": "Showing {shown} / {total} tickers{warming}",
    "screener.meta_loading": "Loading screener...",
    "screener.meta_warming": " · Loading {target} watchlist...",
    "screener.meta_empty_warming": "Showing 0 / {target} · Warming watchlist...",
    "screener.meta_empty_zero": "Showing 0 / 0 cached tickers",
    "screener.table_meta": "{q}Q Study · Watchlist {wl}{asof} · Click row to open Earnings Memory",
    "screener.table_meta_v2": "{filtered} / {total} US equities{asof} · Click any row to open full Earnings Memory",
    "screener.table_meta_catalyst": "{filtered} / {total} Catalyst Deep tickers ({q}Q){asof} · Click row to open Earnings Memory",
    "screener.table_meta_watchlist": "{filtered} / {total} watchlist tickers{hint}{asof} · Click row to open Earnings Memory",
    "screener.watchlist_filtered_hint": " (filtered)",
    "screener.csv_title": "Download filtered screener table as CSV",
    "screener.table_empty": "No cached tickers match the active filter.",
    "screener.row_title": "Open {sym} in Earnings Memory",
    "screener.implied_pure_title": "Pure Earnings Implied Move",
    "screener.implied_total_title": "Total Expiry Implied Move",
    "screener.realized_title": "Median realized: {val}",
    "screener.col.ticker": "TICKER",
    "screener.col.mcap": "M.CAP",
    "screener.col.spot": "PRICE",
    "screener.col.chg": "CHG %",
    "screener.col.vol": "VOL",
    "screener.col.pe": "P/E",
    "screener.col.ps": "P/S",
    "screener.col.net_inc": "NET INC",
    "screener.col.cash": "CASH",
    "screener.col.country": "COUNTRY",
    "screener.col.next_earn": "NEXT EARN",
    "screener.col.implied": "IMPLIED",
    "screener.col.realized": "REALIZED",
    "screener.col.pricing": "PRICING",
    "screener.col.rev_yoy": "REV YOY",
    "screener.col.q_rev": "QTR REV",
    "screener.col.net_margin": "NET MARG",
    "screener.col.gross_margin": "GROSS MARG",
    "screener.col.op_margin": "OP MARG",
    "screener.col.rev_trend": "TREND",
    "screener.col.exceed": "EXCEED %",
    "screener.col.atm_iv": "ATM IV",
    "screener.col.beat": "BEAT %",
    "screener.col.up": "UP %",
    "screener.col.follow_thru": "FOLLOW-THRU",
    "screener.col.gap_fade": "GAP FADE",
    "screener.col.drift5": "5D DRIFT",
    "screener.col.drift20": "20D DRIFT",
    "screener.col.theta": "THETA BURN",

    // Footer & Card Modal
    "footer.disclaimer": "Market data & options models are provided for informational analytics only — not investment advice.",
    "modal.default_title": "Earnings Memory Card Preview",
    "modal.earnings_title": "{ticker} — Earnings Memory Card (2400×1350 PNG)",
    "modal.macro_title": "{event} · {asset} — Macro Catalyst Card",
    "modal.loading": "Rendering high-resolution snapshot card...",
    "modal.err_title": "Preview Unavailable",
    "modal.err_desc": "Unable to render the snapshot card right now. Please try again.",

    // Toasts & Validation
    "toast.invalid_ticker": "Enter a valid ticker symbol (e.g. NVDA, AAPL)",
    "toast.invalid_macro_ticker": "Enter a valid ticker symbol (letters, digits, . or -)",
    "toast.upcoming_refreshed": "Upcoming catalyst calendar refreshed",
    "toast.upcoming_refresh_err": "Unable to refresh upcoming calendar",
    "toast.earnings_refreshed": "{ticker} earnings study refreshed",
    "toast.earnings_load_err": "Failed to load {ticker} earnings study",
    "toast.macro_load_err": "Unable to load {event} study for {asset}",
    "toast.screener_refreshed": "Catalyst screener refreshed",
    "toast.screener_load_err": "Unable to load catalyst screener",
    "toast.watch_removed": "Removed {sym} from Quick Watch",
    "toast.watch_pinned": "Pinned {sym} to Quick Watch",
    "toast.watch_synced_one": "Synced 1 ticker to Quick Watch",
    "toast.watch_synced_many": "Synced {count} tickers to Quick Watch",
    "toast.watch_link_copied": "Watchlist link copied — open on any device to sync",
    "toast.watch_link_err": "Unable to copy watchlist link",
    "toast.png_downloaded": "Card PNG downloaded",
    "toast.png_unavail": "Card PNG export is temporarily unavailable. Please try again shortly.",
    "toast.png_rate_limit": "Too many card exports — please wait a moment and try again.",
    "toast.png_not_found": "Snapshot card is unavailable for this selection.",
    "toast.png_invalid": "Invalid parameters for card export.",
    "toast.png_err": "Unable to export card PNG right now. Please try again.",
    "toast.csv_earnings_empty": "No historical earnings rows to export",
    "toast.csv_earnings_ok_one": "Exported {ticker} earnings CSV (1 row)",
    "toast.csv_earnings_ok": "Exported {ticker} earnings CSV ({count} rows)",
    "toast.csv_macro_empty": "No macro reaction rows to export",
    "toast.csv_macro_ok_one": "Exported {event} {asset} macro CSV (1 row)",
    "toast.csv_macro_ok": "Exported {event} {asset} macro CSV ({count} rows)",
    "toast.csv_screener_empty": "No screener rows to export",
    "toast.csv_screener_ok_one": "Exported screener CSV (1 ticker)",
    "toast.csv_screener_ok": "Exported screener CSV ({count} tickers)",
  },

  tr: {
    "page.title": "Catalyst Terminal — Bilanço ve Makro Analiz Platformu",

    // Topbar & Search
    "search.placeholder": "Hisse veya şirket ara...",
    "search.aria": "Hisse arama",
    "search.kbd_title": "Aramaya odaklanmak için / tuşuna basın",
    "search.go": "Aç",
    "nav.aria": "Analiz Sekmeleri",
    "tab.earnings": "Bilanço Hafızası",
    "tab.earnings_title": "Bilanço Hafızası (1)",
    "tab.macro": "Makro Katalizörler",
    "tab.macro_title": "Makro Katalizörler (2)",
    "tab.screener": "Tarayıcı",
    "tab.screener_title": "Hisse Tarayıcı (3)",
    "topbar.preview_card": "Kart Önizle",
    "topbar.export_png": "PNG İndir",
    "topbar.download_png_title": "PNG Kartı İndir",
    "topbar.preview_earnings_title": "Bilanço Kartını Önizle",
    "topbar.screener_png_disabled": "PNG kart indirmek için bir hisse veya makro analizi açın",
    "topbar.screener_preview_disabled": "PNG kart önizlemek için bir hisse veya makro analizi açın",
    "topbar.macro_png_title": "{event} · {asset} Makro PNG Kartını İndir",
    "topbar.macro_preview_title": "{event} · {asset} Makro PNG Kartını Önizle",
    "topbar.exporting": "İndiriliyor...",
    "lang.toggle_aria": "Dil seçimi",
    "lang.en_title": "Switch interface to English",
    "lang.tr_title": "Arayüzü Türkçeye çevir",
    "theme.to_dark": "Obsidian Koyu temaya geç",
    "theme.to_light": "Daylight Aydınlık temaya geç",
    "theme.aria": "Tema değiştir",
    "ribbon.aria": "Öne çıkan ABD hisseleri",
    "ribbon.label": "LİDERLER",
    "cmd.placeholder": "Hisse, makro veri veya komut ara...",
    "cmd.aria": "Komut paleti",
    "cmd.group.tickers": "HİSSELER & BİLANÇO",
    "cmd.group.macro": "MAKRO KATALİZÖRLER",
    "cmd.group.actions": "HIZLI İŞLEMLER",
    "cmd.empty": "Eşleşen sembol veya komut bulunamadı.",
    "cmd.hint": "↑↓ Gezin · Enter Aç · Esc Kapat",
    "cmd.open_macro": "Makro Katalizörleri Aç",
    "cmd.open_screener": "5.700+ ABD Hisse Tarayıcısını Aç",
    "cmd.toggle_theme": "Daylight / Obsidian Tema Değiştir",
    "cmd.toggle_lang": "Dil Değiştir (EN / TR)",
    "earnings.range.title": "Bilanço Sonrası Beklenen Fiyat Aralığı",
    "earnings.range.unavail": "Beklenen aralık hesaplanamadı — opsiyon zinciri yok",
    "earnings.range.downside": "Alt Beklenti Sınırı (-1σ)",
    "earnings.range.spot": "Güncel Fiyat",
    "earnings.range.upside": "Üst Beklenti Sınırı (+1σ)",
    "earnings.range.band_meta": "Opsiyon Beklenti Bandı ±{imp}% (±${delta})",
    "earnings.verdict.rich": "Opsiyonlar Pahalı · ±{imp}% Beklenti / ±{avg}% Ort.",
    "earnings.verdict.cheap": "Opsiyonlar Ucuz · ±{imp}% Beklenti / ±{avg}% Ort.",
    "earnings.verdict.fair": "Opsiyonlar Adil · ±{imp}% Beklenti / ±{avg}% Ort.",
    "earnings.verdict.neutral": "{q} Çeyrek Analizi · ±{avg}% Ort. Geçmiş Hareket",
    "earnings.ring.days": "{d}G",
    "earnings.ring.today": "BUGÜN",
    "earnings.ring.tbd": "—",
    "sim.be_spot_label": "Senaryo",

    // Market Clock & Health
    "market.open": "ABD AÇIK",
    "market.pre": "ÖN SEANS",
    "market.after": "SEANS SONRASI",
    "market.pause": "ARA",
    "market.overnight": "GECE SEANSI",
    "market.closed": "KAPALI",
    "market.offline": "BAĞLANTI YOK",
    "market.fallback": "ABD PİYASA",
    "market.desc.open": "Normal Seans (09:30–16:00 ET)",
    "market.desc.pre": "Ön Seans (04:00–09:30 ET)",
    "market.desc.after": "Seans Sonrası (16:00–20:00 ET)",
    "market.desc.pause": "Günlük 23/5 Bakım Arası (20:00–21:00 ET)",
    "market.desc.overnight": "23/5 Gece Seansı (21:00–04:00 ET)",
    "market.desc.closed": "Hafta Sonu Kapalı (Paz 21:00 ET açılır)",
    "market.desc.fallback": "ABD Doğu Saati (ET)",
    "market.api_online": "Veri akışı bağlı",
    "market.api_offline": "Veri akışı kesildi — yeniden deneniyor",

    // Left Rail — Quick Watch & Upcoming
    "rail.quick_watch": "Hızlı İzleme",
    "rail.watch_hint": "Bu tarayıcıda saklanır — başka cihaza aktarmak için bağlantıyı paylaşın",
    "rail.pinned_badge_title": "Sabitlenen hisseler",
    "rail.share": "Paylaş",
    "rail.share_title": "İzleme listesini paylaşılabilir bağlantı olarak kopyala",
    "rail.copied": "Kopyalandı",
    "rail.failed": "Hata",
    "rail.upcoming_catalysts": "Yaklaşan Bilançolar",
    "rail.upcoming_window": "Sonraki {days} gün",
    "rail.upcoming_syncing": "{days}G · Güncelleniyor...",
    "rail.upcoming_meta": "{days}G · {count} hisse · ET",
    "rail.upcoming_unavail": "{days}G · Erişilemiyor",
    "rail.upcoming_refresh_title": "Yaklaşan bilanço takvimini yenile (ABD Doğu Saati)",
    "rail.col.ticker": "HİSSE",
    "rail.col.date": "TARİH",
    "rail.col.left": "KALAN",
    "rail.col.left_title": "Kalan gün sayısı (ABD Doğu Saati)",
    "rail.col.event": "VERİ",
    "rail.empty_earnings": "Seçilen aralıkta bilanço bulunmuyor.",
    "rail.unavail_earnings": "Yaklaşan bilanço takvimi şu an yüklenemiyor.",
    "rail.unavail_macro": "Yaklaşan makro takvimi şu an yüklenemiyor.",
    "rail.pinned_suffix": "(Sabit)",
    "rail.unpin_title": "{sym} hissesini listeden kaldır",
    "rail.window.30": "30G",
    "rail.window.60": "60G",
    "rail.window.90": "90G",
    "rail.window.next": "İlk",

    // Common Buttons & States
    "common.retry": "Tekrar Dene",
    "common.refresh": "Yenile",
    "common.refresh_title": "Önbelleği yenileyip güncel veriyi getir",
    "common.reset": "Sıfırla",
    "common.close": "Kapat",
    "common.apply": "Uygula",
    "common.export_csv": "CSV İndir",
    "common.live": "CANLI",
    "common.cached": "ÖNBELLEK",
    "common.stale": "GECİKMELİ",
    "common.stale_title": "Önbellek süresi dolmuş veri",
    "common.na": "—",
    "common.tbd": "Belirsiz",
    "common.q_suffix": "Ç",
    "common.dte": "Gün",
    "common.q_opt.4": "4 Çeyrek",
    "common.q_opt.8": "8 Çeyrek",
    "common.q_opt.12": "12 Çeyrek",
    "common.q_opt.16": "16 Çeyrek",
    "common.q_opt.20": "20 Çeyrek",
    "common.today": "BUGÜN",
    "common.past": "GEÇTİ",
    "common.days_short": "{d}g",
    "common.as_of": "Güncelleme: {date}",
    "common.details": "Detaylar",
    "common.hide": "Gizle",
    "common.watch": "İzle",
    "common.watching": "İzleniyor",
    "common.watch_pin": "{sym} hissesini Hızlı İzlemeye ekle",
    "common.watch_unpin": "{sym} hissesini Hızlı İzlemeden çıkar",
    "common.watch_title": "Hisseyi Hızlı İzlemeye ekle veya çıkar",
    "common.dismiss": "Bildirimi kapat",

    // Accessibility Labels
    "aria.upcoming_refresh": "Yaklaşan bilanço takvimini yenile",
    "aria.upcoming_window": "Yaklaşan bilanço gün aralığı",
    "aria.upcoming_toggle": "Yaklaşan bilançoları aç veya kapat",
    "aria.macro_window": "Yaklaşan makro gün aralığı",
    "aria.macro_toggle": "Yaklaşan makro takvimini aç veya kapat",
    "aria.quarters_select": "Analiz edilecek çeyrek sayısı",
    "aria.quarters_title": "Geçmiş çeyrek sayısı",
    "aria.chart_metric": "Grafik metriği seçici",
    "aria.sim_spot": "Simüle edilen bilanço sonrası hisse hareketi yüzdesi",
    "aria.sim_iv": "Simüle edilen bilanço sonrası volatilite düşüş yüzdesi",
    "aria.macro_custom": "Özel makro varlık sembolü",
    "aria.vix_min": "Minimum önceki gün VIX değeri",
    "aria.vix_max": "Maksimum önceki gün VIX değeri",
    "aria.screener_universe": "Tarayıcı hisse evreni",
    "aria.screener_search": "Tarayıcıyı hisse sembolüne göre filtrele",
    "aria.screener_views": "Tarayıcı tablo görünümleri",
    "aria.rows_per_page": "Sayfa başına satır sayısı",
    "aria.close_preview": "Önizlemeyi kapat",
    "aria.notifications": "Bildirimler",

    // Earnings Workspace
    "earnings.err_title": "Bilanço Analizi Yüklenemedi",
    "earnings.err_desc": "Bilanço verileri şu anda alınamadı. Lütfen tekrar deneyin.",
    "earnings.err_for_ticker": "{ticker} için bilanço verileri yüklenemedi. {detail}",
    "earnings.loading_sr": "Bilanço analizi ve opsiyon verileri yükleniyor",
    "earnings.loading_ticker": "{ticker} bilanço analizi ve opsiyon verileri yükleniyor...",
    "earnings.loading_q": "{q} çeyrek yükleniyor...",
    "earnings.next_label": "SONRAKİ BİLANÇO: {date}",
    "earnings.study_sub": "Son {q} Çeyrek Analizi",
    "earnings.kpi.implied": "Beklenen Hareket",
    "earnings.kpi.pure_implied": "Beklenen Hareket",
    "earnings.kpi.expiry_implied": "Vade Beklentisi",
    "earnings.kpi.options_unavail": "Opsiyon zinciri bulunamadı",
    "earnings.kpi.realized": "Gerçekleşen Ort.",
    "earnings.kpi.median": "Medyan {val}",
    "earnings.kpi.exceed": "Beklentiyi Aşma",
    "earnings.kpi.exceed_sub_default": "Gerçekleşen > beklenen",
    "earnings.kpi.exceed_sub": "±{val}% bandını aştı",
    "earnings.kpi.no_implied": "Opsiyon referansı yok",
    "earnings.kpi.iv": "Vade & ATM IV",
    "earnings.kpi.iv_src_bs": "MODEL IV",
    "earnings.kpi.iv_src_feed": "PİYASA IV",
    "earnings.kpi.no_expiry_selected": "Vade seçilmedi",
    "earnings.kpi.no_expiry": "Vade yok",
    "earnings.pro.badge": "DETAYLI ANALİZ",
    "earnings.pro.post_t0": "BİLANÇO SONRASI",
    "earnings.pro.loading": "Tarihsel sinyaller hesaplanıyor...",
    "earnings.pro.beat_vs_up": "EPS Başarısı & Yükseliş",
    "earnings.pro.up_tag": "{pct}% Artı",
    "earnings.pro.pos_closes": "{up}/{total} pozitif 1. gün kapanışı",
    "earnings.pro.follow_thru": "Trend Devamlılığı",
    "earnings.pro.ft_sub_default": "Devamlılık vs geri çekilme",
    "earnings.pro.ft_sub": "{count}/{total} açılış yönünde devam etti",
    "earnings.pro.no_gaps": "Boşluklu açılış kaydı yok",
    "earnings.pro.gap_fade_bounce": "Açılış Geri Çek. / Tepki",
    "earnings.pro.gap_fade_sub": "Artı Geri Çek. · Eksi Tepki",
    "earnings.pro.drift": "5G / 20G Seyir",
    "earnings.pro.drift_20d": "20G Ort.: {val}",
    "earnings.pro.preview_beat": "EPS Üstü {beat} ({up}% Artı)",
    "earnings.pro.preview_ft": "Devamlılık {ft}",
    "earnings.pro.preview_gap": "Geri Çek./Tepki {fade} / {bounce}",
    "earnings.pro.preview_drift": "5G Seyir {drift}",
    "earnings.note_prefix": "Opsiyon Notu: {note}",

    // Earnings Chart & Table
    "earnings.chart.day1_title": "Geçmiş 1. Gün Tepkisi (%) ve Opsiyon Beklenti Bandı",
    "earnings.chart.day1_sub": "Önceki Kapanış → Tepki Kapanışı",
    "earnings.chart.gap_title": "Geçmiş Bilanço Açılış Boşluğu (Gap %)",
    "earnings.chart.gap_sub": "Önceki Kapanış → Tepki Açılışı",
    "earnings.chart.drift_title": "Bilanço Sonrası 5 İş Günü Seyri (%)",
    "earnings.chart.drift_sub": "T0 Kapanış → T+5 Kapanış",
    "earnings.chart.implied_band": " · Beklenti Bandı ±{val}%",
    "earnings.chart.btn_day1": "1. Gün Tepkisi",
    "earnings.chart.btn_gap": "Açılış Gap",
    "earnings.chart.btn_drift": "5G Seyir",
    "earnings.chart.empty": "Bu hisse için geçmiş bilanço verisi bulunmuyor.",
    "earnings.chart.tt_eps": "EPS Sürprizi",
    "earnings.chart.tt_behavior": "Gün İçi Davranış",
    "earnings.table.title": "Geçmiş Bilanço Tepkileri",
    "earnings.table.meta": "{count} çeyrek · Seans öncesi/sonrası tepki gününe göre · En yeniden eskiye",
    "earnings.table.csv_title": "Geçmiş bilanço tablosunu CSV olarak indir",
    "earnings.table.empty": "Geçmiş bilanço kaydı bulunamadı.",
    "earnings.th.date": "Bilanço Tarihi",
    "earnings.th.sess": "Seans",
    "earnings.th.reaction": "Tepki Günü",
    "earnings.th.eps_est": "EPS Beklenti",
    "earnings.th.eps_act": "EPS Gerçek",
    "earnings.th.surprise": "Sürpriz",
    "earnings.th.gap": "Açılış Gap",
    "earnings.th.intraday": "Gün İçi",
    "earnings.th.day1": "1. Gün",
    "earnings.th.drift5": "5G Seyir",
    "earnings.th.drift20": "20G Seyir",
    "earnings.th.behavior": "Fiyat Davranışı",

    // ATM Greeks & IV Crush Simulator
    "greeks.title": "ATM Opsiyonlar (Greeks)",
    "greeks.unavail": "Bu vade için opsiyon hassasiyetleri mevcut değil",
    "greeks.atm_strike": "Kullanım Fiyatı",
    "greeks.call_put_mid": "Call / Put Orta",
    "greeks.straddle": "Straddle",
    "greeks.col.greek": "Metrik",
    "greeks.col.call": "Alım (Call)",
    "greeks.col.put": "Satım (Put)",
    "greeks.bs_price": "Teorik Fiyat",
    "greeks.delta": "Delta (Δ)",
    "greeks.gamma": "Gamma (Γ)",
    "greeks.vega": "Vega / 1% IV",
    "greeks.theta": "Günlük Theta",
    "greeks.theta_burn": "Straddle Günlük Zaman Erimesi",
    "greeks.straddle_vega": "Straddle Vega: {val} / 1% IV",
    "greeks.per_day": "/gün",
    "greeks.per_d": "/g",
    "sim.title": "Senaryo Simülatörü",
    "sim.reset_title": "Simülatörü varsayılan değerlere döndür",
    "sim.spot_move": "Hisse Hareketi",
    "sim.iv_crush": "Volatilite Düşüşü (IV)",
    "sim.col.position": "Pozisyon",
    "sim.col.theo": "Teorik",
    "sim.col.pnl": "Kâr / Zarar",
    "sim.col.ret": "Getiri",
    "sim.pos.call": "Alım (ATM Call)",
    "sim.pos.put": "Satım (ATM Put)",
    "sim.pos.straddle": "Uzun Straddle",
    "sim.breakevens": "Başabaş Fiyatları",
    "sim.params_meta": "Senaryo: ${spot} · Yeni IV: {iv}% · {dte} Gün",

    // Fundamentals Panel
    "fund.title": "ÇEYREKLİK FİNANSALLAR",
    "fund.syncing": "{ticker} · Finansal tablolar çekiliyor...",
    "fund.loading_sr": "{ticker} çeyreklik finansalları yükleniyor",
    "fund.unavail_meta": "{ticker} · Veri Yok",
    "fund.unavail_404": "{ticker} için çeyreklik finansal veri bulunamadı.",
    "fund.unavail_err": "{ticker} çeyreklik finansalları yüklenemedi.",
    "fund.unavail_empty": "{ticker} için finansal bildirim bulunamadı.",
    "fund.sec_filings": "{ticker} · Resmi Bildirimler",
    "fund.kpi.rev": "Son Çeyrek Gelir",
    "fund.kpi.yoy": "Yıllık Büyüme",
    "fund.kpi.yoy_tag": "YILLIK",
    "fund.kpi.yoy_sub": "Yıllık gelir değişimi",
    "fund.kpi.trend_sub": "Gelir eğilimi: {trend}",
    "fund.kpi.net_margin": "Net Kâr Marjı",
    "fund.kpi.latest_tag": "SON ÇEYREK",
    "fund.kpi.avg_q": "{q} Çeyrek Ort.: {val}%",
    "fund.kpi.net_margin_fallback": "Net Kâr / Gelir",
    "fund.kpi.gross_margin": "Brüt Kâr Marjı",
    "fund.kpi.op_margin": "Faaliyet Marjı: {val}%",
    "fund.kpi.gross_margin_fallback": "Brüt Kâr / Gelir",
    "fund.chart.title": "Çeyreklik Gelir ($B / $M)",
    "fund.chart.meta": "Son {q} Çeyrek",
    "fund.chart.empty": "Çeyreklik gelir verisi bulunmuyor.",
    "fund.chart.tt_rev": "Gelir",
    "fund.chart.filing": "BİLDİRİM",
    "fund.chart.tt_period_end": "Dönem Sonu",
    "fund.chart.tt_yoy": "Yıllık Değişim",
    "fund.chart.tt_net_inc": "Net Kâr",
    "fund.chart.tt_margins": "Net / Brüt Marj",
    "fund.chart.tt_op_margin": "Faaliyet Marjı",
    "fund.period_ended": "Dönem sonu: {date}",
    "fund.table.empty": "Çeyreklik finansal kayıt bulunamadı.",
    "fund.th.period": "DÖNEM",
    "fund.th.form": "FORM",
    "fund.th.revenue": "GELİR",
    "fund.th.yoy": "YILLIK %",
    "fund.th.net_inc": "NET KÂR",
    "fund.th.net_marg": "NET MARJ",
    "fund.th.gross_marg": "BRÜT MARJ",

    // Macro Workspace
    "macro.upcoming_title": "Yaklaşan Makro",
    "macro.upcoming_meta": "{mode} · {count} veri · ET",
    "macro.upcoming_meta_grouped": "{mode} · {types} tür · {count} veri · ET",
    "macro.upcoming_empty": "{mode} aralığında yaklaşan makro veri yok.",
    "macro.more_in_window": " (+{count} tarih daha)",
    "macro.custom_pill_title": "Özel varlık: {asset}",
    "macro.toolbar.event": "Veri",
    "macro.toolbar.asset": "Varlık",
    "macro.toolbar.custom_placeholder": "Özel sembol...",
    "macro.toolbar.vix_min": "Min",
    "macro.toolbar.vix_max": "Maks",
    "macro.toolbar.run": "Analiz Et",
    "macro.empty.title": "Makro Analiz Yüklenemedi",
    "macro.empty.not_found_title": "Sembol Bulunamadı",
    "macro.empty.invalid_title": "Geçersiz Varlık veya Filtre",
    "macro.empty.not_found_desc": "{asset} için piyasa verisi bulunamadı. Geçerli bir sembol girin veya hazır varlıklardan seçin.",
    "macro.empty.invalid_desc": "{asset} için {event} analizi çalıştırılamadı. {detail}",
    "macro.empty.generic_desc": "{asset} için {event} tepkileri yüklenemedi. {detail}",
    "macro.empty.vix_hint": "Sembolü ve T-1 VIX aralığını kontrol edin.",
    "macro.kpi.events": "Olay Sayısı",
    "macro.kpi.all_vix": "Tüm VIX seviyeleri",
    "macro.kpi.abs_move": "Ort. Hareket (±)",
    "macro.kpi.abs_yield": "Ort. Faiz Δ",
    "macro.kpi.abs_tag_move": "1G MUTLAK",
    "macro.kpi.abs_tag_bps": "1G BPS",
    "macro.kpi.median": "Medyan: {val}",
    "macro.kpi.avg_move": "Ort. 1. Gün",
    "macro.kpi.avg_yield": "Ort. 1G Faiz Δ",
    "macro.kpi.up": "Pozitif {val}",
    "macro.kpi.yields_up": "Faiz Artışı {val}",
    "macro.kpi.sub_move": "Açıklama günü kapanış tepkisi",
    "macro.kpi.sub_yield": "Açıklama günü faiz değişimi (bps)",
    "macro.kpi.drift": "5 Günlük Seyir",
    "macro.kpi.drift_yield": "5G Faiz Δ",
    "macro.kpi.drift_sub": "Açıklama sonrası 5 iş günü seyri",
    "macro.chart.title_move": "{event} → {asset} 1. Gün Tepkisi (%)",
    "macro.chart.title_yield": "{event} → {asset} 1. Gün Faiz Değişimi (bps)",
    "macro.chart.sub_latest": "Toplam {total} açıklamanın son {shown} tanesi",
    "macro.chart.sub_all": "{total} geçmiş açıklama",
    "macro.chart.sub_10y": " · ABD 10Y Tahvil Faizi (bps)",
    "macro.chart.empty": "Gösterilecek makro tepki verisi yok.",
    "macro.chart.tt_move": "{asset} Tepkisi",
    "macro.chart.tt_yield": "{asset} Faiz Δ",
    "macro.chart.tt_drift": "5G Seyir",
    "macro.chart.tt_drift_yield": "5G Faiz Δ",
    "macro.chart.tt_act_cons": "Gerçek / Beklenti",
    "macro.chart.tt_act_prev": "Gerçek / Önceki",
    "macro.chart.tt_release_val": "Açıklanan Değer",
    "macro.table.title": "Geçmiş Açıklama Tepkileri",
    "macro.table.meta": "Önceki kapanış VIX (T-1) ile filtrelenir · En yeniden eskiye",
    "macro.table.csv_title": "Makro tepki tablosunu CSV olarak indir",
    "macro.table.empty": "Seçilen VIX filtresine uyan kayıt bulunamadı.",
    "macro.th.event_date": "Açıklama Tarihi",
    "macro.th.reaction_date": "Tepki Günü",
    "macro.th.day1_move": "1. Gün Tepkisi",
    "macro.th.day1_bps": "1. Gün Δ (bps)",
    "macro.th.drift5_move": "5G Seyir",
    "macro.th.drift5_bps": "5G Δ (bps)",
    "macro.th.vix": "T-1 VIX",
    "macro.th.value": "Veri Değeri",

    // Screener Workspace
    "screener.univ.all": "Tüm ABD Hisseleri",
    "screener.univ.catalyst": "Katalizör Analizi",
    "screener.univ.watchlist": "İzleme Listem",
    "screener.toolbar.filter": "Filtre",
    "screener.filter.all": "Tümü",
    "screener.filter.mega_cap": "Mega Cap",
    "screener.filter.high_growth": "Yüksek Büyüme",
    "screener.filter.value_pe": "Düşük F/K",
    "screener.filter.high_margin": "Yüksek Marj",
    "screener.filter.upcoming_14d": "Yaklaşan 14G",
    "screener.filter.rich": "Pahalı",
    "screener.filter.fair": "Adil",
    "screener.filter.cheap": "Ucuz",
    "screener.filter.momentum": "Momentum",
    "screener.filter.mean_rev": "Geri Dönüş",
    "screener.search_placeholder": "Hisse filtrele...",
    "screener.filters_btn": "Filtreler",
    "screener.refresh_title": "Tarayıcı tablosunu yenile",
    "screener.cat.all": "Tüm Filtreler",
    "screener.cat.profile": "Piyasa Profili",
    "screener.cat.fundamentals": "Değerleme & Temel",
    "screener.cat.catalyst": "Opsiyon & Bilanço",
    "screener.opt.any": "Tümü",
    "screener.facet.mcap": "Piyasa Değeri",
    "screener.mcap.mega": "Mega (>$200B)",
    "screener.mcap.large": "Büyük ($10B–$200B)",
    "screener.mcap.mid": "Orta ($2B–$10B)",
    "screener.mcap.small": "Küçük (<$2B)",
    "screener.mcap.gt50": "> $50B",
    "screener.mcap.gt100": "> $100B",
    "screener.facet.sector": "Sektör",
    "screener.facet.all_sectors": "Tüm Sektörler",
    "screener.facet.country": "Ülke",
    "screener.country.us": "ABD",
    "screener.country.non_us": "ABD Dışı",
    "screener.country.china": "Çin",
    "screener.country.canada": "Kanada",
    "screener.country.israel": "İsrail",
    "screener.country.uk": "Birleşik Krallık",
    "screener.facet.price": "Fiyat ($)",
    "screener.price.u20": "$20 Altı",
    "screener.price.u50": "$50 Altı",
    "screener.price.50_200": "$50 – $200",
    "screener.price.o100": "$100 Üstü",
    "screener.price.o200": "$200 Üstü",
    "screener.price.o500": "$500 Üstü",
    "screener.facet.chg": "1G Değişim",
    "screener.chg.up": "Artı (>0%)",
    "screener.chg.up3": "Artı ≥ 3%",
    "screener.chg.up5": "Artı ≥ 5%",
    "screener.chg.dn": "Eksi (<0%)",
    "screener.chg.dn3": "Eksi ≤ -3%",
    "screener.chg.dn5": "Eksi ≤ -5%",
    "screener.facet.vol": "Hacim",
    "screener.facet.pe": "F/K (P/E)",
    "screener.pe.u15": "Düşük (<15)",
    "screener.pe.u25": "25 Altı",
    "screener.pe.o30": "30 Üstü",
    "screener.pe.o50": "50 Üstü",
    "screener.facet.ps": "PD/Satış (P/S)",
    "screener.facet.op_margin": "Faaliyet Marjı",
    "screener.facet.upcoming": "Yaklaşan",
    "screener.facet.any_window": "Tüm Tarihler",
    "screener.facet.next_7": "Sonraki 7G",
    "screener.facet.next_14": "Sonraki 14G",
    "screener.facet.next_30": "Sonraki 30G",
    "screener.facet.next_60": "Sonraki 60G",
    "screener.facet.rev_yoy": "Gelir Yıllık %",
    "screener.yoy.pos": "Pozitif (>0%)",
    "screener.yoy.neg": "Negatif (<0%)",
    "screener.facet.net_margin": "Net Marj",
    "screener.nm.pos": "Kârlı (>0%)",
    "screener.nm.neg": "Zarar (<0%)",
    "screener.facet.gross_margin": "Brüt Marj",
    "screener.facet.rev_trend": "Gelir Eğilimi",
    "screener.trend.expanding": "Büyüyor",
    "screener.trend.stable": "Dengeli",
    "screener.trend.contracting": "Daralıyor",
    "screener.facet.min_implied": "Min Beklenen",
    "screener.facet.any_implied": "Tümü",
    "screener.facet.atm_iv": "ATM IV",
    "screener.iv.low": "Düşük (<35%)",
    "screener.iv.mid": "Orta (35–60%)",
    "screener.iv.high": "Yüksek (≥60%)",
    "screener.iv.extreme": "Çok Yüksek (≥80%)",
    "screener.facet.min_beat": "Min EPS %",
    "screener.facet.any_beat": "Tümü",
    "screener.facet.drift5": "5G Seyir",
    "screener.drift.pos": "Pozitif (>0%)",
    "screener.drift.strong": "Güçlü (≥+2%)",
    "screener.drift.neg": "Negatif (<0%)",
    "screener.view.overview": "Genel Bakış",
    "screener.view.valuation": "Değerleme",
    "screener.view.fundamentals": "Temel Veriler",
    "screener.view.options": "Opsiyon & Vol",
    "screener.view.behavior": "Bilanço Tepkisi",
    "screener.rows_per_page": "Satır",
    "screener.prev_page": "Önceki",
    "screener.next_page": "Sonraki",
    "screener.reset_filters": "Filtreleri Temizle",
    "screener.reset_filters_title": "Tüm aktif filtreleri sıfırla",
    "screener.err_title": "Tarayıcı Yüklenemedi",
    "screener.err_desc": "Tarayıcı verileri şu anda alınamadı. Lütfen tekrar deneyin.",
    "screener.err_detail": "Tarayıcı yüklenemedi. {detail}",
    "screener.empty_title": "Henüz Hazır Hisse Yok",
    "screener.empty_body": "Tarayıcı, takip edilen hisselerin bilanço tepkilerini, opsiyon beklentisi ile gerçekleşen hareket farkını ve günlük zaman erimesini karşılaştırır. Eklemek için <strong>Bilanço Hafızası</strong> sekmesinden bir hisse açın.",
    "screener.empty_goto": "Bilanço Hafızasını Aç",
    "screener.panel.title": "KATALİZÖR TARAYICI",
    "screener.meta_showing": "{shown} / {total} hisse{warming}",
    "screener.meta_loading": "Tarayıcı yükleniyor...",
    "screener.meta_warming": " · {target} hisse hazırlanıyor...",
    "screener.meta_empty_warming": "0 / {target} · İzleme listesi hazırlanıyor...",
    "screener.meta_empty_zero": "0 / 0 hazır hisse",
    "screener.table_meta": "{q} Çeyrek · {wl} takip hissesi{asof} · Detay için satıra tıklayın",
    "screener.table_meta_v2": "{filtered} / {total} ABD hissesi{asof} · Bilanço Hafızasını açmak için satıra tıklayın",
    "screener.table_meta_catalyst": "{filtered} / {total} Katalizör Analizi hissesi ({q}Ç){asof} · Detay için satıra tıklayın",
    "screener.table_meta_watchlist": "{filtered} / {total} izleme listesi hissesi{hint}{asof} · Detay için satıra tıklayın",
    "screener.watchlist_filtered_hint": " (filtrelenmiş)",
    "screener.csv_title": "Filtrelenmiş tarayıcı tablosunu CSV olarak indir",
    "screener.table_empty": "Seçilen filtrelere uyan hisse bulunamadı.",
    "screener.row_title": "{sym} hissesini Bilanço Hafızasında aç",
    "screener.implied_pure_title": "Saf Bilanço Opsiyon Beklentisi",
    "screener.implied_total_title": "Toplam Vade Opsiyon Beklentisi",
    "screener.realized_title": "Medyan gerçekleşen: {val}",
    "screener.col.ticker": "HİSSE",
    "screener.col.mcap": "PİY. DEĞERİ",
    "screener.col.spot": "FİYAT",
    "screener.col.chg": "1G %",
    "screener.col.vol": "HACİM",
    "screener.col.pe": "F/K",
    "screener.col.ps": "PD/SATIŞ",
    "screener.col.net_inc": "NET KÂR",
    "screener.col.cash": "NAKİT",
    "screener.col.country": "ÜLKE",
    "screener.col.next_earn": "BİLANÇO",
    "screener.col.implied": "BEKLENEN",
    "screener.col.realized": "GERÇEKLEŞEN",
    "screener.col.pricing": "FİYATLAMA",
    "screener.col.rev_yoy": "GELİR YILLIK",
    "screener.col.q_rev": "ÇEY. GELİR",
    "screener.col.net_margin": "NET MARJ",
    "screener.col.gross_margin": "BRÜT MARJ",
    "screener.col.op_margin": "FAAL. MARJ",
    "screener.col.rev_trend": "EĞİLİM",
    "screener.col.exceed": "AŞIM %",
    "screener.col.atm_iv": "ATM IV",
    "screener.col.beat": "EPS ÜSTÜ",
    "screener.col.up": "YÜKSELİŞ %",
    "screener.col.follow_thru": "DEVAM %",
    "screener.col.gap_fade": "GERİ ÇEK.",
    "screener.col.drift5": "5G SEYİR",
    "screener.col.drift20": "20G SEYİR",
    "screener.col.theta": "GÜNLÜK THETA",

    // Footer & Card Modal
    "footer.disclaimer": "Piyasa verileri ve opsiyon modelleri yalnızca bilgilendirme amaçlıdır — yatırım tavsiyesi değildir.",
    "modal.default_title": "Bilanço Kartı Önizleme",
    "modal.earnings_title": "{ticker} — Bilanço Hafızası Kartı (2400×1350 PNG)",
    "modal.macro_title": "{event} · {asset} — Makro Katalizör Kartı",
    "modal.loading": "Yüksek çözünürlüklü kart hazırlanıyor...",
    "modal.err_title": "Önizleme Oluşturulamadı",
    "modal.err_desc": "Kart şu anda oluşturulamadı. Lütfen tekrar deneyin.",

    // Toasts & Validation
    "toast.invalid_ticker": "Geçerli bir hisse sembolü girin (ör. NVDA, AAPL)",
    "toast.invalid_macro_ticker": "Geçerli bir sembol girin (harf, rakam, . veya -)",
    "toast.upcoming_refreshed": "Yaklaşan bilanço takvimi yenilendi",
    "toast.upcoming_refresh_err": "Yaklaşan takvim yenilenemedi",
    "toast.earnings_refreshed": "{ticker} bilanço analizi yenilendi",
    "toast.earnings_load_err": "{ticker} bilanço analizi yüklenemedi",
    "toast.macro_load_err": "{asset} için {event} analizi yüklenemedi",
    "toast.screener_refreshed": "Tarayıcı yenilendi",
    "toast.screener_load_err": "Tarayıcı yüklenemedi",
    "toast.watch_removed": "{sym} Hızlı İzlemeden çıkarıldı",
    "toast.watch_pinned": "{sym} Hızlı İzlemeye eklendi",
    "toast.watch_synced_one": "1 hisse Hızlı İzlemeye aktarıldı",
    "toast.watch_synced_many": "{count} hisse Hızlı İzlemeye aktarıldı",
    "toast.watch_link_copied": "İzleme listesi bağlantısı kopyalandı — eşitlemek için başka cihazda açın",
    "toast.watch_link_err": "Bağlantı kopyalanamadı",
    "toast.png_downloaded": "PNG kart indirildi",
    "toast.png_unavail": "PNG kart indirme geçici olarak kullanılamıyor. Birazdan tekrar deneyin.",
    "toast.png_rate_limit": "Çok fazla indirme isteği — lütfen kısa bir süre bekleyin.",
    "toast.png_not_found": "Bu seçim için kart oluşturulamıyor.",
    "toast.png_invalid": "Kart dışa aktarımı için geçersiz parametreler.",
    "toast.png_err": "PNG kart şu anda indirilemedi. Lütfen tekrar deneyin.",
    "toast.csv_earnings_empty": "İndirilecek geçmiş bilanço satırı yok",
    "toast.csv_earnings_ok_one": "{ticker} bilanço CSV indirildi (1 satır)",
    "toast.csv_earnings_ok": "{ticker} bilanço CSV indirildi ({count} satır)",
    "toast.csv_macro_empty": "İndirilecek makro tepki satırı yok",
    "toast.csv_macro_ok_one": "{event} {asset} makro CSV indirildi (1 satır)",
    "toast.csv_macro_ok": "{event} {asset} makro CSV indirildi ({count} satır)",
    "toast.csv_screener_empty": "İndirilecek tarayıcı satırı yok",
    "toast.csv_screener_ok_one": "Tarayıcı CSV indirildi (1 hisse)",
    "toast.csv_screener_ok": "Tarayıcı CSV indirildi ({count} hisse)",
  },
};

const TR_VALUATION = {
  rich: "Pahalı",
  fair: "Adil",
  cheap: "Ucuz",
  "n/a": "—",
};

const TR_STYLE = {
  momentum: "Momentum",
  "mean-rev": "Geri Dönüş",
  balanced: "Dengeli",
  "n/a": "—",
};

const TR_GAP_BEHAVIOR = {
  "Gap-Up & Go": "Artı Açılış & Devam",
  "Gap-Up & Fade": "Artı Açılış & Satış",
  "Gap-Down & Go": "Eksi Açılış & Devam",
  "Gap-Down & Bounce": "Eksi Açılış & Tepki",
  "Gap-Down & Drop": "Eksi Açılış & Düşüş",
  "Flat Open": "Yatay Açılış",
};

const TR_SECTOR = {
  "Tech & AI": "Teknoloji & YZ",
  Semis: "Yarı İletken",
  Software: "Yazılım",
  Financials: "Finans",
  Healthcare: "Sağlık",
  Consumer: "Tüketim",
  "Energy & Ind": "Enerji & Sanayi",
  "Fintech & Growth": "Fintek & Büyüme",
  Other: "Diğer",
};

const TR_TREND = {
  expanding: "Büyüyor",
  accelerating: "Hızlanıyor",
  stable: "Dengeli",
  decelerating: "Yavaşlıyor",
  contracting: "Daralıyor",
};

const TR_VIX_REGIME = {
  Low: "Düşük",
  Normal: "Normal",
  Elevated: "Yüksek",
  High: "Çok Yüksek",
};

const TR_COUNTRY = {
  "United States": "ABD",
  China: "Çin",
  Canada: "Kanada",
  Israel: "İsrail",
  "United Kingdom": "Birleşik Krallık",
  Ireland: "İrlanda",
  Netherlands: "Hollanda",
  Switzerland: "İsviçre",
  Germany: "Almanya",
  France: "Fransa",
  Japan: "Japonya",
  Taiwan: "Tayvan",
  "South Korea": "Güney Kore",
  India: "Hindistan",
  Brazil: "Brezilya",
  Mexico: "Meksika",
  Australia: "Avustralya",
  Singapore: "Singapur",
  "Hong Kong": "Hong Kong",
  Sweden: "İsveç",
  Denmark: "Danimarka",
  Spain: "İspanya",
  Italy: "İtalya",
  Belgium: "Belçika",
  Bermuda: "Bermuda",
  "Cayman Islands": "Cayman Adaları",
};

export function getLang() {
  return VALID_LANGS.has(state.lang) ? state.lang : "en";
}

export function tMonths() {
  return MONTHS[getLang()] || MONTHS.en;
}

export function t(key, vars = {}) {
  const lang = getLang();
  const dict = MESSAGES[lang] || MESSAGES.en;
  let str = Object.prototype.hasOwnProperty.call(dict, key)
    ? dict[key]
    : Object.prototype.hasOwnProperty.call(MESSAGES.en, key)
    ? MESSAGES.en[key]
    : key;
  for (const [k, v] of Object.entries(vars)) {
    str = str.replaceAll(`{${k}}`, String(v ?? ""));
  }
  return str;
}

export function tValuation(raw, uppercase = false) {
  const val = String(raw || "N/A");
  const out = getLang() === "tr" ? TR_VALUATION[val.toLowerCase()] || val : val;
  return uppercase ? out.toLocaleUpperCase(getLang() === "tr" ? "tr-TR" : "en-US") : out;
}

export function tStyle(raw) {
  const val = String(raw || "N/A");
  return getLang() === "tr" ? TR_STYLE[val.toLowerCase()] || val : val;
}

export function tGapBehavior(raw) {
  const val = String(raw || "Flat Open");
  return getLang() === "tr" ? TR_GAP_BEHAVIOR[val] || val : val;
}

export function tSector(raw) {
  const val = String(raw || "").trim();
  if (!val) return "";
  return getLang() === "tr" ? TR_SECTOR[val] || val : val;
}

export function tTrend(raw) {
  const val = String(raw || "").trim();
  if (!val) return "";
  return getLang() === "tr" ? TR_TREND[val.toLowerCase()] || val : val;
}

export function tVixRegimeLabel(raw) {
  const val = String(raw || "");
  return getLang() === "tr" ? TR_VIX_REGIME[val] || val : val;
}

export function tCountry(raw) {
  const val = String(raw || "").trim();
  if (!val) return "";
  return getLang() === "tr" ? TR_COUNTRY[val] || val : val;
}

export function tApiError(rawDetail) {
  const msg = String(rawDetail || "").trim();
  if (!msg || getLang() !== "tr") return msg;
  if (/vix_min\s+cannot\s+be\s+greater\s+than\s+vix_max/i.test(msg)) {
    return "Minimum VIX değeri maksimum VIX değerinden büyük olamaz.";
  }
  if (/must\s+be\s+a\s+finite\s+number\s+between\s+0\s+and\s+150/i.test(msg)) {
    return "VIX filtresi 0 ile 150 arasında geçerli bir sayı olmalıdır.";
  }
  if (/invalid\s+numeric\s+value/i.test(msg)) {
    return "Geçersiz sayısal filtre değeri girdiniz.";
  }
  if (/unsupported\s+macro\s+event/i.test(msg)) {
    return "Desteklenmeyen makro veri türü.";
  }
  if (/invalid\s+ticker|invalid\s+asset/i.test(msg)) {
    return "Geçersiz sembol biçimi.";
  }
  if (/no\s+(?:earnings|price|market|historical).*found|not\s+found|no\s+data\s+for/i.test(msg)) {
    return "Bu sembol için piyasa veya bilanço verisi bulunamadı.";
  }
  if (/temporarily\s+unavailable|rate\s+limit|too\s+many\s+requests/i.test(msg)) {
    return "Piyasa verisi sağlayıcısına şu an erişilemiyor. Kısa süre sonra tekrar deneyin.";
  }
  return msg;
}

export function tOptionsNote(rawNote) {
  const note = String(rawNote || "");
  if (!note || getLang() !== "tr") return note;
  if (/forward-variance term-structure decomposition/i.test(note)) {
    return "İleri varyans vade yapısı ayrıştırmasıyla (bilanço sonrası vs öncesi ATM IV) izole edilmiştir.";
  }
  if (/total expiry/i.test(note) && /pre-earnings/i.test(note)) {
    return "Bilanço öncesi vade bulunamadığından toplam vade opsiyon beklentisi gösteriliyor.";
  }
  if (/fallback|0\.85/i.test(note)) {
    return "ATM straddle fiyatından 0.85 katsayısıyla tahmin edilen toplam vade beklentisi.";
  }
  return note;
}

export function loadSavedLang() {
  try {
    const params = new URLSearchParams(window.location.search || "");
    const urlLang = (params.get("lang") || "").trim().toLowerCase();
    if (VALID_LANGS.has(urlLang)) return urlLang;
  } catch {
    // ignore URL parse issues
  }
  try {
    const saved = (window.localStorage.getItem(LANG_STORAGE_KEY) || "").trim().toLowerCase();
    if (VALID_LANGS.has(saved)) return saved;
  } catch {
    // ignore storage errors
  }
  return "en";
}

export function saveLang(lang) {
  try {
    window.localStorage.setItem(LANG_STORAGE_KEY, lang);
  } catch {
    // ignore storage errors
  }
}

export function applyStaticTranslations() {
  const lang = getLang();
  document.documentElement.lang = lang;
  document.title = t("page.title");

  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const key = el.dataset.i18n;
    if (key) el.textContent = t(key);
  });

  // Preserve trailing child elements (e.g. <span class="sort-ind"></span> inside <th>)
  document.querySelectorAll("[data-i18n-lead]").forEach((el) => {
    const key = el.dataset.i18nLead;
    if (!key) return;
    const translated = t(key);
    if (el.firstChild && el.firstChild.nodeType === Node.TEXT_NODE) {
      el.firstChild.nodeValue = translated;
    } else {
      el.insertBefore(document.createTextNode(translated), el.firstChild);
    }
  });

  document.querySelectorAll("[data-i18n-html]").forEach((el) => {
    const key = el.dataset.i18nHtml;
    if (key) el.innerHTML = t(key);
  });

  document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
    const key = el.dataset.i18nPlaceholder;
    if (key) el.setAttribute("placeholder", t(key));
  });

  document.querySelectorAll("[data-i18n-title]").forEach((el) => {
    const key = el.dataset.i18nTitle;
    if (key) el.setAttribute("title", t(key));
  });

  document.querySelectorAll("[data-i18n-aria]").forEach((el) => {
    const key = el.dataset.i18nAria;
    if (key) el.setAttribute("aria-label", t(key));
  });

  // Translate Screener sector <option> labels while keeping raw English option values intact
  const sectorSel = $("screener-sector-filter");
  if (sectorSel) {
    Array.from(sectorSel.options).forEach((opt) => {
      if (!opt.value) {
        opt.textContent = t("screener.facet.all_sectors");
      } else {
        opt.textContent = tSector(opt.value);
      }
    });
  }

  // Sync EN / TR toggle buttons
  document.querySelectorAll("#lang-toggle .lang-btn").forEach((btn) => {
    const active = btn.dataset.lang === lang;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
  });
}

export function setLang(nextLang, { persist = true } = {}) {
  const normalized = VALID_LANGS.has(String(nextLang || "").toLowerCase())
    ? String(nextLang).toLowerCase()
    : "en";
  state.lang = normalized;
  if (persist) saveLang(normalized);
  applyStaticTranslations();
  return normalized;
}
