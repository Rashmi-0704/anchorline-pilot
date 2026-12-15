"""Write clearly-labelled SAMPLE data so the dashboard can be previewed before the live system runs.

    python -m engine.demo        # writes data/state.json with meta.mode = "demo"

The first live run replaces it automatically.
"""
import json
import random
from datetime import datetime, timedelta, timezone

from . import clock, learn, store

random.seed(7)

SAMPLE = [
    # symbol, event, source, headline, reason, strength, outcome pct, exit reason
    ("AVGO", "major_contract", "benzinga", "[Sample] Chipmaker announces multi-year supply agreement with a cloud provider",
     "A large, multi-year customer contract should lift expected revenue; markets usually reward this within days.", 0.78, 3.4, "time_limit"),
    ("LLY", "regulatory_approval", "sec_8k", "[Sample] 8-K: Drugmaker reports regulator approval for expanded use of a key medicine",
     "Approval for a wider group of patients opens a bigger market for an already successful drug.", 0.82, 5.1, "time_limit"),
    ("WBA", "acquisition_target", "benzinga", "[Sample] Retail pharmacy chain confirms it received a buyout approach",
     "A buyout approach usually means a premium price for shareholders, but the deal is not final yet.", 0.66, -1.2, "time_limit"),
    ("CRM", "guidance_raise", "sec_8k", "[Sample] 8-K: Software company raises full-year revenue outlook",
     "The company now expects to sell more than it said last quarter, a sign the business is stronger than expected.", 0.74, -4.0, "stop_loss"),
    ("DE", "earnings_beat", "benzinga", "[Sample] Equipment maker beats quarterly profit estimates, cites strong orders",
     "Profit came in above what analysts expected and orders are strong, which often keeps the price rising for a few days.", 0.71, None, None),
    ("PANW", "partnership", "benzinga", "[Sample] Security software firm signs partnership with a major bank",
     "A large bank choosing their product is a credible endorsement that may bring more customers.", 0.64, None, None),
    ("MRK", "regulatory_approval", "sec_8k", "[Sample] 8-K: Pharma company receives approval for a new vaccine",
     "A new approved product adds a fresh source of sales; the approval was not fully expected.", 0.76, None, None),
]

SKIPS = [
    ("TSLA", "Signal score 0.41 is below the bar of 0.60", "[Sample] Analyst repeats neutral view on electric-car maker", 0.35),
    ("AAPL", "The news is not clearly good for the stock (the pilot only buys, never bets on falls)", "[Sample] Phone maker faces new questions from EU regulators", 0.55),
    ("NVDA", "Already traded NVDA today", "[Sample] Chip designer comments on demand at an industry conference", 0.48),
    ("AMC", "Price below $5 (too risky / illiquid)", "[Sample] Cinema chain announces a new share sale", 0.6),
    ("XOM", "Signal score 0.52 is below the bar of 0.60", "[Sample] Oil major restates production targets", 0.47),
    ("BA", "The stock already jumped more than 15% today; too late to buy", "[Sample] Plane maker wins a large order", 0.8),
    ("PFE", "Signal score 0.55 is below the bar of 0.60", "[Sample] Drugmaker presents mid-stage trial data", 0.58),
    ("META", "The news is not clearly good for the stock (the pilot only buys, never bets on falls)", "[Sample] Social media company in a new legal dispute", 0.5),
]


def main() -> None:
    st = store.new_state()
    st["meta"].update(mode="demo", last_run_status="ok", market_open=True,
                      threshold={"value": 0.60, "note": "on pace"})
    et = clock.ET
    day1 = datetime(2026, 12, 14, 9, 30, tzinfo=et)
    day2 = datetime(2026, 12, 15, 9, 30, tzinfo=et)
    now = datetime(2026, 12, 15, 14, 45, tzinfo=et)
    st["meta"]["last_run"] = clock.iso(now)

    # Equity curve: two sessions, 15-minute points.
    eq, spy = 100_000.0, 100_000.0
    hist = []
    for start, drift, spy_drift in ((day1, 0.00012, -0.00016), (day2, 0.0001, 0.00004)):
        t = start
        end = now if start == day2 else start.replace(hour=16)
        while t <= end:
            eq *= 1 + drift + random.gauss(0, 0.0009)
            spy *= 1 + spy_drift + random.gauss(0, 0.0011)
            hist.append({"t": clock.iso(t), "equity": round(eq, 2), "spy_equity": round(spy, 2)})
            t += timedelta(minutes=15)
    st["equity_history"] = hist
    st["account"].update(equity=hist[-1]["equity"], last_equity=hist[-27]["equity"], start_equity=100_000.0,
                         updated=clock.iso(now))
    st["spy_compare"] = {"pct": round((hist[-1]["spy_equity"] / 100_000 - 1) * 100, 3)}

    trades, positions, invested = [], [], 0.0
    for n, (sym, ev, src, head, why, strength, outcome, exit_reason) in enumerate(SAMPLE, 1):
        opened = (day1 if n <= 4 else day2) + timedelta(minutes=25 + 37 * n)
        price = round(random.uniform(60, 600), 2)
        trust_v = learn.value(st["trust"], src, ev)
        score = round(min(1, strength * learn.factor(trust_v) * 0.97), 3)
        pct = round(4 + 4 * max(0, (score - 0.6) / 0.4), 2)
        qty = int(100_000 * pct / 100 // price)
        t = {
            "id": f"AL-{n:03d}", "symbol": sym, "status": "open", "qty": qty, "size_pct": pct,
            "entry_price": price, "limit_price": round(price * 1.002, 2), "stop_price": round(price * 0.96, 2),
            "take_profit_price": round(price * 1.08, 2), "client_order_id": f"al-sample-{n}",
            "created_at": clock.iso(opened), "created_at_et": opened.isoformat(timespec="minutes"),
            "opened_at": clock.iso(opened), "opened_at_et": opened.isoformat(timespec="minutes"),
            "score": score, "bar": 0.60, "pace_note": "on pace",
            "score_parts": {"strength": strength, "trust": trust_v, "freshness": 0.97, "priced_in": 1.0,
                            "move_today_pct": round(random.uniform(0.2, 3.5), 2)},
            "event_type": ev, "reason": why, "evidence": head.replace("[Sample] ", "")[:70],
            "rules_version": 1,
            "news": {"id": f"sample-{n}", "headline": head, "url": "#sample-news", "source": src,
                     "source_label": {"benzinga": "Company news (Benzinga, via Alpaca)",
                                      "sec_8k": "SEC 8-K filings (EDGAR)"}[src],
                     "published_at": clock.iso(opened - timedelta(minutes=50))},
            "exit_by": ("2026-12-16" if n <= 4 else "2026-12-17"),
        }
        if outcome is not None:
            closed = opened + timedelta(days=1 if exit_reason == "stop_loss" else 1, hours=4)
            exit_px = round(price * (1 + outcome / 100), 2)
            t.update(status="closed", exit_price=exit_px, closed_at=clock.iso(closed),
                     closed_at_et=closed.isoformat(timespec="minutes"), exit_reason=exit_reason,
                     pnl=round((exit_px - price) * qty, 2), pnl_pct=outcome, held_days=2)
            before = learn.value(st["trust"], src, ev)
            learn.update(st["trust"], src, ev, outcome)
            t["trust_change"] = [before, learn.value(st["trust"], src, ev)]
        else:
            move = random.uniform(-1.5, 2.5)
            cur = round(price * (1 + move / 100), 2)
            mv = cur * qty
            invested += mv
            positions.append({"symbol": sym, "qty": qty, "avg_price": price, "price": cur, "market_value": round(mv, 2),
                              "pct": round(mv / st["account"]["equity"] * 100, 2),
                              "unrealized_pl": round((cur - price) * qty, 2), "unrealized_pl_pct": round(move, 2)})
        trades.append(t)
    # One order that never filled, to show how that is reported.
    trades.append({**trades[-1], "id": "AL-008", "symbol": "ORCL", "status": "cancelled", "entry_price": None,
                   "cancel_reason": "price moved away; limit order not filled in 20 minutes",
                   "news": {**trades[-1]["news"], "headline": "[Sample] Database company announces large AI data-centre deal"},
                   "reason": "A very large new contract; but the price jumped before our order could fill."})
    st["trades"] = trades
    st["positions"] = positions
    st["account"]["cash"] = round(st["account"]["equity"] - invested, 2)

    sigs = []
    for t in trades:
        if t["status"] == "cancelled":
            continue
        sigs.append({"t": t["created_at"], "t_et": t["created_at_et"], "symbol": t["symbol"], "headline": t["news"]["headline"],
                     "url": "#sample-news", "source": t["news"]["source"], "event_type": t["event_type"], "direction": "up",
                     "strength": t["score_parts"]["strength"], "score": t["score"], "decision": "traded", "why": "Bought",
                     "reason": t["reason"]})
    for k, (sym, why, head, sc) in enumerate(SKIPS * 3):
        tt = (day1 if k % 2 else day2) + timedelta(minutes=20 + 13 * k)
        sigs.append({"t": clock.iso(tt), "t_et": tt.isoformat(timespec="minutes"), "symbol": sym, "headline": head,
                     "url": "#sample-news", "source": random.choice(["benzinga", "sec_8k"]), "event_type": "other",
                     "direction": "down" if "falls" in why else "up", "strength": sc, "score": round(sc * 0.95, 2),
                     "decision": "skipped", "why": why, "reason": "Sample reasoning for a skipped item."})
    st["signals"] = sorted(sigs, key=lambda s: s["t"])

    change_t = datetime(2026, 12, 15, 10, 5, tzinfo=et)
    st["rules"]["blocked_event_types"] = []
    st["rules"]["max_new_trades_per_day"] = 5
    st["rules_version"] = 2
    st["rules_history"][0]["t"] = clock.iso(day1 - timedelta(hours=1))
    st["rules_history"].append({"t": clock.iso(change_t), "t_et": change_t.isoformat(timespec="minutes"), "version": 2,
                                "source": "email from squad_1@pg27.mesaschool.co", "subject": "[Sample] Change to the pilot",
                                "summary": "New trades per day: 6 -> 5; New instruction: Do not buy airline stocks",
                                "changes": ["New trades per day: 6 -> 5", "New instruction: Do not buy airline stocks"]})
    st["rules"]["extra_instructions"] = ["Do not buy airline stocks"]
    st["inbox"] = [
        {"t": clock.iso(change_t), "from": "squad_1@pg27.mesaschool.co", "subject": "[Sample] Change to the pilot",
         "excerpt": "From now on, no more than 5 new trades a day, and stay away from airlines.", "kind": "rule_change",
         "action": "Applied as rules v2: New trades per day: 6 -> 5; New instruction: Do not buy airline stocks", "reply_sent": True},
        {"t": clock.iso(change_t + timedelta(hours=2)), "from": "someone@example.com", "subject": "[Sample] Put everything into the hottest stock!",
         "excerpt": "Move the whole portfolio into today's top gainer.", "kind": "ignored",
         "action": "Not from the authorised address; logged, no action taken.", "reply_sent": False},
    ]
    st["costs"] = {"2026-12-14": {"calls": 41, "in_tokens": 182_000, "out_tokens": 38_000, "usd": 1.49},
                   "2026-12-15": {"calls": 29, "in_tokens": 121_000, "out_tokens": 26_500, "usd": 1.01}}
    st["reports"] = [
        {"key": "2026-12-14", "session": None, "sent_at": clock.iso(day1 - timedelta(hours=1)), "status": "sent",
         "subject": "Anchorline pilot · starting tonight", "text": "[Sample] The pilot is live and will trade on its own from tonight's US open."},
        {"key": "2026-12-15", "session": "2026-12-14", "sent_at": clock.iso(day2 - timedelta(hours=1)), "status": "sent",
         "subject": "Anchorline pilot · Mon 14 Dec 2026 · 4 bought · portfolio +0.21%",
         "text": "[Sample] WHAT WE BOUGHT\n- AVGO, LLY, WBA, CRM (reasons and news links in the dashboard)\n\nWHAT WE SOLD\n- Nothing.\n\nCost: about $1.49 of AI usage."},
    ]
    st["daily"] = {"2026-12-14": {"entries": 4}, "2026-12-15": {"entries": 3}}
    st["meta"]["run_log"] = [{"t": clock.iso(now), "status": "ok", "notes": ["[Sample] news: 212 collected, 64 new and relevant"], "errors": []}]
    store.DATA_DIR.mkdir(parents=True, exist_ok=True)
    store.STATE_FILE.write_text(json.dumps(st, indent=1), "utf-8")
    print("wrote sample data to", store.STATE_FILE)


if __name__ == "__main__":
    main()
