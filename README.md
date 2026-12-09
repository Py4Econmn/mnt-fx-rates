# MNT exchange-rate dashboard

A Streamlit dashboard of Mongolian bank exchange rates. It collects rates every hour and keeps the full history.

## How it runs

```
GitHub Actions (hourly) ──► collector.py ──► commits CSVs to the `data` branch
                                                      │
Streamlit Community Cloud ──► app.py ──► reads raw.githubusercontent.com/<user>/<repo>/data/
```

- `main` branch: the code.
- `data` branch: the collected data, one commit per hourly run. Anyone can browse or download it.

Scheduled runs on GitHub can be several minutes late.

## Sources

| Source | What is collected | How |
|---|---|---|
| Bank of Mongolia | Official daily rates, about 38 currencies, back to 2001 | JSON endpoint |
| Golomt Bank | Cash and non-cash buy and sell | JSON API |
| State Bank | Cash and non-cash buy and sell | JSON API |
| TDB | Cash and non-cash buy and sell | HTML table |
| XacBank | Cash and non-cash buy and sell | Data embedded in the Next.js page |

Khan Bank is not included because its rate API blocks automated access with a CAPTCHA.

*Buy* is the rate the bank pays when it buys foreign currency from you. *Sell* is the rate the bank charges when it sells foreign currency to you.

## Deploy on Streamlit Community Cloud

1. Go to https://share.streamlit.io and sign in with GitHub.
2. Click **Create app**, then choose this repo, branch `main` and file `app.py`.
3. Under **Advanced settings → Secrets**, add:
   ```toml
   FX_DATA_URL = "https://raw.githubusercontent.com/Py4Econmn/mnt-fx-rates/data/"
   ```
4. Click **Deploy**.

## Run locally

```bash
pip install -r requirements.txt
streamlit run app.py
```

If `FX_DATA_URL` is not set, the app stores data in `./data` and collects every hour on its own in a background thread. If it is set, the app only reads the published GitHub data.

```bash
python collector.py --once      # one run, if the last run was more than 50 minutes ago
python collector.py --force     # one run now
python collector.py --loop      # hourly, forever
```

## Data files (`data` branch)

- `bank_rates/YYYY-MM.csv`: one row per run, bank and currency. Columns: `fetched_at` (UTC), `official`, `cash_buy`, `cash_sell`, `noncash_buy`, `noncash_sell`.
- `official_rates.csv`: Mongolbank daily rates, with one column per currency.
- `fetch_log/YYYY-MM.csv`: whether each source succeeded on each run, and the error if it failed.
- `manifest.json`: the list of months with data, and the time of the last update.

## Files

- `sources.py`: one fetch function per source. If a bank changes its website, fix that bank's function here.
- `collector.py`: runs every fetcher in parallel and stores the results. A failing bank is logged and the other banks are still saved.
- `storage.py`: reads and writes the CSV files, from a local folder or a URL.
- `app.py`: the dashboard.
- `.github/workflows/collect.yml`: the hourly collection job.
