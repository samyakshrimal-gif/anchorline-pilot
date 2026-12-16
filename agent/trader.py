"""Entries, exits and the hard risk rules.

Hold convention: the entry day is trading day 1. The committee rule "sold within
three trading days" means the position must be gone by the close of trading day 3.
We plan to exit on trading day 2 from 11:30 ET (a full day of slack), and anything
reaching day 3 is closed at the first run of that day, whatever the time.
"""
import math
import secrets
from datetime import datetime

from .broker import BrokerError, last_price, avg_dollar_volume
from .clock import trading_days_between
from .store import now_utc

ENTRY_START, ENTRY_END, ENTRY_END_LAST_DAY = "09:45", "15:00", "13:00"
EXIT_WINDOW = "15:40"          # last-day flattening and stray positions
PLANNED_EXIT_FROM = "11:30"    # day-2 planned exits: news drift is mostly done by late morning,
                               # and it frees cash/slots for that day's new ideas


def _cid(date, symbol):
    return f"anc-{date}-{symbol}-{secrets.token_hex(2)}"


def days_held(calendar, entry_date, today):
    """1 on the entry day, 2 the next trading day, ..."""
    return trading_days_between(calendar, entry_date, today) + 1


# ---------------------------------------------------------------------------
# Reconciliation: bring trades.json in line with what the broker actually did.
# ---------------------------------------------------------------------------
def reconcile(broker, trades, log):
    positions = {p["symbol"]: p for p in broker.positions()}
    newly_closed = []
    for t in trades:
        if t["status"] == "pending":
            try:
                o = broker.order(t["entry_order_id"])
            except BrokerError as e:
                log.append(f"reconcile {t['symbol']}: {e}")
                continue
            if o.get("status") == "filled":
                t["status"] = "open"
                t["entry_price"] = float(o["filled_avg_price"])
                t["qty"] = float(o["filled_qty"])
                t["entry_filled_at"] = o.get("filled_at")
                t["cost"] = round(t["entry_price"] * t["qty"], 2)
            elif o.get("status") in ("canceled", "rejected", "expired"):
                t["status"] = "cancelled"
                t["exit_reason"] = f"entry order {o.get('status')}"
            continue
        if t["status"] != "open":
            continue
        if t["symbol"] in positions:
            p = positions[t["symbol"]]
            t["last_price"] = float(p.get("current_price") or 0)
            t["unrealised_pl"] = float(p.get("unrealized_pl") or 0)
            continue
        # Position gone: a bracket leg (take-profit or stop) must have filled.
        exit_px, reason, at = None, "closed at broker", None
        try:
            o = broker.order(t["entry_order_id"])
            for leg in o.get("legs") or []:
                if leg.get("status") == "filled":
                    exit_px = float(leg["filled_avg_price"])
                    at = leg.get("filled_at")
                    reason = "take-profit hit" if leg.get("type") == "limit" else "stop-loss hit"
            if exit_px is None and t.get("exit_order_id"):
                eo = broker.order(t["exit_order_id"])
                if eo.get("status") == "filled":
                    exit_px, at = float(eo["filled_avg_price"]), eo.get("filled_at")
                    reason = t.get("exit_reason") or "time exit"
        except BrokerError as e:
            log.append(f"reconcile legs {t['symbol']}: {e}")
        close_trade(t, exit_px if exit_px else t.get("last_price") or t["entry_price"], reason, at)
        newly_closed.append(t)
    return newly_closed


def close_trade(t, exit_price, reason, at=None):
    t["status"] = "closed"
    t["exit_price"] = round(float(exit_price), 4)
    t["exit_reason"] = reason
    t["exit_time"] = at or now_utc()
    t["pnl"] = round((t["exit_price"] - t["entry_price"]) * t["qty"], 2)
    t["pnl_pct"] = round((t["exit_price"] / t["entry_price"] - 1) * 100, 3)
    t.pop("unrealised_pl", None)


# ---------------------------------------------------------------------------
# Exits
# ---------------------------------------------------------------------------
def run_exits(broker, trades, rules, calendar, today, now_hhmm, last_day, log, dry=False):
    closed = []
    max_days = int(rules["max_hold_trading_days"])
    planned = min(int(rules["planned_hold_trading_days"]), max_days)
    in_exit_window = now_hhmm >= EXIT_WINDOW
    # 1-day plan = same-day round trip, sold into the close; 2+ days = from late morning
    planned_window = now_hhmm >= (EXIT_WINDOW if planned <= 1 else PLANNED_EXIT_FROM)
    for t in trades:
        if t["status"] != "open":
            continue
        held = days_held(calendar, t["entry_date"], today)
        reason = None
        if held >= max_days:
            reason = f"hold limit: trading day {held} of {max_days}"
        elif planned_window and held >= planned:
            reason = f"planned exit after {held} trading days"
        elif in_exit_window and last_day:
            reason = "pilot ends today: closing all positions"
        if not reason:
            continue
        if dry:
            log.append(f"DRY exit {t['symbol']}: {reason}")
            continue
        try:
            o = broker.close_position(t["symbol"])
            t["exit_order_id"] = o.get("id")
            t["exit_reason"] = reason
            filled = broker.wait_fill(o["id"]) if o.get("id") else {}
            px = float(filled.get("filled_avg_price") or 0) or t.get("last_price") or t["entry_price"]
            if filled.get("status") == "filled":
                close_trade(t, px, reason, filled.get("filled_at"))
                closed.append(t)
            else:
                t["status"] = "open"   # reconcile will pick it up next run
                log.append(f"exit {t['symbol']} submitted, not yet filled")
        except BrokerError as e:
            log.append(f"exit {t['symbol']} failed: {e}")
    return closed


def close_untracked(broker, trades, in_exit_window, log, dry=False):
    """Any position the system did not open with a news reason is closed in the
    exit window, so every holding stays explainable."""
    tracked = {t["symbol"] for t in trades if t["status"] in ("open", "pending")}
    for p in broker.positions():
        if p["symbol"] not in tracked and in_exit_window:
            log.append(f"closing untracked position {p['symbol']}")
            if not dry:
                try:
                    broker.close_position(p["symbol"])
                except BrokerError as e:
                    log.append(f"untracked close failed {p['symbol']}: {e}")


def trim_oversized(broker, trades, rules, equity, log, dry=False):
    cap = equity * rules["max_position_pct"] / 100
    for p in broker.positions():
        mv = float(p.get("market_value") or 0)
        if mv <= cap:
            continue
        px = float(p["current_price"])
        target = equity * rules["target_position_pct"] / 100
        sell = math.ceil((mv - target) / px)
        log.append(f"trim {p['symbol']}: {mv:,.0f} > cap {cap:,.0f}, selling {sell}")
        if dry or sell <= 0:
            continue
        try:
            broker.cancel_orders_for(p["symbol"])
            broker.sell_qty(p["symbol"], sell, _cid("trim", p["symbol"]))
            remaining = int(float(p["qty"])) - sell
            t = next((x for x in trades if x["symbol"] == p["symbol"] and x["status"] == "open"), None)
            if t and remaining > 0:
                # re-arm stop and target on the remaining shares
                broker.t("POST", "/v2/orders", retries=1, json={
                    "symbol": p["symbol"], "qty": str(remaining), "side": "sell",
                    "type": "limit", "time_in_force": "gtc", "order_class": "oco",
                    "take_profit": {"limit_price": f"{t['take_profit']:.2f}"},
                    "stop_loss": {"stop_price": f"{t['stop_loss']:.2f}"},
                })
                t.setdefault("notes", []).append(f"trimmed {sell} shares to respect {rules['max_position_pct']}% cap")
        except BrokerError as e:
            log.append(f"trim failed {p['symbol']}: {e}")


# ---------------------------------------------------------------------------
# Entries
# ---------------------------------------------------------------------------
def entry_threshold(rules, trades, trading_days_left, target_days_left=None):
    """Lower the bar (never below the floor) when behind the committee's 20-trade
    minimum. With a target date set, pace against it. A bad trade is still worse
    than no trade, so the floor is never crossed."""
    done = sum(1 for t in trades if t["status"] == "closed")
    live = sum(1 for t in trades if t["status"] in ("open", "pending"))
    need = max(0, rules["target_completed_trades"] - done - live)
    days = target_days_left or trading_days_left or 5
    per_day = need / max(1, days)
    base, cap = rules["min_conviction"], rules["max_new_trades_per_day"]
    if per_day >= cap * 0.8:
        return rules["conviction_floor"], need
    if per_day > cap * 0.5:
        return max(rules["conviction_floor"], base - 0.04), need
    return base, need


def run_entries(broker, candidates, rules, trades, account, today, now_hhmm, last_day,
                trading_days_left, ctx, log, dry=False, calendar_days=None):
    opened, rejected = [], []
    end = ENTRY_END_LAST_DAY if last_day else ("14:30" if int(rules["planned_hold_trading_days"]) <= 1 else ENTRY_END)
    if rules.get("trading_paused"):
        log.append("trading paused by instruction; no entries")
        return opened, rejected
    if not (ENTRY_START <= now_hhmm <= end):
        return opened, rejected

    equity = float(account["equity"])
    cash = float(account["cash"])
    reserve = equity * rules["min_cash_pct"] / 100
    target_days = None
    if rules.get("trade_target_date") and calendar_days:
        target_days = len([d for d in calendar_days if today <= d <= rules["trade_target_date"]]) or 1
    threshold, need = entry_threshold(rules, trades, trading_days_left, target_days)
    today_count = sum(1 for t in trades if t["entry_date"] == today and t["status"] != "cancelled")
    open_syms = {t["symbol"] for t in trades if t["status"] in ("open", "pending")}
    traded_today = {t["symbol"] for t in trades if t["entry_date"] == today}
    held = {p["symbol"] for p in broker.positions()}
    open_count = len(open_syms | held)

    # one idea per symbol: keep the best-scored item, attach the rest as support
    best = {}
    for c in candidates:
        if c["symbol"] in best:
            best[c["symbol"]].setdefault("supporting_news", []).append(
                {"source": c["source"], "headline": c["headline"], "url": c["url"]})
        else:
            best[c["symbol"]] = c

    for sym, c in best.items():
        why_not = None
        if today_count >= rules["max_new_trades_per_day"]:
            why_not = "daily new-trade limit reached"
        elif open_count >= rules["max_open_positions"]:
            why_not = "max open positions reached"
        elif c["score"] < threshold:
            why_not = f"score {c['score']:.2f} below bar {threshold:.2f}"
        elif sym in open_syms or sym in held:
            why_not = "already holding"
        elif sym in traded_today:
            why_not = "already traded today"
        elif sym in rules.get("blocked_symbols", []):
            why_not = "symbol blocked by instruction"
        elif rules.get("allowed_symbols_only") and sym not in rules["allowed_symbols_only"]:
            why_not = "not in allowed list"
        if why_not:
            rejected.append({**c, "why_not": why_not})
            continue

        a = broker.asset(sym)
        if not a or not a.get("tradable") or a.get("status") != "active" \
                or a.get("exchange") in ("OTC", None) or a.get("class") != "us_equity":
            rejected.append({**c, "why_not": "not a tradable listed US stock"})
            continue
        snap = ctx.get(sym, {}).get("snap")
        px = last_price(snap)
        if not px or px < rules["min_price"]:
            rejected.append({**c, "why_not": f"price {px} below minimum"})
            continue
        if avg_dollar_volume(snap) < rules["min_iex_dollar_volume"]:
            rejected.append({**c, "why_not": "too illiquid"})
            continue

        budget = min(equity * rules["target_position_pct"] / 100,
                     equity * rules["max_position_pct"] / 100 * 0.95)
        qty = int(budget // (px * 1.01))
        cost = qty * px * 1.01
        if qty < 1:
            rejected.append({**c, "why_not": "position size under one share"})
            continue
        if cash - cost < reserve:
            rejected.append({**c, "why_not": f"would breach {rules['min_cash_pct']}% cash reserve"})
            continue

        tp = round(px * (1 + rules["take_profit_pct"] / 100), 2)
        sl = round(px * (1 - rules["stop_loss_pct"] / 100), 2)
        trade = {
            "id": f"T{today.replace('-', '')}-{sym}",
            "symbol": sym, "side": "long", "status": "pending",
            "entry_date": today, "entry_time": now_utc(), "qty": qty,
            "entry_price": px, "planned_cost": round(qty * px, 2),
            "take_profit": tp, "stop_loss": sl,
            "score": c["score"], "conviction": c["conviction"], "source_trust": c["source_trust"],
            "event_type": c["event_type"], "decided_by": c["decided_by"],
            "reason": c["reason"],
            "news": {"source": c["source"], "publisher": c.get("publisher"),
                     "headline": c["headline"], "url": c["url"], "published": c["published"]},
            "supporting_news": c.get("supporting_news", []),
            "rules_at_entry": {k: rules[k] for k in ("max_position_pct", "target_position_pct",
                                                      "min_cash_pct", "max_hold_trading_days")},
        }
        if dry:
            trade["status"] = "dry_run"
            log.append(f"DRY buy {qty} {sym} @~{px}")
            opened.append(trade)
            continue
        try:
            o = broker.bracket_buy(sym, qty, tp, sl, _cid(today, sym))
            trade["entry_order_id"] = o["id"]
            f = broker.wait_fill(o["id"])
            if f.get("status") == "filled":
                trade["status"] = "open"
                trade["entry_price"] = float(f["filled_avg_price"])
                trade["entry_filled_at"] = f.get("filled_at")
                trade["cost"] = round(trade["entry_price"] * qty, 2)
            elif f.get("status") in ("canceled", "rejected", "expired"):
                rejected.append({**c, "why_not": f"order {f.get('status')}"})
                continue
            trades.append(trade)
            opened.append(trade)
            cash -= cost
            today_count += 1
            open_count += 1
            open_syms.add(sym)
        except BrokerError as e:
            rejected.append({**c, "why_not": f"order error: {str(e)[:150]}"})
    return opened, rejected


def market_context(broker, symbols):
    snaps = broker.snapshots(symbols)
    ctx = {}
    for s, snap in snaps.items():
        px = last_price(snap)
        prev = ((snap or {}).get("prevDailyBar") or {}).get("c")
        move = round((px / float(prev) - 1) * 100, 2) if px and prev else None
        ctx[s] = {"snap": snap, "price": px, "move_pct": move}
    return ctx
