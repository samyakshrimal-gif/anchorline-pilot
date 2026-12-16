"""Tiny JSON store. Every file in state/ is committed back to the repo after each
run, so the git history is a tamper-evident audit log of everything the system did."""
import copy
import json
from datetime import datetime, timezone

from .config import STATE, DEFAULT_RULES

DEFAULTS = {
    "trades.json": [],              # every position, open and closed, with its reason
    "equity.json": [],              # equity snapshots for the chart
    "sources.json": {},             # source -> trust stats
    "rules.json": None,             # filled from DEFAULT_RULES
    "rule_changes.json": [],        # every rule change, with the email that caused it
    "emails.json": [],              # every email seen and what was done with it
    "runs.json": [],                # every run: what happened, tokens used
    "costs.json": {},               # date -> cost breakdown
    "news_seen.json": [],           # ids of news already evaluated
    "decisions.json": [],           # news evaluated and *not* traded, with why (bounded)
    "meta.json": {},                # flags such as report_sent_<date>
    "families.json": None,
}


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load(name):
    path = STATE / name
    if path.exists():
        with open(path) as f:
            return json.load(f)
    if name == "rules.json":
        return copy.deepcopy(DEFAULT_RULES)
    return copy.deepcopy(DEFAULTS.get(name))


def save(name, data):
    STATE.mkdir(parents=True, exist_ok=True)
    tmp = STATE / (name + ".tmp")
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2, default=str)
    tmp.replace(STATE / name)


def rules():
    r = copy.deepcopy(DEFAULT_RULES)
    r.update(load("rules.json") or {})
    return r
