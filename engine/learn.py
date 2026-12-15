"""Source trust that learns from closed trades.

Each (source, event type) pair keeps a win/loss tally with a prior of 2 wins and 2 losses,
so trust starts at 0.50 and moves slowly. A source that keeps leading us wrong drifts down
and its signals need to be stronger to pass the bar.
"""
PRIOR_A, PRIOR_B = 2.0, 2.0
SOURCE_PRIOR = {"sec_8k": (2.4, 1.6), "benzinga": (2.0, 2.0)}  # filings start a little more trusted


def _entry(trust: dict, key: str, prior=(PRIOR_A, PRIOR_B)) -> dict:
    return trust.setdefault(key, {"a": prior[0], "b": prior[1], "wins": 0, "losses": 0, "pnl": 0.0})


def value(trust: dict, source: str, event_type: str) -> float:
    """Blend source-level and source+event trust (event-level counts more once it has evidence)."""
    s = trust.get(source) or dict(zip(("a", "b"), SOURCE_PRIOR.get(source, (PRIOR_A, PRIOR_B))))
    s_val = s["a"] / (s["a"] + s["b"])
    e = trust.get(f"{source}:{event_type}")
    if not e or e["wins"] + e["losses"] == 0:
        return round(s_val, 3)
    n = e["wins"] + e["losses"]
    w = min(0.7, n / 6)
    return round((1 - w) * s_val + w * e["a"] / (e["a"] + e["b"]), 3)


def update(trust: dict, source: str, event_type: str, pnl_pct: float) -> None:
    """A trade closed: a gain above +0.25% counts as a win, below -0.25% as a loss, else half each."""
    for key, prior in ((source, SOURCE_PRIOR.get(source, (PRIOR_A, PRIOR_B))),
                       (f"{source}:{event_type}", (PRIOR_A, PRIOR_B))):
        e = _entry(trust, key, prior)
        if pnl_pct > 0.25:
            e["a"] += 1; e["wins"] += 1
        elif pnl_pct < -0.25:
            e["b"] += 1; e["losses"] += 1
        else:
            e["a"] += 0.5; e["b"] += 0.5
        e["pnl"] = round(e["pnl"] + pnl_pct, 3)


def factor(trust_value: float) -> float:
    """Trust 0.50 -> x1.00, 0.70 -> x1.20, 0.30 -> x0.80."""
    return 0.5 + trust_value
