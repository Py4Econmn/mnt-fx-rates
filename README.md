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

1. **Sign in.** Go to https://share.streamlit.io and click **Continue with GitHub**. Sign in as **Py4Econmn**, the account that owns the repo, and authorize Streamlit. (If the browser is signed in to another GitHub account, sign out of github.com first or use a private window.)
2. **New app.** Click **Create app**, then **Yup, I have an app** (deploy from GitHub).
3. **Form:**

   | Field | Value |
   |---|---|
   | Repository | `Py4Econmn/mnt-fx-rates` |
   | Branch | `main` |
   | Main file path | `app.py` |
   | App URL | optional, e.g. `mnt-fx-rates` (gives `mnt-fx-rates.streamlit.app`) |

4. **Advanced settings.** Set Python version to **3.11**. Under **Secrets**, paste:
   ```toml
   FX_DATA_URL = "https://raw.githubusercontent.com/Py4Econmn/mnt-fx-rates/data/"
   ```
   Click **Save**.
5. **Deploy.** The first build takes about 2–5 minutes. When it works, the sidebar says *"Updated hourly by GitHub Actions"* and shows ✅ next to each source.

After deployment:
- Apps with no visitors go to sleep. The next visitor clicks **"Yes, get this app back up!"** and it wakes in about 30 seconds. Data isn't affected, because GitHub Actions collects it, not the app.
- Pushing to `main` redeploys the app. The hourly data commits go to the `data` branch, so they don't trigger redeploys.
- To change the secret later: open the app → **Manage app** (bottom right) or **⋮** → **Settings** → **Secrets**.

Troubleshooting:
- **Repo not listed, or "Repository not found":** you're signed in to Streamlit with the wrong GitHub account. Sign out of both and sign in as Py4Econmn.
- **The app shows "Fetch now" instead of "Reload data":** the `FX_DATA_URL` secret is missing or misspelled.
- **The build fails:** open **Manage app** to see the build log.

## Keeping it running

- `main` must stay the default branch. GitHub runs scheduled workflows only from the default branch.
- Under Settings → Actions → **Workflow permissions**, keep **Read and write** on, or the workflow can't commit the data.
- GitHub may pause scheduled workflows after 60 days with no repo activity. If collection stops, re-enable it in the **Actions** tab.
- When a source breaks, it shows ❌ in the app sidebar and in the **Fetch log** tab, and the other sources keep being saved. Fix that source's function in `sources.py`.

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
