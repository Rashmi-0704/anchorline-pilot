"""Free news reader: keyword rules instead of an AI model. Used when no ANTHROPIC_API_KEY is set.

Same interface as brain.Brain (judge_news, read_email, spent_today), so the rest of the system
is unchanged: code still scores, checks rules and sizes every trade. Costs nothing to run.
"""
import re

# (pattern, event_type, direction, strength, plain-English reason)
PATTERNS = [
    (r"(to be acquired|agrees? to be (acquired|bought)|definitive (merger )?agreement to be acquired|"
     r"to go private|take[- ]private|all-cash (deal|offer)|per share in cash)", "acquisition_target", "up", 0.85,
     "The company agreed to be bought, usually at a premium to today's price, which tends to lift the shares toward the offer."),
    (r"(raises?|lifts?|boosts?|ups) (its )?(full[- ]year |fy|annual |20\d\d )?(guidance|outlook|forecast)", "guidance_raise", "up", 0.75,
     "The company now expects better results than it said before, a sign the business is stronger than the market thought."),
    (r"(beats?|tops?|exceeds?|surpass\w*) .{0,40}(estimates|expectations|consensus|views?)", "earnings_beat", "up", 0.68,
     "Results came in above what analysts expected, which often keeps the price rising for a few days."),
    (r"\b(fda|ema|regulators?) (approv\w+|grants?|clears?)|(receives?|wins?|gains?) (fda|regulatory) (approval|clearance)",
     "regulatory_approval", "up", 0.78,
     "A regulator approved the company's product, opening it to sales that were not certain before."),
    (r"(awarded|wins?|secures?|lands?) .{0,30}(contract|order|deal)( worth| valued)? .{0,20}\$\s?\d", "major_contract", "up", 0.66,
     "The company won a large, dollar-valued contract that should add to future revenue."),
    (r"(new|increases?|expands?|authori[sz]es?) .{0,25}(share )?(buyback|repurchase)", "buyback_or_dividend", "up", 0.6,
     "The company will buy back its own shares, which supports the price and signals confidence."),
    (r"(raises?|increases?|hikes?) .{0,15}(quarterly )?dividend", "buyback_or_dividend", "up", 0.55,
     "The company raised its dividend, a sign management expects steady cash flow."),
    (r"upgrade[sd]? .{0,40}(to (buy|outperform|overweight))", "analyst_upgrade", "up", 0.5,
     "An analyst upgraded the stock to a buy rating, which can attract new buyers."),
    (r"(lowers?|cuts?|slashes?|reduces?) (its )?(full[- ]year |annual )?(guidance|outlook|forecast)", "guidance_cut", "down", 0.75,
     "The company now expects weaker results than before."),
    (r"(misses?|falls? short of|below) .{0,30}(estimates|expectations|consensus)", "earnings_miss", "down", 0.65,
     "Results came in below what analysts expected."),
    (r"(complete response letter|fda (rejects?|declines?)|clinical hold|fails? to meet .{0,20}endpoint)", "regulatory_setback", "down", 0.75,
     "A regulatory or trial setback for a key product."),
    (r"(proposed|announces?|prices?) .{0,25}(public offering|offering of .{0,20}(shares|common stock))", "share_offering", "down", 0.6,
     "The company is selling new shares, which dilutes existing shareholders."),
    (r"(sec investigation|subpoena|class action|fraud|restat\w+ .{0,20}(results|financials))", "legal_or_investigation", "down", 0.6,
     "The company faces a legal or regulatory investigation."),
    (r"downgrade[sd]? .{0,40}(to (sell|underperform|underweight|neutral|hold))", "analyst_downgrade", "down", 0.5,
     "An analyst downgraded the stock."),
]
COMPILED = [(re.compile(p, re.I), e, d, s, r) for p, e, d, s, r in PATTERNS]
SEC_ITEM = {"1.01": ("major_contract", 0.0), "2.02": ("other", 0.0)}  # 8-K items alone are not a direction


class RulesBrain:
    """Deterministic reader. 'strength' is fixed per event type; trust learning still adjusts scores."""

    model = "keyword rules (free mode)"

    def __init__(self, state: dict) -> None:
        self.state = state

    def spent_today(self) -> float:
        return 0.0

    def judge_news(self, items: list[dict], context: dict, extra_instructions: list[str]) -> list[dict]:
        out = []
        for it in items:
            text = f"{it['headline']}. {it.get('summary', '')[:800]}"
            verdict = {"id": it["id"], "ticker": it["symbols"][0], "event_type": "other", "direction": "none",
                       "strength": 0.0, "reason": "No clear company-specific event found in the headline or summary.",
                       "evidence": it["headline"][:80]}
            for rx, ev, d, s, why in COMPILED:
                m = rx.search(text)
                if m:
                    # A headline match is stronger evidence than one buried in the summary.
                    in_head = bool(rx.search(it["headline"]))
                    verdict.update(event_type=ev, direction=d, strength=round(s if in_head else s * 0.85, 2),
                                   reason=why, evidence=m.group(0)[:120])
                    break
            # Several symbols in one story: less likely to be about one specific company.
            if len(it["symbols"]) > 2:
                verdict["strength"] = round(verdict["strength"] * 0.8, 2)
            out.append(verdict)
        return out

    def read_email(self, subject: str, body: str, rules: dict) -> dict:
        """Parse common rule-change phrasings with regular expressions."""
        t = f"{subject}\n{body}"
        low = t.lower()
        ch = {"kind": "other", "summary": "", "max_position_pct": None, "cash_floor_pct": None, "max_hold_days": None,
              "stop_loss_pct": None, "take_profit_pct": None, "max_new_trades_per_day": None, "entry_size_max_pct": None,
              "min_score": None, "block_tickers": [], "unblock_tickers": [], "only_tickers": [], "block_event_types": [],
              "sell_now_tickers": [], "sell_everything": False, "other_instruction": None, "reply": ""}

        def num(pattern):
            m = re.search(pattern, low)
            return float(m.group(1)) if m else None

        ch["max_position_pct"] = num(r"(?:single (?:stock|position)|per stock|any (?:one )?(?:stock|position)|position size|max(?:imum)? position)[^.%\d]{0,40}?(\d+(?:\.\d+)?)\s*%")
        ch["cash_floor_pct"] = num(r"cash[^.%\d]{0,40}?(\d+(?:\.\d+)?)\s*%")
        v = num(r"(?:hold|sell)[^.\d]{0,40}?within\s+(\d)\s+(?:trading )?days?") or num(r"(\d)\s+(?:trading )?days?\s+(?:max|maximum|holding)")
        ch["max_hold_days"] = int(v) if v else None
        ch["stop_loss_pct"] = num(r"stop[- ]loss[^.%\d]{0,30}?(\d+(?:\.\d+)?)\s*%")
        ch["take_profit_pct"] = num(r"(?:take[- ]profit|profit target)[^.%\d]{0,30}?(\d+(?:\.\d+)?)\s*%")
        v = num(r"(?:no more than|at most|max(?:imum)?(?: of)?|up to|limit (?:of|to))\s+(\d+)\s+(?:new )?trades?")
        ch["max_new_trades_per_day"] = int(v) if v else None
        tick = r"\$?([A-Z]{1,5})\b"
        for m in re.finditer(r"(?i:do not|don't|stop|avoid|no more)\s+(?i:trade|trading|buy|buying)\s+((?:\$?[A-Z]{1,5}(?:,\s*|\s+and\s+|\s+or\s+)?)+)", t):
            ch["block_tickers"] += re.findall(tick, m.group(1))
        for m in re.finditer(r"\b(?i:sell)\s+((?:\$?[A-Z]{2,5}(?:,\s*|\s+and\s+)?)+)\s+(?i:now|immediately|today)", t):
            ch["sell_now_tickers"] += re.findall(tick, m.group(1))
        ch["sell_everything"] = bool(re.search(r"sell (everything|all (positions|holdings|stocks))|close all positions|liquidate", low))
        m = re.search(r"(?:avoid|no|do not (?:buy|trade)|don't (?:buy|trade)|stay away from)\s+(?:any\s+)?([a-z][a-z &/-]{2,40}?)\s+(?:stocks|shares|companies|sector)", low)
        if m:
            ch["other_instruction"] = f"Do not buy {m.group(1).strip()} stocks"
        if re.search(r"\b(pause|halt|stop trading|suspend)\b", low):
            ch["kind"] = "pause"
        elif re.search(r"\b(resume|restart|start trading again)\b", low):
            ch["kind"] = "resume"
        elif any(ch[k] not in (None, [], False) for k in ch if k not in ("kind", "summary", "reply")):
            ch["kind"] = "rule_change"
        if ch["kind"] == "other":
            ch["reply"] = ("Thanks, received. I did not find a rule change I could apply automatically. "
                           "To change a rule, write it plainly, e.g. 'No single stock above 5%', 'At most 3 new trades per day', "
                           "'Do not trade TSLA', 'Sell AAPL now', 'Avoid bank stocks', or 'PAUSE' / 'RESUME'.")
        else:
            ch["reply"] = "Thanks, Karthik. Your instruction has been applied from the next run (within about 15 minutes)."
        ch["summary"] = ch["kind"]
        return ch
