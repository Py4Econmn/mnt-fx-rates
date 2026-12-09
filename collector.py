"""Hourly collector.

    python collector.py --once     # collect now (if not already collected in the last 50 min)
    python collector.py --force    # collect now regardless
    python collector.py --loop     # run forever, collecting at the top of every hour
    python collector.py --force --data-dir path/to/data   # write somewhere else

On GitHub this runs from .github/workflows/collect.yml every hour and commits
the CSVs to the `data` branch. Locally, the Streamlit app starts the loop in a
background thread, unless it is reading a remote (GitHub) data source.
"""
from __future__ import annotations

import argparse
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import sources
from storage import DEFAULT_ROOT, Store

log = logging.getLogger("fx.collector")
MIN_GAP = timedelta(minutes=50)


def collect(force: bool = False, store: Store | None = None) -> dict | None:
    """Fetch every source once and store results. Returns {source: (ok, rows, error)} or None if skipped."""
    store = store or Store()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    last = store.last_run()
    if not force and last and now - datetime.fromisoformat(last) < MIN_GAP:
        log.info("Skipped: last run at %s is less than %s ago", last, MIN_GAP)
        return None
    ts = now.isoformat()

    jobs = dict(sources.BANKS)
    jobs["Mongolbank"] = sources.fetch_mongolbank_official
    results: dict[str, tuple[bool, int, str | None]] = {}
    data: dict[str, list[dict]] = {}

    with ThreadPoolExecutor(max_workers=len(jobs)) as ex:
        futs = {name: ex.submit(fn) for name, fn in jobs.items()}
        for name, fut in futs.items():
            try:
                data[name] = fut.result()
                if not data[name]:
                    raise ValueError("no rates parsed")
                results[name] = (True, len(data[name]), None)
            except Exception as e:  # one broken source must not stop the others
                data.pop(name, None)
                results[name] = (False, 0, f"{type(e).__name__}: {e}"[:300])
                log.warning("%s failed: %s", name, e)

    official = data.pop("Mongolbank", [])
    bank_rows = [{"fetched_at": ts, "bank": bank, **r} for bank, rows in data.items() for r in rows]
    log_rows = [{"fetched_at": ts, "source": s, "ok": int(ok), "rows": n, "error": err or ""}
                for s, (ok, n, err) in results.items()]
    store.save_run(ts, bank_rows, official, log_rows)

    log.info("Collected at %s: %s", ts, {k: v[1] if v[0] else "FAILED" for k, v in results.items()})
    return results


def seconds_to_next_hour() -> float:
    now = datetime.now(timezone.utc)
    nxt = (now + timedelta(hours=1)).replace(minute=0, second=5, microsecond=0)
    return (nxt - now).total_seconds()


def run_forever(stop_event=None, store: Store | None = None) -> None:
    """Collect now (if due), then at the top of every hour."""
    while True:
        try:
            collect(store=store)
        except Exception:
            log.exception("Collection run crashed")
        wait = seconds_to_next_hour()
        if stop_event is not None:
            if stop_event.wait(wait):
                return
        else:
            time.sleep(wait)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--once", action="store_true", help="collect once if due (default)")
    g.add_argument("--force", action="store_true", help="collect once even if a run happened recently")
    g.add_argument("--loop", action="store_true", help="collect every hour forever")
    p.add_argument("--data-dir", default=DEFAULT_ROOT, help="data folder (default: ./data or $FX_DATA_DIR)")
    p.add_argument("--strict", action="store_true", help="exit 1 if every source failed")
    a = p.parse_args()
    st = Store(a.data_dir)
    if a.loop:
        run_forever(store=st)
    else:
        res = collect(force=a.force, store=st)
        if res:
            for s, (ok, n, err) in res.items():
                print(f"{s:12s} {'OK' if ok else 'FAIL':4s} {n:6d} {err or ''}")
            if a.strict and not any(ok for ok, _, _ in res.values()):
                raise SystemExit(1)
