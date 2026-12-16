"""Settings from environment variables, plus the hard limits nobody can change by email."""
import os
from pathlib import Path

# Local runs: read .env if present (GitHub Actions passes secrets as real environment variables).
_ENV = Path(__file__).resolve().parent.parent / ".env"
if _ENV.exists():
    for _line in _ENV.read_text("utf-8").splitlines():
        if "=" in _line and not _line.lstrip().startswith("#"):
            _k, _v = _line.split("=", 1)
            if _v.strip():
                os.environ.setdefault(_k.strip(), _v.strip())

PAPER_URL = "https://paper-api.alpaca.markets"
DATA_URL = "https://data.alpaca.markets"


def env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name, default)
    return value.strip() if isinstance(value, str) else value


ALPACA_KEY = env("ALPACA_API_KEY_ID")
ALPACA_SECRET = env("ALPACA_API_SECRET_KEY")
ALPACA_BASE_URL = env("ALPACA_BASE_URL", PAPER_URL)

ANTHROPIC_MODEL = env("ANTHROPIC_MODEL", "claude-opus-5-5")
# Claude Opus 5.5 list price, USD per million tokens (used for the daily cost panel).
PRICE_IN_PER_M = float(env("PRICE_IN_PER_M", "4.0"))
PRICE_OUT_PER_M = float(env("PRICE_OUT_PER_M", "20.0"))
DAILY_AI_BUDGET_USD = float(env("DAILY_AI_BUDGET_USD", "4.0"))

PILOT_EMAIL = env("PILOT_EMAIL")              # the Gmail address the system sends from and reads
PILOT_EMAIL_APP_PASSWORD = (env("PILOT_EMAIL_APP_PASSWORD") or "").replace(" ", "") or None  # Google shows it with spaces
KARTHIK_EMAIL = (env("KARTHIK_EMAIL", "squad_1@pg27.mesaschool.co") or "").lower()
REPORT_TO = env("REPORT_TO", KARTHIK_EMAIL)

SEC_USER_AGENT = env("SEC_USER_AGENT", "Anchorline paper pilot (contact via repo)")

PILOT_START = env("PILOT_START", "2026-12-14")
PILOT_END = env("PILOT_END", "2026-12-18")
STARTING_CAPITAL = 100_000.0
TARGET_TRADES = 20

DASHBOARD_URL = env("DASHBOARD_URL", "")

# ---- Hard limits: the envelope. Email can tighten these, never loosen past them. ----
HARD = {
    "max_position_pct": 10.0,     # no stock above 10% of the portfolio
    "min_cash_floor_pct": 5.0,    # cash never below this, whatever an email says
    "max_hold_days": 3,           # sold within three trading days
    "max_new_trades_per_day": 10,
}

# ---- Default rules (Karthik can change these by email) ----
DEFAULT_RULES = {
    "max_position_pct": 10.0,      # cap per stock (drift trims above this)
    "entry_size_min_pct": 4.0,     # smallest new position
    "entry_size_max_pct": 8.0,     # largest new position (leaves headroom under the cap)
    "cash_floor_pct": 10.0,        # always keep at least this much cash
    "max_hold_days": 3,            # trading days, entry day counts as day 1
    "stop_loss_pct": 4.0,          # broker-side stop on every position
    "take_profit_pct": 8.0,        # broker-side take-profit on every position
    "max_new_trades_per_day": 8,
    "min_score": 0.60,             # signal quality needed to trade
    "min_score_floor": 0.52,       # how far pacing may relax it, never lower
    "daily_loss_stop_pct": 2.0,    # no new entries after the portfolio is down this much today
    "max_drawdown_halt_pct": 6.0,  # sell everything and stop if down this much from start
    "min_price": 5.0,
    "min_dollar_volume": 20_000_000,
    "blocked_tickers": [],
    "allowed_tickers": [],         # empty = any
    "blocked_event_types": [],
    "paused": False,
    "extra_instructions": [],      # free-text guidance from Karthik passed to the news reader
}


def paper_guard() -> None:
    """Refuse to run against anything except Alpaca's paper endpoint."""
    if (ALPACA_BASE_URL or "").rstrip("/") != PAPER_URL:
        raise SystemExit(f"Refusing to run: ALPACA_BASE_URL must be {PAPER_URL} (paper only).")
