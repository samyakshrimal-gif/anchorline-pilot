"""Drive agent.run.main() end to end with a fake broker across a simulated day."""
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from agent import run, store, news, inbox
from tests.test_pilot import FakeBroker, snap

ET = ZoneInfo("America/New_York")


class E2EBroker(FakeBroker):
    open_ = True
    def lock_down_account(self): return {"ok": True}
    def clock(self): return {"is_open": self.open_}
    def calendar(self, a, b): return [{"date": d} for d in ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"]]
    def snapshots(self, syms): return {s: snap(self.prices.get(s, 30.0)) for s in syms if s in self.prices}
    def news(self, *a, **k): return []


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "STATE", tmp_path)
    b = E2EBroker({"ACME": 40.0, "BETA": 25.0, "ZED": 12.0})
    monkeypatch.setattr(run, "Alpaca", lambda: b)
    monkeypatch.setattr(run.llm, "available", lambda: False)
    monkeypatch.setattr(run.scoring.llm, "available", lambda: False)
    monkeypatch.setattr(inbox.mailer, "configured", lambda: False)
    monkeypatch.setattr(run.mailer, "configured", lambda: False)
    items = [
        {"id": "a1", "source": "alpaca_news", "publisher": "benzinga", "symbols": ["ACME"],
         "headline": "Acme raises full-year guidance on record demand", "summary": "", "url": "https://n/a1",
         "published": "2026-12-16T13:00:00Z", "extra": {}},
        {"id": "b1", "source": "alpaca_news", "publisher": "benzinga", "symbols": ["BETA"],
         "headline": "Beta Corp raises full-year guidance after record quarter", "summary": "", "url": "https://n/b1",
         "published": "2026-12-16T13:10:00Z", "extra": {}},
        {"id": "z1", "source": "alpaca_news", "publisher": "benzinga", "symbols": ["ZED"],
         "headline": "Why Zed shares are trading higher", "summary": "", "url": "https://n/z1",
         "published": "2026-12-16T13:20:00Z", "extra": {}},
    ]
    monkeypatch.setattr(run.news, "gather", lambda b_, since, seen, blocked=(): ([i for i in items if i["id"] not in seen], {}))
    return b, tmp_path, monkeypatch


def at(monkeypatch, y, m, d, hh, mm):
    dt = datetime(y, m, d, hh, mm, tzinfo=ET)
    monkeypatch.setattr(run, "now_et", lambda: dt)
    iso = lambda: dt.astimezone(ZoneInfo("UTC")).isoformat(timespec="seconds")
    from agent import trader, learning
    for mod in (store, trader, learning, inbox):
        monkeypatch.setattr(mod, "now_utc", iso)


def test_day_cycle(env):
    b, path, mp = env
    at(mp, 2026, 12, 16, 8, 50); assert run.main() == 0           # pre-open: report built
    reports = json.load(open(path / "reports.json")); assert reports and "NOTHING BOUGHT OR SOLD" in reports[0]["text"]
    at(mp, 2026, 12, 16, 10, 0); assert run.main() == 0           # entries
    trades = json.load(open(path / "trades.json"))
    assert {t["symbol"] for t in trades} == {"ACME", "BETA"}      # 'Why ... trading higher' filtered as noise
    at(mp, 2026, 12, 16, 10, 15); run.main()                       # no double entry
    assert len(json.load(open(path / "trades.json"))) == 2
    b.prices["ACME"] = 41.0; b.prices["BETA"] = 24.5
    at(mp, 2026, 12, 17, 8, 50); run.main()                        # next day report mentions buys
    rep = json.load(open(path / "reports.json"))[-1]["text"]; assert "BOUGHT" in rep and "ACME" in rep
    at(mp, 2026, 12, 17, 11, 45); run.main()                       # planned exits
    trades = json.load(open(path / "trades.json"))
    assert all(t["status"] == "closed" for t in trades)
    src = json.load(open(path / "sources.json"))
    assert src["alpaca_news"]["trades"] == 2 and src["alpaca_news"]["history"]
    costs = json.load(open(path / "costs.json")); assert "2026-12-17" in costs
    runs = json.load(open(path / "runs.json")); assert all(r["ok"] for r in runs)
