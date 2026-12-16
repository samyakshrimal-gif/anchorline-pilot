// Shared data, shell and charts for the three dashboard views.
// Data: the state/ folder the pilot commits to GitHub after every run.
const START = 100000;
const FILES = ["trades", "equity", "sources", "rules", "rule_changes", "emails", "runs", "costs",
  "decisions", "families", "reports", "meta"];

async function loadAll() {
  const bases = [window.DATA_BASE, "../state/", "/state/"].filter(Boolean);
  const out = {};
  await Promise.all(FILES.map(async f => {
    for (const b of bases) {
      try {
        const r = await fetch(`${b}${f}.json?t=${Date.now()}`, { cache: "no-store" });
        if (r.ok) { out[f] = await r.json(); return; }
      } catch (e) { /* next */ }
    }
    out[f] = null;
  }));
  out.trades = (out.trades || []).filter(t => t.status !== "dry_run");
  out.equity = out.equity || []; out.runs = out.runs || [];
  return out;
}

// ---------- formatting ----------
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (x, d = 2) => (x < 0 ? "-$" : "$") + Math.abs(x).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
const signed = (x, d = 2) => (x >= 0 ? "+" : "-") + money(Math.abs(x), d);
const pct = (x, d = 2) => (x >= 0 ? "+" : "") + x.toFixed(d) + "%";
const cls = x => x > 0 ? "up" : x < 0 ? "down" : "";
const ist = iso => { if (!iso) return ""; const d = new Date(iso); return d.toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false }) + " IST"; };
const PALETTE = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"];
const logo = s => { let h = 0; for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) >>> 0; const t = String(s).slice(0, 4); return `<span class="logo" style="background:${PALETTE[h % PALETTE.length]};font-size:${t.length > 3 ? 9 : 11}px">${esc(t)}</span>`; };
const ICON = {
  wallet: '<svg viewBox="0 0 24 24" fill="none" stroke-width="2"><path d="M3 7h18v12H3z"/><path d="M16 13h2"/><path d="M3 7l3-3h12l3 3"/></svg>',
  target: '<svg viewBox="0 0 24 24" fill="none" stroke-width="2"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/></svg>',
  layers: '<svg viewBox="0 0 24 24" fill="none" stroke-width="2"><path d="M12 3l9 5-9 5-9-5 9-5z"/><path d="M3 13l9 5 9-5"/></svg>',
  bolt: '<svg viewBox="0 0 24 24" fill="none" stroke-width="2"><path d="M13 2L4 14h7l-1 8 9-12h-7l1-8z"/></svg>',
  shield: '<svg viewBox="0 0 24 24" fill="none" stroke-width="2"><path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6l8-3z"/></svg>',
};

function summary(D) {
  const last = D.equity.at(-1) || { equity: START, cash: START, invested: 0 };
  const closed = D.trades.filter(t => t.status === "closed");
  const open = D.trades.filter(t => t.status === "open" || t.status === "pending");
  const wins = closed.filter(t => t.pnl > 0).length;
  const realised = closed.reduce((a, t) => a + t.pnl, 0);
  return { equity: last.equity, cash: last.cash, invested: last.invested ?? (last.equity - last.cash),
    pnl: last.equity - START, ret: (last.equity / START - 1) * 100, closed, open, wins, realised,
    target: (D.rules && D.rules.target_completed_trades) || 20 };
}

function windowLabel(D) {
  const p = D.meta && D.meta.pilot;
  if (!p) return "Paper portfolio";
  const f = d => new Date(d + "T12:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
  return p.end ? `${f(p.start)} – ${f(p.end)}` : `Live since ${f(p.start)} · open-ended`;
}

// ---------- shell: top bar + ticker tape ----------
function shell(active, D) {
  const r = D.runs.at(-1);
  const age = r ? Math.max(0, Math.round((Date.now() - new Date(r.at)) / 60000)) : null;
  const ok = r && r.ok !== false && age < 90;
  const state = !r ? "Waiting for first run" : r.ok === false ? "Last run hit an error" :
    (r.market_open ? "Market open" : "Market closed") + ` · synced ${age}m ago`;
  const tabs = [["index.html", "Terminal"], ["family.html", "Family"], ["owner.html", "Owner"]]
    .map(([h, l]) => `<a href="${h}" class="${h === active ? "on" : ""}">${l}</a>`).join("");
  const S = summary(D);
  const items = [
    `<span class="tick"><b>PORTFOLIO</b> ${money(S.equity, 0)} <span class="${cls(S.pnl)}">${pct(S.ret)}</span></span>`,
    `<span class="tick"><b>TRADES</b> ${S.closed.length}/${S.target} completed</span>`,
    `<span class="tick"><b>CASH</b> ${(S.cash / S.equity * 100).toFixed(0)}%</span>`];
  D.trades.filter(t => t.status === "open").forEach(t => {
    const ch = t.last_price ? (t.last_price / t.entry_price - 1) * 100 : 0;
    items.push(`<span class="tick"><b>${esc(t.symbol)}</b> ${money(t.last_price || t.entry_price)} <span class="${cls(ch)}">${pct(ch)}</span> <span class="muted">OPEN</span></span>`);
  });
  D.trades.filter(t => t.status === "closed").slice(-12).reverse().forEach(t =>
    items.push(`<span class="tick"><b>${esc(t.symbol)}</b> <span class="${cls(t.pnl)}">${signed(t.pnl, 0)} (${pct(t.pnl_pct)})</span> <span class="muted">CLOSED</span></span>`));
  const tape = items.join("");
  return `<div class="top"><div class="top-in">
      <div class="brand"><span class="mark"><svg viewBox="0 0 24 24" fill="none" stroke="#06080c" stroke-width="2.4" stroke-linecap="round"><circle cx="12" cy="5" r="2"/><path d="M12 7v13M5 13a7 7 0 0 0 14 0M8 10h8"/></svg></span>
        <span>Anchorline<small>${esc(windowLabel(D))}</small></span></div>
      <nav class="tabs">${tabs}</nav>
      <span class="live"><span class="dot ${ok ? "on" : r && r.ok === false ? "err" : ""}"></span>${esc(state)}</span>
    </div></div>
    <div class="tape"><div class="tape-in">${tape}${tape}${tape}${tape}</div></div>`;
}

// ---------- count-up for hero numbers ----------
function countUp(el, to, fmt, ms = 900) {
  const from = +(el.dataset.v || to * 0.985); el.dataset.v = to;
  const t0 = performance.now();
  const step = t => { const k = Math.min(1, (t - t0) / ms), e = 1 - Math.pow(1 - k, 3);
    el.textContent = fmt(from + (to - from) * e); if (k < 1) requestAnimationFrame(step); };
  requestAnimationFrame(step);
}

// ---------- area chart: one series, gradient fill, crosshair tooltip ----------
function areaChart(el, points, { key = "equity", scale = 1, label = "Portfolio value", h = 280 } = {}) {
  const W = Math.max(300, Math.round(el.clientWidth || 1000)), H = W < 600 ? Math.round(h * 0.75) : h, P = { l: 8, r: 70, t: 16, b: 28 };
  if (points.length < 2) {
    el.innerHTML = `<div class="empty">The chart fills in as the system runs (a point every ~10 minutes in market hours).</div>`; return;
  }
  const ys = points.map(p => p[key] * scale), base = START * scale;
  let lo = Math.min(...ys, base), hi = Math.max(...ys, base);
  const pad = Math.max((hi - lo) * 0.18, base * 0.0015); lo -= pad; hi += pad;
  const X = i => P.l + i / (points.length - 1) * (W - P.l - P.r);
  const Y = v => P.t + (1 - (v - lo) / (hi - lo)) * (H - P.t - P.b);
  const up = ys.at(-1) >= base, col = up ? "#34d399" : "#fb7185", id = "g" + Math.random().toString(36).slice(2, 7);
  const line = ys.map((v, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join("");
  const area = `${line}L${X(ys.length - 1)},${H - P.b}L${X(0)},${H - P.b}Z`;
  let grid = "";
  for (let k = 0; k <= 4; k++) { const v = lo + (hi - lo) * k / 4;
    grid += `<line x1="${P.l}" x2="${W - P.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="rgba(255,255,255,.06)"/>
      <text x="${W - P.r + 8}" y="${Y(v) + 4}" font-size="11" fill="#6b7686" font-family="JetBrains Mono">${money(v, 0)}</text>`; }
  let lastDay = "", days = "";
  points.forEach((p, i) => { const d = new Date(p.at).toLocaleDateString("en-US", { timeZone: "America/New_York", month: "short", day: "numeric" });
    if (d !== lastDay) { days += `<text x="${X(i)}" y="${H - 6}" font-size="11" fill="#6b7686">${d}</text>`; lastDay = d; } });
  el.innerHTML = `<div class="chart"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${label} over time">
    <defs><linearGradient id="${id}" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="${col}" stop-opacity=".32"/><stop offset="1" stop-color="${col}" stop-opacity="0"/></linearGradient></defs>
    ${grid}${days}
    <line x1="${P.l}" x2="${W - P.r}" y1="${Y(base)}" y2="${Y(base)}" stroke="rgba(255,255,255,.28)" stroke-dasharray="3 5"/>
    <path d="${area}" fill="url(#${id})"/>
    <path d="${line}" fill="none" stroke="${col}" stroke-width="2" stroke-linejoin="round"/>
    <circle cx="${X(ys.length - 1)}" cy="${Y(ys.at(-1))}" r="4" fill="${col}"/><circle cx="${X(ys.length - 1)}" cy="${Y(ys.at(-1))}" r="9" fill="${col}" opacity=".18"/>
    <line class="xh" y1="${P.t}" y2="${H - P.b}" stroke="rgba(255,255,255,.25)" visibility="hidden"/>
    <circle class="hd" r="5" fill="${col}" stroke="#06080c" stroke-width="2" visibility="hidden"/>
    <rect class="hit" x="${P.l}" y="0" width="${W - P.l - P.r}" height="${H}" fill="transparent"/>
  </svg><div class="tip"></div></div>
  <details><summary>Show as table</summary><div class="scroll"><table class="tbl"><tr><th>Time</th><th class="r">${label}</th></tr>
  ${points.slice(-30).reverse().map(p => `<tr><td class="mono">${ist(p.at)}</td><td class="r mono">${money(p[key] * scale)}</td></tr>`).join("")}</table></div></details>`;
  const svg = el.querySelector("svg"), tip = el.querySelector(".tip"), xh = el.querySelector(".xh"), hd = el.querySelector(".hd");
  el.querySelector(".hit").addEventListener("mousemove", ev => {
    const r = svg.getBoundingClientRect(), sx = (ev.clientX - r.left) / r.width * W;
    const i = Math.max(0, Math.min(points.length - 1, Math.round((sx - P.l) / (W - P.l - P.r) * (points.length - 1))));
    xh.setAttribute("x1", X(i)); xh.setAttribute("x2", X(i)); xh.setAttribute("visibility", "visible");
    hd.setAttribute("cx", X(i)); hd.setAttribute("cy", Y(ys[i])); hd.setAttribute("visibility", "visible");
    const d = ys[i] - base;
    tip.innerHTML = `<b>${money(ys[i])}</b> <span class="${cls(d)}">${signed(d)}</span><br><span class="muted">${ist(points[i].at)}</span>`;
    tip.style.display = "block"; tip.style.left = Math.min(r.width - 180, X(i) / W * r.width + 14) + "px"; tip.style.top = (Y(ys[i]) / H * r.height - 18) + "px";
  });
  el.querySelector(".hit").addEventListener("mouseleave", () => { tip.style.display = "none"; xh.setAttribute("visibility", "hidden"); hd.setAttribute("visibility", "hidden"); });
}

// ---------- P&L per trade: diverging bars from zero ----------
function pnlBars(el, trades, scale = 1) {
  if (!trades.length) { el.innerHTML = `<div class="empty">No completed trades yet. Each one appears here with its profit or loss.</div>`; return; }
  const W = Math.max(300, Math.round(el.clientWidth || 1000)), H = 210, P = { l: 8, r: 64, t: 12, b: 30 };
  const vals = trades.map(t => t.pnl * scale), m = Math.max(...vals.map(Math.abs), 1) * 1.15;
  const Y = v => P.t + (1 - (v + m) / (2 * m)) * (H - P.t - P.b);
  const bw = (W - P.l - P.r) / trades.length, w = Math.max(3, Math.min(26, bw - 4));
  const bars = trades.map((t, i) => {
    const v = vals[i], x = P.l + i * bw + (bw - w) / 2, y0 = Y(0), h = Math.max(1, Math.abs(Y(v) - y0)), r = Math.min(4, w / 2, h), up = v >= 0;
    const d = up ? `M${x},${y0}V${y0 - h + r}Q${x},${y0 - h} ${x + r},${y0 - h}H${x + w - r}Q${x + w},${y0 - h} ${x + w},${y0 - h + r}V${y0}Z`
                 : `M${x},${y0}V${y0 + h - r}Q${x},${y0 + h} ${x + r},${y0 + h}H${x + w - r}Q${x + w},${y0 + h} ${x + w},${y0 + h - r}V${y0}Z`;
    return `<path d="${d}" fill="${up ? "#34d399" : "#fb7185"}"/><rect class="hb" data-i="${i}" x="${P.l + i * bw}" y="${P.t}" width="${bw}" height="${H - P.t - P.b}" fill="transparent"/>
      ${bw >= 26 ? `<text x="${x + w / 2}" y="${H - 10}" text-anchor="middle" font-size="10" fill="#6b7686" font-family="JetBrains Mono">${esc(t.symbol)}</text>` : ""}`;
  }).join("");
  const lim = m / 1.15;
  el.innerHTML = `<div class="chart"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Profit or loss per completed trade">
    ${[lim, 0, -lim].map(v => `<line x1="${P.l}" x2="${W - P.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="${v === 0 ? "rgba(255,255,255,.25)" : "rgba(255,255,255,.06)"}"/>
      <text x="${W - P.r + 8}" y="${Y(v) + 4}" font-size="11" fill="#6b7686" font-family="JetBrains Mono">${v === 0 ? "$0" : signed(v, 0)}</text>`).join("")}
    ${bars}</svg><div class="tip"></div></div>`;
  const svg = el.querySelector("svg"), tip = el.querySelector(".tip");
  el.querySelectorAll(".hb").forEach(r => {
    r.addEventListener("mousemove", ev => { const t = trades[+r.dataset.i], b = svg.getBoundingClientRect();
      tip.innerHTML = `<b>${esc(t.symbol)}</b> <span class="${cls(t.pnl)}">${signed(t.pnl * scale)} (${pct(t.pnl_pct)})</span><br><span class="muted">${esc(t.exit_reason || "")}</span>`;
      tip.style.display = "block"; tip.style.left = Math.min(b.width - 230, ev.clientX - b.left + 12) + "px"; tip.style.top = (ev.clientY - b.top - 40) + "px"; });
    r.addEventListener("mouseleave", () => tip.style.display = "none");
  });
}

function kpi(icon, label, value, sub = "", extra = "") {
  return `<div class="card kpi c3 fade"><div class="l"><span class="ic">${ICON[icon] || ""}</span>${label}</div>
    <div class="v">${value}</div><div class="d">${sub}</div>${extra}</div>`;
}
const progress = (frac, green) => `<div class="bar ${green ? "green" : ""}"><i style="width:${Math.max(2, Math.min(100, frac * 100)).toFixed(1)}%"></i></div>`;
const chip = x => `<span class="chip ${x > 0 ? "up" : x < 0 ? "down" : "flat"}">${x >= 0 ? "▲" : "▼"} ${pct(x)}</span>`;
