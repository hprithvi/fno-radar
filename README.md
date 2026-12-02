# F&O Regulatory Radar

A Streamlit dashboard of upcoming regulatory and data events for India's F&O stocks, grouped by sector, with a
relevance score (0-100) and a horizon to materialise.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
python run_all.py --sample --daily                          # sample data, no network -> sample_data/
FNO_DATA_DIR=sample_data streamlit run app/streamlit_app.py  # view the sample
python run_all.py --daily                                   # the real daily job -> data/
streamlit run app/streamlit_app.py
```

The app is **read-only**: it shows what the daily job wrote to `data/` and never fetches anything itself.
Pages: Home -> Event -> Company, plus a Data status page. Home filters on minimum score (default 75), horizon,
sector and direction (default: positive and negative). Every page has its own URL, so browser
Back/Forward and shared links work; external links (documents, articles) open in a new tab.

Tests:

- `pytest` runs the offline tests.
- `pytest -m live tests/live` runs the **live dependency tests**. They hit every external source (regulators,
  NSE bhavcopy, option chains, IV, Google News, article text) and write per-dataset results to
  `data/status/live_tests.json`.

## Daily job and deployment

`.github/workflows/daily.yml` runs at 19:30 IST, Monday to Friday. You can also start it from the Actions tab.
The run goes:

1. Offline tests. If they fail, the run stops and nothing is committed.
2. Live dependency tests. Failures are not fatal; they're reported on the home page.
3. `python run_all.py --daily`.
4. Commits `data/` to the branch.

Streamlit Community Cloud redeploys on that push.

To deploy: on share.streamlit.io, choose **Create app**, pick this repo and branch, set the main file to
`app/streamlit_app.py`, and select Python 3.12.

What `--daily` writes:

| Path | Contents |
|---|---|
| `data/items.json` | Scored events (latest run) |
| `data/latest/oi.json` | Per symbol: latest OI metrics + 20-day history |
| `data/latest/news.json` | Per company: top articles + extractive summary |
| `data/history/<dataset>/<YYYY-MM-DD>.parquet` | One file per day for `events`, `oi`, `options`, `news`, `status` |
| `data/status.json` | Per-dataset availability. Home shows one status line ("All data current" or "N sources unavailable ›") linking to the Data status page |
| `data/oi/<exchange>/` | Raw daily OI snapshots, used to backfill missing days |

Read history for comparisons with `history.store.load("options", "2026-12-01", "2026-12-31")`, or open the
Parquet files with pandas or DuckDB. History grows by about 1 MB a day.

**Sources that block GitHub's runners:** run the same job on your own machine with
`FNO_PUSH=1 scripts/daily_run.sh`, scheduled as below. It commits `data/` and pushes it.

### Running the daily job locally

`scripts/daily_run.sh` (macOS/Linux) and `scripts/daily_run.bat` (Windows) run the live tests and then
`run_all.py --daily`. Output goes to `logs/daily_YYYY-MM.log`. Both use `.venv` if present, otherwise the
system Python; set `FNO_PYTHON` to override.

**macOS (launchd, catches up after sleep):**
```bash
sed "s#/PATH/TO/fno-radar#$(pwd)#" scripts/com.fnoradar.daily.plist > ~/Library/LaunchAgents/com.fnoradar.daily.plist
launchctl load ~/Library/LaunchAgents/com.fnoradar.daily.plist
```

**Linux (cron):** `(crontab -l 2>/dev/null; echo "30 19 * * 1-5 /bin/bash $(pwd)/scripts/daily_run.sh") | crontab -`

**Windows:** `schtasks /Create /TN "FnO Radar daily" /TR "\"%CD%\scripts\daily_run.bat\"" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 19:30`

## How it works

```
fetchers/ (one per source type)  ->  raw/*.json
pipeline/classify.py  stage, sectors, tickers, impact terms (keyword rules, offline)
pipeline/score.py     relevance score + horizon
pipeline/build.py     ranking -> data/items.json
pipeline/daily.py     OI, option chains + IV, company news, history, status (run_all.py --daily)
oi/options.py         per-strike prices and Black-76 implied volatility from the NSE bhavcopy
history/store.py      daily Parquet history
app/                  Streamlit app (read-only)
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

The event page shows:

- **Likely direction:** positive, negative, mixed or neutral, with a confidence level and a one-line reason.
- **Sectors impacted:** each tagged sector with its own direction (a safeguard duty helps steel makers but
  hurts auto makers that buy steel).
- **F&O companies impacted:** companies named in the document first. If a sector has no named company,
  every F&O stock in that sector is listed as sector-wide exposure.

Directions come from ordered keyword rules in `config/direction.yaml`; the first match wins. Each rule can
override the direction for a sector or a single company (higher crude is negative overall, positive for
ONGC and Oil India). Items matching no rule are marked neutral with low confidence. Add a rule when you see
a pattern recur. Direction is a first read of the wording, not a price forecast.

## News (company page)

The daily job collects news for every company linked to an event scoring at least `min_event_score` (75) in
`config/news.yaml`. Other company pages say that no news was collected.

- **Where it looks:** Google News RSS (last 60 days) plus publisher RSS feeds. Only the whitelisted finance
  publications in `config/news.yaml` are kept.
- **How it ranks:** matches on the company name count most, then title words, then recency. It prefers
  three different publishers.
- **The summary:** up to 5 sentences taken word for word from the articles, each tagged with its source
  number. Nothing is rewritten.

## Open interest and options (company page)

- **Data:** NSE's daily F&O bhavcopy (UDiFF format) for stocks and indices.
- **MCX is not covered.** MCX blocks automated downloads, so open interest and options for GOLD and CRUDEOIL
  are off (`mcx.enabled: false` in `config/oi.yaml`). Their events are still tracked. To turn it back on, set
  `enabled: true` and save each day's bhavcopy CSV from mcxindia.com as `data/oi/mcx/inbox/YYYY-MM-DD.csv`.
- **Open interest:** futures price and OI with daily change, the buildup label, the put-call ratio, call and
  put walls, and 20-day charts of price and OI.
- **Expiries:** current month is the next monthly expiry (the last expiry of a calendar month, so weekly
  index expiries are skipped); next month is the one after it. A toggle switches both views below.
- **Volatility smile:** call and put IV against strike. IV is computed with Black-76 on the same-expiry
  futures price (`risk_free_rate` in `config/oi.yaml`), so it can differ slightly from NSE's own figures.
- **Prices around the money:** 5 strikes at or below the underlying and 5 above, with call and put price,
  IV and OI. Prices are closes; a `*` marks NSE's settlement price for contracts that didn't trade that day.
- **Units:** as reported by NSE (shares; index: units).

## F&O ban watch (Home) and the ban study

The daily job reads NSE's combined-OI file (`archives/nsccl/mwpl/combineoi_DDMMYYYY.zip`) and computes each stock's
MWPL utilisation: Future Equivalent OI ÷ MWPL, or plain OI ÷ MWPL on older files. A stock enters the F&O ban
above 95% at day end and leaves below 80%. Home lists:

- **Approaching ban:** not banned, and either at 80% or more, or at 60% or more and rising for 3 sessions on pace
  for 95% within 3 sessions. The thresholds are in `config/oi.yaml` under `ban_watch`.
- **In ban next session:** "No Fresh Positions" in the file, with sessions in ban and the distance to the 80% exit.

Ten sessions of utilisation are kept in `data/history/mwpl/`.

The **F&O ban study** page (`?page=ban-study`) is a one-time event study (2017 onwards) of prices around ban
entry and exit, plus an ex-ante version based on utilisation threshold crossings. To refresh it:

```bash
.venv/bin/pip install -r requirements-dev.txt   # scipy
python -m research.fetch        # ~7,700 NSE archive files into research/cache/ (git-ignored, resumable)
python -m research.ban_study    # writes data/research/ban_study.json
```

## Gold and crude oil

`GOLD` and `CRUDEOIL` (MCX) are a "Commodities (MCX)" sector in `config/sectors.yaml`. They're tagged by
phrases such as "gold prices", "bullion", "import duty on gold", "Brent", "crude oil" and "OPEC", and have their
own direction rules (a gold import duty hike is positive for GOLD and negative for jewellers; higher crude is
positive for CRUDEOIL). The NSE universe check ignores them. Their company pages show events only (no MCX
market data; see above).

## Keeping it healthy

- **Home says "N sources unavailable".** Open Data status to see which source failed in the latest run and why. Regulator sites
  change layouts and some block scripts (NSE especially). Fix the URL or `container` selector in `config/sources.yaml`; the rest of the run is unaffected.
- **Items land in "unassigned".** Add keywords to the right sector in `config/sectors.yaml`.
- **Routine NSE notices are hidden.** Stocks entering or leaving F&O follow SEBI's open-interest and liquidity
  eligibility rules, so NSE inclusion/exclusion notices are filtered by the `suppress` rules under `nse` in
  `config/sources.yaml`. New index derivatives (Nifty, Sensex, Bankex) are kept. Hidden notices are kept in
  `data/items.json` under `hidden`. Other sources can use the same `suppress` block.
- **The F&O universe changes.** The NSE fetcher writes `data/universe_diff.json` listing symbols live on NSE
  but missing from your config, and vice versa. Update `config/sectors.yaml` to match.
- **Calibration.** As items materialise, compare actual dates with `expected_date` in `data/items.json` and
  adjust `config/lags.yaml` and source `authority` values.

Scores rank what to read first. They are not trading signals.
