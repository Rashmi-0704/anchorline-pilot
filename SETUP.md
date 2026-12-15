# Getting it live: step by step

About 45 minutes. You need five free accounts. Do them in order; each step says what to copy.

> **Never put keys in the code or commit a `.env` file.** They go only into GitHub Secrets (step 5) or your local `.env` (which `.gitignore` already excludes).

## 1. Alpaca paper account (the broker)

1. Sign up at **alpaca.markets** and choose **Paper Trading**. Do not open a live account.
2. In the paper dashboard: **API Keys → Generate New Keys**. Copy the **Key ID** and **Secret Key** (the secret is shown once).
3. Optional but recommended: in the paper account settings, turn off shorting and set margin to 1×.

You will need: `ALPACA_API_KEY_ID`, `ALPACA_API_SECRET_KEY`.

## 2. Claude API key (the news reader)

1. Go to **console.anthropic.com**, sign in, add a small amount of credit (about $15 covers the week).
2. **API Keys → Create Key**. Copy it.

You will need: `ANTHROPIC_API_KEY`.

## 3. A Gmail address for the pilot (sends reports, reads Karthik's emails)

1. Create a new Gmail account just for this, e.g. `yourname.anchorline@gmail.com`.
2. Turn on **2-Step Verification** (Google Account → Security).
3. Create an **App password** (Google Account → Security → App passwords). Copy the 16 characters, without spaces.

You will need: `PILOT_EMAIL`, `PILOT_EMAIL_APP_PASSWORD`. This is the address you submit as "the email address your system sends from and reads".

## 4. Try it on your computer first (optional, 5 minutes)

```powershell
pip install -r requirements.txt pytest
python -m pytest -q
copy .env.example .env      # then fill in the values from steps 1-3
python -m engine.run
```

The run prints what it did. Outside US market hours it only syncs the account and checks email, and that is expected.

## 5. GitHub (runs it every 15 minutes, for free)

1. Create a **public** repository (public = unlimited free Actions minutes), e.g. `anchorline-pilot`.
2. Upload this folder: `git init`, `git add .`, `git commit -m "Anchorline pilot"`, then push to the repo.
3. Repo **Settings → Secrets and variables → Actions → New repository secret**. Add:
   - `ALPACA_API_KEY_ID`
   - `ALPACA_API_SECRET_KEY`
   - `ANTHROPIC_API_KEY`
   - `PILOT_EMAIL`
   - `PILOT_EMAIL_APP_PASSWORD`
   - `SEC_USER_AGENT`: your name and email, e.g. `Anchorline pilot Jane Doe jane@example.com` (SEC requires a contact)
4. Same page, **Variables** tab: add `DASHBOARD_URL` once you have it (step 6).
5. **Settings → Actions → General → Workflow permissions → Read and write permissions → Save.**
6. **Actions** tab → enable workflows → **pilot** → **Run workflow**. After a minute you should see a green tick and a new commit "pilot run …" that changes `data/state.json`.

From now on it runs by itself every 15 minutes from 6:30 pm to 3:15 am IST on weekdays, and checks email hourly otherwise.

## 6. Vercel (the dashboard link)

1. Sign in at **vercel.com** with GitHub → **Add New → Project** → import the repo.
2. Framework preset **Other**, no build command, output directory blank → **Deploy**.
3. Copy the URL (e.g. `https://anchorline-pilot.vercel.app`) and add it as the `DASHBOARD_URL` variable in GitHub (step 5.4).

Every run commits new data, and Vercel redeploys within a minute. (Alternative: GitHub Pages, via Settings → Pages → deploy from branch `main`.)

## 7. Submit

- **Live system with dashboard:** your Vercel URL
- **GitHub repository:** your repo URL
- **Paper key pair:** the Alpaca Key ID and Secret, only in the form the school sends
- **Email address:** the pilot Gmail from step 3

## Checking it is healthy

- Dashboard header shows **LIVE · updated N min ago**. Red **LAST RUN … AGO** means runs stopped: check the Actions tab.
- **Investment desk → System health** lists every run, what it did and any errors.
- To stop trading at any time, email the pilot address from Karthik's account with the word **STOP**; **RESUME** restarts it.

## Notes

- GitHub can delay scheduled runs by 5–15 minutes at busy times. Exits are timed for 3:15 pm ET (45 minutes before the close) to allow for that.
- The pilot window and email addresses are settings: `PILOT_START`, `PILOT_END`, `KARTHIK_EMAIL`, `REPORT_TO` (see `engine/config.py`).
- Daylight saving: the schedule assumes US winter time (EST), which is correct for December.
