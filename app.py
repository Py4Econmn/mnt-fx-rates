"""Mongolian bank exchange-rate dashboard.

    streamlit run app.py

Data source:
  * FX_DATA_URL set (env var or Streamlit secret), e.g.
    https://raw.githubusercontent.com/Py4Econmn/mnt-fx-rates/data/
    -> read-only; GitHub Actions does the hourly collection.
  * otherwise -> local ./data folder, and this app collects hourly itself.
"""
from __future__ import annotations

import logging
import os
import sys
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import collector
from sources import BANKS, UB_TZ
from storage import DEFAULT_ROOT, Store

st.set_page_config(page_title="MNT Exchange Rates", page_icon="💱", layout="wide")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

# Fixed color per bank (validated categorical slots 1-4); never re-assigned by filter.
BANK_COLORS = {
    "Golomt Bank": "#257de0",
    "State Bank": "#f47230",
    "TDB": "#00b894",
    "XacBank": "#f2a600",
}
OFFICIAL_COLOR = "#8a8a8a"
RATE_TYPES = {
    "cash_buy": "Cash buy (bank buys from you)",
    "cash_sell": "Cash sell (bank sells to you)",
    "noncash_buy": "Non-cash buy",
    "noncash_sell": "Non-cash sell",
}
MAIN_CCY = ["USD", "EUR", "CNY", "RUB", "JPY", "KRW", "GBP"]


def _data_root() -> str:
    url = os.environ.get("FX_DATA_URL")
    if not url:
        try:
            url = st.secrets.get("FX_DATA_URL")
        except Exception:  # no secrets file
            url = None
    return url or DEFAULT_ROOT


STORE = Store(_data_root())
TTL = 300 if STORE.remote else 60


# ------------------------------------------------------------------ background collector (local mode only)

@st.cache_resource
def start_scheduler() -> threading.Thread:
    """Start the hourly collector once per server process."""
    t = threading.Thread(target=collector.run_forever, kwargs={"store": STORE}, name="fx-collector", daemon=True)
    t.start()
    return t


if not STORE.remote:
    start_scheduler()


# ------------------------------------------------------------------ data access

def _to_ub(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s, utc=True).dt.tz_convert(UB_TZ).dt.tz_localize(None)


@st.cache_data(ttl=TTL, show_spinner="Loading rates…")
def _bank_rates(since_month: str | None) -> pd.DataFrame:
    df = STORE.bank_rates(since_month)
    df["time"] = _to_ub(df["fetched_at"])
    return df.sort_values("fetched_at")


def load_bank_rates(currency: str | None = None, start_utc: str | None = None) -> pd.DataFrame:
    df = _bank_rates(start_utc[:7] if start_utc else None)
    if currency:
        df = df[df["currency"] == currency]
    if start_utc:
        df = df[df["fetched_at"] >= start_utc]
    return df


def load_latest() -> pd.DataFrame:
    """Most recent snapshot per bank (so a bank that failed last hour still shows its last value)."""
    months = STORE.manifest()["months"]
    df = _bank_rates(months[-2] if len(months) >= 2 else None)
    if df.empty:
        return df
    last = df.groupby("bank")["fetched_at"].transform("max")
    return df[df["fetched_at"] == last]


@st.cache_data(ttl=TTL, show_spinner=False)
def _official_all() -> pd.DataFrame:
    df = STORE.official()
    df["rate_date"] = pd.to_datetime(df["rate_date"])
    return df


def load_official(currency: str) -> pd.DataFrame:
    df = _official_all()
    return df[df["currency"] == currency][["rate_date", "rate"]].sort_values("rate_date").reset_index(drop=True)


@st.cache_data(ttl=TTL, show_spinner=False)
def load_log() -> pd.DataFrame:
    df = STORE.fetch_log().sort_values("fetched_at", ascending=False)
    df["ok"] = df["ok"].astype(bool)
    df["error"] = df["error"].fillna("").astype(str)
    df["time"] = _to_ub(df["fetched_at"])
    return df


def available_currencies() -> list[str]:
    cur = load_latest()["currency"].unique().tolist()
    return sorted(cur, key=lambda c: (MAIN_CCY.index(c) if c in MAIN_CCY else 99, c))


def fmt(v, digits=2):
    return "—" if v is None or pd.isna(v) else f"{v:,.{digits}f}"


def style_fig(fig: go.Figure, y_title: str, height: int = 420) -> go.Figure:
    fig.update_layout(
        height=height, margin=dict(l=10, r=10, t=30, b=10),
        hovermode="x unified", plot_bgcolor="white", paper_bgcolor="white",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, title=None),
        yaxis_title=y_title, xaxis_title=None, font=dict(color="#191919"),
    )
    fig.update_xaxes(showgrid=False, linecolor="#d0d0d0", showspikes=True, spikemode="across",
                     spikethickness=1, spikecolor="#999", spikedash="solid")
    fig.update_yaxes(gridcolor="#eeeeee", zeroline=False, tickformat=",.2f")
    return fig


# ------------------------------------------------------------------ sidebar

st.sidebar.title("💱 MNT Exchange Rates")
currencies = available_currencies()
if not currencies:
    if STORE.remote:
        st.info("No data published yet. The hourly GitHub Action has not produced its first snapshot.")
    else:
        st.info("No data yet. The first collection is running in the background. Refresh in a few seconds.")
        if st.button("Fetch now"):
            with st.spinner("Fetching…"):
                collector.collect(force=True, store=STORE)
            st.cache_data.clear(); st.rerun()
    st.stop()

ccy = st.sidebar.selectbox("Currency", currencies, index=currencies.index("USD") if "USD" in currencies else 0)
banks_sel = st.sidebar.multiselect("Banks", list(BANKS), default=list(BANKS))

st.sidebar.divider()
log_df = load_log()
if not log_df.empty:
    st.sidebar.caption(f"Last update: **{log_df['time'].max():%Y-%m-%d %H:%M}** (Ulaanbaatar time)")
    if STORE.remote:
        st.sidebar.caption("Updated hourly by GitHub Actions")
    else:
        nxt = datetime.now(UB_TZ) + timedelta(seconds=collector.seconds_to_next_hour())
        st.sidebar.caption(f"Next scheduled: {nxt:%H:%M}")
    last = log_df[log_df["fetched_at"] == log_df["fetched_at"].max()]
    for _, r in last.iterrows():
        st.sidebar.caption(f"{'✅' if r.ok else '❌'} {r.source}" + ("" if r.ok else f" — {r.error[:80]}"))
if STORE.remote:
    if st.sidebar.button("🔄 Reload data", help="Pull the latest published data from GitHub"):
        st.cache_data.clear(); st.rerun()
elif st.sidebar.button("🔄 Fetch now", help="Collect rates immediately, outside the hourly schedule"):
    with st.spinner("Fetching from all banks…"):
        collector.collect(force=True, store=STORE)
    st.cache_data.clear()
    st.rerun()
st.sidebar.caption("Khan Bank is not included: its rate API blocks automated access with a CAPTCHA.")

# ------------------------------------------------------------------ header + KPIs

st.title(f"{ccy} / MNT")
latest = load_latest()
cur = latest[(latest["currency"] == ccy) & (latest["bank"].isin(banks_sel))].copy()
off = load_official(ccy)

c1, c2, c3, c4 = st.columns(4)
if len(off) >= 2:
    c1.metric(f"Mongolbank official · {off['rate_date'].iloc[-1]:%b %d}", fmt(off["rate"].iloc[-1]),
              f"{off['rate'].iloc[-1] - off['rate'].iloc[-2]:+,.2f} vs prev. day", delta_color="off")
elif len(off) == 1:
    c1.metric("Mongolbank official", fmt(off["rate"].iloc[-1]))
else:
    c1.metric("Mongolbank official", "—")


def best(col, fn):
    s = cur.dropna(subset=[col])
    if s.empty:
        return "—", None
    v = s[col].max() if fn == "max" else s[col].min()
    return fmt(v), ", ".join(sorted(s.loc[s[col] == v, "bank"]))  # list every bank tied at the best rate


v, b = best("cash_buy", "max")
c2.metric("Best to SELL cash to a bank", v, b, delta_color="off", help="Highest cash buy rate")
v, b = best("cash_sell", "min")
c3.metric("Best to BUY cash from a bank", v, b, delta_color="off", help="Lowest cash sell rate")
v, b = best("noncash_sell", "min")
c4.metric("Best non-cash buy (transfer)", v, b, delta_color="off", help="Lowest non-cash sell rate")

tab_now, tab_hist, tab_off, tab_data, tab_log = st.tabs(
    ["📋 Latest rates", "📈 Bank history", "🏛️ Mongolbank official", "🗂️ Data & download", "🩺 Fetch log"])

# ------------------------------------------------------------------ latest
with tab_now:
    st.subheader(f"{ccy}: bank comparison")
    if cur.empty:
        st.warning("No rates for this currency from the selected banks.")
    else:
        t = cur[["bank", "official", "cash_buy", "cash_sell", "noncash_buy", "noncash_sell", "time"]].copy()
        t["cash_spread"] = t["cash_sell"] - t["cash_buy"]
        t = t.sort_values("cash_sell")
        st.dataframe(t, hide_index=True, use_container_width=True, column_config={
            "bank": "Bank", "time": st.column_config.DatetimeColumn("Updated", format="YYYY-MM-DD HH:mm"),
            **{k: st.column_config.NumberColumn(lbl, format="%.2f") for k, lbl in
               [("official", "Mongolbank"), ("cash_buy", "Cash buy"), ("cash_sell", "Cash sell"),
                ("noncash_buy", "Non-cash buy"), ("noncash_sell", "Non-cash sell"), ("cash_spread", "Cash spread")]},
        })
        # buy/sell range per bank, ordered by cash sell
        fig = go.Figure()
        for _, r in t.iterrows():
            color = BANK_COLORS.get(r["bank"], "#666")
            fig.add_trace(go.Scatter(
                x=[r["cash_buy"], r["cash_sell"]], y=[r["bank"], r["bank"]], mode="lines+markers",
                line=dict(color=color, width=2), marker=dict(size=10, color=color, line=dict(color="white", width=2)),
                showlegend=False, hovertemplate="%{y}: %{x:,.2f}<extra></extra>"))
        if len(off):
            fig.add_vline(x=off["rate"].iloc[-1], line=dict(color=OFFICIAL_COLOR, dash="dash", width=1),
                          annotation_text="Mongolbank", annotation_position="top")
        style_fig(fig, "", height=60 + 50 * len(t))
        fig.update_layout(hovermode="closest", xaxis_title="Cash buy ← → Cash sell (MNT)")
        fig.update_xaxes(showgrid=True, gridcolor="#eeeeee", tickformat=",.2f", showspikes=False)
        fig.update_yaxes(showgrid=False, tickformat=None)
        st.plotly_chart(fig, use_container_width=True)

    st.subheader("All currencies, by bank")
    b = st.selectbox("Bank", banks_sel or list(BANKS), key="bank_all")
    t = latest[latest["bank"] == b][["currency", "official", "cash_buy", "cash_sell", "noncash_buy", "noncash_sell"]]
    t = t.sort_values("currency", key=lambda s: s.map(lambda c: (MAIN_CCY.index(c) if c in MAIN_CCY else 99, c)))
    st.dataframe(t, hide_index=True, use_container_width=True)

# ------------------------------------------------------------------ history
with tab_hist:
    f1, f2, f3 = st.columns([2, 2, 3])
    rtype = f1.selectbox("Rate type", list(RATE_TYPES), format_func=RATE_TYPES.get, index=1)
    rng = f2.radio("Range", ["24h", "7d", "30d", "90d", "1y", "All"], index=2, horizontal=True)
    days = {"24h": 1, "7d": 7, "30d": 30, "90d": 90, "1y": 365}.get(rng)
    start = (datetime.utcnow() - timedelta(days=days)).isoformat() if days else None
    h = load_bank_rates(ccy, start)
    h = h[h["bank"].isin(banks_sel)]
    show_off = f3.checkbox("Show Mongolbank official rate", value=True)

    if h.empty:
        st.info("No history for this selection yet: data builds up with each hourly fetch.")
    else:
        if h["fetched_at"].nunique() < 2:
            st.caption("Only one snapshot so far. Lines appear as hourly data accumulates.")
        fig = go.Figure()
        for bank in BANKS:
            s = h[h["bank"] == bank]
            if s.empty:
                continue
            fig.add_trace(go.Scatter(x=s["time"], y=s[rtype], name=bank, mode="lines+markers" if len(s) < 50 else "lines",
                                     line=dict(color=BANK_COLORS[bank], width=2, shape="hv"), marker=dict(size=8),
                                     hovertemplate="%{y:,.2f}"))
        if show_off:
            o = h.groupby("time", as_index=False)["official"].median()
            fig.add_trace(go.Scatter(x=o["time"], y=o["official"], name="Mongolbank", mode="lines",
                                     line=dict(color=OFFICIAL_COLOR, width=2, dash="dash", shape="hv"),
                                     hovertemplate="%{y:,.2f}"))
        st.plotly_chart(style_fig(fig, f"MNT per 1 {ccy}"), use_container_width=True)
        with st.expander("Table view"):
            pv = h.pivot_table(index="time", columns="bank", values=rtype).sort_index(ascending=False)
            st.dataframe(pv, use_container_width=True)

# ------------------------------------------------------------------ official
with tab_off:
    if off.empty:
        st.info("No official rates for this currency.")
    else:
        lo, hi = off["rate_date"].min().date(), off["rate_date"].max().date()
        default_start = max(lo, hi - timedelta(days=365))
        d = st.slider("Period", min_value=lo, max_value=hi, value=(default_start, hi), format="YYYY-MM-DD")
        o = off[(off["rate_date"].dt.date >= d[0]) & (off["rate_date"].dt.date <= d[1])]
        fig = go.Figure(go.Scatter(x=o["rate_date"], y=o["rate"], name="Mongolbank", mode="lines",
                                   line=dict(color=BANK_COLORS["Golomt Bank"], width=2),
                                   hovertemplate="%{y:,.2f}<extra></extra>"))
        fig.update_layout(showlegend=False)
        st.plotly_chart(style_fig(fig, f"MNT per 1 {ccy}"), use_container_width=True)
        if len(o) > 1:
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Period change", fmt(o["rate"].iloc[-1] - o["rate"].iloc[0]),
                      f"{(o['rate'].iloc[-1] / o['rate'].iloc[0] - 1) * 100:+.2f}%", delta_color="off")
            m2.metric("High", fmt(o["rate"].max()), f"{o.loc[o['rate'].idxmax(), 'rate_date']:%Y-%m-%d}", delta_color="off")
            m3.metric("Low", fmt(o["rate"].min()), f"{o.loc[o['rate'].idxmin(), 'rate_date']:%Y-%m-%d}", delta_color="off")
            m4.metric("Average", fmt(o["rate"].mean()))
        st.caption("Source: Bank of Mongolia (mongolbank.mn), daily official rates since 2001.")

# ------------------------------------------------------------------ data
with tab_data:
    st.subheader("Hourly bank snapshots")
    d1, d2, d3 = st.columns(3)
    today = datetime.now(UB_TZ).date()
    dr = d1.date_input("Dates (Ulaanbaatar)", value=(today - timedelta(days=7), today))
    ccys = d2.multiselect("Currencies", currencies, default=[ccy])
    bks = d3.multiselect("Banks", list(BANKS), default=banks_sel, key="data_banks")
    allr = load_bank_rates(start_utc=(datetime(dr[0].year, dr[0].month, dr[0].day) - timedelta(days=1)).isoformat() if isinstance(dr, tuple) and len(dr) == 2 else None)
    if isinstance(dr, tuple) and len(dr) == 2:
        allr = allr[(allr["time"].dt.date >= dr[0]) & (allr["time"].dt.date <= dr[1])]
    if ccys:
        allr = allr[allr["currency"].isin(ccys)]
    if bks:
        allr = allr[allr["bank"].isin(bks)]
    out = allr[["time", "bank", "currency", "official", "cash_buy", "cash_sell", "noncash_buy", "noncash_sell"]] \
        .sort_values(["time", "bank", "currency"], ascending=[False, True, True])
    st.caption(f"{len(out):,} rows")
    st.dataframe(out, hide_index=True, use_container_width=True,
                 column_config={"time": st.column_config.DatetimeColumn("Time (UB)", format="YYYY-MM-DD HH:mm")})
    st.download_button("⬇️ Download CSV", out.to_csv(index=False).encode("utf-8-sig"),
                       file_name=f"bank_rates_{date.today():%Y%m%d}.csv", mime="text/csv")

    st.subheader("Mongolbank official daily rates")
    o = off.rename(columns={"rate_date": "date"}).sort_values("date", ascending=False)
    st.download_button(f"⬇️ Download {ccy} official history CSV", o.to_csv(index=False).encode("utf-8-sig"),
                       file_name=f"mongolbank_{ccy}.csv", mime="text/csv")

# ------------------------------------------------------------------ log
with tab_log:
    st.caption("One row per source per hourly run. Failures keep the previous values visible in the dashboard.")
    st.dataframe(log_df[["time", "source", "ok", "rows", "error"]], hide_index=True, use_container_width=True,
                 column_config={"time": st.column_config.DatetimeColumn("Time (UB)", format="YYYY-MM-DD HH:mm"),
                                "ok": st.column_config.CheckboxColumn("OK")})
