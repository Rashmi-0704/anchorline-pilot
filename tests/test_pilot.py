"""Tests: pure rules, plus whole runs against a fake broker and a fake AI (no network, no keys)."""
import copy
import os
import tempfile
from datetime import date, datetime, timezone

import pytest

os.environ["ANCHORLINE_DATA_DIR"] = tempfile.mkdtemp()
os.environ.setdefault("ALPACA_API_KEY_ID", "test")
os.environ.setdefault("ALPACA_API_SECRET_KEY", "test")

from engine import clock, config, learn, report, risk, run, store  # noqa: E402

R = copy.deepcopy(config.DEFAULT_RULES)


# ---------------------------------------------------------------- pure logic
def test_trading_days():
    assert clock.add_trading_days(date(2026, 12, 14), 2) == date(2026, 12, 16)
    assert clock.add_trading_days(date(2026, 12, 18), 1) == date(2026, 12, 21)  # skips weekend
    assert clock.trading_days_between(date(2026, 12, 14), date(2026, 12, 18)) == 5


def test_size_respects_cap_and_cash_floor():
    qty, pct, why = risk.size(1.0, 100_000, 100_000, 50.0, R, 0.6)
    assert why is None and pct <= R["max_position_pct"] * 0.9 + 0.01
    qty, pct, why = risk.size(0.9, 100_000, 11_000, 50.0, R, 0.6)   # only $1k above the 10% floor
    assert why is None and qty * 50 <= 1_000
    assert risk.size(0.9, 100_000, 9_000, 50.0, R, 0.6)[2]           # below floor: refused


def _cand(**kw):
    c = {"symbol": "ABC", "direction": "up", "event_type": "earnings_beat", "fresh": 1.0, "pricedin": 1.0,
         "price": 50.0, "dollar_volume": 1e9, "score": 0.8}
    c.update(kw)
    return c


def _ctx(**kw):
    c = {"rules": copy.deepcopy(R), "halted": False, "threshold": 0.6, "held": set(), "traded_today": set(),
         "entries_today": 0, "day_change_pct": 0.0}
    c.update(kw)
    return c


@pytest.mark.parametrize("cand,ctx,expect", [
    ({}, {}, None),
    ({"direction": "down"}, {}, "only buys"),
    ({"score": 0.5}, {}, "below the bar"),
    ({}, {"held": {"ABC"}}, "Already holding"),
    ({}, {"entries_today": 6}, "Daily limit"),
    ({"price": 3.0}, {}, "Price below"),
    ({"pricedin": 0.0}, {}, "too late"),
    ({}, {"day_change_pct": -2.5}, "no new buys"),
])
def test_gate(cand, ctx, expect):
    why = risk.gate(_cand(**cand), _ctx(**ctx))
    assert (why is None) if expect is None else (expect in why)


def test_gate_follows_karthik_lists():
    ctx = _ctx()
    ctx["rules"]["blocked_tickers"] = ["ABC"]
    assert "do-not-trade" in risk.gate(_cand(), ctx)
    ctx = _ctx()
    ctx["rules"]["paused"] = True
    assert "paused" in risk.gate(_cand(), ctx)


def test_email_change_cannot_loosen_envelope():
    new, notes = risk.apply_email_change(R, {"kind": "rule_change", "max_position_pct": 50, "max_hold_days": 10,
                                             "cash_floor_pct": 0})
    assert new["max_position_pct"] == 10 and new["max_hold_days"] == 3 and new["cash_floor_pct"] == 5
    assert any("hard limits" in n for n in notes)


def test_email_change_tightens():
    new, notes = risk.apply_email_change(R, {"kind": "rule_change", "max_position_pct": 5,
                                             "block_tickers": ["$tsla"], "other_instruction": "Avoid banks"})
    assert new["max_position_pct"] == 5 and new["entry_size_max_pct"] <= 4.5
    assert "TSLA" in new["blocked_tickers"] and "Avoid banks" in new["extra_instructions"]


def test_trust_learns():
    t = {}
    start = learn.value(t, "benzinga", "earnings_beat")
    for _ in range(4):
        learn.update(t, "benzinga", "earnings_beat", -3.0)
    assert learn.value(t, "benzinga", "earnings_beat") < start - 0.15


# ---------------------------------------------------------------- whole runs (fake world)
class FakeBroker:
    def __init__(self):
        self.cash, self.positions_, self.orders_, self.closed = 100_000.0, {}, {}, []

    def calendar(self, s, e):
        d, out = date.fromisoformat(s), []
        while d <= date.fromisoformat(e):
            if clock.is_trading_day(d):
                out.append({"date": d.isoformat()})
            d = date.fromordinal(d.toordinal() + 1)
        return out

    def clock(self):
        return {"is_open": True}

    def account(self):
        eq = self.cash + sum(p["qty"] * p["px"] for p in self.positions_.values())
        return {"equity": eq, "cash": self.cash, "last_equity": 100_000, "buying_power": self.cash}

    def positions(self):
        return [{"symbol": s, "qty": p["qty"], "avg_entry_price": p["avg"], "current_price": p["px"],
                 "market_value": p["qty"] * p["px"], "unrealized_pl": p["qty"] * (p["px"] - p["avg"]),
                 "unrealized_plpc": p["px"] / p["avg"] - 1} for s, p in self.positions_.items()]

    def data(self, path, params=None):
        return {"bars": [{"o": 600.0, "t": "2026-12-14T05:00:00Z"}]}

    def latest_trade_price(self, s):
        return 603.0

    def snapshots(self, syms):
        return {s: {"latestTrade": {"p": 100.0}, "latestQuote": {"ap": 100.05},
                    "prevDailyBar": {"c": 99.0, "v": 2_000_000}} for s in syms if s != "PENNY"}

    def asset(self, s):
        return {"tradable": True, "status": "active"}

    def buy_bracket(self, symbol, qty, limit_price, stop_price, take_profit, client_order_id):
        assert stop_price < limit_price < take_profit
        self.orders_[client_order_id] = {"id": client_order_id, "status": "filled", "filled_qty": str(qty),
                                         "filled_avg_price": str(limit_price), "filled_at": clock.iso(clock.now_utc()),
                                         "submitted_at": clock.iso(clock.now_utc())}
        self.positions_[symbol] = {"qty": qty, "avg": limit_price, "px": limit_price}
        self.cash -= qty * limit_price
        return {"id": client_order_id}

    def order_by_client_id(self, coid):
        return self.orders_[coid]

    def close_position(self, symbol, qty=None):
        p = self.positions_.pop(symbol)
        self.cash += p["qty"] * p["px"]
        self.closed.append({"symbol": symbol, "side": "sell", "filled_qty": str(p["qty"]), "type": "market",
                            "filled_avg_price": str(p["px"]), "filled_at": clock.iso(clock.now_utc())})

    def orders(self, status="all", after=None, nested=True):
        return self.closed

    def cancel_order(self, oid):
        pass


class FakeBrain:
    def __init__(self, state):
        self.state = state

    def spent_today(self):
        return 0.0

    def judge_news(self, items, ctx, extra):
        out = []
        for it in items:
            good = "beats" in it["headline"]
            out.append({"id": it["id"], "ticker": it["symbols"][0], "event_type": "earnings_beat" if good else "other",
                        "direction": "up" if good else "none", "strength": 0.85 if good else 0.2,
                        "reason": "Profit came in above expectations.", "evidence": it["headline"][:40]})
        return out


def _news(n):
    now = clock.iso(clock.now_utc())
    items = [{"id": f"bz-{i}", "source": "benzinga", "source_label": "x", "published_at": now,
              "headline": f"Company {i} beats estimates and raises outlook", "summary": "", "url": f"https://news/{i}",
              "symbols": [f"CO{chr(65 + i)}"]} for i in range(n)]
    items.append({**items[0], "id": "bz-noise", "headline": "10 stocks moving in today's session", "symbols": ["NOIS"]})
    items.append({**items[0], "id": "bz-penny", "headline": "Tiny firm beats", "symbols": ["PENNY"]})
    return items


def _make_run(monkeypatch, broker, now_et, news_items):
    monkeypatch.setattr(run, "Alpaca", lambda: broker)
    monkeypatch.setattr(run.mailbox, "enabled", lambda: False)
    monkeypatch.setattr(run.news, "collect", lambda b, since, log: news_items)
    monkeypatch.setattr(clock, "now_utc", lambda: now_et.astimezone(timezone.utc))
    r = run.Run()
    r.brain = FakeBrain(r.state)
    return r


def test_full_day_cycle(monkeypatch):
    for f in (store.STATE_FILE, store.SEEN_FILE):
        f.unlink(missing_ok=True)
    broker = FakeBroker()
    mon = datetime(2026, 12, 14, 10, 30, tzinfo=clock.ET)
    _make_run(monkeypatch, broker, mon, _news(8)).go()
    st, _ = store.load()
    opened = [t for t in st["trades"] if t["status"] in ("open", "pending")]
    assert len(opened) == R["max_new_trades_per_day"]                 # daily limit holds
    assert all(t["news"]["url"] and t["reason"] for t in opened)      # every trade explained
    assert all(p["pct"] <= R["max_position_pct"] for p in st["positions"])
    assert st["account"]["cash"] / st["account"]["equity"] >= R["cash_floor_pct"] / 100
    assert not any(s["symbol"] in ("NOIS", "PENNY") for s in st["signals"])

    # Wednesday 15:20 ET: Monday's buys hit their 3-trading-day limit and are sold.
    wed = datetime(2026, 12, 16, 15, 20, tzinfo=clock.ET)
    _make_run(monkeypatch, broker, wed, []).go()
    _make_run(monkeypatch, broker, datetime(2026, 12, 16, 15, 35, tzinfo=clock.ET), []).go()
    st, _ = store.load()
    closed = [t for t in st["trades"] if t["status"] == "closed"]
    assert len(closed) == len(opened) and all(t["exit_reason"] == "time_limit" for t in closed)
    assert not broker.positions_
    assert any(":" in k for k in st["trust"])                          # learning recorded

    subject, text, html = report.build(st, "2026-12-16")
    assert "WHAT WE SOLD" in text and "sold" in subject


def test_report_on_quiet_day():
    st = store.new_state()
    st["signals"] = [{"t_et": "2026-12-15T10:00", "symbol": "X", "headline": "h", "score": 0.4,
                      "decision": "skipped", "why": "Signal score 0.40 is below the bar of 0.60"}]
    subject, text, _ = report.build(st, "2026-12-15")
    assert "quiet day" in subject and "WHY NO NEW TRADES" in text
