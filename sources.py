"""Fetchers for Mongolian exchange-rate sources.

Each bank fetcher returns a list of dicts with keys:
    currency, official, cash_buy, cash_sell, noncash_buy, noncash_sell
Rates are MNT per 1 unit of foreign currency. Missing values are None.

Khan Bank is not included: its rate API sits behind a bot CAPTCHA.
"""
from __future__ import annotations

import io
import json
import re
from datetime import datetime, timedelta, timezone

import pandas as pd
import requests

UB_TZ = timezone(timedelta(hours=8))  # Asia/Ulaanbaatar, no DST
HEADERS = {"User-Agent": "Mozilla/5.0 (fx-dashboard)"}
TIMEOUT = 30


def _num(v):
    """Parse '3,615.83' / 3615.83 / '' / 0 -> float or None (0 treated as missing)."""
    if v is None:
        return None
    if isinstance(v, str):
        v = v.replace(",", "").strip()
        if not v or v == "-":
            return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f > 0 else None


def _row(cur, official, cash_buy, cash_sell, noncash_buy, noncash_sell):
    return {
        "currency": str(cur).strip().upper(),
        "official": _num(official),
        "cash_buy": _num(cash_buy),
        "cash_sell": _num(cash_sell),
        "noncash_buy": _num(noncash_buy),
        "noncash_sell": _num(noncash_sell),
    }


# ---------------------------------------------------------------- banks

def fetch_golomt() -> list[dict]:
    today = datetime.now(UB_TZ).strftime("%Y%m%d")
    r = requests.get(f"https://www.golomtbank.com/api/exchange?date={today}",
                     headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()
    out = []
    for code, d in (r.json().get("result") or {}).items():
        if not isinstance(d, dict) or "cash_buy" not in d:
            continue
        g = lambda k: (d.get(k) or {}).get("cvalue")  # noqa: E731  cvalue = current rate
        out.append(_row(d.get("fixcurcode") or code, g("mongolbank"), g("cash_buy"),
                        g("cash_sell"), g("non_cash_buy"), g("non_cash_sell")))
    return out


def fetch_statebank() -> list[dict]:
    r = requests.get("https://www.statebank.mn/back/api/fetchrate", headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()
    return [
        _row(d["curCode"], d.get("mnBankSale"), d.get("cashBuy"), d.get("cashSale"),
             d.get("nonCashBuy"), d.get("nonCashSale"))
        for d in r.json()
        if d.get("curCode") and d["curCode"] != "MNT"
    ]


def fetch_tdb() -> list[dict]:
    r = requests.get("https://www.tdbm.mn/en/exchange-rates", headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()
    for t in pd.read_html(io.StringIO(r.text), header=None):
        if t.shape[1] < 8 or not t.astype(str).apply(lambda c: c.str.contains("Mongol Bank")).any().any():
            continue
        out = []
        for _, row in t.iterrows():
            code = str(row.iloc[1]).strip()
            if re.fullmatch(r"[A-Z]{3}", code):
                # cols: 3 Mongol Bank, 4 non-cash buy, 5 non-cash sell, 6 cash buy, 7 cash sell
                out.append(_row(code, row.iloc[3], row.iloc[6], row.iloc[7], row.iloc[4], row.iloc[5]))
        return out
    raise ValueError("TDB rate table not found on page")


def fetch_xacbank() -> list[dict]:
    r = requests.get("https://www.xacbank.mn/calculator/rates", headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()
    # Next.js streams page data as JSON string chunks: self.__next_f.push([1,"..."])
    chunks = []
    for m in re.finditer(r"self\.__next_f\.push\((\[.*?\])\)</script>", r.text, re.S):
        try:
            arr = json.loads(m.group(1))
        except json.JSONDecodeError:
            continue
        if len(arr) > 1 and isinstance(arr[1], str):
            chunks.append(arr[1])
    payload = "".join(chunks)
    i = payload.find('"currencies":[')
    if i < 0:
        raise ValueError("XacBank currencies payload not found")
    data, _ = json.JSONDecoder().raw_decode(payload, i + len('"currencies":'))
    return [
        _row(d["code"], d.get("alban"), d.get("buyCash"), d.get("sellCash"), d.get("buy"), d.get("sell"))
        for d in data if d.get("code")
    ]


BANKS = {
    "Golomt Bank": fetch_golomt,
    "State Bank": fetch_statebank,
    "TDB": fetch_tdb,
    "XacBank": fetch_xacbank,
}


# ---------------------------------------------------------------- central bank

def fetch_mongolbank_official() -> list[dict]:
    """Official daily rates from the Bank of Mongolia.

    The endpoint ignores the date range and returns the full history (2001→today).
    Returns rows {rate_date: 'YYYY-MM-DD', currency, rate}.
    """
    today = datetime.now(UB_TZ).strftime("%Y-%m-%d")
    r = requests.post("https://www.mongolbank.mn/en/currency-rate-movement/data",
                      headers=HEADERS, data={"startDate": today, "endDate": today}, timeout=90)
    r.raise_for_status()
    j = r.json()
    if not j.get("success"):
        raise ValueError("Mongolbank returned success=false")
    out = []
    for d in j.get("data") or []:
        date = d.get("RATE_DATE")
        if not date:
            continue
        for k, v in d.items():
            if k != "RATE_DATE" and (rate := _num(v)) is not None:
                out.append({"rate_date": date[:10], "currency": k.upper(), "rate": rate})
    return out
