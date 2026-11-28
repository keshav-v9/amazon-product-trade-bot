"""Phase 5: quarterly tone aggregation, baseline, delta and eligibility.

All three tone measures go through the same code path:
  * ``llm``   - the rubric score (−2..+2) from the chosen scorer
  * ``stars`` - star rating − 3 (1★ → −2 … 5★ → +2)
  * ``vader`` - 2 × VADER compound (so it lives on the same −2..+2 scale as θ)
Each is averaged over the *same* sampled reviews that the LLM classified as product reviews, so
differences between measures reflect the measure, not the sample (PREREGISTRATION.md §3).

Baseline / delta / eligibility (pre-registered):
  baseline_t  = equal-weighted mean of the quarterly means of quarters t-1..t-4 (calendar-adjacent
                fiscal quarters; a missing quarter makes the baseline undefined)
  delta_t     = mean_tone_t − baseline_t;  negative swing ⇔ delta_t ≤ −θ
  eligible_t  = n_product_reviews ≥ min_n in t and in each of t-1..t-4, and t is complete
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date

import numpy as np
import pandas as pd

from reviewtone.config import settings
from reviewtone.fiscal import FiscalCalendar
from reviewtone.schemas import TAGS

EPS = 1e-9
MEASURES = ("llm", "stars", "vader")


def assign_quarters(
    df: pd.DataFrame, calendars: dict[str, FiscalCalendar], date_col: str = "review_date"
) -> pd.DataFrame:
    """Add fiscal_year, fiscal_quarter, quarter_key, quarter_label, period_start, period_end, q_index
    (vectorised: one searchsorted over quarter ends per company)."""
    out = df.copy()
    dates = pd.to_datetime(out[date_col]).to_numpy(dtype="datetime64[D]")
    pos = np.full(len(out), -1)
    tick = out["ticker"].to_numpy()
    tables = {}
    for t in pd.unique(tick):
        qs = calendars[t].quarters
        ends = np.array([q.period_end for q in qs], dtype="datetime64[D]")
        m = tick == t
        i = np.searchsorted(ends, dates[m], side="left")
        if (i >= len(qs)).any() or (dates[m] < np.datetime64(qs[0].period_start)).any():
            raise ValueError(f"{t}: review dates outside the fiscal calendar")
        pos[m] = i
        tables[t] = qs
    fy = np.empty(len(out), dtype=int)
    fq = np.empty(len(out), dtype=int)
    ps = np.empty(len(out), dtype=object)
    pe = np.empty(len(out), dtype=object)
    for t, qs in tables.items():
        m = tick == t
        idx = pos[m]
        fy[m] = np.array([q.fiscal_year for q in qs])[idx]
        fq[m] = np.array([q.fiscal_quarter for q in qs])[idx]
        ps[m] = np.array([q.period_start for q in qs], dtype=object)[idx]
        pe[m] = np.array([q.period_end for q in qs], dtype=object)[idx]
    out["fiscal_year"] = fy
    out["fiscal_quarter"] = fq
    out["quarter_key"] = [f"{y}Q{q}" for y, q in zip(fy, fq, strict=True)]
    out["quarter_label"] = [f"FY{y % 100:02d} Q{q}" for y, q in zip(fy, fq, strict=True)]
    out["period_start"] = ps
    out["period_end"] = pe
    out["q_index"] = fy * 4 + fq - 1
    return out


def _stats(g: pd.DataFrame, tone_col: str) -> pd.Series:
    prod = g.loc[g["is_product_review"].astype(bool)]
    tones = prod[tone_col].dropna().astype(float)
    n = len(tones)
    row = {
        "n_records": len(g),
        "n_product_reviews": n,
        "n_seller_only": int((~g["is_product_review"].astype(bool)).sum()),
        "mean_tone": tones.mean() if n else np.nan,
        "median_tone": tones.median() if n else np.nan,
        "sd_tone": tones.std(ddof=1) if n > 1 else np.nan,
        "se_tone": tones.std(ddof=1) / np.sqrt(n) if n > 1 else np.nan,
        "pct_negative": (tones <= -1 + EPS).mean() if n else np.nan,
        "mean_stars": prod["rating"].astype(float).mean() if n else np.nan,
    }
    if "tags" in g:
        tag_lists = prod["tags"].fillna("").astype(str).str.split(";")
        for tag in TAGS:
            row[f"share_{tag}"] = (
                tag_lists.apply(lambda ts, tag=tag: tag in ts).mean() if n else np.nan
            )
    return pd.Series(row)


def quarterly_stats(df: pd.DataFrame, entity_cols: list[str], tone_col: str) -> pd.DataFrame:
    keys = [
        *entity_cols,
        "fiscal_year",
        "fiscal_quarter",
        "quarter_key",
        "quarter_label",
        "period_start",
        "period_end",
        "q_index",
    ]
    rows = []
    for k, g in df.groupby(keys, sort=True, dropna=False):
        s = _stats(g, tone_col)
        rows.append({**dict(zip(keys, k, strict=True)), **s.to_dict()})
    return pd.DataFrame(rows)


def add_baseline(
    q: pd.DataFrame,
    entity_cols: list[str],
    min_n: int | None = None,
    theta: float | None = None,
    k: int | None = None,
    cutoff: date | None = None,
    mean_col: str = "mean_tone",
    n_col: str = "n_product_reviews",
    prefix: str = "",
) -> pd.DataFrame:
    """Baseline from the k calendar-adjacent prior quarters, delta, eligibility and status."""
    sig = settings()["signal"]
    min_n = sig["min_n"] if min_n is None else min_n
    theta = sig["theta"] if theta is None else theta
    k = sig["baseline_quarters"] if k is None else k
    q = q.sort_values([*entity_cols, "q_index"]).copy()
    base, base_w, sparse, elig = [], [], [], []
    for _, g in q.groupby(entity_cols, sort=False, dropna=False):
        by_idx = {i: (m, n) for i, m, n in zip(g["q_index"], g[mean_col], g[n_col], strict=True)}
        for i, n_t in zip(g["q_index"], g[n_col], strict=True):
            prior = [by_idx.get(i - j) for j in range(1, k + 1)]
            reasons = []
            if any(p is None or pd.isna(p[0]) for p in prior):
                missing = [f"t-{j}" for j, p in enumerate(prior, 1) if p is None or pd.isna(p[0])]
                reasons.append("no reviews in " + ",".join(missing))
                base.append(np.nan)
                base_w.append(np.nan)
            else:
                means = np.array([p[0] for p in prior], dtype=float)
                ns = np.array([p[1] for p in prior], dtype=float)
                base.append(means.mean())
                base_w.append(float((means * ns).sum() / ns.sum()))
            if n_t < min_n:
                reasons.append(f"n_t={int(n_t)}<{min_n}")
            thin = [
                f"t-{j}:n={int(p[1])}"
                for j, p in enumerate(prior, 1)
                if p is not None and p[1] < min_n
            ]
            if thin:
                reasons.append("prior quarters below min_n (" + ", ".join(thin) + ")")
            sparse.append("; ".join(reasons))
            elig.append(not reasons)
    q[f"{prefix}baseline"] = base
    q[f"{prefix}baseline_weighted"] = base_w
    q[f"{prefix}delta"] = q[mean_col] - q[f"{prefix}baseline"]
    q[f"{prefix}delta_weighted"] = q[mean_col] - q[f"{prefix}baseline_weighted"]
    q[f"{prefix}sparse_reason"] = sparse
    q[f"{prefix}eligible"] = elig
    sr = f"{prefix}sparse_reason"
    if cutoff is None:
        prov = np.zeros(len(q), dtype=bool)
    else:
        prov = (pd.to_datetime(q["period_end"]).dt.date > cutoff).to_numpy()
    q[f"{prefix}provisional"] = prov
    q.loc[prov, f"{prefix}eligible"] = False
    q.loc[prov, sr] = [
        "; ".join(filter(None, [r, "provisional: quarter not complete"])) for r in q.loc[prov, sr]
    ]
    q[f"{prefix}negative_swing"] = q[f"{prefix}delta"] <= -theta + EPS
    q[f"{prefix}signal_status"] = np.select(
        [q[f"{prefix}provisional"], ~q[f"{prefix}eligible"], q[f"{prefix}negative_swing"]],
        ["provisional", "insufficient_data", "negative_swing"],
        default="no_swing",
    )
    return q


def family_equal_company(family_q: pd.DataFrame) -> pd.DataFrame:
    """Robustness: company tone = equal-weighted mean across product families with reviews."""
    keys = [
        "ticker",
        "fiscal_year",
        "fiscal_quarter",
        "quarter_key",
        "quarter_label",
        "period_start",
        "period_end",
        "q_index",
    ]
    g = family_q.dropna(subset=["mean_tone"]).groupby(keys, as_index=False)
    return g.agg(mean_tone_family_eq=("mean_tone", "mean"), n_families=("mean_tone", "size"))


def aggregate_all(
    scored: pd.DataFrame,
    cutoff: date | None,
    population: pd.DataFrame | None = None,
    measures: Iterable[str] = MEASURES,
) -> pd.DataFrame:
    """quarterly_tone.csv: one row per (measure, level, entity, quarter)."""
    out = []
    for m in measures:
        col = f"tone_{m}"
        if col not in scored:
            continue
        for level, ents in (
            ("company", ["ticker"]),
            ("product_family", ["ticker", "product_family"]),
            ("parent_asin", ["ticker", "parent_asin"]),
        ):
            q = quarterly_stats(scored, ents, col)
            q = add_baseline(q, ents, cutoff=cutoff)
            if level == "company":
                fam = quarterly_stats(scored, ["ticker", "product_family"], col)
                fe = family_equal_company(fam)
                q = q.merge(
                    fe,
                    on=[
                        c
                        for c in fe.columns
                        if c in q.columns and c not in ("mean_tone_family_eq", "n_families")
                    ],
                    how="left",
                )
                q = add_baseline(
                    q, ents, cutoff=cutoff, mean_col="mean_tone_family_eq", prefix="fe_"
                )
                if population is not None:
                    q = q.merge(population, on=["ticker", "quarter_key"], how="left")
            q["entity"] = q[ents[-1]]
            q.insert(0, "level", level)
            q.insert(0, "measure", m)
            out.append(q)
    res = pd.concat(out, ignore_index=True)
    lead = [
        "measure",
        "level",
        "ticker",
        "entity",
        "quarter_key",
        "quarter_label",
        "fiscal_year",
        "fiscal_quarter",
        "period_start",
        "period_end",
    ]
    return res[lead + [c for c in res.columns if c not in lead]]
