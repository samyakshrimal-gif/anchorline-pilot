"""Source trust that learns from closed trades.

Each source, and each (source, event_type) pair, keeps a Beta(wins, losses)
record seeded from a prior. After a trade closes, a win adds to `wins`, a loss to
`losses`, weighted by how big the move was (capped), so a source that keeps
leading the system wrong drifts down and its future ideas need more conviction to
clear the bar. The pair-level trust is blended in once it has enough history.
"""
from .store import now_utc

PRIORS = {           # starting trust, and how many 'virtual trades' that prior is worth
    "alpaca_news": (0.60, 4),
    "sec_8k": (0.55, 4),
    "fed_press": (0.50, 4),
}
DEFAULT_PRIOR = (0.50, 4)


def _seed(source):
    p, k = PRIORS.get(source.split(":")[0], DEFAULT_PRIOR)
    return {"wins": p * k, "losses": (1 - p) * k, "trades": 0, "pnl": 0.0, "history": []}


def _trust(rec):
    return rec["wins"] / (rec["wins"] + rec["losses"])


def trust_for(state, source, event_type=None):
    base = _trust(state.get(source) or _seed(source))
    if event_type:
        pair = state.get(f"{source}:{event_type}")
        if pair and pair["trades"] >= 2:
            w = min(0.5, pair["trades"] / 10)
            return (1 - w) * base + w * _trust(pair)
    return base


def update(state, trade):
    """Apply one closed trade to source trust. Mutates and returns state."""
    ret = float(trade.get("pnl_pct") or 0.0)
    weight = min(2.0, 0.5 + abs(ret) / 2.0)        # 1% move -> 1.0, cap at 4%+
    won = ret > 0
    keys = [trade["news"]["source"], f"{trade['news']['source']}:{trade.get('event_type', 'other')}"]
    for key in keys:
        rec = state.get(key) or _seed(key)
        before = _trust(rec)
        if won:
            rec["wins"] += weight
        else:
            rec["losses"] += weight
        rec["trades"] += 1
        rec["pnl"] = round(rec["pnl"] + float(trade.get("pnl") or 0), 2)
        rec["history"].append({
            "at": now_utc(), "trade_id": trade["id"], "symbol": trade["symbol"],
            "pnl_pct": round(ret, 3), "trust_before": round(before, 3),
            "trust_after": round(_trust(rec), 3),
        })
        rec["history"] = rec["history"][-50:]
        rec["trust"] = round(_trust(rec), 3)
        state[key] = rec
    return state


def ensure_seeded(state):
    for s in PRIORS:
        if s not in state:
            rec = _seed(s)
            rec["trust"] = round(_trust(rec), 3)
            state[s] = rec
    return state
