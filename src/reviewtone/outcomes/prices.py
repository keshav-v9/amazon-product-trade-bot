"""Daily adjusted closes (yfinance) and market-model abnormal returns.

AR_t = r_t − (α + β·r_m,t) with r_m = SPY, (α, β) estimated by OLS over the 250 trading days
ending the day before the signal date (skipped if < 120 days are available).
  * CAR[−1,+1] around event day 0 (the earnings announcement, next trading day if after close)
  * drift = Σ AR from the signal date through day 0 + 1
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from reviewtone.config import PATHS, settings


def download_prices(
    tickers: list[str],
    start: str = "2014-01-01",
    end: str | None = None,
    raw_dir: Path | None = None,
) -> pd.DataFrame:
    from reviewtone.outcomes.sec import require_prereg

    require_prereg()
    import yfinance as yf

    raw_dir = raw_dir or PATHS.raw / "yfinance" / date.today().isoformat()
    raw_dir.mkdir(parents=True, exist_ok=True)
    frames = []
    for t in tickers:
        h = yf.Ticker(t).history(start=start, end=end, auto_adjust=True, actions=False)
        if h.empty:
            continue
        h.to_csv(raw_dir / f"{t}.csv")
        frames.append(
            pd.DataFrame(
                {
                    "date": h.index.tz_localize(None).date,
                    "ticker": t,
                    "adj_close": h["Close"].to_numpy(),
                }
            )
        )
    (raw_dir / "_meta.json").write_text(
        json.dumps({"source": "yfinance", "auto_adjust": True, "start": start, "tickers": tickers})
    )
    return pd.concat(frames, ignore_index=True)


def returns_wide(prices: pd.DataFrame) -> pd.DataFrame:
    w = prices.pivot(index="date", columns="ticker", values="adj_close").sort_index()
    w.index = pd.to_datetime(w.index)
    return w.pct_change(fill_method=None)


def market_model(ret: pd.DataFrame, ticker: str, signal_date: date, market: str | None = None):
    p = settings()["prices"]
    market = market or p["market"]
    idx = ret.index
    pos = idx.searchsorted(pd.Timestamp(signal_date))
    est = ret.iloc[max(0, pos - p["beta_window"]) : pos][[ticker, market]].dropna()
    if len(est) < p["beta_min_days"]:
        return None
    beta, alpha = np.polyfit(est[market], est[ticker], 1)
    return float(alpha), float(beta), len(est)


def abnormal(
    ret: pd.DataFrame, ticker: str, alpha: float, beta: float, market: str | None = None
) -> pd.Series:
    market = market or settings()["prices"]["market"]
    return ret[ticker] - (alpha + beta * ret[market])


def event_day0(
    ret_index: pd.DatetimeIndex, announce_date: date, after_close: bool
) -> pd.Timestamp | None:
    pos = ret_index.searchsorted(pd.Timestamp(announce_date))
    if pos < len(ret_index) and ret_index[pos].date() == announce_date and after_close:
        pos += 1
    return ret_index[pos] if pos < len(ret_index) else None


def event_returns(
    ret: pd.DataFrame,
    ticker: str,
    signal_date: date,
    announce_date: date,
    after_close: bool,
    market: str | None = None,
) -> dict:
    out = {"car_m1_p1": np.nan, "drift": np.nan, "beta": np.nan, "est_days": 0, "day0": pd.NaT}
    if ticker not in ret:
        return out
    mm = market_model(ret, ticker, signal_date, market)
    if mm is None:
        return out
    a, b, n = mm
    ar = abnormal(ret, ticker, a, b, market)
    d0 = event_day0(ret.index, announce_date, after_close)
    if d0 is None:
        return out
    i0 = ret.index.get_loc(d0)
    if i0 - 1 < 0 or i0 + 1 >= len(ret.index):
        return out
    window = ar.iloc[i0 - 1 : i0 + 2]
    s = ret.index.searchsorted(pd.Timestamp(signal_date))
    drift = ar.iloc[s : i0 + 2]
    out.update(
        car_m1_p1=float(window.sum()) if window.notna().all() else np.nan,
        drift=float(drift.sum(min_count=1)),
        beta=b,
        est_days=n,
        day0=d0,
    )
    return out
