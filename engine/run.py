"""One run of the pilot. Scheduled every 15 minutes by GitHub Actions; safe to run any time.

Order of work each run:
  1. sync the account and positions from Alpaca
  2. reconcile orders: fills, cancellations, positions closed by stop/target
  3. read new email (rule changes from Karthik)
  4. exits: holding-period limit, rule changes, trims, loss limits, end of pilot
  5. entries: read news -> Claude verdicts -> score -> risk gate -> size -> bracket order
  6. snapshot the equity curve, send the daily report when due, save state
"""
import hashlib
import sys
import traceback
from datetime import date, datetime, time as dtime, timedelta

from . import clock, config, learn, mailbox, news, report, risk, store
from .broker import Alpaca, BrokerError

ENTRY_START, ENTRY_END, LAST_DAY_ENTRY_END = dtime(9, 45), dtime(15, 0), dtime(12, 0)
EXIT_TIME = dtime(15, 15)
REPORT_START = dtime(8, 0)


class Run:
    def __init__(self) -> None:
        self.state, self.seen = store.load()
        self.now = clock.now_utc()
        self.now_et = clock.et(self.now)
        self.today = self.now_et.date()
        self.errors: list[str] = []
        self.notes: list[str] = []
        self.broker = Alpaca()
        self.brain = None
        self.cal: set[date] = set()
        self.market_open = False

    # ------------------------------------------------------------------ utils
    def log(self, msg: str) -> None:
        self.notes.append(msg)
        print(msg, flush=True)

    def stage(self, name, fn, *a):
        try:
            return fn(*a)
        except Exception as exc:  # keep going: one stage failing must not stop the others
            self.errors.append(f"{name}: {exc}")
            traceback.print_exc()
            return None

    def get_brain(self):
        if self.brain is None:
            if config.env("ANTHROPIC_API_KEY"):
                from .brain import Brain
                self.brain = Brain(self.state)
                self.brain.model = config.ANTHROPIC_MODEL
            elif config.env("GEMINI_API_KEY"):
                from .gemini_brain import GeminiBrain
                self.brain = GeminiBrain(self.state)
            else:
                from .rules_brain import RulesBrain
                self.brain = RulesBrain(self.state)
        return self.brain

    @property
    def rules(self) -> dict:
        return self.state["rules"]

    def pilot_days(self) -> tuple[date, date]:
        return date.fromisoformat(config.PILOT_START), date.fromisoformat(config.PILOT_END)

    def in_window(self) -> bool:
        s, e = self.pilot_days()
        return s <= self.today <= e

    def exit_by(self, opened: date) -> date:
        return clock.add_trading_days(opened, self.rules["max_hold_days"] - 1, self.cal or None)

    def trade(self, symbol: str, status: str = "open") -> dict | None:
        return next((t for t in self.state["trades"] if t["symbol"] == symbol and t["status"] == status), None)

    # ------------------------------------------------------------- 1. sync
    def load_calendar(self) -> None:
        s, e = self.pilot_days()
        rows = self.broker.calendar((s - timedelta(days=14)).isoformat(), (e + timedelta(days=14)).isoformat())
        self.cal = {date.fromisoformat(r["date"]) for r in rows}
        self.market_open = bool(self.broker.clock().get("is_open"))

    def sync(self) -> None:
        a = self.broker.account()
        acct = self.state["account"]
        acct.update({"equity": float(a["equity"]), "cash": float(a["cash"]),
                     "last_equity": float(a["last_equity"]), "buying_power": float(a["buying_power"]),
                     "updated": clock.iso(self.now)})
        if self.in_window() and not self.state["meta"].get("start_locked"):
            # Lock the baseline at the first run inside the window.
            acct["start_equity"] = float(a["last_equity"]) or config.STARTING_CAPITAL
            self.state["meta"]["start_locked"] = True
        eq = acct["equity"]
        self.state["positions"] = [{
            "symbol": p["symbol"], "qty": int(float(p["qty"])), "avg_price": float(p["avg_entry_price"]),
            "price": float(p["current_price"]), "market_value": float(p["market_value"]),
            "pct": round(float(p["market_value"]) / eq * 100, 2),
            "unrealized_pl": float(p["unrealized_pl"]),
            "unrealized_pl_pct": round(float(p["unrealized_plpc"]) * 100, 2),
        } for p in self.broker.positions()]

    def spy(self) -> None:
        s, _ = self.pilot_days()
        base = self.state.get("spy_base")
        if not base and self.today >= s:
            bars = self.broker.data("/v2/stocks/SPY/bars", params={
                "timeframe": "1Day", "start": s.isoformat(), "limit": 1, "feed": "iex"}).get("bars") or []
            if bars:
                base = self.state["spy_base"] = {"price": bars[0]["o"], "date": bars[0]["t"][:10]}
        if base:
            px = self.broker.latest_trade_price("SPY")
            if px:
                self.state["spy_compare"] = {"price": px, "pct": round((px / base["price"] - 1) * 100, 3)}

    # -------------------------------------------------------- 2. reconcile
    def reconcile(self) -> None:
        held = {p["symbol"]: p for p in self.state["positions"]}
        for t in self.state["trades"]:
            if t["status"] == "pending":
                o = self.broker.order_by_client_id(t["client_order_id"])
                filled = int(float(o.get("filled_qty") or 0))
                if o["status"] == "filled" or (filled and o["status"] in ("canceled", "expired")):
                    self._mark_open(t, o, filled)
                elif o["status"] in ("canceled", "expired", "rejected"):
                    t.update(status="cancelled", cancel_reason=f"order {o['status']} before filling")
                elif self.now - clock.parse_ts(o["submitted_at"]) > timedelta(minutes=20):
                    try:
                        self.broker.cancel_order(o["id"])
                    except BrokerError:
                        pass
                    if filled:
                        self._mark_open(t, o, filled)
                    else:
                        t.update(status="cancelled", cancel_reason="price moved away; limit order not filled in 20 minutes")
            elif t["status"] == "open":
                pos = held.get(t["symbol"])
                if not pos:
                    self._mark_closed(t)
                elif pos["qty"] < t["qty"]:
                    t["qty"] = pos["qty"]  # partly trimmed

    def _mark_open(self, t: dict, o: dict, filled: int) -> None:
        price = float(o.get("filled_avg_price") or t["limit_price"])
        opened = clock.parse_ts(o.get("filled_at") or o["submitted_at"])
        t.update(status="open", qty=filled, entry_price=price, opened_at=clock.iso(opened),
                 opened_at_et=clock.et(opened).isoformat(timespec="minutes"),
                 exit_by=self.exit_by(clock.et(opened).date()).isoformat())
        t["size_pct"] = round(filled * price / self.state["account"]["equity"] * 100, 2)
        self.log(f"filled: bought {filled} {t['symbol']} @ {price:.2f}")

    def _mark_closed(self, t: dict) -> None:
        sells = [o for o in self.broker.orders(status="closed", after=t["opened_at"], nested=False)
                 if o["symbol"] == t["symbol"] and o["side"] == "sell" and float(o.get("filled_qty") or 0) > 0]
        if sells:
            last = max(sells, key=lambda o: o["filled_at"])
            exit_px = float(last["filled_avg_price"])
            closed = clock.parse_ts(last["filled_at"])
            auto = {"stop": "stop_loss", "stop_limit": "stop_loss", "limit": "take_profit"}.get(last["type"], "closed")
        else:
            exit_px = t.get("last_price") or t["entry_price"]
            closed, auto = self.now, "closed"
        reason = t.pop("exit_requested", None) or auto
        pnl = (exit_px - t["entry_price"]) * t["qty"]
        pnl_pct = (exit_px / t["entry_price"] - 1) * 100
        t.update(status="closed", exit_price=exit_px, closed_at=clock.iso(closed),
                 closed_at_et=clock.et(closed).isoformat(timespec="minutes"), exit_reason=reason,
                 pnl=round(pnl, 2), pnl_pct=round(pnl_pct, 3),
                 held_days=clock.trading_days_between(clock.parse_ts(t["opened_at_et"]).date(),
                                                      clock.et(closed).date(), self.cal or None))
        before = learn.value(self.state["trust"], t["news"]["source"], t["event_type"])
        learn.update(self.state["trust"], t["news"]["source"], t["event_type"], pnl_pct)
        after = learn.value(self.state["trust"], t["news"]["source"], t["event_type"])
        t["trust_change"] = [before, after]
        self.log(f"closed: {t['symbol']} {pnl_pct:+.2f}% ({reason}); trust {before:.2f}->{after:.2f}")

    # ------------------------------------------------------------ 3. inbox
    def inbox(self) -> None:
        if not mailbox.enabled():
            return
        s, _ = self.pilot_days()
        since = (min(s, self.today) - timedelta(days=3)).isoformat()
        # Message-IDs are stored only as one-way hashes: the repo is public and the mailbox may be personal.
        digest = lambda mid: hashlib.sha256(mid.encode()).hexdigest()[:16]
        processed = set(self.seen["emails"])
        for m in mailbox.fetch_new(processed, since, key=digest):
            self.seen["emails"].append(digest(m["message_id"]))
            if m["from"] != config.KARTHIK_EMAIL:
                # Not from Karthik: never stored or shown (privacy). Only counted.
                self.state["meta"]["other_emails_ignored"] = self.state["meta"].get("other_emails_ignored", 0) + 1
                continue
            entry = {"t": clock.iso(self.now), "from": m["from"], "subject": m["subject"],
                     "received": m["date"], "excerpt": m["body"][:400]}
            if not m["auth_ok"]:
                entry.update(kind="ignored", action="Sender address matched but email authentication (SPF/DKIM) failed; possible spoof, no action taken.")
            else:
                self._handle_karthik(m, entry)
            self.state["inbox"].append(entry)
            self.log(f"email from {m['from']}: {entry['kind']}")

    def _handle_karthik(self, m: dict, entry: dict) -> None:
        body = m["body"].strip()
        first = body.split()[0].upper().strip(".!:") if body else ""
        subj = m["subject"].strip().upper()
        # Emergency keywords work without the AI.
        if first in ("STOP", "PAUSE") or subj in ("STOP", "PAUSE"):
            ch = {"kind": "pause", "summary": "Pause requested", "reply": "Understood: trading is paused. "
                  "No new buys will be made; open positions are still protected and sold on time. Reply RESUME to restart."}
        elif first == "RESUME" or subj == "RESUME":
            ch = {"kind": "resume", "summary": "Resume requested", "reply": "Understood: trading has resumed."}
        else:
            ch = self.get_brain().read_email(m["subject"], body, self.rules)
            if not ch:
                entry.update(kind="error", action="Could not read the email; no change made. Please resend.")
                return
        new_rules, notes = risk.apply_email_change(self.rules, ch)
        if ch.get("sell_everything"):
            self.state["pending_sells"] = ["*"]
            notes.append("Sell everything at the next opportunity")
        for sym in ch.get("sell_now_tickers") or []:
            self.state.setdefault("pending_sells", []).append(sym.upper().lstrip("$"))
            notes.append(f"Sell {sym.upper()} at the next opportunity")
        if notes:
            self.state["rules"] = new_rules
            self.state["rules_version"] += 1
            self.state["rules_history"].append({
                "t": clock.iso(self.now), "t_et": self.now_et.isoformat(timespec="minutes"),
                "version": self.state["rules_version"], "source": f"email from {m['from']}",
                "subject": m["subject"], "summary": "; ".join(notes), "changes": notes})
            entry.update(kind="rule_change", action=f"Applied as rules v{self.state['rules_version']}: " + "; ".join(notes))
            # Positions already open: a shorter holding period applies to them too (never extends).
            for t in self.state["trades"]:
                if t["status"] == "open":
                    t["exit_by"] = min(t["exit_by"], self.exit_by(clock.parse_ts(t["opened_at_et"]).date()).isoformat())
        else:
            entry.update(kind=ch.get("kind", "other"), action="No rule change needed; replied.")
        reply = ch.get("reply") or "Received."
        if notes:
            reply += "\n\nChanges now in force (rules v{}):\n- {}".format(self.state["rules_version"], "\n- ".join(notes))
        reply += "\n\n-- Anchorline pilot (automated). Paper trading only."
        try:
            mailbox.send(m["from"], "Re: " + m["subject"], reply, reply_to_msg=m)
            entry["reply_sent"] = True
        except Exception as exc:
            entry["reply_sent"] = False
            self.errors.append(f"reply email: {exc}")

    # ------------------------------------------------------------ 4. exits
    def close(self, sym: str, reason: str, qty: int | None = None) -> None:
        t = self.trade(sym)
        try:
            self.broker.close_position(sym, qty)
        except BrokerError as exc:
            self.errors.append(f"close {sym}: {exc}")
            return
        if t and not qty:
            t["exit_requested"] = reason
        self.log(f"exit: {sym} ({reason}{', qty ' + str(qty) if qty else ''})")

    def exits(self) -> None:
        if not self.market_open:
            return
        _, end = self.pilot_days()
        acct, r = self.state["account"], self.rules
        drawdown = (acct["equity"] / acct.get("start_equity", config.STARTING_CAPITAL) - 1) * 100
        pending = set(self.state.pop("pending_sells", []) or [])
        late = self.now_et.time() >= EXIT_TIME
        for p in list(self.state["positions"]):
            sym = p["symbol"]
            t = self.trade(sym)
            if t:
                t["last_price"] = p["price"]
            if "*" in pending or sym in pending:
                self.close(sym, "manual")
            elif drawdown <= -r["max_drawdown_halt_pct"]:
                self.state["halted"] = True
                self.close(sym, "loss_limit")
            elif self.today >= end and late:
                self.close(sym, "pilot_end")
            elif t and (self.today > date.fromisoformat(t["exit_by"]) or
                        (self.today == date.fromisoformat(t["exit_by"]) and late)):
                self.close(sym, "time_limit")
            elif not t and late:
                self.close(sym, "time_limit")  # untracked holding: never keep it overnight past the rules
            elif sym in r["blocked_tickers"] or (r["allowed_tickers"] and sym not in r["allowed_tickers"]):
                self.close(sym, "rule_change")
            elif p["pct"] > r["max_position_pct"]:
                excess = p["market_value"] - acct["equity"] * (r["max_position_pct"] - 1) / 100
                qty = max(1, int(excess // p["price"]) + 1)
                if qty >= p["qty"]:
                    self.close(sym, "trim")
                else:
                    self.close(sym, "trim", qty)

    # ---------------------------------------------------------- 5. entries
    def can_enter(self) -> str | None:
        _, end = self.pilot_days()
        if not self.in_window():
            return "outside the pilot window"
        if not self.market_open:
            return "market closed"
        t = self.now_et.time()
        if t < ENTRY_START:
            return "waiting 15 minutes after the open for prices to settle"
        if t > ENTRY_END or (self.today == end and t > LAST_DAY_ENTRY_END):
            return "too close to the close for a new position"
        return None

    def entries(self) -> None:
        why_not = self.can_enter()
        if why_not:
            self.log(f"entries: skipped ({why_not})")
            return
        brain = self.get_brain()
        since = news.default_since(self.state.get("last_news_check"))
        raw = news.collect(self.broker, since, self.log)
        items = news.dedupe(raw, set(self.seen["news"]))
        noise = [i for i in items if risk.is_noise(i["headline"])]
        items = [i for i in items if not risk.is_noise(i["headline"])]
        self.seen["news"].extend(i["id"] for i in noise)
        self.log(f"news: {len(raw)} collected, {len(items)} new and relevant, {len(noise)} filtered as noise")

        # Market data for every mentioned symbol (liquidity, price, today's move).
        held_syms = {p["symbol"] for p in self.state["positions"]}
        syms = sorted({s for i in items for s in i["symbols"]})
        snaps: dict = {}
        for k in range(0, len(syms), 100):
            snaps.update(self.stage("snapshots", self.broker.snapshots, syms[k:k + 100]) or {})
        ctx = {}
        for s, sn in snaps.items():
            px = (sn.get("latestTrade") or {}).get("p")
            prev = (sn.get("prevDailyBar") or {})
            ask = (sn.get("latestQuote") or {}).get("ap")
            ctx[s] = {"price": px, "ask": ask if ask and px and abs(ask / px - 1) < 0.02 else px,
                      "move_today_pct": (px / prev["c"] - 1) * 100 if px and prev.get("c") else None,
                      "dollar_volume": (prev.get("v") or 0) * (prev.get("c") or 0)}
        r = self.rules

        def liquid(s):
            c = ctx.get(s) or {}
            return (c.get("price") or 0) >= r["min_price"] and c.get("dollar_volume", 0) >= r["min_dollar_volume"]

        usable = [i for i in items if any(liquid(s) or s in held_syms for s in i["symbols"])]
        self.seen["news"].extend(i["id"] for i in items if i not in usable)
        usable.sort(key=lambda i: i["published_at"], reverse=True)
        budget_left = config.DAILY_AI_BUDGET_USD - brain.spent_today()
        max_items = 100 if budget_left > 0.5 else 0
        to_judge = usable[:max_items]
        if len(usable) > max_items:
            self.log(f"news: {len(usable) - max_items} older items not read (AI budget/volume cap)")
            self.seen["news"].extend(i["id"] for i in usable[max_items:])

        verdicts = []
        for k in range(0, len(to_judge), 20):
            batch = to_judge[k:k + 20]
            v = self.stage("claude", brain.judge_news, batch, ctx, r["extra_instructions"])
            if v is None:
                continue  # failed batch: not marked seen, retried next run
            verdicts += v
            self.seen["news"].extend(i["id"] for i in batch)
        by_id = {i["id"]: i for i in to_judge}

        completed = sum(1 for t in self.state["trades"] if t["status"] == "closed")
        open_count = sum(1 for t in self.state["trades"] if t["status"] in ("open", "pending"))
        _, end = self.pilot_days()
        days_left = clock.trading_days_between(self.today, end, self.cal or None)
        bar, pace_note = risk.threshold(r, completed, open_count, days_left)
        day = self.state["daily"].setdefault(self.today.isoformat(), {"entries": 0})
        acct = self.state["account"]
        gctx = {
            "rules": r, "halted": self.state.get("halted"), "threshold": bar,
            "held": held_syms | {t["symbol"] for t in self.state["trades"] if t["status"] == "pending"},
            "traded_today": {t["symbol"] for t in self.state["trades"]
                             if (t.get("created_at_et") or "")[:10] == self.today.isoformat()},
            "entries_today": day["entries"],
            "day_change_pct": (acct["equity"] / acct["last_equity"] - 1) * 100 if acct.get("last_equity") else 0,
        }

        cands = []
        for v in verdicts:
            it = by_id[v["id"]]
            sym = v["ticker"].upper() if v.get("ticker") and v["ticker"].upper() in it["symbols"] else it["symbols"][0]
            c = ctx.get(sym, {})
            trust_v = learn.value(self.state["trust"], it["source"], v["event_type"])
            fresh = risk.freshness(it["published_at"], self.now)
            pin = risk.priced_in(c.get("move_today_pct"))
            cand = {**v, "symbol": sym, "item": it, "price": c.get("price"), "ask": c.get("ask"),
                    "dollar_volume": c.get("dollar_volume"), "move_today_pct": c.get("move_today_pct"),
                    "trust": trust_v, "fresh": fresh, "pricedin": pin,
                    "score": risk.score(v["strength"], trust_v, fresh, pin) if v["direction"] == "up" else 0.0}
            # Bad news on something we hold: sell early.
            if v["direction"] == "down" and sym in held_syms and v["strength"] >= 0.6:
                self.close(sym, "bad_news")
                self._signal(cand, "acted", f"Bad news on a stock we hold; sold early")
                continue
            cands.append(cand)

        for cand in sorted(cands, key=lambda c: c["score"], reverse=True):
            why = risk.gate(cand, gctx)
            if why is None:
                why = self._buy(cand, gctx, bar, pace_note)
            self._signal(cand, "traded" if why is None else "skipped", why or "Bought")
        self.state["last_news_check"] = clock.iso(self.now)
        self.state["meta"]["threshold"] = {"value": bar, "note": pace_note}

    def _buy(self, c: dict, gctx: dict, bar: float, pace_note: str) -> str | None:
        r, acct = self.rules, self.state["account"]
        try:
            asset = self.broker.asset(c["symbol"])
            if not asset.get("tradable") or asset.get("status") != "active":
                return "Not tradable at the broker"
        except BrokerError:
            return "Not found at the broker"
        ref = c["ask"] or c["price"]
        limit = round(ref * 1.002, 2)
        qty, pct, why = risk.size(c["score"], acct["equity"], acct["cash"], limit, r, bar)
        if why:
            return why
        stop = round(ref * (1 - r["stop_loss_pct"] / 100), 2)
        tp = round(ref * (1 + r["take_profit_pct"] / 100), 2)
        coid = "al-" + self.today.strftime("%m%d") + "-" + c["symbol"] + "-" + hashlib.sha1(c["item"]["id"].encode()).hexdigest()[:8]
        try:
            o = self.broker.buy_bracket(c["symbol"], qty, limit, stop, tp, coid)
        except BrokerError as exc:
            return f"Order rejected by broker: {str(exc)[:120]}"
        n = len(self.state["trades"]) + 1
        it = c["item"]
        self.state["trades"].append({
            "id": f"AL-{n:03d}", "symbol": c["symbol"], "status": "pending", "qty": qty, "size_pct": pct,
            "limit_price": limit, "stop_price": stop, "take_profit_price": tp, "entry_price": None,
            "client_order_id": coid, "order_id": o.get("id"),
            "created_at": clock.iso(self.now), "created_at_et": self.now_et.isoformat(timespec="minutes"),
            "score": c["score"], "bar": bar, "pace_note": pace_note,
            "score_parts": {"strength": c["strength"], "trust": c["trust"], "freshness": c["fresh"],
                            "priced_in": c["pricedin"], "move_today_pct": c["move_today_pct"]},
            "event_type": c["event_type"], "reason": c["reason"], "evidence": c["evidence"],
            "rules_version": self.state["rules_version"],
            "news": {"id": it["id"], "headline": it["headline"], "url": it["url"], "source": it["source"],
                     "source_label": it["source_label"], "published_at": it["published_at"]},
            "exit_by": self.exit_by(self.today).isoformat(),
        })
        gctx["held"].add(c["symbol"])
        gctx["traded_today"].add(c["symbol"])
        gctx["entries_today"] += 1
        self.state["daily"][self.today.isoformat()]["entries"] += 1
        acct["cash"] -= qty * limit
        self.log(f"order: buy {qty} {c['symbol']} limit {limit} (score {c['score']:.2f}) on '{it['headline'][:80]}'")
        return None

    def _signal(self, c: dict, decision: str, why: str) -> None:
        it = c["item"]
        self.state["signals"].append({
            "t": clock.iso(self.now), "t_et": self.now_et.isoformat(timespec="minutes"),
            "symbol": c["symbol"], "headline": it["headline"], "url": it["url"], "source": it["source"],
            "event_type": c["event_type"], "direction": c["direction"], "strength": c["strength"],
            "score": c["score"], "decision": decision, "why": why, "reason": c["reason"],
        })

    # ----------------------------------------------------- 6. snapshot/report
    def snapshot(self) -> None:
        acct, hist = self.state["account"], self.state["equity_history"]
        spy = self.state.get("spy_compare") or {}
        point = {"t": clock.iso(self.now), "equity": round(acct["equity"], 2),
                 "spy_equity": round(acct.get("start_equity", config.STARTING_CAPITAL) * (1 + spy["pct"] / 100), 2)
                 if spy.get("pct") is not None else None}
        if self.market_open or not hist or hist[-1]["equity"] != point["equity"]:
            hist.append(point)

    def maybe_report(self) -> None:
        if not mailbox.enabled():
            return
        s, e = self.pilot_days()
        sent = {r["key"] for r in self.state["reports"] if r.get("status") == "sent"}
        prev = [d for d in sorted(self.cal) if d < self.today]
        key = None
        if s <= self.today <= e and self.today in self.cal and self.now_et.time() >= REPORT_START:
            key, session = self.today.isoformat(), (prev[-1].isoformat() if prev else None)
        elif self.today >= e and (self.today > e or self.now_et.time() >= dtime(16, 10)):
            key, session = "final", e.isoformat()
        if not key or key in sent:
            return
        if session is None or date.fromisoformat(session) < s:
            subject = "Anchorline pilot · starting tonight"
            text = ("The Anchorline paper-trading pilot is live and will trade on its own from tonight's US open "
                    f"(about 8:00 pm IST). Rules: no stock above {self.rules['max_position_pct']:.0f}% of the portfolio, "
                    f"at least {self.rules['cash_floor_pct']:.0f}% kept in cash, every position sold within "
                    f"{self.rules['max_hold_days']} trading days, every trade linked to a news item.\n\n"
                    "You will get a report like this each evening before the open.\n"
                    + (f"Dashboard: {config.DASHBOARD_URL}\n" if config.DASHBOARD_URL else "")
                    + "\nPaper trading only: no real money is involved.")
            html = None
        else:
            subject, text, html = report.build(self.state, session)
            if key == "final":
                subject = subject.replace("Anchorline pilot ·", "Anchorline pilot · FINAL ·")
            if self.market_open and key != "final":
                subject += " (sent late)"
        mailbox.send(config.REPORT_TO, subject, text, html)
        self.state["reports"].append({"key": key, "session": session, "sent_at": clock.iso(self.now),
                                      "subject": subject, "text": text, "status": "sent", "to": config.REPORT_TO})
        self.log(f"report sent: {subject}")

    # ------------------------------------------------------------------ main
    def go(self) -> int:
        self.stage("calendar", self.load_calendar)
        self.stage("sync", self.sync)
        self.stage("spy", self.spy)
        self.stage("reconcile", self.reconcile)
        self.stage("inbox", self.inbox)
        self.stage("exits", self.exits)
        self.stage("entries", self.entries)
        self.stage("resync", self.sync)
        self.stage("snapshot", self.snapshot)
        self.stage("report", self.maybe_report)
        m = self.state["meta"]
        m.update(mode="live", last_run=clock.iso(self.now), market_open=self.market_open,
                 last_run_status="ok" if not self.errors else "degraded",
                 model=getattr(self.get_brain(), "model", "unknown"),
                 halted=bool(self.state.get("halted")), paused=self.rules["paused"])
        m["run_log"].append({"t": clock.iso(self.now), "status": m["last_run_status"],
                             "notes": self.notes[-12:], "errors": self.errors})
        store.save(self.state, self.seen)
        print("errors:", self.errors or "none")
        return 0


def main() -> int:
    return Run().go()


if __name__ == "__main__":
    sys.exit(main())
