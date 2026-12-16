# Anchorline Capital: news-driven trading pilot

An autonomous system that reads public company news and filings, opens short-term
positions in US stocks **only** when a specific news event justifies one, and closes
them within three trading days. It runs in an Alpaca **paper** account ($100,000 of
pretend money) through the test window, **16 to 23 December 2026** (moved from 14–18 Dec;
set by the repository variables `PILOT_START` / `PILOT_END`), with nobody at the controls.

*A learning exercise. Paper money only. Not investment advice.*

## How it works

```
GitHub Actions "loop" run (every ~9 min in US market hours, ~29 min otherwise;
re-dispatches itself every 5h40m; cron runs act as a watchdog that restarts it)
   │
   ├─ 1. Inbox      Gmail IMAP → verified mail from the authorised address changes the rules
   ├─ 2. Reconcile  Alpaca positions/orders → trades.json (stop or target hits are detected)
   ├─ 3. Exits      day-2 planned exit from 11:30 ET · forced exit on day 3 · flat by Fri close
   ├─ 4. News       Alpaca/Benzinga newswire · SEC EDGAR 8-K feed · Federal Reserve releases
   ├─ 5. Decide     one batched LLM call: buy/skip, conviction, written reason
   │                score = 0.65 × conviction + 0.35 × learned source trust
   ├─ 6. Enter      risk checks → bracket order (market buy + broker-side stop-loss and take-profit)
   ├─ 7. Learn      every closed trade updates its source's trust (Beta win/loss record)
   ├─ 8. Report     evening email at 08:45 ET (19:15 IST) before the open, final report Friday
   └─ 9. Commit     state/*.json is committed back: the git history is the audit trail
                                       │
                         Vercel dashboard (https://anchorline-pilot-eight.vercel.app) reads state/ ── 3 views
```

## The committee's rules, and where each is enforced

| Rule | How |
|---|---|
| Every position comes from a specific news event | Entries only happen from a scored news item. Each trade stores the headline, source, link, publish time and a written reason. Any position without one is closed (`close_untracked`). |
| Sold within 3 trading days | The entry day counts as day 1. The planned exit is day 2 from 11:30 ET. Day 3 forces an exit at the first run, whatever the time. Everything is flat by Friday's close. |
| No stock above 10% of the portfolio | Entries are sized at 6%. Oversized positions are trimmed back (`trim_oversized`). |
| Never run out of cash | A 10% cash reserve is checked before every order. The broker account is also locked to **no margin and no shorting** (`lock_down_account`). |
| At least 20 completed trades, but no trade without a good reason | Up to 10 new trades a day. If the system falls behind the 20-trade pace, the bar drops by 0.04 at most and never below a fixed floor (0.55). |
| Every trade has a checkable written reason | The reason and news link are stored per trade, shown on the dashboard and sent in the evening email. |
| The system chooses its sources and how far to trust them | Three sources, each with a prior trust level that is updated after every closed trade, per source and per event type. |
| Follow emailed changes to the conditions | `agent/inbox.py` (see below). |

## Safety checks on decisions

- Gemini (free tier) reads news in batches of 10 with a hard time limit per batch and
  four fallback models. If all fail, a conservative rule set decides, and that is shown
  on every affected trade.
- Long-only sanity check: a "buy" is overridden if the model expects the price to fall,
  describes the news as bad, or the headline is negative.
- Emailed rule changes are parsed by the LLM **and** by a deterministic parser, so a
  numeric limit (e.g. "keep 30% in cash") is always enforced, not just noted.

## Testing

- `python -m pytest -q`: 18 offline tests with a fake broker, including a full simulated day.
- `python -m agent.e2e_test` (or push a change to `.github/e2e-trigger`): an end-to-end
  check against the real services: live news, real LLM decisions, every risk rule on the
  live account, an order placed and cancelled at the broker, rule-change and phishing
  emails, learning, and the report email (sent only to the system's own inbox). Results:
  `state/e2e_report.json`. Last run: 26/26 checks passed.

## Email handling and safety

- Only `squad_1@pg27.mesaschool.co` can change rules. Gmail's SPF, DKIM and DMARC
  results must confirm the message really came from that domain. Unverified mail that
  claims to be from that address is quarantined, and the system asks the real address
  to confirm.
- Mail from any other sender is logged and shown in the report and dashboard. It is
  never acted on and never replied to.
- The LLM maps each instruction onto known rule fields, and every value is checked
  against bounds. Instructions that don't fit a field become standing instructions
  for the news analyst. Reports can't be redirected to outside addresses. Every
  change is logged with the email it came from and acknowledged by reply.
- If the LLM is unavailable, a rule-based parser handles common phrasings.

## Dashboard (three users)

- `index.html` (investment head): every trade with its reason and news link,
  open positions, daily running cost, learned source trust, rule changes, emails,
  news not traded and why, sent reports, and system health.
- `family.html?f=F07` (a family's point of contact): that family's share of the
  portfolio. The per-family shares are **assumed** (see `state/families.json`),
  because the brief doesn't give them.
- `owner.html` (Mr Anand): the headline number, return, trade count and current risk.

## Running cost

The LLM runs on a free tier (Gemini by default), and GitHub Actions and Vercel are
free, so actual spend is $0. The dashboard still logs tokens per day and what they
would cost at list price.

## Setup

Repository secrets (Settings → Secrets and variables → Actions):

| Secret | Value |
|---|---|
| `ALPACA_API_KEY`, `ALPACA_SECRET_KEY` | Alpaca **paper** keys |
| `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD` | The system's Gmail and its 16-character app password |
| `LLM_API_KEY` | Gemini key (free tier) |

Optional variables: `LLM_PROVIDER` (gemini, groq, openrouter or openai), `LLM_MODEL`, `DASHBOARD_URL`.

Run once manually: Actions → pilot → Run workflow (tick *dry run* for a run with no
orders and no emails).

Tests: `pip install pytest requests && python -m pytest -q`. The tests use a fake
broker, including a full simulated trading day.

## Code map

```
agent/run.py       one idempotent run (safe to repeat; never double-trades or double-sends)
agent/trader.py    entries, exits, reconciliation, risk rules
agent/news.py      sources and parsers
agent/scoring.py   LLM decision prompt, rule-based fallback, score
agent/learning.py  source trust
agent/inbox.py     rule changes by email
agent/report.py    evening email
agent/broker.py    Alpaca REST (paper endpoint hard-coded)
dashboard/         static site on Vercel
state/             live data and audit trail
```
