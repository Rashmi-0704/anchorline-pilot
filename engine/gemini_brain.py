"""Gemini news reader (Google AI Studio free tier), with the keyword reader as a safety net.

Batches 20 news items per request to stay inside free-tier limits. If Gemini times out, is rate
limited or returns bad JSON, that batch is read by the keyword rules instead, so nothing stalls.
"""
import json
import time

import requests

from . import clock, config
from .brain import EMAIL_SCHEMA, EMAIL_SYSTEM, EVENT_TYPES, NEWS_SYSTEM
from .rules_brain import RulesBrain

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

NEWS_FORMAT = (
    '\n\nReply with JSON only: {"verdicts": [{"id": str, "ticker": str or null, "event_type": one of '
    + json.dumps(EVENT_TYPES)
    + ', "direction": "up"|"down"|"none", "strength": number 0-1, "reason": str, "evidence": str}]} '
    "with exactly one verdict per input id."
)
EMAIL_FORMAT = "\n\nReply with JSON only, with exactly these keys: " + json.dumps(list(EMAIL_SCHEMA["properties"]))


class GeminiBrain:
    def __init__(self, state: dict) -> None:
        self.state = state
        self.key = config.env("GEMINI_API_KEY")
        self.models = [m for m in [config.env("GEMINI_MODEL"), "gemini-flash-latest", "gemini-2.5-flash"] if m]
        self.fallback = RulesBrain(state)
        self.model = self.models[0]
        self.failures = 0

    def spent_today(self) -> float:
        return 0.0  # free tier

    def _record(self, usage: dict, ok: bool) -> None:
        day = clock.et(clock.now_utc()).date().isoformat()
        c = self.state["costs"].setdefault(day, {"calls": 0, "in_tokens": 0, "out_tokens": 0, "usd": 0.0})
        c["calls"] += 1
        c["in_tokens"] += usage.get("promptTokenCount", 0)
        c["out_tokens"] += usage.get("candidatesTokenCount", 0)
        c.setdefault("fallbacks", 0)
        if not ok:
            c["fallbacks"] += 1

    def _ask(self, system: str, user: str) -> dict | None:
        if self.failures >= 4:
            return None  # Gemini is having a bad run: use keyword rules for the rest of this cycle
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
        }
        for model in list(self.models):
            for attempt in range(2):
                try:
                    r = requests.post(API.format(model=model), json=body, timeout=60,
                                      headers={"x-goog-api-key": self.key})
                except requests.RequestException:
                    time.sleep(3)
                    continue
                if r.status_code == 404:
                    break  # model name not available: try the next one
                if r.status_code in (429, 500, 503):
                    time.sleep(5 * (attempt + 1))
                    continue
                if r.status_code >= 400:
                    self._record({}, False)
                    self.failures += 1
                    return None
                data = r.json()
                try:
                    text = data["candidates"][0]["content"]["parts"][0]["text"]
                    out = json.loads(text.strip().removeprefix("```json").removesuffix("```"))
                except (KeyError, IndexError, ValueError):
                    self._record(data.get("usageMetadata", {}), False)
                    self.failures += 1
                    return None
                self.model = model
                self._record(data.get("usageMetadata", {}), True)
                return out
        self._record({}, False)
        self.failures += 1
        return None

    def judge_news(self, items: list[dict], context: dict, extra_instructions: list[str]) -> list[dict]:
        lines = []
        for it in items:
            mv = context.get(it["symbols"][0], {}).get("move_today_pct")
            lines.append(json.dumps({"id": it["id"], "symbols": it["symbols"], "published": it["published_at"],
                                     "source": it["source_label"], "headline": it["headline"],
                                     "summary": it["summary"][:1200],
                                     "price_move_today_pct": None if mv is None else round(mv, 2)}))
        system = NEWS_SYSTEM + NEWS_FORMAT
        if extra_instructions:
            system += "\n\nStanding instructions from the investment head (follow strictly):\n- " + "\n- ".join(extra_instructions)
        out = self._ask(system, "News items, one JSON object per line:\n" + "\n".join(lines))
        verdicts = []
        if out and isinstance(out.get("verdicts"), list):
            valid = {it["id"] for it in items}
            for v in out["verdicts"]:
                try:
                    if v["id"] in valid and v["event_type"] in EVENT_TYPES and v["direction"] in ("up", "down", "none"):
                        v["strength"] = max(0.0, min(1.0, float(v["strength"])))
                        v["reason"], v["evidence"] = str(v.get("reason", "")), str(v.get("evidence", ""))
                        verdicts.append(v)
                except (KeyError, TypeError, ValueError):
                    continue
        # Anything Gemini missed or failed on is read by the keyword rules.
        done = {v["id"] for v in verdicts}
        missing = [it for it in items if it["id"] not in done]
        if missing:
            verdicts += self.fallback.judge_news(missing, context, extra_instructions)
        return verdicts

    def read_email(self, subject: str, body: str, rules: dict) -> dict:
        user = (f"Current rules (JSON): {json.dumps({k: rules[k] for k in rules if k != 'extra_instructions'})}\n"
                f"Current extra instructions: {rules.get('extra_instructions')}\n\n"
                f"Email subject: {subject}\n\nEmail body:\n{body[:6000]}")
        out = self._ask(EMAIL_SYSTEM + EMAIL_FORMAT, user)
        if not out or "kind" not in out:
            return self.fallback.read_email(subject, body, rules)
        base = self.fallback.read_email("", "", rules)  # all keys with empty defaults
        base.update({k: out[k] for k in base if k in out and out[k] is not None})
        for k in ("block_tickers", "unblock_tickers", "only_tickers", "block_event_types", "sell_now_tickers"):
            if not isinstance(base[k], list):
                base[k] = []
        base["block_event_types"] = [e for e in base["block_event_types"] if e in EVENT_TYPES]
        for k in ("max_position_pct", "cash_floor_pct", "stop_loss_pct", "take_profit_pct", "entry_size_max_pct",
                  "min_score", "max_hold_days", "max_new_trades_per_day"):
            try:
                base[k] = None if base[k] is None else float(base[k])
            except (TypeError, ValueError):
                base[k] = None
        for k in ("max_hold_days", "max_new_trades_per_day"):
            if base[k] is not None:
                base[k] = int(base[k])
        return base
