"""Pre-registered review sampling for LLM scoring.

Within each (company, fiscal quarter), reviews are ranked by sha256(f"{seed}|{review_id}") and the
first `per_company_quarter` are scored. Hash-ranking makes the sample:
  * reproducible (no RNG state),
  * stable under appends - a new review only enters the sample if it out-ranks an existing one,
    and quarters that receive no new reviews are untouched,
  * independent of review content, rating and date within the quarter.
"""

from __future__ import annotations

import hashlib

import pandas as pd

from reviewtone.config import settings


def hash_rank(review_ids: pd.Series, seed: int) -> pd.Series:
    return review_ids.astype(str).map(lambda r: hashlib.sha256(f"{seed}|{r}".encode()).hexdigest())


def sample_company_quarters(
    reviews: pd.DataFrame, per: int | None = None, seed: int | None = None
) -> pd.DataFrame:
    s = settings()["sampling"]
    per = per or s["per_company_quarter"]
    seed = s["seed"] if seed is None else seed
    df = reviews.copy()
    df["_rank"] = hash_rank(df["review_id"], seed)
    df = df.sort_values(["ticker", "quarter_key", "_rank"])
    out = df.groupby(["ticker", "quarter_key"], sort=False).head(per)
    return out.drop(columns="_rank").reset_index(drop=True)


def population_counts(reviews: pd.DataFrame) -> pd.DataFrame:
    return (
        reviews.groupby(["ticker", "quarter_key"])
        .agg(n_population=("review_id", "size"), mean_stars_population=("rating", "mean"))
        .reset_index()
    )
