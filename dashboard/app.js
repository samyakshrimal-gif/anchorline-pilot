// Shared data loading and charts for the three dashboard views.
// Data is the state/ folder the pilot commits to GitHub after every run.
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
      } catch (e) { /* try next */ }
    }
    out[f] = null;
  }));
  out.trades = out.trades || []; out.equity = out.equity || []; out.runs = out.runs || [];
  showWindow(out);
  return out;
}

function showWindow(D) {
  const p = D.meta && D.meta.pilot;
  if (!p) return;
  const f = d => new Date(d + "T12:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  const label = `${f(p.start)}\u2013${f(p.end)} 2026`;
  window.PILOT_START_LABEL = f(p.start);
  document.querySelectorAll(".sub").forEach(el => { el.innerHTML = el.innerHTML.replace(/14\u201318 Dec 2026|\d+ \w{3}\u2013\d+ \w{3} 2026/, label); });
}

const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (x, d = 2) => (x < 0 ? "-$" : "$") + Math.abs(x).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
const signed = (x, d = 2) => (x >= 0 ? "+" : "") + money(x, d);
const pct = (x, d = 2) => (x >= 0 ? "+" : "") + x.toFixed(d) + "%";
const cls = x => x > 0 ? "up" : x < 0 ? "down" : "";
const ist = iso => { if (!iso) return ""; const d = new Date(iso); return d.toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false }) + " IST"; };

function summary(D) {
  const last = D.equity.at(-1) || { equity: START, cash: START, invested: 0 };
  const closed = D.trades.filter(t => t.status === "closed");
  const open = D.trades.filter(t => t.status === "open" || t.status === "pending");
  const wins = closed.filter(t => t.pnl > 0).length;
  const realised = closed.reduce((a, t) => a + t.pnl, 0);
  const lastRun = D.runs.at(-1);
  return { equity: last.equity, cash: last.cash, invested: last.invested, pnl: last.equity - START,
    ret: (last.equity / START - 1) * 100, closed, open, wins, realised, lastRun,
    target: (D.rules && D.rules.target_completed_trades) || 20 };
}

function kpi(label, value, delta, deltaCls = "") {
  return `<div class="kpi"><div class="l">${label}</div><div class="v">${value}</div>${delta ? `<div class="d ${deltaCls}">${delta}</div>` : ""}</div>`;
}

function healthBanner(D) {
  const r = D.runs.at(-1);
  if (!r) return `<div class="banner">Waiting for the system's first run.</div>`;
  const ageMin = (Date.now() - new Date(r.at)) / 60000;
  const bits = [`Last run ${ist(r.at)} (${Math.round(ageMin)} min ago)`];
  if (r.ok === false) bits.push(`<b>last run hit an error</b>: ${esc(r.error)}`);
  if (r.market_open !== undefined) bits.push(r.market_open ? "market open" : "market closed");
  if (D.rules && D.rules.trading_paused) bits.push("<b>trading paused by instruction</b>");
  return `<div class="banner">${bits.join(" · ")}</div>`;
}

// ---- Equity line: one series, no legend; crosshair + tooltip ----------------
function lineChart(el, points, { valueKey = "equity", scale = 1, label = "Portfolio value" } = {}) {
  const W = 1000, H = 260, P = { l: 64, r: 16, t: 14, b: 28 };
  if (!points.length) { el.innerHTML = `<p class="muted">No data yet.</p>`; return; }
  const xs = points.map(p => new Date(p.at).getTime());
  const ys = points.map(p => p[valueKey] * scale);
  const base = START * scale;
  let lo = Math.min(...ys, base), hi = Math.max(...ys, base);
  const pad = Math.max((hi - lo) * 0.15, base * 0.002); lo -= pad; hi += pad;
  const x0 = Math.min(...xs), x1 = Math.max(...xs, x0 + 1);
  // compress overnight gaps: plot by index so closed-market hours don't flatten the line
  const X = i => P.l + (points.length === 1 ? 0.5 : i / (points.length - 1)) * (W - P.l - P.r);
  const Y = v => P.t + (1 - (v - lo) / (hi - lo)) * (H - P.t - P.b);
  const ticks = 4, grid = [];
  for (let k = 0; k <= ticks; k++) {
    const v = lo + (hi - lo) * k / ticks;
    grid.push(`<line x1="${P.l}" x2="${W - P.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--grid)" stroke-width="1"/>
      <text x="${P.l - 8}" y="${Y(v) + 4}" text-anchor="end" font-size="11" fill="var(--ink2)">${money(v, 0)}</text>`);
  }
  // day labels at the first point of each day
  let lastDay = "", days = [];
  points.forEach((p, i) => { const d = new Date(p.at).toLocaleDateString("en-US", { timeZone: "America/New_York", month: "short", day: "numeric" }); if (d !== lastDay) { days.push(`<text x="${X(i)}" y="${H - 8}" font-size="11" fill="var(--ink2)">${d}</text>`); lastDay = d; } });
  const path = ys.map((v, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join("");
  el.innerHTML = `<div class="chart"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${label} over time">
    ${grid.join("")}
    <line x1="${P.l}" x2="${W - P.r}" y1="${Y(base)}" y2="${Y(base)}" stroke="var(--axis)" stroke-dasharray="4 4"/>
    <text x="${W - P.r}" y="${Y(base) - 5}" text-anchor="end" font-size="11" fill="var(--ink2)">start ${money(base, 0)}</text>
    ${days.join("")}
    <path d="${path}" fill="none" stroke="var(--s1)" stroke-width="2" stroke-linejoin="round"/>
    <line class="xh" y1="${P.t}" y2="${H - P.b}" stroke="var(--axis)" visibility="hidden"/>
    <circle class="dot" r="4.5" fill="var(--s1)" stroke="var(--surface)" stroke-width="2" visibility="hidden"/>
    <rect x="${P.l}" y="0" width="${W - P.l - P.r}" height="${H}" fill="transparent" class="hit"/>
  </svg><div class="tip"></div></div>
  <details><summary>Show as table</summary><div class="scroll"><table><tr><th>Time</th><th class="num">${label}</th></tr>
  ${points.slice(-40).reverse().map((p, i) => `<tr><td>${ist(p.at)}</td><td class="num">${money(p[valueKey] * scale)}</td></tr>`).join("")}</table></div></details>`;
  const svg = el.querySelector("svg"), tip = el.querySelector(".tip"), xh = el.querySelector(".xh"), dot = el.querySelector(".dot");
  el.querySelector(".hit").addEventListener("mousemove", ev => {
    const r = svg.getBoundingClientRect(); const sx = (ev.clientX - r.left) / r.width * W;
    const i = Math.max(0, Math.min(points.length - 1, Math.round((sx - P.l) / (W - P.l - P.r) * (points.length - 1))));
    xh.setAttribute("x1", X(i)); xh.setAttribute("x2", X(i)); xh.setAttribute("visibility", "visible");
    dot.setAttribute("cx", X(i)); dot.setAttribute("cy", Y(ys[i])); dot.setAttribute("visibility", "visible");
    const d = ys[i] - base;
    tip.innerHTML = `<b>${money(ys[i])}</b> <span class="${cls(d)}">${signed(d)}</span><br><span class="muted">${ist(points[i].at)}</span>`;
    tip.style.display = "block";
    const px = X(i) / W * r.width; tip.style.left = Math.min(r.width - 170, px + 12) + "px"; tip.style.top = (Y(ys[i]) / H * r.height - 10) + "px";
  });
  el.querySelector(".hit").addEventListener("mouseleave", () => { tip.style.display = "none"; xh.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); });
}

// ---- P&L per closed trade: diverging blue (gain) / red (loss) from zero ------
function pnlBars(el, trades, scale = 1) {
  if (!trades.length) { el.innerHTML = `<p class="muted">No completed trades yet.</p>`; return; }
  const W = 1000, H = 220, P = { l: 56, r: 10, t: 12, b: 34 };
  const vals = trades.map(t => t.pnl * scale);
  const m = Math.max(...vals.map(Math.abs), 1) * 1.15;
  const Y = v => P.t + (1 - (v + m) / (2 * m)) * (H - P.t - P.b);
  const bw = (W - P.l - P.r) / trades.length;
  const w = Math.max(3, Math.min(28, bw - 2));
  const bars = trades.map((t, i) => {
    const v = vals[i], x = P.l + i * bw + (bw - w) / 2, y0 = Y(0), y1 = Y(v);
    const h = Math.max(1, Math.abs(y1 - y0)), r = Math.min(4, w / 2, h);
    const top = v >= 0;
    const y = top ? y1 : y0;
    // rounded data-end, square at the baseline
    const d = top
      ? `M${x},${y0} V${y + r} Q${x},${y} ${x + r},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${y0} Z`
      : `M${x},${y0} V${y0 + h - r} Q${x},${y0 + h} ${x + r},${y0 + h} H${x + w - r} Q${x + w},${y0 + h} ${x + w},${y0 + h - r} V${y0} Z`;
    return `<path d="${d}" fill="${top ? "var(--gain)" : "var(--loss)"}"/>
      <rect x="${P.l + i * bw}" y="${P.t}" width="${bw}" height="${H - P.t - P.b}" fill="transparent" data-i="${i}" class="hb"/>
      ${trades.length <= 30 ? `<text x="${x + w / 2}" y="${H - 18}" text-anchor="middle" font-size="10" fill="var(--ink2)">${esc(t.symbol)}</text>` : ""}`;
  }).join("");
  el.innerHTML = `<div class="chart"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Profit or loss per completed trade">
    <line x1="${P.l}" x2="${W - P.r}" y1="${Y(m / 1.15)}" y2="${Y(m / 1.15)}" stroke="var(--grid)"/>
    <line x1="${P.l}" x2="${W - P.r}" y1="${Y(-m / 1.15)}" y2="${Y(-m / 1.15)}" stroke="var(--grid)"/>
    <text x="${P.l - 8}" y="${Y(m / 1.15) + 4}" text-anchor="end" font-size="11" fill="var(--ink2)">${signed(m / 1.15, 0)}</text>
    <text x="${P.l - 8}" y="${Y(-m / 1.15) + 4}" text-anchor="end" font-size="11" fill="var(--ink2)">${signed(-m / 1.15, 0)}</text>
    <line x1="${P.l}" x2="${W - P.r}" y1="${Y(0)}" y2="${Y(0)}" stroke="var(--axis)"/>
    <text x="${P.l - 8}" y="${Y(0) + 4}" text-anchor="end" font-size="11" fill="var(--ink2)">$0</text>
    ${bars}</svg><div class="tip"></div></div>`;
  const svg = el.querySelector("svg"), tip = el.querySelector(".tip");
  el.querySelectorAll(".hb").forEach(r => {
    r.addEventListener("mousemove", ev => {
      const t = trades[+r.dataset.i], b = svg.getBoundingClientRect();
      tip.innerHTML = `<b>${esc(t.symbol)}</b> <span class="${cls(t.pnl)}">${signed(t.pnl * scale)} (${pct(t.pnl_pct)})</span><br><span class="muted">${esc(t.exit_reason || "")}</span>`;
      tip.style.display = "block"; tip.style.left = Math.min(b.width - 220, ev.clientX - b.left + 12) + "px"; tip.style.top = (ev.clientY - b.top - 30) + "px";
    });
    r.addEventListener("mouseleave", () => tip.style.display = "none");
  });
}

function nav(active) {
  const pages = [["index.html", "Investment head"], ["family.html", "Family view"], ["owner.html", "Owner summary"]];
  return pages.map(([h, l]) => `<a href="${h}" class="${h === active ? "on" : ""}">${l}</a>`).join("");
}
