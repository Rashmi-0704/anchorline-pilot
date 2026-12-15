"""The evening email to Karthik: what was bought or sold, why, and what happened to earlier trades."""
import html as H
from collections import Counter

from . import clock, config

EXIT_WORDS = {
    "time_limit": "holding-period limit reached",
    "stop_loss": "stop-loss triggered",
    "take_profit": "profit target hit",
    "bad_news": "bad news on the stock",
    "rule_change": "Karthik's rule change",
    "trim": "trimmed to stay under the per-stock cap",
    "pilot_end": "end of the pilot window",
    "loss_limit": "portfolio loss limit",
    "manual": "Karthik's instruction",
    "closed": "closed at the broker",
}


def _money(x: float) -> str:
    return f"${x:,.2f}"


def _pct(x: float) -> str:
    return f"{x:+.2f}%"


def build(state: dict, session_date: str) -> tuple[str, str, str]:
    acct = state["account"]
    eq = acct["equity"]
    start = acct.get("start_equity", config.STARTING_CAPITAL)
    since_start = (eq / start - 1) * 100
    spy = state.get("spy_compare") or {}
    trades = state["trades"]
    bought = [t for t in trades if (t.get("opened_at") or "")[:10] == session_date and t["status"] in ("open", "closed")]
    sold = [t for t in trades if t["status"] == "closed" and (t.get("closed_at_et") or "")[:10] == session_date]
    holding = [t for t in trades if t["status"] == "open"]
    completed = sum(1 for t in trades if t["status"] == "closed")
    day_signals = [s for s in state["signals"] if (s.get("t_et") or "")[:10] == session_date]
    changes = [c for c in state["rules_history"] if (c.get("t") or "")[:10] >= session_date]
    cost = state["costs"].get(session_date, {}).get("usd", 0.0)
    nice_date = clock.parse_ts(session_date + "T12:00:00Z").strftime("%a %d %b %Y")

    subj_bits = []
    if bought:
        subj_bits.append(f"{len(bought)} bought")
    if sold:
        subj_bits.append(f"{len(sold)} sold")
    subject = f"Anchorline pilot · {nice_date} · " + (", ".join(subj_bits) if subj_bits else "quiet day, no trades") + \
              f" · portfolio {_pct(since_start)}"

    L = [f"Anchorline paper-trading pilot: report for the US session of {nice_date}", ""]
    L.append(f"Portfolio value: {_money(eq)} ({_pct(since_start)} since the $100,000 start)")
    if spy.get("pct") is not None:
        L.append(f"The same money in the S&P 500 (SPY) would be {_pct(spy['pct'])}.")
    L.append(f"Completed trades so far: {completed} of the {config.TARGET_TRADES} the committee needs.")
    L.append("")

    L.append("WHAT WE BOUGHT")
    if bought:
        for t in bought:
            L.append(f"- {t['symbol']}: {t['qty']} shares at {_money(t['entry_price'] or t.get('limit_price', 0))} "
                     f"({t['size_pct']:.1f}% of the portfolio), signal score {t['score']:.2f}")
            L.append(f"  Why: {t['reason']}")
            L.append(f"  News: \"{t['news']['headline']}\" ({t['news']['source_label']}, {t['news']['url']})")
            L.append(f"  Must be sold by: {t['exit_by']}")
    else:
        L.append("- Nothing.")
    L.append("")

    L.append("WHAT WE SOLD")
    if sold:
        for t in sold:
            L.append(f"- {t['symbol']}: {_pct(t['pnl_pct'])} ({_money(t['pnl'])}), sold because of "
                     f"{EXIT_WORDS.get(t.get('exit_reason'), t.get('exit_reason'))}. Bought on: \"{t['news']['headline']}\"")
    else:
        L.append("- Nothing.")
    L.append("")

    L.append("STILL HOLDING")
    if holding:
        for t in holding:
            pos = next((p for p in state["positions"] if p["symbol"] == t["symbol"]), {})
            L.append(f"- {t['symbol']}: {_pct(pos.get('unrealized_pl_pct', 0))} so far, "
                     f"{pos.get('pct', t['size_pct']):.1f}% of the portfolio, will be sold by {t['exit_by']}")
    else:
        L.append("- No open positions.")
    L.append("")

    if not bought:
        L.append("WHY NO NEW TRADES")
        if not day_signals:
            L.append("- No usable news items were read for this session (or the system was paused).")
        else:
            reasons = Counter(s["why"] if s["decision"] == "skipped" else "traded" for s in day_signals)
            best = max(day_signals, key=lambda s: s.get("score") or 0)
            L.append(f"- {len(day_signals)} news items were read. None was strong enough to justify a trade.")
            L.append(f"- Best candidate: {best.get('symbol')} (score {best.get('score', 0):.2f}): \"{best['headline']}\"")
            for why, n in reasons.most_common(4):
                L.append(f"- {n} x {why}")
        L.append("- A trade without a good reason is worse than no trade, so the system waited.")
        L.append("")

    if changes:
        L.append("RULE CHANGES")
        for c in changes:
            L.append(f"- v{c['version']} ({c.get('source')}): {c['summary']}")
        L.append("")

    L.append(f"Cost of running the system that day: about {_money(cost)} of AI usage; hosting, broker and email are free.")
    if config.DASHBOARD_URL:
        L.append(f"Full detail, every trade and its news link: {config.DASHBOARD_URL}")
    L.append("")
    L.append("Paper trading only: no real money is involved. This is not investment advice.")
    text = "\n".join(L)

    body = "".join(
        f"<h3 style='margin:18px 0 6px;font-size:14px;color:#1f3b2f'>{H.escape(line)}</h3>" if line.isupper() and line
        else f"<p style='margin:2px 0'>{_linkify(line)}</p>" if line else "<br>"
        for line in L[2:])
    html = (f"<div style='font-family:Segoe UI,Arial,sans-serif;font-size:14px;color:#1d2420;max-width:640px'>"
            f"<h2 style='color:#1f3b2f;margin:0 0 4px'>Anchorline pilot · {H.escape(nice_date)}</h2>{body}</div>")
    return subject, text, html


def _linkify(line: str) -> str:
    import re
    esc = H.escape(line)
    return re.sub(r"(https?://[^\s,)]+)", r"<a href='\1'>\1</a>", esc)
