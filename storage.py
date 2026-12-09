"""CSV storage: plain text, so hourly commits to git stay small.

Layout (under the data root):
    manifest.json               {"months": [...], "last_update": "...UTC ISO"}
    bank_rates/YYYY-MM.csv      one row per run x bank x currency (append-only)
    official_rates.csv          Mongolbank daily rates, wide: rate_date + one column per currency
    fetch_log/YYYY-MM.csv       one row per run x source

The root is either a local folder (read/write) or an http(s) URL such as
https://raw.githubusercontent.com/<user>/<repo>/data/ (read-only).
"""
from __future__ import annotations

import io
import json
import os
from pathlib import Path

import pandas as pd
import requests

BANK_COLS = ["fetched_at", "bank", "currency", "official", "cash_buy", "cash_sell", "noncash_buy", "noncash_sell"]
LOG_COLS = ["fetched_at", "source", "ok", "rows", "error"]
DEFAULT_ROOT = os.environ.get("FX_DATA_DIR", str(Path(__file__).parent / "data"))


class Store:
    def __init__(self, root: str | os.PathLike = DEFAULT_ROOT):
        root = str(root)
        self.remote = root.startswith(("http://", "https://"))
        self.root = root.rstrip("/") + "/" if self.remote else Path(root)

    # ------------------------------------------------------------ low level
    def _read_text(self, rel: str) -> str | None:
        if self.remote:
            r = requests.get(self.root + rel, timeout=60)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.content.decode("utf-8-sig")
        p = self.root / rel
        return p.read_text(encoding="utf-8-sig") if p.exists() else None

    def _read_csv(self, rel: str, cols: list[str] | None = None) -> pd.DataFrame:
        txt = self._read_text(rel)
        if not txt:
            return pd.DataFrame(columns=cols)
        return pd.read_csv(io.StringIO(txt))

    def _path(self, rel: str) -> Path:
        if self.remote:
            raise PermissionError("Remote store is read-only")
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def _append(self, rel: str, df: pd.DataFrame) -> None:
        p = self._path(rel)
        df.to_csv(p, mode="a", header=not p.exists(), index=False, lineterminator="\n")

    # ------------------------------------------------------------ manifest
    def manifest(self) -> dict:
        txt = self._read_text("manifest.json")
        return json.loads(txt) if txt else {"months": [], "last_update": None}

    def _save_manifest(self, m: dict) -> None:
        self._path("manifest.json").write_text(json.dumps(m, indent=1) + "\n", encoding="utf-8")

    # ------------------------------------------------------------ write
    def save_run(self, ts: str, bank_rows: list[dict], official_rows: list[dict], log_rows: list[dict]) -> None:
        month = ts[:7]
        if bank_rows:
            self._append(f"bank_rates/{month}.csv", pd.DataFrame(bank_rows, columns=BANK_COLS))
        if official_rows:
            self._upsert_official(official_rows)
        self._append(f"fetch_log/{month}.csv", pd.DataFrame(log_rows, columns=LOG_COLS))
        m = self.manifest()
        m["months"] = sorted(set(m["months"]) | {month})
        m["last_update"] = ts
        self._save_manifest(m)

    def _upsert_official(self, rows: list[dict]) -> None:
        new = pd.DataFrame(rows).pivot_table(index="rate_date", columns="currency", values="rate", aggfunc="last")
        p = self._path("official_rates.csv")
        old_txt = p.read_text(encoding="utf-8") if p.exists() else ""
        if old_txt:
            old = pd.read_csv(io.StringIO(old_txt), index_col="rate_date")
            new = new.combine_first(old)  # new values win, old history kept
        new = new.sort_index()
        new = new[sorted(new.columns)]
        new.index.name = "rate_date"
        txt = new.to_csv(lineterminator="\n")
        if txt != old_txt:  # avoid no-op rewrites (and empty git commits)
            p.write_text(txt, encoding="utf-8")

    # ------------------------------------------------------------ read
    def last_run(self) -> str | None:
        return self.manifest().get("last_update")

    def bank_rates(self, since_month: str | None = None) -> pd.DataFrame:
        months = [m for m in self.manifest()["months"] if not since_month or m >= since_month]
        parts = [self._read_csv(f"bank_rates/{m}.csv", BANK_COLS) for m in months]
        parts = [p for p in parts if not p.empty]
        return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=BANK_COLS)

    def official(self) -> pd.DataFrame:
        """Long format: rate_date, currency, rate."""
        w = self._read_csv("official_rates.csv")
        if w.empty:
            return pd.DataFrame(columns=["rate_date", "currency", "rate"])
        return w.melt(id_vars="rate_date", var_name="currency", value_name="rate").dropna()

    def fetch_log(self, months: int = 2) -> pd.DataFrame:
        ms = self.manifest()["months"][-months:]
        parts = [self._read_csv(f"fetch_log/{m}.csv", LOG_COLS) for m in ms]
        parts = [p for p in parts if not p.empty]
        return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=LOG_COLS)
