# LPRS Desk

Live signal state and the supporting evidence for two mechanical rules:

- **LPRS** — a weekly rotation between covered calls, leveraged SPXL, and cash,
  driven by Fear & Greed and VIX.
- **SVIX** — a short-volatility carry gate that only turns green on a fresh VIX
  cross above 25 with the futures curve still in contango.

Live at **https://lprs-desk.netlify.app**

The page reports what the rules say about current market conditions. It carries
no position data, no balances, and is not advice.

## How it updates

| Job | Schedule | What it does |
|---|---|---|
| `.github/workflows/refresh.yml` | every 15 min, 13:00–21:59 UTC Mon–Fri | `refresh.py` → `data.json` → deploy |
| `.github/workflows/research.yml` | Saturdays 09:20 UTC | `research.py` → `research.json`, commit, deploy |

The cron window is wide enough to cover the US session under both EST and EDT,
since GitHub cron is UTC and does not shift with daylight saving. `refresh.py`
works out for itself whether the market is actually open and records that in
`data.json`, so out-of-hours runs are cheap no-ops that simply republish the
last close.

## Files

| File | Role |
|---|---|
| `index.html` | the whole dashboard; no build step, no framework |
| `refresh.py` | fetches market data, resolves both signals, writes `data.json` |
| `research.py` | rebuilds the historical evidence tables into `research.json` |
| `deploy.py` | three-step Netlify digest deploy, no `netlify-cli` needed |
| `lprs_signals.py`, `svix_signals.py` | **copies** of the pure decision modules |

### The two signal modules are copies

`lprs_signals.py` and `svix_signals.py` are duplicated here from
`claude_apps/` so that CI is self-contained. They are the source of truth for
the rules; if you change the originals, copy them over or the dashboard will
quietly report the old rule. Nothing else in this repo should hold strategy
logic.

## Why research is a separate job

`research.py` downloads 20+ years of history and rebuilds every table on the
page. It is slow and sample-dependent, so it is deliberately kept out of the
15-minute path: a failure in the historical work must never blank the live
panel. `deploy.py` refuses to publish if `research.json` is missing, so a
half-built site cannot go out.

## Data sources

- Prices and index levels: Yahoo Finance via `yfinance`
- Fear & Greed: the `whit3rabbit/fear-greed-data` daily CSV
- 3-month T-bill: FRED `DTB3`, keyless CSV endpoint

## Secrets

Set as GitHub Actions repository secrets:

- `NETLIFY_AUTH_TOKEN` — a Netlify personal access token
- `NETLIFY_SITE_ID` — the site's API ID

## Running it locally

```bash
pip install -r requirements.txt
python refresh.py          # writes data.json
python research.py         # writes research.json (slow)
python -m http.server 8000 # then open http://localhost:8000
```

To deploy by hand, set both secrets in your shell and run `python deploy.py`.

## A caveat worth keeping in view

Every statistic on the page rests on a small number of independent episodes —
17 for the SVIX gate, not the several hundred overlapping days the day counts
suggest. Overlapping 4-week windows are not independent observations, and the
page reports episode counts alongside day counts for exactly that reason. The
gate's demonstrated value is in the tail, not the average.
