"""The evening email to Karthik (sent before the US open, ~19:15 IST)."""
import html as H
from collections import Counter

from .clock import fmt_ist
from .config import STARTING_CAPITAL, DASHBOARD_URL


def _money(x):
    return f"${x:,.2f}"


def _plain_why(w):
    w = w or "analyst: skip"
    if w.startswith("analyst"):
        return "news judged not material or already priced in"
    if w.startswith("score"):
        return "not convincing enough after weighting by source trust"
    return w


def _day_n(calendar, entry, today):
    if not calendar:
        return None
    return len([d for d in calendar if entry < d <= today]) + 1


def build(kind, account, trades, decisions, rule_changes, emails, sources, costs,
          since_iso, rules, today, days_left, had_session=None, calendar=None):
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

    from datetime import date as _date
    nice_day = _date.fromisoformat(today).strftime("%A, %d %B %Y")
    title = {"daily": f"Anchorline Capital | Evening briefing, {nice_day}",
             "final": f"Anchorline Capital | Final pilot report, {nice_day}"}[kind]
    L = [title, ""]
    L.append(f"Portfolio: {_money(equity)} ({'+' if pnl >= 0 else ''}{_money(pnl)}, "
             f"{pnl / STARTING_CAPITAL * 100:+.2f}% vs $100,000 start). Cash {_money(cash)} "
             f"({cash / equity * 100:.0f}%).")
    L.append(f"Completed trades: {len(closed_all)} of the committee's minimum "
             f"{rules['target_completed_trades']} ({wins} winners). Open now: {len(open_)}. "
             + (f"Trading days left: {days_left}." if days_left is not None
                else "Window: open-ended, runs until the investment head ends it."))
    L.append("")

    if not bought and not sold:
        L.append("NOTHING BOUGHT OR SOLD SINCE THE LAST REPORT - WHY:")
        n = len(recent_dec)
        if n:
            why = Counter(_plain_why(d.get("why_not")) for d in recent_dec).most_common(4)
            L.append(f"  The system read {n} news items and filings; none was strong enough to trade. Main reasons:")
            for w, c in why:
                L.append(f"  - {w} ({c})")
            top = sorted(recent_dec, key=lambda d: d.get("score") or 0, reverse=True)[:2]
            for d in top:
                L.append(f"  Closest call: {d.get('symbol')} - {d.get('headline', '')[:90]} "
                         f"(score {d.get('score', 0):.2f}, needed {rules['min_conviction']:.2f})")
        elif had_session is False:
            L.append("  There was no US trading session since the last report, so the system could not trade.")
            L.append("  It reads overnight news at the open and trades only if an item clears the bar.")
        elif rules.get("trading_paused"):
            L.append("  Trading is paused on the investment head's instruction.")
        else:
            L.append("  No new company news or filings arrived during trading hours.")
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
        L.append("STILL OPEN (each exits within the 3-trading-day limit)")
        for t in open_:
            day = _day_n(calendar, t["entry_date"], today)
            same_day = int(rules["planned_hold_trading_days"]) <= 1
            when = ("sold before today's close (by 02:10 IST)" if same_day else
                    "exits today from 11:30 New York (22:00 IST)" if day and day >= int(rules["planned_hold_trading_days"])
                    else "planned exit next trading day") if day else ""
            L.append(f"  {t['symbol']}: bought {t['entry_date']} @ {_money(t['entry_price'])}, "
                     f"stop {_money(t['stop_loss'])}, target {_money(t['take_profit'])}"
                     + (f" - trading day {day} of {rules['max_hold_trading_days']}, {when}" if day else ""))
        L.append("")
    if kind == "daily":
        L.append("TODAY'S RULES IN FORCE")
        L.append(f"  Max {rules['max_position_pct']:g}% per stock (buys at {rules['target_position_pct']:g}%), "
                 f"at least {rules['min_cash_pct']:g}% cash, sell within {rules['max_hold_trading_days']} trading days, "
                 f"up to {rules['max_new_trades_per_day']} new trades a day, stop-loss {rules['stop_loss_pct']:g}%."
                 + (" TRADING PAUSED." if rules.get("trading_paused") else ""))
        for x in (rules.get("extra_instructions") or [])[-3:]:
            L.append(f"  Standing instruction: {x[:160]}")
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

    # ---- quiet-day explanation reused in HTML ----------------------------------------
    quiet = []
    if not bought and not sold:
        start = L.index("NOTHING BOUGHT OR SOLD SINCE THE LAST REPORT - WHY:") + 1
        for line in L[start:]:
            if not line.strip():
                break
            quiet.append(line.strip().lstrip("- "))
    html = render_html(kind, nice_day, equity, cash, pnl, closed_all, wins, open_, bought, sold,
                       quiet, rules, new_rules, new_mail, moved, cost_rows, days_left, calendar, today)
    return title, text, html


# ---------------------------------------------------------------------------------------
# HTML version: table layout and inline styles so it renders the same in Gmail,
# Outlook and Apple Mail, on desktop and phone.
# ---------------------------------------------------------------------------------------
NAVY, INK, MUTED, LINE, BG, GOOD, BAD, GOLD = "#0f2540", "#1d2733", "#6b7785", "#e4e8ee", "#f4f6f9", "#0b7a3e", "#b3261e", "#b08d3c"
FONT = "font-family:-apple-system,'Segoe UI',Helvetica,Arial,sans-serif;"


def _e(x):
    return H.escape(str(x if x is not None else ""))


def _signed(x, money=True):
    s = f"{abs(x):,.2f}"
    return ("+" if x >= 0 else "&minus;") + ("$" if money else "") + s


def _section(title, inner):
    return (f'<tr><td style="padding:22px 32px 0 32px;">'
            f'<div style="{FONT}font-size:11px;letter-spacing:1.6px;text-transform:uppercase;color:{GOLD};'
            f'font-weight:700;border-bottom:1px solid {LINE};padding-bottom:6px;margin-bottom:12px;">{_e(title)}</div>'
            f'{inner}</td></tr>')


def _kpi(label, value, sub="", color=INK):
    return (f'<td width="25%" valign="top" style="padding:14px 12px;background:#ffffff;border:1px solid {LINE};">'
            f'<div style="{FONT}font-size:11px;color:{MUTED};text-transform:uppercase;letter-spacing:.8px;">{label}</div>'
            f'<div style="{FONT}font-size:20px;font-weight:700;color:{color};margin-top:4px;white-space:nowrap;">{value}</div>'
            f'<div style="{FONT}font-size:12px;color:{MUTED};margin-top:2px;">{sub}</div></td>')


def _trade_card(t, sold=False):
    if sold:
        col = GOOD if t["pnl"] >= 0 else BAD
        head = (f'<b>{_e(t["symbol"])}</b> &nbsp;sold at {_money(t["exit_price"])} '
                f'<span style="color:{col};font-weight:700;">{_signed(t["pnl"])} ({t["pnl_pct"]:+.2f}%)</span>')
        body = f'Bought at {_money(t["entry_price"])} on {_e(t["entry_date"])}. Exit: {_e(t["exit_reason"])}.'
    else:
        head = (f'<b>{_e(t["symbol"])}</b> &nbsp;{t["qty"]:g} shares at {_money(t["entry_price"])} '
                f'<span style="color:{MUTED};">({_money(t["entry_price"] * t["qty"])}, '
                f'conviction {t["score"]:.2f})</span>')
        body = (f'{_e(t["reason"])}<br><span style="color:{MUTED};font-size:12px;">Source: '
                f'<a href="{_e(t["news"]["url"])}" style="color:{NAVY};">{_e(t["news"]["headline"][:110])}</a> '
                f'&middot; {_e(t["news"]["source"])} &middot; stop {_money(t["stop_loss"])}, target {_money(t["take_profit"])}</span>')
    return (f'<div style="{FONT}border-left:3px solid {NAVY};background:{BG};padding:10px 14px;margin-bottom:10px;">'
            f'<div style="font-size:14px;color:{INK};">{head}</div>'
            f'<div style="font-size:13px;color:{INK};line-height:1.5;margin-top:4px;">{body}</div></div>')


def render_html(kind, nice_day, equity, cash, pnl, closed_all, wins, open_, bought, sold, quiet,
                rules, new_rules, new_mail, moved, cost_rows, days_left, calendar, today):
    pc = GOOD if pnl >= 0 else BAD
    target = rules["target_completed_trades"]
    rows = []
    # header
    rows.append(f'<tr><td style="background:{NAVY};padding:26px 32px;">'
                f'<div style="{FONT}color:{GOLD};font-size:11px;letter-spacing:2px;text-transform:uppercase;font-weight:700;">'
                f'Anchorline Capital &middot; News-driven pilot</div>'
                f'<div style="{FONT}color:#ffffff;font-size:22px;font-weight:600;margin-top:6px;">'
                f'{"Final pilot report" if kind == "final" else "Evening briefing"}</div>'
                f'<div style="{FONT}color:#c9d3df;font-size:13px;margin-top:4px;">{_e(nice_day)} &middot; prepared before the US open</div>'
                f'</td></tr>')
    # summary line
    headline = (f"The portfolio stands at <b>{_money(equity)}</b>, "
                f'<span style="color:{pc};font-weight:700;">{_signed(pnl)} ({pnl / STARTING_CAPITAL * 100:+.2f}%)</span> '
                f"since the $100,000 start. ")
    if bought or sold:
        headline += f"Since the last briefing the system bought {len(bought)} and sold {len(sold)} position(s)."
    else:
        headline += "No trades were made since the last briefing; the reason is set out below."
    rows.append(f'<tr><td style="padding:24px 32px 4px 32px;{FONT}font-size:15px;line-height:1.6;color:{INK};">'
                f'Dear Karthik,<br><br>{headline}</td></tr>')
    # KPIs
    rows.append(f'<tr><td style="padding:16px 32px 0 32px;"><table role="presentation" width="100%" cellspacing="0" '
                f'cellpadding="0" style="border-collapse:collapse;"><tr>'
                + _kpi("Portfolio", _money(equity).split(".")[0], f'<span style="color:{pc};">{_signed(pnl)}</span>')
                + _kpi("Cash", f"{cash / equity * 100:.0f}%", f"{_money(cash).split('.')[0]} &middot; min {rules['min_cash_pct']:g}%")
                + _kpi("Completed trades", f"{len(closed_all)} / {target}", f"{wins} profitable")
                + _kpi("Open positions", str(len(open_)), "each with a stop-loss")
                + '</tr></table></td></tr>')
    # quiet day
    if quiet:
        items = "".join(f'<li style="margin:3px 0;">{_e(q)}</li>' for q in quiet)
        rows.append(_section("Why nothing was traded",
                             f'<ul style="{FONT}font-size:13px;color:{INK};line-height:1.5;margin:0;padding-left:18px;">{items}</ul>'))
    if bought:
        rows.append(_section(f"Bought ({len(bought)})", "".join(_trade_card(t) for t in bought)))
    if sold:
        realised = sum(t["pnl"] for t in sold)
        rows.append(_section(f"Sold ({len(sold)}) · realised {_signed(realised).replace('&minus;', '-')}", "".join(_trade_card(t, True) for t in sold)))
    if open_:
        trs = ""
        for t in open_:
            day = _day_n(calendar, t["entry_date"], today)
            plan = ("sold before the close" if int(rules["planned_hold_trading_days"]) <= 1 else
                    "exits today, from 22:00 IST" if day and day >= int(rules["planned_hold_trading_days"])
                    else "exits next trading day") if day else ""
            trs += (f'<tr><td style="padding:7px 8px;border-bottom:1px solid {LINE};"><b>{_e(t["symbol"])}</b></td>'
                    f'<td style="padding:7px 8px;border-bottom:1px solid {LINE};">{_money(t["entry_price"])}</td>'
                    f'<td style="padding:7px 8px;border-bottom:1px solid {LINE};">{_money(t["stop_loss"])} / {_money(t["take_profit"])}</td>'
                    f'<td style="padding:7px 8px;border-bottom:1px solid {LINE};color:{MUTED};">'
                    f'{"day " + str(day) + " of " + str(rules["max_hold_trading_days"]) + ", " + plan if day else ""}</td></tr>')
        rows.append(_section("Positions still open", f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" '
                             f'style="{FONT}font-size:13px;color:{INK};border-collapse:collapse;">'
                             f'<tr style="color:{MUTED};font-size:11px;text-transform:uppercase;"><td style="padding:4px 8px;">Stock</td>'
                             f'<td style="padding:4px 8px;">Entry</td><td style="padding:4px 8px;">Stop / target</td>'
                             f'<td style="padding:4px 8px;">Plan</td></tr>{trs}</table>'))
    if new_rules:
        items = "".join(f'<li style="margin:3px 0;">{_e(r.get("summary") or r["after"])}</li>' for r in new_rules)
        rows.append(_section("Your instructions, now in effect",
                             f'<ul style="{FONT}font-size:13px;color:{INK};line-height:1.5;margin:0;padding-left:18px;">{items}</ul>'))
    if moved:
        items = "".join(f'<li style="margin:3px 0;">{_e(k)}: trust {h["trust_before"]:.2f} &rarr; {h["trust_after"]:.2f} '
                        f'after {_e(h["symbol"])} ({h["pnl_pct"]:+.2f}%)</li>' for k, h in moved[-6:])
        rows.append(_section("What the system learned",
                             f'<ul style="{FONT}font-size:13px;color:{INK};line-height:1.5;margin:0;padding-left:18px;">{items}</ul>'))
    # rules + cost in one compact block
    extra = "".join(f'<br>&bull; {_e(x[:160])}' for x in (rules.get("extra_instructions") or [])[-3:])
    rules_txt = (f'Max {rules["max_position_pct"]:g}% per stock &middot; at least {rules["min_cash_pct"]:g}% cash &middot; '
                 f'sold within {rules["max_hold_trading_days"]} trading days &middot; stop-loss {rules["stop_loss_pct"]:g}% &middot; '
                 f'up to {rules["max_new_trades_per_day"]} new trades a day'
                 + (' &middot; <b style="color:#b3261e;">TRADING PAUSED</b>' if rules.get("trading_paused") else "") + extra)
    cost = "".join(f'{_e(d)}: <b>${c.get("total_usd", 0):.2f}</b> ({c.get("llm_calls", 0)} AI calls)<br>' for d, c in cost_rows[-2:])
    window = (f"{days_left} trading day(s) left" if days_left is not None else "open-ended, runs until you end it")
    rows.append(_section("Rules in force · running cost",
                         f'<div style="{FONT}font-size:13px;color:{INK};line-height:1.6;">{rules_txt}'
                         f'<br><span style="color:{MUTED};">Pilot window: {window}.</span></div>'
                         + (f'<div style="{FONT}font-size:12px;color:{MUTED};margin-top:8px;">{cost}</div>' if cost else "")))
    if new_mail:
        items = "".join(f'<li>{_e(e["from"])}: {_e(e["subject"])}</li>' for e in new_mail[-5:])
        rows.append(_section("Emails received", f'<ul style="{FONT}font-size:12px;color:{MUTED};margin:0;padding-left:18px;">{items}</ul>'))
    # CTA + footer
    if DASHBOARD_URL:
        rows.append(f'<tr><td align="left" style="padding:26px 32px 4px 32px;">'
                    f'<a href="{_e(DASHBOARD_URL)}" style="{FONT}background:{NAVY};color:#ffffff;text-decoration:none;'
                    f'padding:11px 20px;font-size:14px;font-weight:600;display:inline-block;">Open the live dashboard &rarr;</a></td></tr>')
    rows.append(f'<tr><td style="padding:22px 32px 26px 32px;{FONT}font-size:11px;color:{MUTED};line-height:1.5;">'
                f'Sent automatically by the Anchorline pilot system. Paper trading only, no real money; not investment advice. '
                f'Reply to this email to change the pilot&#39;s conditions.</td></tr>')
    return (f'<!DOCTYPE html><html><body style="margin:0;padding:0;background:{BG};">'
            f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:{BG};">'
            f'<tr><td align="center" style="padding:24px 10px;">'
            f'<table role="presentation" width="640" cellspacing="0" cellpadding="0" '
            f'style="max-width:640px;width:100%;background:#ffffff;border:1px solid {LINE};">'
            + "".join(rows) + '</table></td></tr></table></body></html>')
