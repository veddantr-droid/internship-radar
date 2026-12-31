# Internship Radar

Scans company career feeds and job boards every ~10 minutes and alerts you (phone push + email) the moment a matching
internship appears. Runs free on GitHub Actions. It never applies for you.

## One-time setup (about 20 minutes, on your Mac)
1. Create a free GitHub account, then a **public** repo named `internship-radar` (public = unlimited free run minutes and lets Google Sheets read the list).
2. Put these files in it. In Terminal, from this folder:
   `git init && git add . && git commit -m "radar" && git branch -M main && git remote add origin https://github.com/YOUR_USERNAME/internship-radar.git && git push -u origin main`
3. Repo > Settings > Secrets and variables > Actions > New repository secret. Add (type them yourself, never paste them in chat):
   - `NTFY_TOPIC`: any long random word, e.g. `veddant-radar-x7k29q` (this is your private push channel)
   - `SMTP_USER`: veddantr@gmail.com
   - `SMTP_PASS`: a Gmail **app password** (myaccount.google.com/apppasswords; needs 2-step verification on)
   - `ALERT_EMAIL`: optional, where to send alerts (defaults to SMTP_USER)
   - `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`: free at developer.adzuna.com (adds broad coverage incl. Singapore and Europe)
4. Phone: install the free **ntfy** app and subscribe to your `NTFY_TOPIC`.
5. Repo > Actions > enable workflows > "Internship Radar" > Run workflow. The first run fills the sheet silently and sends one "Radar is live" push.
6. Open `data/health.json` in the repo. Any source with `"ok": false` needs a fix (a wrong company feed address, or a missing key). Send me that file and I will fix the list.
7. Google Sheet: new sheet, cell A2 of a tab: `=IMPORTDATA("https://raw.githubusercontent.com/YOUR_USERNAME/internship-radar/main/data/jobs.csv")`

## Tuning
- `config.yaml`: roles, keywords, regions (US first; Asia and Europe included), alert threshold.
- `companies.yaml`: companies, tiers (automotive > GOEE partners > big brands) and career feeds.
- `python3 -m unittest discover -s tests` runs the tests. `python3 tools_build_sheet.py` rebuilds the Excel tracker.

## Limits
- GitHub scheduled runs can be 5-20 minutes late. Job boards (Adzuna, Muse) refresh hourly by design to respect free limits.
- About 170 companies are read straight from their own career sites (Workday, Oracle, Eightfold, SuccessFactors, Greenhouse, Lever, SmartRecruiters, Amazon), so a new posting reaches you within 10-30 minutes, usually days before LinkedIn.
- Workday sites are read one at a time in rotation (they block fast readers), so each one is checked about every 20-30 minutes.
- A company feed read for the first time is saved quietly; you only get alerts for postings that appear after that.
- Companies with no public feed (Tesla, Apple, Google, Meta, IBM, Siemens, Delta, etc.) are still caught through job boards by name, which is slower. Set a LinkedIn or company job alert for those.
- Respect each site's terms: this bot only reads public job feeds and APIs.
