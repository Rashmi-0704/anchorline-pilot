"""Claude reads; code decides.

Claude turns each news item into a structured verdict (which stock, what kind of event,
which way, how strong, a plain-English reason and a quote). It never places orders.
"""
import json

import anthropic

from . import clock, config

EVENT_TYPES = [
    "earnings_beat", "earnings_miss", "guidance_raise", "guidance_cut", "acquisition_target",
    "acquisition_buyer", "regulatory_approval", "regulatory_setback", "major_contract",
    "partnership", "buyback_or_dividend", "analyst_upgrade", "analyst_downgrade",
    "legal_or_investigation", "leadership_change", "share_offering", "product_news",
    "market_commentary", "other",
]

NEWS_SCHEMA = {
    "type": "object",
    "properties": {
        "verdicts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "ticker": {"type": ["string", "null"]},
                    "event_type": {"type": "string", "enum": EVENT_TYPES},
                    "direction": {"type": "string", "enum": ["up", "down", "none"]},
                    "strength": {"type": "number"},
                    "reason": {"type": "string"},
                    "evidence": {"type": "string"},
                },
                "required": ["id", "ticker", "event_type", "direction", "strength", "reason", "evidence"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["verdicts"],
    "additionalProperties": False,
}

NEWS_SYSTEM = """You are the news reader for a cautious, rules-based paper-trading pilot run by a family office.
For each news item, decide whether it is a specific, new, company-level event likely to move that
stock's price over the next one to three trading days.

Return one verdict per item:
- ticker: the single US stock the event is about (must be one of the item's listed symbols), or null.
- event_type: the closest category.
- direction: "up" if the event is clearly good for the stock, "down" if clearly bad, "none" if unclear,
  already old news, routine, a market wrap, an opinion piece, a list of movers, options-flow chatter,
  or a story that only reports that the price moved.
- strength: 0.0 to 1.0. How confident you are that this specific event moves the price in that
  direction. 0.8+ only for unambiguous, material, surprising events (e.g. agreed takeover at a premium,
  large earnings beat with raised guidance, decisive regulatory approval). Routine news is below 0.4.
  If the stock has already moved a lot today on this news, lower the strength: it may be priced in.
- reason: one or two plain-English sentences a non-expert family member could follow. No jargon.
- evidence: a short exact quote copied from the headline or summary that supports the verdict.

Be sceptical. A trade without a good reason is worse than no trade."""

EMAIL_SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["rule_change", "pause", "resume", "question", "other"]},
        "summary": {"type": "string"},
        "max_position_pct": {"type": ["number", "null"]},
        "cash_floor_pct": {"type": ["number", "null"]},
        "max_hold_days": {"type": ["integer", "null"]},
        "stop_loss_pct": {"type": ["number", "null"]},
        "take_profit_pct": {"type": ["number", "null"]},
        "max_new_trades_per_day": {"type": ["integer", "null"]},
        "entry_size_max_pct": {"type": ["number", "null"]},
        "min_score": {"type": ["number", "null"]},
        "block_tickers": {"type": "array", "items": {"type": "string"}},
        "unblock_tickers": {"type": "array", "items": {"type": "string"}},
        "only_tickers": {"type": "array", "items": {"type": "string"}},
        "block_event_types": {"type": "array", "items": {"type": "string", "enum": EVENT_TYPES}},
        "sell_now_tickers": {"type": "array", "items": {"type": "string"}},
        "sell_everything": {"type": "boolean"},
        "other_instruction": {"type": ["string", "null"]},
        "reply": {"type": "string"},
    },
    "required": ["kind", "summary", "max_position_pct", "cash_floor_pct", "max_hold_days",
                 "stop_loss_pct", "take_profit_pct", "max_new_trades_per_day", "entry_size_max_pct",
                 "min_score", "block_tickers", "unblock_tickers", "only_tickers", "block_event_types",
                 "sell_now_tickers", "sell_everything", "other_instruction", "reply"],
    "additionalProperties": False,
}

EMAIL_SYSTEM = """You read emails sent to an automated paper-trading pilot by Karthik, its investment head.
Turn the email into a structured change to the pilot's rules. Only fill a field when the email clearly
asks for it; otherwise leave numbers null and lists empty. Percentages are percent of the portfolio
(e.g. "no stock above 5%" -> max_position_pct 5).
- Sector or theme restrictions you cannot express as tickers or event types go in other_instruction,
  phrased as an instruction to the news reader (e.g. "Do not buy any bank or insurance stocks").
- If he asks to stop/pause trading use kind "pause"; to restart use "resume".
- "reply" is a short, polite confirmation to Karthik in plain English stating exactly what will change
  and from when (it applies from the next run, within about 15 minutes during market hours).
If the email is not about the pilot's rules, use kind "question" or "other" and write a helpful reply."""


class Brain:
    def __init__(self, state: dict) -> None:
        self.client = anthropic.Anthropic()
        self.state = state

    def _record_cost(self, usage) -> None:
        day = clock.et(clock.now_utc()).date().isoformat()
        c = self.state["costs"].setdefault(day, {"calls": 0, "in_tokens": 0, "out_tokens": 0, "usd": 0.0})
        tin = (usage.input_tokens or 0) + (getattr(usage, "cache_read_input_tokens", 0) or 0)
        tout = usage.output_tokens or 0
        c["calls"] += 1
        c["in_tokens"] += tin
        c["out_tokens"] += tout
        c["usd"] = round(c["in_tokens"] / 1e6 * config.PRICE_IN_PER_M + c["out_tokens"] / 1e6 * config.PRICE_OUT_PER_M, 4)

    def spent_today(self) -> float:
        day = clock.et(clock.now_utc()).date().isoformat()
        return self.state["costs"].get(day, {}).get("usd", 0.0)

    def _ask(self, system: str, user: str, schema: dict, effort: str) -> dict | None:
        resp = self.client.beta.messages.create(
            model=config.ANTHROPIC_MODEL,
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        self._record_cost(resp.usage)
        if resp.stop_reason in ("refusal", "max_tokens"):
            return None
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        return json.loads(text)

    def judge_news(self, items: list[dict], context: dict, extra_instructions: list[str]) -> list[dict]:
        """items carry a 'move_today_pct' field from market data. Returns verdicts keyed by id."""
        lines = []
        for it in items:
            mv = context.get(it["symbols"][0], {}).get("move_today_pct")
            lines.append(json.dumps({
                "id": it["id"], "symbols": it["symbols"], "published": it["published_at"],
                "source": it["source_label"], "headline": it["headline"], "summary": it["summary"],
                "price_move_today_pct": None if mv is None else round(mv, 2),
            }))
        system = NEWS_SYSTEM
        if extra_instructions:
            system += "\n\nStanding instructions from the investment head (follow them strictly):\n- " + \
                      "\n- ".join(extra_instructions)
        out = self._ask(system, "News items, one JSON object per line:\n" + "\n".join(lines),
                        NEWS_SCHEMA, effort="low")
        if not out:
            return []
        valid_ids = {it["id"] for it in items}
        verdicts = []
        for v in out.get("verdicts", []):
            if v["id"] in valid_ids:
                v["strength"] = max(0.0, min(1.0, float(v["strength"])))
                verdicts.append(v)
        return verdicts

    def read_email(self, subject: str, body: str, rules: dict) -> dict | None:
        user = (f"Current rules (JSON): {json.dumps({k: rules[k] for k in rules if k != 'extra_instructions'})}\n"
                f"Current extra instructions: {rules.get('extra_instructions')}\n\n"
                f"Email subject: {subject}\n\nEmail body:\n{body[:6000]}")
        return self._ask(EMAIL_SYSTEM, user, EMAIL_SCHEMA, effort="medium")
