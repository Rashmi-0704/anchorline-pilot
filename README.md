# Anchorline Capital · news-driven paper-trading pilot

An autonomous system that reads company news and SEC filings, trades a **$100,000 Alpaca paper account** (no real money) under strict rules, emails Karthik a report every evening, follows his rule changes by email, and shows everything on a plain-English dashboard.

**The AI reads; plain code decides.** Claude turns each news story into a structured verdict (which stock, what happened, good or bad, how strong, a reason and an exact quote). Fixed, tested code then scores it, checks every rule and places the order. Claude never touches the broker.

## Links

| For | Link | Answers |
| --- | --- | --- |
| Mr Anand, owner | `<dashboard>/#overview` | Are we up? Are we beating the market? Are the rules kept? |
| Karthik, investment head | `<dashboard>/#karthik` | Every trade and its reason, news read and skipped, rules and emails, source trust, daily cost, reports, health |
| A family's point of contact | `<dashboard>/#family` | What is our share worth? What is it invested in? Is it safe? (all 14 families selectable) |
| Anyone | `<dashboard>/#how` | How does it decide, and what are the brakes? |

## How a trade happens

1. **Collect.** Every 15 minutes during US market hours: company news (Benzinga via Alpaca's news API) and SEC 8-K filings from EDGAR, including the press release attached to the filing.
2. **Filter.** Drop repeats, market chatter ("10 stocks moving today"), stocks under $5 and anything trading under $20M a day.
3. **Read.** Claude returns one verdict per item, in a fixed JSON format.
4. **Score.** `strength × source trust × freshness × not-already-priced-in`. Trades need 0.60 or more. If the pilot is behind pace for 20 trades, the bar may drop slightly, never below 0.52, because a trade without a good reason is worse than no trade.
5. **Check rules.** Paused? Blocked stock or news type? Already held or traded today? Daily trade limit? Down 2% today? Liquid enough? The first failed check stops the trade, and its reason is shown on the dashboard.
6. **Trade.** A limit order (ask + 0.2%) with a broker-held **stop-loss (−4%)** and **profit target (+8%)**, sized 4–8% of the portfolio by signal strength.

## The rules (the pilot's conditions)

| Condition from the brief | How it is enforced |
| --- | --- |
| Every position opened because of a specific news event | Orders exist only from a news verdict; the headline, link, quote and reason are stored with the trade |
| Sold within three trading days | Each trade gets a sell-by date (entry day counts as day 1); sold at 3:15 pm ET that day at the latest. Everything is flat by the end of 18 Dec |
| No stock above 10% of the portfolio | New positions are at most 8% (9% max headroom); holdings that drift above the cap are trimmed |
| Never run out of cash | At least 10% is always in cash; no margin, no short selling |
| At least 20 completed trades, but no bad trades | Up to 6 new trades a day, a quality bar, and a pace monitor that relaxes the bar only slightly |
| Every trade has a checkable written reason | Plain-English reason, exact quote and news link on the dashboard and in the email |
| Learn which sources lead it wrong | Win/loss tally per source and per source+event type; trust scales every future score |
| Follow Karthik's emailed changes | Read every run; applied within ~15 minutes; confirmed by reply; logged with version numbers |
| A daily report, even on quiet days | Sent ~6:30 pm IST before the open; a quiet day says why nothing was traded |
| Dashboard for three kinds of user | Overview (Mr Anand), Investment desk (Karthik), Family view (any of the 14 families) |

**Brakes:** no new buys after −2% on the day; everything sold and buying halted at −6% from the start; STOP / PAUSE / RESUME emails work by keyword even if the AI is down; AI spending is capped at $4 a day.

**Email safety:** only `squad_1@pg27.mesaschool.co` can change rules, and only when the email passes SPF/DKIM checks. Other emails are logged and ignored. Changes can tighten the rules freely, but cannot loosen past the brief's hard limits (10% per stock, 3 trading days). If asked to, the system replies explaining the limit.

## How it runs

```
GitHub Actions (every 15 min, 6:30 pm–3:15 am IST; hourly otherwise for email)
   └─ python -m engine.run
        ├─ Alpaca paper API  (account, orders, positions, market data, news)
        ├─ SEC EDGAR         (8-K filings)
        ├─ Claude API        (reads news and emails)
        ├─ Gmail IMAP/SMTP   (reads Karthik's emails, sends reports and replies)
        └─ writes data/state.json  →  committed to git  →  dashboard (Vercel) redeploys
```

No server and no database: the state is a JSON file, and **every run is a git commit**, so the full history of every decision is auditable in the repo.

| Path | What it is |
| --- | --- |
| `engine/run.py` | One cycle: sync → reconcile → email → exits → entries → snapshot → report |
| `engine/risk.py` | Scoring, risk gate, sizing, applying email changes (pure, tested) |
| `engine/brain.py` | Claude prompts and JSON schemas for news and email |
| `engine/news.py` | Alpaca news and SEC EDGAR collectors |
| `engine/learn.py` | Source trust learning |
| `engine/report.py` | The daily email |
| `engine/broker.py` | Alpaca client; refuses any non-paper endpoint |
| `engine/demo.py` | Writes clearly labelled sample data for previewing the dashboard |
| `index.html`, `app.js`, `styles.css` | The dashboard (no build step) |
| `.github/workflows/pilot.yml` | The schedule |
| `tests/` | Rule tests and whole-day simulations against a fake broker |

## Run it

See **[SETUP.md](SETUP.md)** for the step-by-step guide. In short:

```bash
pip install -r requirements.txt pytest
python -m pytest -q          # 16 tests, no keys needed
python -m engine.demo       # sample data for the dashboard
python -m http.server 8000  # open http://localhost:8000
python -m engine.run        # one live cycle (needs .env)
```

## Running cost

AI usage is the only cost (about $1–3 a day with Claude Opus 5.5 at the volumes above; capped at $4). GitHub Actions on a public repo, the Alpaca paper account, SEC EDGAR, Gmail and Vercel Hobby are free. The daily cost is on Karthik's dashboard.

---
Paper trading only. This is a learning exercise and not investment advice.
