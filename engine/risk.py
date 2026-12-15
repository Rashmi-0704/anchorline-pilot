"""Deterministic scoring, risk checks and sizing. No network calls here, so it is easy to test."""
import copy
import math
import re
from datetime import datetime

from . import clock, config, learn

NOISE = re.compile(
    r"(shares are trading|stocks? moving|movers|whale|options activity|unusual options|"
    r"premarket session|mid-day|session update|what's going on|why is .* (up|down|trading)|"
    r"top \d+|\d+ stocks|market wrap|earnings preview|ahead of earnings|price over earnings|"
    r"p/e ratio|short interest|technical analysis|crypto|ETF)", re.I)


def is_noise(headline: str) -> bool:
    return bool(NOISE.search(headline))


def freshness(published_at: str, now: datetime) -> float:
    age_h = (now - clock.parse_ts(published_at)).total_seconds() / 3600
    if age_h <= 2:
        return 1.0
    if age_h >= 18:
        return 0.0
    return round(1.0 - 0.5 * (age_h - 2) / 16, 3)


def priced_in(move_today_pct: float | None) -> float:
    if move_today_pct is None:
        return 0.9
    if move_today_pct > 15:
        return 0.0          # do not chase a stock that has already jumped
    if move_today_pct > 8:
        return 0.6
    if move_today_pct < -5:
        return 0.8          # good news on a falling stock: less confirmation
    return 1.0


def score(strength: float, trust_value: float, fresh: float, pricedin: float) -> float:
    return round(min(1.0, strength * learn.factor(trust_value) * fresh * pricedin), 3)


def threshold(rules: dict, completed: int, open_count: int, days_left: int) -> tuple[float, str]:
    """Relax the bar slightly when behind pace for 20 trades, never below the floor."""
    base = rules["min_score"]
    needed = config.TARGET_TRADES - completed - open_count
    if needed <= 0 or days_left <= 0:
        return base, "on pace"
    per_day = needed / days_left
    if per_day > rules["max_new_trades_per_day"] * 0.6:
        t = max(rules["min_score_floor"], base - 0.06)
        return t, f"behind pace ({needed} more trades needed in {days_left} day(s)), bar lowered a little"
    return base, "on pace"


def gate(c: dict, ctx: dict) -> str | None:
    """Return None if the trade may go ahead, else a plain-English reason it may not."""
    r = ctx["rules"]
    sym = c["symbol"]
    if r["paused"]:
        return "Trading is paused"
    if ctx.get("halted"):
        return "The portfolio hit its loss limit, so the system has stopped buying"
    if c["direction"] != "up":
        return "The news is not clearly good for the stock (the pilot only buys, never bets on falls)"
    if sym in r["blocked_tickers"]:
        return f"{sym} is on Karthik's do-not-trade list"
    if r["allowed_tickers"] and sym not in r["allowed_tickers"]:
        return f"{sym} is not on Karthik's allowed list"
    if c["event_type"] in r["blocked_event_types"]:
        return f"Karthik asked not to trade on '{c['event_type'].replace('_', ' ')}' news"
    if sym in ctx["held"]:
        return f"Already holding {sym}"
    if sym in ctx["traded_today"]:
        return f"Already traded {sym} today"
    if ctx["entries_today"] >= r["max_new_trades_per_day"]:
        return f"Daily limit of {r['max_new_trades_per_day']} new trades reached"
    if ctx["day_change_pct"] <= -r["daily_loss_stop_pct"]:
        return f"Portfolio is down {abs(ctx['day_change_pct']):.1f}% today, so no new buys"
    if c["fresh"] <= 0:
        return "The news is too old"
    if c["pricedin"] <= 0:
        return "The stock already jumped more than 15% today; too late to buy"
    if c["price"] is None or c["price"] < r["min_price"]:
        return f"Price below ${r['min_price']:.0f} (too risky / illiquid)"
    if (c.get("dollar_volume") or 0) < r["min_dollar_volume"]:
        return "Not enough daily trading volume"
    if not c.get("tradable", True):
        return "Not tradable at the broker"
    if c["score"] < ctx["threshold"]:
        return f"Signal score {c['score']:.2f} is below the bar of {ctx['threshold']:.2f}"
    return None


def size(score_value: float, equity: float, cash: float, price: float, rules: dict, threshold_value: float) -> tuple[int, float, str | None]:
    """Whole shares between entry_size_min_pct and entry_size_max_pct of equity, scaled by score,
    never above the per-stock cap and never pushing cash below the floor."""
    lo, hi = rules["entry_size_min_pct"], min(rules["entry_size_max_pct"], rules["max_position_pct"] * 0.9)
    lo = min(lo, hi)
    span = max(1e-6, 1.0 - threshold_value)
    pct = lo + (hi - lo) * max(0.0, min(1.0, (score_value - threshold_value) / span))
    dollars = equity * pct / 100
    spendable = cash - equity * rules["cash_floor_pct"] / 100
    if spendable <= 0:
        return 0, 0.0, f"Cash would fall below the {rules['cash_floor_pct']:.0f}% floor"
    dollars = min(dollars, spendable)
    qty = math.floor(dollars / (price * 1.003))
    if qty < 1:
        return 0, 0.0, "Not enough spare cash for one share"
    return qty, round(qty * price / equity * 100, 2), None


def apply_email_change(rules: dict, ch: dict) -> tuple[dict, list[str]]:
    """Apply Karthik's requested change inside the hard envelope. Returns new rules and a change list."""
    new = copy.deepcopy(rules)
    notes: list[str] = []

    def setnum(key, val, lo, hi, label, unit="%"):
        if val is None:
            return
        clamped = max(lo, min(hi, val))
        if clamped != val:
            notes.append(f"{label}: asked for {val}{unit}, set to {clamped}{unit} (outside the pilot's hard limits)")
        else:
            notes.append(f"{label}: {new[key]}{unit} -> {clamped}{unit}")
        new[key] = clamped

    setnum("max_position_pct", ch.get("max_position_pct"), 1, config.HARD["max_position_pct"], "Max per stock")
    if new["entry_size_max_pct"] > new["max_position_pct"] * 0.9:
        new["entry_size_max_pct"] = round(new["max_position_pct"] * 0.9, 2)
        new["entry_size_min_pct"] = min(new["entry_size_min_pct"], new["entry_size_max_pct"])
    setnum("entry_size_max_pct", ch.get("entry_size_max_pct"), 0.5, new["max_position_pct"] * 0.9, "Largest new position")
    setnum("cash_floor_pct", ch.get("cash_floor_pct"), config.HARD["min_cash_floor_pct"], 90, "Cash floor")
    setnum("max_hold_days", ch.get("max_hold_days"), 1, config.HARD["max_hold_days"], "Max holding period", " trading days")
    setnum("stop_loss_pct", ch.get("stop_loss_pct"), 0.5, 20, "Stop loss")
    setnum("take_profit_pct", ch.get("take_profit_pct"), 0.5, 50, "Take profit")
    setnum("max_new_trades_per_day", ch.get("max_new_trades_per_day"), 0, config.HARD["max_new_trades_per_day"], "New trades per day", "")
    setnum("min_score", ch.get("min_score"), 0.3, 0.95, "Signal bar", "")
    if ch.get("min_score") is not None:
        new["min_score_floor"] = min(new["min_score_floor"], new["min_score"])

    def tick(xs):
        return [x.strip().upper().lstrip("$") for x in xs or [] if x.strip()]

    for t in tick(ch.get("block_tickers")):
        if t not in new["blocked_tickers"]:
            new["blocked_tickers"].append(t)
            notes.append(f"Do not trade {t}")
    for t in tick(ch.get("unblock_tickers")):
        if t in new["blocked_tickers"]:
            new["blocked_tickers"].remove(t)
            notes.append(f"{t} allowed again")
    if ch.get("only_tickers"):
        new["allowed_tickers"] = tick(ch["only_tickers"])
        notes.append("Only trade: " + ", ".join(new["allowed_tickers"]))
    for e in ch.get("block_event_types") or []:
        if e not in new["blocked_event_types"]:
            new["blocked_event_types"].append(e)
            notes.append(f"No trades on {e.replace('_', ' ')} news")
    if ch.get("other_instruction"):
        new["extra_instructions"].append(ch["other_instruction"])
        notes.append(f"New instruction: {ch['other_instruction']}")
    if ch.get("kind") == "pause" and not new["paused"]:
        new["paused"] = True
        notes.append("Trading paused (no new buys; open positions still managed and sold on time)")
    if ch.get("kind") == "resume" and new["paused"]:
        new["paused"] = False
        notes.append("Trading resumed")
    return new, notes
