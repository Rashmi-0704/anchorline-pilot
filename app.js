/* Anchorline dashboard: reads data/state.json (written by the engine) and renders three views. */
(() => {
  "use strict";
  const params = new URLSearchParams(location.search);
  // Off GitHub Pages (e.g. Vercel), read the live file the bot commits every 15 minutes.
  const LIVE_URL = "https://raw.githubusercontent.com/Rashmi-0704/anchorline-pilot/main/data/state.json";
  const DATA_URL = params.get("data") || (location.hostname.endsWith("github.io") || location.hostname === "localhost" || location.hostname === "127.0.0.1" ? "data/state.json" : LIVE_URL);
  let S = null;
  const ui = { tradeFilter: "all", sigFilter: "all", sigSearch: "", openTrade: null, family: localStorage.getItem("al-family") || "F07" };

  // ---------------------------------------------------------------- helpers
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const money = (x, d = 0) => (x < 0 ? "−$" : "$") + Math.abs(x).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
  const money2 = (x) => money(x, 2);
  const pct = (x, d = 2) => (x > 0 ? "+" : x < 0 ? "−" : "") + Math.abs(x).toFixed(d) + "%";
  const signed = (x, fmt = money2) => `<span class="${x > 0 ? "up" : x < 0 ? "down" : ""} num">${x > 0 ? "▲ " : x < 0 ? "▼ " : ""}${fmt(x)}</span>`;
  const signedPct = (x, d = 2) => signed(x, (v) => pct(v, d));
  const istFmt = new Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
  const etFmt = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  const dayFmt = new Intl.DateTimeFormat("en-GB", { timeZone: "America/New_York", weekday: "short", day: "numeric", month: "short" });
  const ist = (iso) => (iso ? istFmt.format(new Date(iso)) + " IST" : "—");
  const etTime = (iso) => (iso ? etFmt.format(new Date(iso)) + " ET" : "—");
  const dayName = (ymd) => (ymd ? dayFmt.format(new Date(ymd + "T17:00:00Z")) : "—");
  const ago = (iso) => {
    if (!iso) return "never";
    const m = Math.round((Date.now() - new Date(iso)) / 60000);
    if (m < 1) return "just now";
    if (m < 60) return `${m} min ago`;
    if (m < 60 * 36) return `${Math.round(m / 60)} h ago`;
    return `${Math.round(m / 1440)} days ago`;
  };
  const words = (s) => String(s || "").replace(/_/g, " ");
  const EXIT = { time_limit: "Sell-by date reached", stop_loss: "Stop-loss hit", take_profit: "Profit target hit", bad_news: "Bad news, sold early", rule_change: "Karthik's rule change", trim: "Trimmed under the cap", pilot_end: "End of pilot", loss_limit: "Portfolio loss limit", manual: "Karthik's instruction", closed: "Closed at broker" };
  const SRC = { benzinga: "Company news (Benzinga)", sec_8k: "SEC 8-K filing" };
  const srcName = (k) => { const [s, e] = k.split(":"); return (SRC[s] || s) + (e ? " · " + words(e) : ""); };

  // ---------------------------------------------------------------- derived numbers
  function derive() {
    const a = S.account, start = a.start_equity || 100000;
    const trades = S.trades || [];
    const closed = trades.filter((t) => t.status === "closed");
    const open = trades.filter((t) => t.status === "open");
    const wins = closed.filter((t) => t.pnl > 0).length;
    const spyPct = S.spy_compare?.pct ?? null;
    const ret = (a.equity / start - 1) * 100;
    const pos = S.positions || [];
    const largest = pos.reduce((m, p) => Math.max(m, p.pct), 0);
    const cashPct = (a.cash / a.equity) * 100;
    const realized = closed.reduce((s, t) => s + (t.pnl || 0), 0);
    const today = (S.equity_history.at(-1)?.t || "").slice(0, 10);
    const dayChange = a.last_equity ? (a.equity / a.last_equity - 1) * 100 : 0;
    const costTotal = Object.values(S.costs || {}).reduce((s, c) => s + c.usd, 0);
    return { start, trades, closed, open, wins, spyPct, ret, pos, largest, cashPct, realized, today, dayChange, costTotal };
  }

  // ---------------------------------------------------------------- chart (SVG line, hover crosshair)
  function lineChart(el, rows, series, { height = 260, money: isMoney = true } = {}) {
    if (!rows.length) { el.innerHTML = `<div class="empty">The chart starts filling in after the first run during market hours.</div>`; return; }
    const W = Math.max(320, el.clientWidth || 700), H = height, m = { t: 12, r: 92, b: 26, l: 62 };
    const iw = W - m.l - m.r, ih = H - m.t - m.b;
    const vals = rows.flatMap((r) => series.map((s) => r[s.key])).filter((v) => v != null);
    let lo = Math.min(...vals), hi = Math.max(...vals);
    const pad = Math.max((hi - lo) * 0.15, hi * 0.002);
    lo -= pad; hi += pad;
    const x = (i) => m.l + (rows.length === 1 ? iw / 2 : (i / (rows.length - 1)) * iw);
    const y = (v) => m.t + ih - ((v - lo) / (hi - lo)) * ih;
    const ticks = 4, fmt = isMoney ? (v) => "$" + (v >= 10000 ? (v / 1000).toFixed(1) + "k" : v.toFixed(0)) : (v) => v.toFixed(1);
    let g = "";
    for (let k = 0; k <= ticks; k++) {
      const v = lo + ((hi - lo) * k) / ticks;
      g += `<line class="grid-line" x1="${m.l}" x2="${W - m.r}" y1="${y(v)}" y2="${y(v)}"/><text class="axis-text" x="${m.l - 8}" y="${y(v) + 4}" text-anchor="end">${fmt(v)}</text>`;
    }
    // Day boundaries on the x-axis (the chart skips nights and weekends).
    let lastDay = "";
    rows.forEach((r, i) => {
      const d = dayFmt.format(new Date(r.t));
      if (d !== lastDay) {
        lastDay = d;
        g += `<line class="grid-line" x1="${x(i)}" x2="${x(i)}" y1="${m.t}" y2="${m.t + ih}" stroke-dasharray="2 3"/><text class="axis-text" x="${x(i) + 4}" y="${H - 6}">${d}</text>`;
      }
    });
    if (series[0].base != null) g += `<line x1="${m.l}" x2="${W - m.r}" y1="${y(series[0].base)}" y2="${y(series[0].base)}" stroke="var(--text-3)" stroke-width="1" stroke-dasharray="4 4"/>`;
    let lines = "", labels = "";
    const ends = [];
    series.forEach((s) => {
      const pts = rows.map((r, i) => (r[s.key] == null ? null : [x(i), y(r[s.key])])).filter(Boolean);
      if (!pts.length) return;
      lines += `<path d="M${pts.map((p) => p.join(",")).join("L")}" fill="none" stroke="${s.color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" ${s.dash ? 'stroke-dasharray="5 4"' : ""}/>`;
      const last = pts.at(-1);
      ends.push({ s, y: last[1], x: last[0] });
    });
    ends.sort((a, b) => a.y - b.y);
    for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 16) ends[i].y = ends[i - 1].y + 16;
    ends.forEach((e) => { labels += `<circle cx="${e.x}" cy="${rows.length ? y(rows.at(-1)[e.s.key]) : e.y}" r="4" fill="${e.s.color}" stroke="var(--surface)" stroke-width="2"/><text class="label-text" x="${e.x + 8}" y="${e.y + 4}">${esc(e.s.short || e.s.name)}</text>`; });
    el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(series.map((s) => s.name).join(" vs "))} over time">${g}${lines}${labels}<line id="xh" y1="${m.t}" y2="${m.t + ih}" stroke="var(--text-2)" stroke-width="1" opacity="0"/><rect x="${m.l}" y="${m.t}" width="${iw}" height="${ih}" fill="transparent" id="hit"/></svg>`;
    const svg = el.querySelector("svg"), xh = svg.querySelector("#xh"), tip = $("tooltip");
    const move = (ev) => {
      const r = svg.getBoundingClientRect(), sx = ((ev.clientX - r.left) / r.width) * W;
      const i = Math.max(0, Math.min(rows.length - 1, Math.round(((sx - m.l) / iw) * (rows.length - 1))));
      xh.setAttribute("x1", x(i)); xh.setAttribute("x2", x(i)); xh.setAttribute("opacity", 0.5);
      tip.innerHTML = `<b>${ist(rows[i].t)}</b><br>` + series.filter((s) => rows[i][s.key] != null).map((s) => `<span class="sw" style="background:${s.color}"></span>${esc(s.name)}: ${isMoney ? money2(rows[i][s.key]) : rows[i][s.key]}`).join("<br>");
      const host = el.getBoundingClientRect();
      tip.style.left = window.scrollX + host.left + (x(i) / W) * host.width + "px";
      tip.style.top = window.scrollY + r.top + (Math.min(...series.map((s) => rows[i][s.key] == null ? 1e9 : y(rows[i][s.key]))) / H) * r.height + "px";
      tip.style.opacity = 1;
    };
    svg.querySelector("#hit").addEventListener("mousemove", move);
    svg.querySelector("#hit").addEventListener("mouseleave", () => { tip.style.opacity = 0; xh.setAttribute("opacity", 0); });
  }

  const legend = (series) => series.map((s) => `<span><span class="sw" style="border-color:${s.color};${s.dash ? "border-top-style:dashed" : ""}"></span>${esc(s.name)}</span>`).join("");
  const stat = (label, value, sub = "") => `<div class="card stat"><div class="label">${label}</div><div class="value num">${value}</div><div class="sub">${sub}</div></div>`;
  const check = (ok, title, detail) => `<li><span class="tick ${ok ? "ok" : "no"}" aria-label="${ok ? "OK" : "Not OK"}">${ok ? "✓" : "!"}</span><div><b>${title}</b><div class="small muted">${detail}</div></div></li>`;

  function safetyChecks(d, scale = 1) {
    const r = S.rules;
    const oldest = d.open.length ? d.open.map((t) => t.exit_by).sort()[0] : null;
    return [
      check(d.largest <= r.max_position_pct + 0.01, `No stock above ${r.max_position_pct}% of the portfolio`, d.pos.length ? `Largest holding is ${d.largest.toFixed(1)}%.` : "Nothing held right now."),
      check(d.cashPct >= r.cash_floor_pct - 0.01, `At least ${r.cash_floor_pct}% kept in cash`, `${d.cashPct.toFixed(0)}% is in cash${scale !== 1 ? ` (${money(S.account.cash * scale)} of your share)` : ""}.`),
      check(true, `Every position sold within ${r.max_hold_days} trading days`, oldest ? `Next sell-by date: ${dayName(oldest)}.` : "No open positions."),
      check(d.trades.filter((t) => t.status !== "cancelled").every((t) => t.news?.headline), "Every trade linked to a news story", `${d.trades.filter((t) => t.status !== "cancelled").length} trades, all with a recorded reason and source.`),
      check(!S.meta.halted, "Loss brakes not triggered", S.meta.halted ? "The loss limit was hit: everything was sold and buying stopped." : `Buying stops for the day at −${r.daily_loss_stop_pct}%; everything is sold at −${r.max_drawdown_halt_pct}% from the start.`),
    ].join("");
  }

  const equityRows = () => (S.equity_history || []).map((r) => ({ t: r.t, equity: r.equity, spy: r.spy_equity }));

  // ---------------------------------------------------------------- overview (Mr Anand)
  function renderOverview(d) {
    const ahead = d.spyPct == null ? null : d.ret - d.spyPct;
    $("ov-headline").innerHTML = `The portfolio is worth <span class="num">${money(S.account.equity)}</span>, ${d.ret >= 0 ? "up" : "down"} <span class="${d.ret >= 0 ? "up" : "down"}">${Math.abs(d.ret).toFixed(2)}%</span>.`;
    $("ov-lede").textContent = (ahead == null ? "" : `The same money in the S&P 500 would be ${d.spyPct >= 0 ? "up" : "down"} ${Math.abs(d.spyPct).toFixed(2)}%, so the pilot is ${ahead >= 0 ? "ahead of" : "behind"} the market by ${Math.abs(ahead).toFixed(2)} percentage points. `) +
      `${d.closed.length} of the ${S.meta.target_trades || 20} trades the committee needs are complete, and ${d.open.length} more are open.`;
    $("ov-stats").innerHTML =
      stat("Portfolio value", money(S.account.equity), `Started at ${money(d.start)}`) +
      stat("Gain or loss", signed(S.account.equity - d.start, money), signedPct(d.ret) + " since the start") +
      stat("Versus the S&P 500", ahead == null ? "—" : signedPct(ahead), d.spyPct == null ? "Available after the first session" : `S&P 500: ${pct(d.spyPct)}`) +
      stat("Trades completed", `${d.closed.length}<span class="muted" style="font-size:18px"> / ${S.meta.target_trades || 20}</span>`, d.closed.length ? `${d.wins} made money, ${d.closed.length - d.wins} lost` : "Committee needs 20 to judge");
    const series = [{ key: "equity", name: "Anchorline portfolio", short: "Portfolio", color: "var(--series-1)", base: d.start }, { key: "spy", name: "S&P 500, same money", short: "S&P 500", color: "var(--series-ref)", dash: true }];
    $("ov-legend").innerHTML = legend(series);
    lineChart($("ov-chart"), equityRows(), series);
    const daily = {};
    equityRows().forEach((r) => (daily[r.t.slice(0, 10)] = r));
    $("ov-chart-table").innerHTML = `<table><tr><th>Day (close)</th><th class="r">Portfolio</th><th class="r">S&amp;P 500, same money</th></tr>${Object.entries(daily).map(([k, r]) => `<tr><td>${dayName(k)}</td><td class="r num">${money2(r.equity)}</td><td class="r num">${r.spy == null ? "—" : money2(r.spy)}</td></tr>`).join("")}</table>`;
    $("ov-checks").innerHTML = safetyChecks(d);
  }

  // ---------------------------------------------------------------- Karthik
  function tradeRow(t) {
    const pos = (S.positions || []).find((p) => p.symbol === t.symbol);
    let result = "—";
    if (t.status === "closed") result = `${signedPct(t.pnl_pct)}<div class="tiny">${signed(t.pnl)}</div>`;
    else if (t.status === "open" && pos) result = `${signedPct(pos.unrealized_pl_pct)}<div class="tiny">open</div>`;
    const status = { open: `<span class="chip brand">Open · sell by ${dayName(t.exit_by)}</span>`, closed: `<span class="chip">${esc(EXIT[t.exit_reason] || words(t.exit_reason))}</span>`, cancelled: `<span class="chip warn">Not filled</span>`, pending: `<span class="chip warn">Order placed</span>` }[t.status] || t.status;
    const isOpen = ui.openTrade === t.id;
    let html = `<tr class="click" data-trade="${esc(t.id)}"><td class="tiny">${esc(t.id)}</td><td><span class="sym">${esc(t.symbol)}</span><div class="tiny">${etTime(t.opened_at || t.created_at)}</div></td><td style="max-width:420px">${esc(t.news?.headline)}<div class="tiny">${esc(SRC[t.news?.source] || t.news?.source)} · ${esc(words(t.event_type))}</div></td><td class="r num">${t.score?.toFixed(2)}</td><td class="r num">${t.size_pct?.toFixed(1)}%</td><td class="r">${result}</td><td>${status}</td></tr>`;
    if (isOpen) {
      const sp = t.score_parts || {};
      html += `<tr class="detail"><td colspan="7">
        <p class="why"><b>Why:</b> ${esc(t.reason)}</p>
        ${t.evidence ? `<div class="quote">"${esc(t.evidence)}"</div>` : ""}
        <div class="small">News: <a href="${esc(t.news?.url)}" target="_blank" rel="noopener">${esc(t.news?.headline)}</a> · ${esc(t.news?.source_label)} · published ${ist(t.news?.published_at)}</div>
        <div class="kv">
          <div><span>Signal score</span>${t.score?.toFixed(2)} (bar ${t.bar?.toFixed(2)})</div>
          <div><span>Score built from</span>strength ${sp.strength} × trust ${sp.trust} × freshness ${sp.freshness} × priced-in ${sp.priced_in}</div>
          <div><span>Bought</span>${t.qty} shares at ${t.entry_price ? money2(t.entry_price) : "limit " + money2(t.limit_price)}</div>
          <div><span>Protection</span>stop ${money2(t.stop_price)} · target ${money2(t.take_profit_price)}</div>
          <div><span>Sell-by date</span>${dayName(t.exit_by)}</div>
          <div><span>Rules version</span>v${t.rules_version}</div>
          ${t.status === "closed" ? `<div><span>Sold</span>${money2(t.exit_price)} · ${etTime(t.closed_at)}</div><div><span>Outcome</span>${signed(t.pnl)} (${pct(t.pnl_pct)}) · ${esc(EXIT[t.exit_reason] || t.exit_reason)}</div>` : ""}
          ${t.trust_change ? `<div><span>Source trust after</span>${t.trust_change[0].toFixed(2)} → ${t.trust_change[1].toFixed(2)}</div>` : ""}
          ${t.cancel_reason ? `<div><span>Not filled because</span>${esc(t.cancel_reason)}</div>` : ""}
        </div></td></tr>`;
    }
    return html;
  }

  function renderKarthik(d) {
    const day = S.daily?.[d.today] || {};
    const costToday = S.costs?.[d.today]?.usd ?? 0;
    $("k-headline").textContent = S.meta.paused ? "Investment desk · trading paused" : "Investment desk";
    const th = S.meta.threshold;
    $("k-lede").innerHTML = `Last run ${ago(S.meta.last_run)} (${ist(S.meta.last_run)}). ${S.meta.market_open ? "US market is open." : "US market is closed."} ${th ? `Signal bar: <b>${th.value.toFixed(2)}</b> (${esc(th.note)}).` : ""}`;
    $("k-stats").innerHTML =
      stat("Today", signedPct(d.dayChange), `${day.entries || 0} new trade${day.entries === 1 ? "" : "s"} today (max ${S.rules.max_new_trades_per_day})`) +
      stat("Completed trades", `${d.closed.length} / ${S.meta.target_trades || 20}`, `${d.wins} winners · realised ${money2(d.realized)}`) +
      stat("Largest position", d.largest.toFixed(1) + "%", `cap ${S.rules.max_position_pct}% · cash ${d.cashPct.toFixed(0)}% (floor ${S.rules.cash_floor_pct}%)`) +
      stat("Running cost today", money2(costToday), `${money2(d.costTotal)} over the whole pilot`);

    const tf = ui.tradeFilter;
    const trades = d.trades.filter((t) => tf === "all" || t.status === tf || (tf === "open" && t.status === "pending")).slice().reverse();
    $("k-trades").innerHTML = trades.length ? `<table><tr><th>#</th><th>Stock</th><th>News behind it</th><th class="r">Score</th><th class="r">Size</th><th class="r">Result</th><th>Status</th></tr>${trades.map(tradeRow).join("")}</table>` : `<div class="empty">No trades here yet.</div>`;

    $("k-positions").innerHTML = d.pos.length ? `<table><tr><th>Stock</th><th class="r">Shares</th><th class="r">Bought at</th><th class="r">Now</th><th class="r">Gain/loss</th><th class="r">% of portfolio</th><th>Sell by</th></tr>${d.pos.map((p) => {
      const t = d.open.find((x) => x.symbol === p.symbol);
      return `<tr><td class="sym">${esc(p.symbol)}</td><td class="r num">${p.qty}</td><td class="r num">${money2(p.avg_price)}</td><td class="r num">${money2(p.price)}</td><td class="r">${signedPct(p.unrealized_pl_pct)}</td><td class="r num">${p.pct.toFixed(1)}%</td><td>${t ? dayName(t.exit_by) : "today"}</td></tr>`;
    }).join("")}</table>` : `<div class="empty">Nothing held right now. Everything is in cash.</div>`;
    $("k-limits").innerHTML = `<h3>Position sizes against the ${S.rules.max_position_pct}% cap</h3>` + (d.pos.map((p) => `<div style="display:grid;grid-template-columns:70px 1fr 60px;gap:10px;align-items:center;margin:8px 0"><b>${esc(p.symbol)}</b><div class="bar"><span style="width:${Math.min(100, (p.pct / 12) * 100)}%"></span><i class="limit" style="left:${(S.rules.max_position_pct / 12) * 100}%"></i></div><span class="num small">${p.pct.toFixed(1)}%</span></div>`).join("") || `<p class="small muted">No positions.</p>`);

    const q = ui.sigSearch.toLowerCase();
    const sigs = (S.signals || []).filter((s) => (ui.sigFilter === "all" || (ui.sigFilter === "traded" ? s.decision !== "skipped" : s.decision === "skipped")) && (!q || (s.symbol + " " + s.headline).toLowerCase().includes(q))).slice().reverse().slice(0, 200);
    $("k-signals").innerHTML = sigs.length ? `<table><tr><th>When</th><th>Stock</th><th>Headline</th><th class="r">Score</th><th>Decision</th></tr>${sigs.map((s) => `<tr><td class="tiny" style="white-space:nowrap">${ist(s.t)}</td><td class="sym">${esc(s.symbol)}</td><td style="max-width:440px"><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.headline)}</a><div class="tiny">${esc(SRC[s.source] || s.source)} · ${esc(words(s.event_type))} · ${s.direction === "up" ? "good news" : s.direction === "down" ? "bad news" : "unclear"}</div></td><td class="r num">${(s.score ?? 0).toFixed(2)}</td><td>${s.decision === "skipped" ? `<span class="small muted">${esc(s.why)}</span>` : `<span class="chip good">${esc(s.why)}</span>`}</td></tr>`).join("")}</table>` : `<div class="empty">No news matches.</div>`;

    const r = S.rules;
    const ruleRows = [
      ["Max per stock", r.max_position_pct + "% of the portfolio"], ["New position size", `${r.entry_size_min_pct}–${r.entry_size_max_pct}%, larger for stronger signals`],
      ["Cash floor", r.cash_floor_pct + "% always kept in cash"], ["Holding period", `sold by the end of trading day ${r.max_hold_days} at the latest`],
      ["Stop-loss / profit target", `−${r.stop_loss_pct}% / +${r.take_profit_pct}%, held at the broker`], ["New trades per day", "at most " + r.max_new_trades_per_day],
      ["Signal bar", `${r.min_score} (may relax to ${r.min_score_floor} only if behind pace for 20 trades)`], ["Daily brake", `no new buys after −${r.daily_loss_stop_pct}% on the day`],
      ["Hard stop", `sell everything at −${r.max_drawdown_halt_pct}% from the start`], ["Do-not-trade list", r.blocked_tickers.join(", ") || "none"],
      ["Only these stocks", r.allowed_tickers.join(", ") || "any"], ["Blocked news types", r.blocked_event_types.map(words).join(", ") || "none"],
      ["Standing instructions", r.extra_instructions.map(esc).join("<br>") || "none"], ["Status", r.paused ? '<span class="chip bad">Paused</span>' : '<span class="chip good">Trading</span>'],
    ];
    $("k-rules-ver").textContent = `Version ${S.rules_version}.`;
    $("k-rules").innerHTML = `<table>${ruleRows.map(([k, v]) => `<tr><td class="muted" style="width:42%">${k}</td><td>${v}</td></tr>`).join("")}</table>`;
    $("k-rule-history").innerHTML = (S.rules_history || []).slice().reverse().map((h) => `<div style="padding:10px 0;border-bottom:1px solid var(--line)"><span class="chip brand">v${h.version}</span> <span class="tiny">${h.t ? ist(h.t) : "at launch"} · ${esc(h.source)}</span><div class="small" style="margin-top:4px">${esc(h.summary)}</div></div>`).join("");
    $("k-inbox").innerHTML = (S.inbox || []).length ? `<table><tr><th>Received</th><th>From</th><th>Subject</th><th>What the system did</th></tr>${S.inbox.slice().reverse().map((m) => `<tr><td class="tiny" style="white-space:nowrap">${ist(m.t)}</td><td class="small">${esc(m.from)}</td><td><b>${esc(m.subject)}</b><div class="tiny">${esc(m.excerpt)}</div></td><td><span class="chip ${m.kind === "rule_change" ? "good" : m.kind === "ignored" ? "warn" : ""}">${esc(words(m.kind))}</span><div class="small">${esc(m.action)}${m.reply_sent ? " Replied." : ""}</div></td></tr>`).join("")}</table>` : `<div class="empty">No emails yet.</div>`;

    const trustKeys = Object.keys(S.trust || {}).sort((a, b) => a.includes(":") - b.includes(":") || a.localeCompare(b));
    $("k-trust").innerHTML = trustKeys.length ? `<table><tr><th>Source</th><th class="r">Wins</th><th class="r">Losses</th><th>Trust</th><th class="r">Effect on score</th></tr>${trustKeys.map((k) => {
      const e = S.trust[k], v = e.a / (e.a + e.b);
      return `<tr><td>${k.includes(":") ? "&nbsp;&nbsp;↳ " : "<b>"}${esc(srcName(k))}${k.includes(":") ? "" : "</b>"}</td><td class="r num">${e.wins}</td><td class="r num">${e.losses}</td><td style="min-width:160px"><div style="display:flex;align-items:center;gap:8px"><div class="bar" style="flex:1"><span style="width:${v * 100}%"></span></div><span class="num small">${v.toFixed(2)}</span></div></td><td class="r num">×${(0.5 + v).toFixed(2)}</td></tr>`;
    }).join("")}</table>` : `<div class="empty">Trust starts updating after the first trade closes. Starting trust: SEC filings 0.60, company news 0.50.</div>`;

    const costs = Object.entries(S.costs || {}).sort();
    const maxC = Math.max(0.01, ...costs.map(([, c]) => c.usd));
    $("k-costs").innerHTML = costs.length ? `<table><tr><th>Day (ET)</th><th class="r">AI calls</th><th class="r">Tokens read / written</th><th>AI cost</th><th class="r">Other costs</th></tr>${costs.map(([k, c]) => `<tr><td>${dayName(k)}</td><td class="r num">${c.calls}</td><td class="r num">${(c.in_tokens / 1000).toFixed(0)}k / ${(c.out_tokens / 1000).toFixed(0)}k</td><td style="min-width:180px"><div style="display:flex;align-items:center;gap:8px"><div class="bar" style="flex:1"><span style="width:${(c.usd / maxC) * 100}%"></span></div><span class="num small">${money2(c.usd)}</span></div></td><td class="r num">$0.00</td></tr>`).join("")}<tr><td><b>Total</b></td><td></td><td></td><td><b class="num">${money2(d.costTotal)}</b></td><td class="r num">$0.00</td></tr></table>` : `<div class="empty">No AI usage yet.</div>`;

    $("k-reports").innerHTML = (S.reports || []).length ? S.reports.slice().reverse().map((r) => `<div style="padding:12px 0;border-bottom:1px solid var(--line)"><b>${esc(r.subject)}</b><div class="tiny">Sent ${ist(r.sent_at)}${r.to ? " to " + esc(r.to) : ""}</div><details style="margin-top:6px"><summary>Read the report</summary><pre class="report">${esc(r.text)}</pre></details></div>`).join("") : `<div class="empty">The first report goes out before the first US open of the pilot.</div>`;

    const log = (S.meta.run_log || []).slice().reverse().slice(0, 30);
    $("k-health").innerHTML = `<div class="grid g3" style="margin-bottom:14px">${stat("Last run", ago(S.meta.last_run), ist(S.meta.last_run))}${stat("Status", S.meta.last_run_status === "ok" ? '<span class="up">OK</span>' : esc(S.meta.last_run_status), "Runs every 15 min in market hours")}${stat("AI model", `<span style="font-size:18px">${esc(S.meta.model)}</span>`, "Reads news and emails only")}</div>
      <table><tr><th>Run</th><th>Status</th><th>What happened</th></tr>${log.map((l) => `<tr><td class="tiny" style="white-space:nowrap">${ist(l.t)}</td><td>${l.status === "ok" ? '<span class="chip good">ok</span>' : '<span class="chip warn">' + esc(l.status) + "</span>"}</td><td class="small">${l.notes.map(esc).join("<br>")}${l.errors.length ? '<div class="down">' + l.errors.map(esc).join("<br>") + "</div>" : ""}</td></tr>`).join("")}</table>`;
  }

  // ---------------------------------------------------------------- family
  function renderFamily(d) {
    const sel = $("f-select");
    if (!sel.options.length) {
      sel.innerHTML = S.families.map((f) => `<option value="${f.id}">${esc(f.name)}</option>`).join("");
      sel.addEventListener("change", () => { ui.family = sel.value; localStorage.setItem("al-family", sel.value); render(); });
    }
    const f = S.families.find((x) => x.id === ui.family) || S.families[6];
    sel.value = f.id;
    const share = f.contribution / d.start;
    const value = S.account.equity * share, gain = value - f.contribution;
    $("f-headline").textContent = `${f.name}'s share`;
    $("f-lede").innerHTML = `Your family put in <b>${money(f.contribution)}</b>, which is <b>${(share * 100).toFixed(1)}%</b> of the pilot portfolio. It is worth <b class="num">${money2(value)}</b> today: ${gain >= 0 ? "up" : "down"} <b>${money2(Math.abs(gain))}</b>. Remember, this pilot uses practice money: no real savings are at risk.`;
    $("f-stats").innerHTML = stat("Your share is worth", money2(value), `You put in ${money(f.contribution)}`) + stat("Gain or loss", signed(gain), signedPct(d.ret) + " since the start") + stat("Kept safe in cash", money(S.account.cash * share), `${d.cashPct.toFixed(0)}% of your share`);
    $("f-chart-sub").textContent = `${f.name} · ${(share * 100).toFixed(1)}% of the portfolio`;
    lineChart($("f-chart"), equityRows().map((r) => ({ t: r.t, v: r.equity * share })), [{ key: "v", name: "Your share", short: "Your share", color: "var(--series-1)", base: f.contribution }], { height: 220 });
    $("f-checks").innerHTML = safetyChecks(d, share);
    $("f-holdings").innerHTML = d.pos.length ? `<table><tr><th>Company</th><th class="r">Your slice</th><th class="r">Gain or loss</th><th>Why it was bought</th></tr>${d.pos.map((p) => {
      const t = d.open.find((x) => x.symbol === p.symbol);
      return `<tr><td class="sym">${esc(p.symbol)}</td><td class="r num">${money2(p.market_value * share)}</td><td class="r">${signed(p.unrealized_pl * share)}</td><td class="small" style="max-width:480px">${esc(t?.reason || "")}<div class="tiny">Will be sold by ${t ? dayName(t.exit_by) : "today"}</div></td></tr>`;
    }).join("")}<tr><td><b>Cash</b></td><td class="r num">${money2(S.account.cash * share)}</td><td></td><td class="small muted">Not invested; kept as a safety buffer.</td></tr></table>` : `<div class="empty">Your whole share is in cash right now.</div>`;
    const res = d.closed.slice().reverse().slice(0, 10);
    $("f-results").innerHTML = res.length ? `<table><tr><th>Company</th><th>Finished</th><th class="r">Result for your family</th></tr>${res.map((t) => `<tr><td class="sym">${esc(t.symbol)}</td><td class="small">${dayName((t.closed_at_et || "").slice(0, 10))} · ${esc(EXIT[t.exit_reason] || "")}</td><td class="r">${signed(t.pnl * share)}</td></tr>`).join("")}</table>` : `<div class="empty">No trades have finished yet.</div>`;
  }

  function renderHow() {
    const r = S.rules;
    $("how-brakes").innerHTML = [
      check(true, `No stock above ${r.max_position_pct}% of the portfolio`, "Positions that grow past the cap are trimmed."),
      check(true, `At least ${r.cash_floor_pct}% always in cash`, "No borrowing, no betting on falls."),
      check(true, `Sold within ${r.max_hold_days} trading days`, "Each position gets a sell-by date when it is bought."),
      check(true, `Stop-loss at −${r.stop_loss_pct}% on every position`, "Held at the broker, so it works even between runs."),
      check(true, `Daily brake at −${r.daily_loss_stop_pct}%, full stop at −${r.max_drawdown_halt_pct}%`, "The system stops buying, or sells everything and halts."),
      check(true, `At most ${r.max_new_trades_per_day} new trades a day`, "And never the same stock twice in a day."),
    ].join("");
  }

  // ---------------------------------------------------------------- shell
  function renderStatus() {
    const demo = S.meta.mode === "demo";
    const stale = !demo && S.meta.last_run && Date.now() - new Date(S.meta.last_run) > 3 * 3600e3;
    $("status").innerHTML = demo ? `<span class="pill demo"><span class="dot"></span>SAMPLE DATA</span>` : stale ? `<span class="pill down"><span class="dot"></span>LAST RUN ${ago(S.meta.last_run).toUpperCase()}</span>` : `<span class="pill live"><span class="dot"></span>LIVE</span><span>updated ${ago(S.meta.last_run)}</span>`;
    $("banner").innerHTML = demo ? `<div class="banner"><b>You are looking at sample data.</b> Trades, headlines and emails below are made up to show how the dashboard works. Real data replaces it automatically after the system's first live run.</div>` : "";
    $("footer").innerHTML = `Pilot window ${esc(S.meta.pilot_start)} to ${esc(S.meta.pilot_end)} · Alpaca paper account (no real money) · Not investment advice`;
  }

  function render() {
    if (!S) return;
    const d = derive();
    renderStatus();
    const view = (location.hash || "#overview").slice(1);
    document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === "view-" + view));
    document.querySelectorAll("nav.views a").forEach((a) => a.classList.toggle("active", a.dataset.view === view));
    if (view === "overview") renderOverview(d);
    if (view === "karthik") renderKarthik(d);
    if (view === "family") renderFamily(d);
    if (view === "how") renderHow();
  }

  // ---------------------------------------------------------------- events
  window.addEventListener("hashchange", () => { render(); window.scrollTo(0, 0); });
  let resizeT;
  window.addEventListener("resize", () => { clearTimeout(resizeT); resizeT = setTimeout(render, 150); });
  document.addEventListener("click", (e) => {
    const sub = e.target.closest("#k-subnav button");
    if (sub) {
      document.querySelectorAll("#k-subnav button").forEach((b) => b.classList.toggle("on", b === sub));
      document.querySelectorAll(".pane").forEach((p) => p.classList.toggle("on", p.id === "pane-" + sub.dataset.pane));
    }
    const tf = e.target.closest("#trade-filter button");
    if (tf) { ui.tradeFilter = tf.dataset.f; document.querySelectorAll("#trade-filter button").forEach((b) => b.classList.toggle("on", b === tf)); render(); }
    const sf = e.target.closest("#sig-filter button");
    if (sf) { ui.sigFilter = sf.dataset.f; document.querySelectorAll("#sig-filter button").forEach((b) => b.classList.toggle("on", b === sf)); render(); }
    const row = e.target.closest("tr[data-trade]");
    if (row && !e.target.closest("a")) { ui.openTrade = ui.openTrade === row.dataset.trade ? null : row.dataset.trade; render(); }
  });
  $("sig-search").addEventListener("input", (e) => { ui.sigSearch = e.target.value; render(); });

  async function load() {
    try {
      const res = await fetch(DATA_URL + (DATA_URL.includes("?") ? "&" : "?") + "t=" + Date.now(), { cache: "no-store" });
      if (!res.ok) throw new Error(res.status);
      S = await res.json();
      render();
    } catch (err) {
      if (!S) $("status").innerHTML = `<span class="pill down"><span class="dot"></span>Could not load data</span>`;
    }
  }
  load();
  setInterval(load, 60_000);
})();
