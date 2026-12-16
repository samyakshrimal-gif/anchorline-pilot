"""One run of the pilot. Safe to call as often as you like: every step checks the
clock and the saved state, so repeated or late runs never double-trade or
double-send. GitHub Actions calls this every ~15 minutes on US trading days."""
import sys
import traceback
from datetime import datetime, timedelta, timezone

from . import inbox, learning, llm, mailer, news, report, scoring, store, trader
from .broker import Alpaca, BrokerError
from .clock import now_et, hhmm, in_pilot, is_last_day, pilot_end
from .config import DRY_RUN, PILOT_START, PILOT_END, STARTING_CAPITAL


def healthcheck(log):
    """Dry-run only: prove every connection works, without trading or sending."""
    import imaplib, smtplib
    from .config import GMAIL_ADDRESS, GMAIL_APP_PASSWORD
    checks = {}
    try:
        a = Alpaca().account()
        checks["alpaca"] = f"ok: paper account {a.get('account_number')}, equity ${float(a['equity']):,.2f}, cash ${float(a['cash']):,.2f}, status {a.get('status')}"
    except Exception as e:
        checks["alpaca"] = f"FAIL: {str(e)[:200]}"
    try:
        n = Alpaca().news((datetime.now(timezone.utc) - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ"), limit=10, pages=1)
        checks["alpaca_news"] = f"ok: {len(n)} items in last 24h"
    except Exception as e:
        checks["alpaca_news"] = f"FAIL: {str(e)[:200]}"
    try:
        sec = news.fetch_sec_8k(datetime.now(timezone.utc) - timedelta(hours=48))
        checks["sec_8k"] = f"ok: {len(sec)} relevant 8-Ks in last 48h"
    except Exception as e:
        checks["sec_8k"] = f"FAIL: {str(e)[:200]}"
    try:
        with imaplib.IMAP4_SSL("imap.gmail.com", 993) as M:
            M.login(GMAIL_ADDRESS, GMAIL_APP_PASSWORD)
            M.select("INBOX")
        checks["imap"] = "ok: inbox readable"
    except Exception as e:
        checks["imap"] = f"FAIL: {str(e)[:200]}"
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as sm:
            sm.login(GMAIL_ADDRESS, GMAIL_APP_PASSWORD)
        checks["smtp"] = "ok: can send"
    except Exception as e:
        checks["smtp"] = f"FAIL: {str(e)[:200]}"
    try:
        import requests as rq
        from .config import LLM_API_KEY
        r = rq.get("https://generativelanguage.googleapis.com/v1beta/models?pageSize=50",
                   headers={"x-goog-api-key": LLM_API_KEY}, timeout=20)
        names = [m["name"].split("/")[-1] for m in (r.json().get("models") or [])] if r.ok else []
        flash = [n for n in names if "flash" in n][:8]
        checks["gemini_models"] = f"HTTP {r.status_code}; key length {len(LLM_API_KEY)}, starts '{LLM_API_KEY[:3]}'; flash models: {flash or r.text[:200]}"
    except Exception as e:
        checks["gemini_models"] = f"FAIL: {str(e)[:200]}"
    try:
        out = llm.chat_json("Reply with JSON only.", 'Return {"ok": true, "model_check": "anchorline"}', max_tokens=50)
        checks["llm"] = f"ok: {llm.usage_cost()['model']} replied {out}"
    except Exception as e:
        checks["llm"] = f"FAIL: {str(e)[:300]}"
    log.append({"healthcheck": checks})
    return checks


def main():
    log = []
    started = store.now_utc()
    trades = store.load("trades.json")
    equity_hist = store.load("equity.json")
    sources = learning.ensure_seeded(store.load("sources.json"))
    rules = store.rules()
    rule_changes = store.load("rule_changes.json")
    emails = store.load("emails.json")
    runs = store.load("runs.json")
    costs = store.load("costs.json")
    seen = set(store.load("news_seen.json"))
    decisions = store.load("decisions.json")
    meta = store.load("meta.json")

    b = Alpaca()
    et = now_et()
    today, t_hhmm = et.date().isoformat(), hhmm(et)
    summary = {"at": started, "et": f"{today} {t_hhmm}", "dry_run": DRY_RUN}

    try:
        if not meta.get("account_locked"):
            res = b.lock_down_account()
            meta["account_locked"] = "error" not in res
            log.append(f"account guard rails: {res}")

        clock = b.clock()
        from datetime import date as _d
        c0 = (_d.fromisoformat(PILOT_START) - timedelta(days=14)).isoformat()
        end = pilot_end(rules)
        c1 = ((_d.fromisoformat(end) if end else _d.fromisoformat(today) + timedelta(days=30))
              + timedelta(days=7)).isoformat()
        cal = [d["date"] for d in b.calendar(c0, c1)]
        is_trading_day = today in cal
        market_open = bool(clock.get("is_open"))
        pilot_days = [d for d in cal if PILOT_START <= d and (not end or d <= end)]
        days_left = len([d for d in pilot_days if d >= today]) if end else None
        last_day = is_last_day(today, rules)
        summary.update(market_open=market_open, trading_day=is_trading_day)
        meta["pilot"] = {"start": PILOT_START, "end": end or None,
                         "trading_days": [d for d in pilot_days if d <= today]}

        # 1. Inbox: rule changes take effect before anything else this run.
        rules, actions, new_mail = inbox.process(emails, rules, rule_changes, log, dry=DRY_RUN)
        if new_mail:
            summary["emails"] = len(new_mail)
            summary["emails_seen"] = [
                {"from": e["from"], "subject": e["subject"][:80], "handled": e["handled"]}
                if e["from"] in inbox.AUTHORISED_SENDERS else
                {"from": "other@" + e["from"].split("@")[-1], "handled": e["handled"]}
                for e in new_mail if not e.get("private")]
        meta.setdefault("pending_actions", []).extend(actions)
        if pilot_end(rules) != end:      # end date changed by email this run
            end = pilot_end(rules)
            last_day = is_last_day(today, rules)
            days_left = len([d for d in cal if today <= d and (not end or d <= end)]) if end else None

        # 2. Reconcile with the broker; learn from anything that closed.
        closed = trader.reconcile(b, trades, log)

        account = b.account()
        equity = float(account["equity"])

        if market_open and in_pilot(today, rules):
            # 3a. Actions requested by email (close all / close some).
            for a in meta.get("pending_actions", []):
                syms = [t["symbol"] for t in trades if t["status"] == "open"] if a["type"] == "close_all" \
                    else [s.upper() for s in a.get("symbols", [])]
                for t in trades:
                    if t["status"] == "open" and t["symbol"] in syms and not DRY_RUN:
                        try:
                            o = b.close_position(t["symbol"])
                            t["exit_order_id"] = o.get("id")
                            t["exit_reason"] = "closed on investment head's instruction"
                        except BrokerError as e:
                            log.append(f"instructed close {t['symbol']}: {e}")
                log.append(f"executed emailed action {a}")
            meta["pending_actions"] = []

            # 3b. Exits, size cap, stray positions.
            closed += trader.run_exits(b, trades, rules, cal, today, t_hhmm, last_day, log, dry=DRY_RUN)
            trader.trim_oversized(b, trades, rules, equity, log, dry=DRY_RUN)
            trader.close_untracked(b, trades, t_hhmm >= trader.EXIT_WINDOW, log, dry=DRY_RUN)

            # 3c. Entries from fresh news.
            end = trader.ENTRY_END_LAST_DAY if last_day else trader.ENTRY_END
            if trader.ENTRY_START <= t_hhmm <= end and not rules.get("trading_paused"):
                floor = datetime.now(timezone.utc) - timedelta(hours=20)
                last_news = meta.get("last_news_at")
                since = max(floor, datetime.fromisoformat(last_news)) if last_news else floor
                fetched_at = datetime.now(timezone.utc)
                items, errs = news.gather(b, since - timedelta(minutes=10), seen, rules.get("blocked_sources", []))
                if errs:
                    log.append(f"news source errors: {errs}")
                summary["news_raw"] = {**news.LAST_ERR.get("raw_counts", {}), "unseen": len(items),
                                       "window_from": (since - timedelta(minutes=10)).isoformat(timespec="seconds")}
                items = scoring.prefilter(items)
                summary["news_items"] = len(items)
                if items:
                    syms = sorted({s for it in items for s in it["symbols"][:3]})
                    ctx = trader.market_context(b, syms)
                    cands, skipped, mode = scoring.score(items, ctx, rules, sources)
                    summary["decided_by"] = mode
                    account = b.account()
                    opened, rejected = trader.run_entries(
                        b, cands, rules, trades, account, today, t_hhmm, last_day,
                        days_left, ctx, log, dry=DRY_RUN, calendar_days=cal)
                    summary["opened"] = [t["symbol"] for t in opened]
                    for row in skipped + rejected:
                        decisions.append({
                            "at": store.now_utc(), "symbol": row["symbol"], "source": row["source"],
                            "headline": row["headline"], "url": row["url"], "score": row["score"],
                            "action": row["action"], "reason": row["reason"],
                            "why_not": row.get("why_not") or "analyst: skip",
                        })
                    seen.update(it["id"] for it in items)
                meta["last_news_at"] = fetched_at.isoformat()

        # 4. Learning from trades that closed this run.
        for t in closed:
            if t["status"] == "closed" and not t.get("learned"):
                learning.update(sources, t)
                t["learned"] = True
        for t in trades:   # also catch any closed via reconcile in earlier failed runs
            if t["status"] == "closed" and not t.get("learned"):
                learning.update(sources, t)
                t["learned"] = True

        account = b.account()
        equity = float(account["equity"])

        # 5. Evening report (before the open), once per trading day of the pilot.
        sent_key = f"report_{today}"
        if is_trading_day and in_pilot(today, rules) and t_hhmm >= rules["report_time_et"] and not meta.get(sent_key):
            if _send_report("daily", account, trades, decisions, rule_changes, emails, sources,
                            costs, meta, rules, today, days_left, log, cal):
                meta[sent_key] = store.now_utc()
        if last_day and t_hhmm >= "16:05" and not meta.get("report_final"):
            if _send_report("final", account, trades, decisions, rule_changes, emails, sources,
                            costs, meta, rules, today, 0, log, cal):
                meta["report_final"] = store.now_utc()

        # 6. Equity snapshot for the dashboard.
        positions_value = float(account.get("long_market_value") or 0)
        if not equity_hist or equity_hist[-1]["at"][:16] != store.now_utc()[:16]:
            equity_hist.append({"at": store.now_utc(), "equity": round(equity, 2),
                                "cash": round(float(account["cash"]), 2),
                                "invested": round(positions_value, 2),
                                "pnl": round(equity - STARTING_CAPITAL, 2)})
        summary["equity"] = round(equity, 2)
        summary["ok"] = True
    except Exception as e:
        summary["ok"] = False
        summary["error"] = f"{type(e).__name__}: {e}"
        log.append(traceback.format_exc()[-1500:])
    finally:
        u = llm.usage_cost()
        day = costs.setdefault(today, {"llm_calls": 0, "tokens": 0, "llm_list_usd": 0.0,
                                       "llm_actual_usd": 0.0, "compute_usd": 0.0, "runs": 0})
        day["llm_calls"] += u["calls"]
        day["tokens"] += u["prompt_tokens"] + u["completion_tokens"]
        day["llm_list_usd"] = round(day["llm_list_usd"] + u["list_price_usd"], 4)
        day["llm_actual_usd"] = round(day["llm_actual_usd"] + u["actual_usd"], 4)
        day["runs"] += 1
        day["total_usd"] = round(day["llm_actual_usd"] + day["compute_usd"], 4)
        day["model"] = f"{u['provider']}/{u['model']}"
        summary["llm"] = {k: u[k] for k in ("calls", "failures", "prompt_tokens", "completion_tokens")}
        if llm.ERRORS:
            summary["llm"]["errors"] = llm.ERRORS[-5:]
        summary["log"] = log[-30:]
        runs.append(summary)
        if DRY_RUN:
            summary["healthcheck"] = healthcheck(log)
            store.save("runs.json", runs[-800:])
            print(summary)
            return 0 if summary.get("ok") else 1
        store.save("trades.json", trades)
        store.save("equity.json", equity_hist[-3000:])
        store.save("sources.json", sources)
        store.save("rules.json", rules)
        store.save("rule_changes.json", rule_changes)
        store.save("emails.json", emails)
        store.save("runs.json", runs[-800:])
        store.save("costs.json", costs)
        store.save("news_seen.json", sorted(seen)[-5000:])
        store.save("decisions.json", decisions[-1500:])
        store.save("meta.json", meta)
        print(summary)
    return 0 if summary.get("ok") else 1


def _send_report(kind, account, trades, decisions, rule_changes, emails, sources, costs,
                 meta, rules, today, days_left, log, cal=None):
    since = meta.get("last_report_at", PILOT_START + "T00:00:00+00:00")
    # Was there a US session (09:30-16:00 New York) between the last report and now?
    from zoneinfo import ZoneInfo
    et = ZoneInfo("America/New_York")
    s_dt = datetime.fromisoformat(since).astimezone(et)
    n_dt = now_et()
    had_session = False
    for d in cal or []:
        o = datetime.fromisoformat(d + "T09:30:00").replace(tzinfo=et)
        c = datetime.fromisoformat(d + "T16:00:00").replace(tzinfo=et)
        if o < n_dt and c > s_dt:
            had_session = True
    title, text, html = report.build(kind, account, trades, decisions, rule_changes, emails,
                                     sources, costs, since, rules, today, days_left,
                                     had_session=had_session, calendar=cal)
    reports = store.load("reports.json") or []
    reports.append({"at": store.now_utc(), "kind": kind, "subject": title, "text": text})
    store.save("reports.json", reports[-30:])
    if DRY_RUN or not mailer.configured():
        log.append(f"report built ({kind}); email {'skipped (dry run)' if DRY_RUN else 'not configured'}")
    else:
        try:
            mailer.send(rules["report_to"], title, text, html)
            log.append(f"report sent to {rules['report_to']}")
        except Exception as e:
            log.append(f"report send failed: {e}")
            return False
    meta["last_report_at"] = store.now_utc()
    return True


if __name__ == "__main__":
    sys.exit(main())
