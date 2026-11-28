"""Earnings announcement dates from the EDGAR filing index.

Primary source: 8-K filings whose `items` include 2.02 (Results of Operations). For 20-F filers,
6-K filings whose primary document description mentions results. Fallback: the 10-Q/10-K filing
itself. Each announcement is attached to the latest fiscal quarter that ended before it (within
120 days). Event day 0 is the acceptance date, moved to the next trading day when accepted at or
after 16:00 New York time (EDGAR's acceptanceDateTime is Eastern time despite the 'Z').
"""

from __future__ import annotations

from datetime import time as dtime

import pandas as pd

EARNINGS_COLUMNS = [
    "ticker",
    "quarter_key",
    "period_end",
    "announce_datetime",
    "announce_date",
    "after_close",
    "source_form",
    "accession",
    "source",
]


def earnings_dates(filings: pd.DataFrame, calendar, ticker: str) -> pd.DataFrame:
    f = filings.copy()
    f["items"] = f.get("items", "").fillna("").astype(str)
    desc = (
        f.get("primaryDocDescription", pd.Series("", index=f.index))
        .fillna("")
        .astype(str)
        .str.lower()
    )
    is_802 = (f["form"] == "8-K") & f["items"].str.contains(r"\b2\.02\b")
    is_6k = (f["form"] == "6-K") & desc.str.contains("result|earnings|financial statements")
    is_periodic = f["form"].isin(["10-Q", "10-K", "20-F"])
    rows = []
    for _, r in f[is_802 | is_6k | is_periodic].iterrows():
        acc = r.get("acceptanceDateTime")
        ts = pd.Timestamp(acc).tz_localize(None) if pd.notna(acc) else pd.Timestamp(r["filingDate"])
        prior = [
            q
            for q in calendar.quarters
            if q.period_end < ts.date() and (ts.date() - q.period_end).days <= 120
        ]
        if not prior:
            continue
        q = prior[-1]
        src = (
            "8-K 2.02"
            if r["form"] == "8-K"
            else ("6-K results" if r["form"] == "6-K" else "periodic filing")
        )
        rows.append(
            {
                "ticker": ticker,
                "quarter_key": q.key,
                "period_end": q.period_end,
                "announce_datetime": ts,
                "announce_date": ts.date(),
                "after_close": ts.time() >= dtime(16, 0),
                "source_form": r["form"],
                "accession": r["accessionNumber"],
                "source": src,
            }
        )
    df = pd.DataFrame(rows, columns=EARNINGS_COLUMNS)
    if df.empty:
        return df
    pri = df["source"].map({"8-K 2.02": 0, "6-K results": 1, "periodic filing": 2})
    df = df.assign(_p=pri).sort_values(["quarter_key", "_p", "announce_datetime"])
    return df.drop_duplicates("quarter_key").drop(columns="_p").reset_index(drop=True)
