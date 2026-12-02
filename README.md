# F&O Regulatory Radar

A local dashboard of upcoming regulatory and data events for India's F&O stocks, grouped by sector, with a
relevance score (0-100) and a horizon to materialise.

## Quick start

```bash
pip install -r requirements.txt
python run_all.py --sample --open   # demo with bundled sample data, no network
python run_all.py --open            # live fetch from all sources
```

The output is `web/dashboard.html`, a single self-contained file. It opens without a server, but news and
open interest need the local lookup server:

```bash
python serve.py            # http://127.0.0.1:8765, opens the dashboard
python serve.py --sample   # synthetic OI, no live news (layout demo)
```

The server listens on localhost only and serves just the `web/` and `data/` folders. The header shows whether
it's running.
Raw data is in `data/items.json`, and each run is logged to `logs/run.log`.

Other options:

- `python run_all.py --only sebi rbi` fetches a subset of sources.
- `python run_all.py --as-of 2026-09-26` scores as of a given date.
- `python run_all.py --oi` also prefetches 20 days of open interest, so the first company lookup is instant.
- `python -m unittest discover tests` runs the offline tests.

To refresh daily, see "Daily batch job" below.

## Daily batch job

`scripts/daily_run.sh` (macOS/Linux) and `scripts/daily_run.bat` (Windows) run `run_all.py --oi`, which fetches
every source, stores the day's open-interest snapshot and rebuilds `web/dashboard.html`. Output is appended to
`logs/daily_YYYY-MM.log`. Both use `.venv` if present, else the system Python; set `FNO_PYTHON` to override.

Run it once by hand first to confirm it works: `bash scripts/daily_run.sh` or `scripts\daily_run.bat`.

**Recommended time: 7:30 PM IST, Monday-Friday.** NSE publishes the F&O bhavcopy in the evening; if a run
is early, that day's OI is simply fetched by the next run.

**macOS (launchd, catches up after sleep):**
```bash
sed "s#/PATH/TO/fno-radar#$(pwd)#" scripts/com.fnoradar.daily.plist > ~/Library/LaunchAgents/com.fnoradar.daily.plist
launchctl load ~/Library/LaunchAgents/com.fnoradar.daily.plist
launchctl start com.fnoradar.daily        # optional: run now to test
```
Remove with `launchctl unload ~/Library/LaunchAgents/com.fnoradar.daily.plist`.

**Linux (cron; skipped if the machine is off or asleep):**
```bash
(crontab -l 2>/dev/null; echo "30 19 * * 1-5 /bin/bash $(pwd)/scripts/daily_run.sh") | crontab -
```
Cron uses the machine's time zone. If it isn't IST, convert 19:30 IST to local time (cronie also accepts a
`CRON_TZ=Asia/Kolkata` line above the entry; Debian/Ubuntu cron does not).

**Windows (Task Scheduler), from a Command Prompt in the project folder:**
```bat
schtasks /Create /TN "FnO Radar daily" /TR "\"%CD%\scripts\daily_run.bat\"" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 19:30
```
Then open Task Scheduler > FnO Radar daily > Settings and tick "Run task as soon as possible after a scheduled
start is missed", so a run missed while the PC was asleep still happens.

The job does not need `serve.py`. Keep `python serve.py` running (or start it when you want to look) to use the
news and OI panels; it always serves the latest `dashboard.html`.

## How it works

```
fetchers/ (one per source type)  ->  raw/*.json
pipeline/classify.py  stage, sectors, tickers, impact terms (keyword rules, offline)
pipeline/score.py     relevance score + horizon
pipeline/build.py     ranking -> data/items.json + web/dashboard.html
```

| Source | Fetcher | What it captures |
|---|---|---|
| SEBI | RSS | Consultation papers, circulars, board outcomes |
| RBI | RSS | Press releases, draft directions, notifications |
| PIB | RSS (keyword-filtered) | DAC approvals, GST Council, ministry decisions |
| IRDAI, CERC, TRAI, DGTR | HTML link lists | Exposure drafts, staff papers, consultations, trade-remedy cases |
| NSE | CSV | F&O ban list (stock inclusions/exclusions are hidden; see below) |
| USFDA | openFDA API | Drug recalls by Indian firms |
| Manual | `manual/manual_items.csv` | Anything paywalled or unscrapable (NielsenIQ, ISG, CRIF, FDA warning letters, broker notes) |

## Scoring

`score = 100 x (0.30 stage + 0.20 source + 0.20 exposure + 0.20 impact + 0.10 recency)`

- **Stage:** certainty the event happens (final 1.0 ... discussion paper 0.5).
- **Source:** authority / track record per source.
- **Exposure:** sector weight, discounted when no specific ticker is named.
- **Impact:** sum of impact phrases found ("risk weight", "safeguard", "market coupling"...), capped at 1.
- **Recency:** 45-day half-life.

All weights and vocabularies are in `config/scoring.yaml`.

## Horizon

If a document states a date ("with effect from 30 September 2026"), that date is used. Otherwise the
typical lag for that source and stage from `config/lags.yaml` is used. Seeds come from real cases: SEBI
consultation to circular took about 63 days (Jul to Oct 2024), DGTR safeguard initiation to provisional
duty about 123 days (Dec 2024 to Apr 2025), CERC staff paper to order about 700 days (Aug 2023 to Jul 2025).
Items whose date has passed show "In effect or due now".

## Direction and impacted companies

Clicking an item shows three extra sections:

- **Likely direction:** positive, negative, mixed or neutral, with a confidence level and a one-line reason.
- **Sectors impacted:** each tagged sector with its own direction (a safeguard duty helps steel makers but
  hurts auto makers that buy steel).
- **F&O companies impacted:** companies named in the document first. If a sector has no named company,
  every F&O stock in that sector is listed as sector-wide exposure.

Directions come from ordered keyword rules in `config/direction.yaml`; the first match wins. Each rule can
override the direction for a sector or a single company (higher crude is negative overall, positive for
ONGC and Oil India). Items matching no rule are marked neutral with low confidence. Add a rule when you see
a pattern recur. Direction is a first read of the wording, not a price forecast.

## News coverage (on demand)

Opening an item searches for related coverage and shows the 3 most relevant articles with an extractive summary.

- **Where it looks:** Google News RSS (last 60 days) plus publisher RSS feeds, keeping only the whitelisted
  finance publications in `config/news.yaml` (ET, Mint, Business Standard, Moneycontrol, Financial Express,
  BusinessLine, CNBC-TV18, Reuters, Bloomberg, FT and others).
- **How it ranks:** matches on company names and key phrases count most, then shared title words, then
  recency. It prefers three different publishers.
- **The summary:** up to 5 sentences taken word for word from the articles (at most 2 per article), each
  tagged with its source number. Nothing is rewritten.
- **Paywalls:** Mint, Business Standard and ET Prime often block full text. Those articles are marked
  "headline and description only" and contribute less to the summary.
- **Links:** Google News returns redirect links. With `googlenewsdecoder` installed they're converted to the
  publisher's URL; otherwise the Google link still opens the article.
- Results are cached for 6 hours in `cache/news/`. Use Refresh in the panel to search again.

## Open interest (on demand)

Select any company chip in an item, or use "Look up a company" above the sector grid.

- **Data:** NSE's daily F&O bhavcopy (UDiFF format) for stocks and indices; MCX's daily bhavcopy for GOLD and
  CRUDEOIL. Snapshots are stored per day in `data/oi/<exchange>/` and kept for 90 days.
- **The panel:** futures price and OI with daily change, the buildup label (long buildup, short buildup, short
  covering, long unwinding), put-call ratio, highest call and put OI strikes for the nearest expiry, a 20-day
  chart of OI and price, and every dashboard item that mentions the company.
- **First load:** downloads about 20 trading days of files, which can take a minute. Later loads fetch only
  the new day. Today's file appears after NSE publishes it in the evening.
- **MCX fallback:** MCX's site may refuse scripts. If so, download the day's bhavcopy CSV from mcxindia.com and
  save it as `data/oi/mcx/inbox/YYYY-MM-DD.csv`; it's picked up automatically.
- **Units:** as reported by the exchange (NSE: shares; MCX: lots).

## Gold and crude oil

`GOLD` and `CRUDEOIL` (MCX) are a "Commodities (MCX)" sector in `config/sectors.yaml`. They're tagged by
phrases such as "gold prices", "bullion", "import duty on gold", "Brent", "crude oil" and "OPEC", and have their
own direction rules (a gold import duty hike is positive for GOLD and negative for jewellers; higher crude is
positive for CRUDEOIL). The NSE universe check ignores them.

## Keeping it healthy

- **A source shows "Failed" in the footer table.** Regulator sites change layouts and some block scripts
  (NSE especially). Fix the URL or `container` selector in `config/sources.yaml`; the rest of the run is unaffected.
- **Items land in "unassigned".** Add keywords to the right sector in `config/sectors.yaml`.
- **Routine NSE notices are hidden.** Stocks entering or leaving F&O follow SEBI's open-interest and liquidity
  eligibility rules, so NSE inclusion/exclusion notices are filtered by the `suppress` rules under `nse` in
  `config/sources.yaml`. New index derivatives (Nifty, Sensex, Bankex) are kept. Hidden notices are listed in
  the dashboard footer so nothing disappears silently. Other sources can use the same `suppress` block.
- **The F&O universe changes.** The NSE fetcher writes `data/universe_diff.json` listing symbols live on NSE
  but missing from your config, and vice versa. The footer shows it; update `config/sectors.yaml` to match.
- **Calibration.** As items materialise, compare actual dates with `expected_date` in `data/items.json` and
  adjust `config/lags.yaml` and source `authority` values.

Scores rank what to read first. They are not trading signals.
