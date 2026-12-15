"""State lives in data/*.json, committed to git after every run, so the git history is the audit log."""
import copy
import json
import os
from pathlib import Path

from . import config

DATA_DIR = Path(os.environ.get("ANCHORLINE_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
STATE_FILE = DATA_DIR / "state.json"
SEEN_FILE = DATA_DIR / "seen.json"

FAMILIES = [
    ("F01", "Raman family", 9_000), ("F02", "Iyer family", 6_500), ("F03", "Krishnan family", 8_000),
    ("F04", "Subramanian family", 5_000), ("F05", "Natarajan family", 7_500), ("F06", "Venkatesh family", 6_000),
    ("F07", "Pillai family", 7_000), ("F08", "Menon family", 9_500), ("F09", "Chettiar family", 8_500),
    ("F10", "Gounder family", 6_000), ("F11", "Sundaram family", 7_000), ("F12", "Rajan family", 5_500),
    ("F13", "Balaji family", 7_500), ("F14", "Murugan family", 7_000),
]
assert sum(f[2] for f in FAMILIES) == 100_000


def new_state() -> dict:
    return {
        "meta": {"mode": "live", "last_run": None, "last_run_status": "never run", "run_log": [],
                 "pilot_start": config.PILOT_START, "pilot_end": config.PILOT_END,
                 "target_trades": config.TARGET_TRADES, "model": config.ANTHROPIC_MODEL},
        "account": {"equity": config.STARTING_CAPITAL, "cash": config.STARTING_CAPITAL,
                    "last_equity": config.STARTING_CAPITAL, "start_equity": config.STARTING_CAPITAL},
        "equity_history": [],
        "spy_base": None,
        "positions": [],
        "trades": [],
        "signals": [],
        "rules": copy.deepcopy(config.DEFAULT_RULES),
        "rules_version": 1,
        "rules_history": [{"t": None, "version": 1, "source": "system", "summary": "Starting rules",
                           "changes": {}}],
        "trust": {},
        "costs": {},
        "inbox": [],
        "reports": [],
        "families": [{"id": i, "name": n, "contribution": c, "share": c / 100_000} for i, n, c in FAMILIES],
        "daily": {},
        "last_news_check": None,
    }


def load() -> tuple[dict, dict]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    state = json.loads(STATE_FILE.read_text("utf-8")) if STATE_FILE.exists() else new_state()
    if state.get("meta", {}).get("mode") == "demo":
        # Demo data never mixes with a live run: start clean.
        state = new_state()
    seen = json.loads(SEEN_FILE.read_text("utf-8")) if SEEN_FILE.exists() else {}
    seen.setdefault("news", [])
    seen.setdefault("emails", [])
    # Fill in any keys added in later versions.
    for k, v in new_state().items():
        state.setdefault(k, v)
    for k, v in config.DEFAULT_RULES.items():
        state["rules"].setdefault(k, v)
    return state, seen


def save(state: dict, seen: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    state["signals"] = state["signals"][-500:]
    state["equity_history"] = state["equity_history"][-2000:]
    state["meta"]["run_log"] = state["meta"]["run_log"][-200:]
    seen["news"] = seen["news"][-5000:]
    seen["emails"] = seen["emails"][-1000:]
    STATE_FILE.write_text(json.dumps(state, indent=1, default=str), "utf-8")
    SEEN_FILE.write_text(json.dumps(seen), "utf-8")
