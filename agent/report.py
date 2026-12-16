"""The evening email to Karthik (sent before the US open, ~19:15 IST)."""
import html as H
from collections import Counter

from .clock import fmt_ist
from .config import STARTING_CAPITAL, DASHBOARD_URL


def _money(x):
    return f"${x:,.2f}"


def build(kind, account, trades, decisions, rule_changes, emails, sources, costs,
          since_iso, rules, today, days_left):
    equity = float(account.get("equity", STARTING_CAPITAL))
    cash = float(account.get("cash", equity))
    pnl = equity - STARTING_CAPITAL
    bought = [t for t in trades if t.get("entry_time", "") > since_iso and t["status"] not in ("cancelled", "dry_run")]
    sold = [t for t in trades if t["status"] == "closed" and (t.get("exit_time") or "") > since_iso]
    open_ = [t for t in trades if t["status"] == "open"]
    closed_all = [t for t in trades if t["status"] == "closed"]
    wins = sum(1 for t in closed_all if t["pnl"] > 0)
    new_rules = [r for r in rule_changes if r["at"] > since_iso]
    new_mail = [e for e in emails if e["received_run"] > since_iso and not e.get("private")]
    recent_dec = [d for d in decisions if d.get("at", "") > since_iso]
    cost_rows = sorted(costs.items())[-3:]

    title = {"daily": f"Anchorline pilot - evening report {today}",
             "final": f"Anchorline pilot - FINAL report {today}"}[kind]
    L = [title, "=" * len(title), ""]
    L.append(f"Portfolio: {_money(equity)} ({'+' if pnl >= 0 else ''}{_money(pnl)}, "
             f"{pnl / STARTING_CAPITAL * 100:+.2f}% vs $100,000 start). Cash {_money(cash)} "
             f"({cash / equity * 100:.0f}%).")
    L.append(f"Completed trades: {len(closed_all)} of the committee's minimum "
             f"{rules['target_completed_trades']} ({wins} winners). Open now: {len(open_)}. "
             f"Trading days left: {days_left}.")
    L.append("")

    if not bought and not sold:
        L.append("NO TRADES SINCE THE LAST REPORT.")
        n = len(recent_dec)
        if n:
            why = Counter(d.get("why_not") or "analyst said skip" for d in recent_dec).most_common(4)
            L.append(f"The system read {n} news items and filings and none cleared the bar. Main reasons:")
            for w, c in why:
                L.append(f"  - {w}: {c}")
        else:
            L.append("No qualifying news arrived in the window (or the market was closed).")
        L.append("")

    if bought:
        L.append("BOUGHT")
        for t in bought:
            L.append(f"  {t['symbol']}: {t['qty']:g} sh @ {_money(t['entry_price'])} "
                     f"({fmt_ist(t.get('entry_filled_at') or t['entry_time'])}), score {t['score']:.2f}")
            L.append(f"    Why: {t['reason']}")
            L.append(f"    News: {t['news']['headline']} [{t['news']['source']}] {t['news']['url']}")
        L.append("")
    if sold:
        L.append("SOLD")
        for t in sold:
            L.append(f"  {t['symbol']}: {_money(t['entry_price'])} -> {_money(t['exit_price'])} = "
                     f"{'+' if t['pnl'] >= 0 else ''}{_money(t['pnl'])} ({t['pnl_pct']:+.2f}%). {t['exit_reason']}.")
        L.append("")
    if open_:
        L.append("STILL OPEN (all exit within the 3-trading-day limit)")
        for t in open_:
            L.append(f"  {t['symbol']}: bought {t['entry_date']} @ {_money(t['entry_price'])}, "
                     f"stop {_money(t['stop_loss'])}, target {_money(t['take_profit'])}")
        L.append("")
    if new_rules:
        L.append("CHANGES TO THE PILOT'S CONDITIONS (applied)")
        for r in new_rules:
            L.append(f"  {fmt_ist(r['at'])} from {r['from']}: {r.get('summary') or r['after']}")
        L.append("")
    if new_mail:
        L.append("EMAILS RECEIVED")
        for e in new_mail:
            L.append(f"  {e['from']} - \"{e['subject']}\" -> {e['handled']}")
        L.append("")
    moved = []
    for k, v in sources.items():
        for h in v.get("history", []):
            if h["at"] > since_iso:
                moved.append((k, h))
    if moved:
        L.append("WHAT THE SYSTEM LEARNED (source trust after closed trades)")
        for k, h in moved[-8:]:
            L.append(f"  {k}: {h['trust_before']:.2f} -> {h['trust_after']:.2f} after {h['symbol']} ({h['pnl_pct']:+.2f}%)")
        L.append("")
    if cost_rows:
        L.append("RUNNING COST")
        for d, c in cost_rows:
            L.append(f"  {d}: ${c.get('total_usd', 0):.2f} actual "
                     f"(LLM {c.get('llm_calls', 0)} calls, {c.get('tokens', 0):,} tokens, "
                     f"${c.get('llm_list_usd', 0):.3f} at list price)")
        L.append("")
    if DASHBOARD_URL:
        L.append(f"Dashboard: {DASHBOARD_URL}")
    L.append("Paper trading only. Not investment advice.")
    text = "\n".join(L)
    html = "<pre style='font-family:Menlo,Consolas,monospace;font-size:13px;line-height:1.45'>" + \
        H.escape(text) + "</pre>"
    return title, text, html
