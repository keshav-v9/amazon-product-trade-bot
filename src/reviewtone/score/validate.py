"""Scorer validation on a gold set (done before bulk scoring and before any outcome data).

Gold set: 200 Logitech reviews, 40 per star rating, spread across years (hash-ranked within
star x year, then round-robin over years). Labelled by the gold model with the same rubric.
Candidates are compared on: exact agreement, agreement within ±1, quadratic-weighted kappa vs gold,
Spearman vs star rating, and seller-only precision/recall. Stars- and VADER-mapped tone are
reported as reference rows. Test-retest agreement (the CLI exposes no temperature) is measured by
re-scoring a subset with the bulk model, bypassing the cache.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import spearmanr
from sklearn.metrics import cohen_kappa_score

from reviewtone.config import settings
from reviewtone.sampling import hash_rank

_VADER = None


def vader_compound(texts: pd.Series) -> pd.Series:
    global _VADER
    if _VADER is None:
        from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

        _VADER = SentimentIntensityAnalyzer()
    return texts.fillna("").map(lambda t: _VADER.polarity_scores(t)["compound"])


def review_text(df: pd.DataFrame) -> pd.Series:
    return df["title"].fillna("").astype(str) + ". " + df["body"].fillna("").astype(str)


def add_baseline_tones(df: pd.DataFrame) -> pd.DataFrame:
    """tone_stars = rating − 3; tone_vader = 2 × VADER compound (both on the −2..+2 scale)."""
    out = df.copy()
    out["tone_stars"] = out["rating"].astype(float) - 3.0
    out["vader_compound"] = vader_compound(review_text(out))
    out["tone_vader"] = 2.0 * out["vader_compound"]
    return out


def build_gold(
    reviews: pd.DataFrame, size: int | None = None, seed: int | None = None
) -> pd.DataFrame:
    s = settings()
    size = size or s["scoring"]["gold_size"]
    seed = (s["sampling"]["seed"] if seed is None else seed) + 1  # distinct from the bulk sample
    per_star = size // 5
    df = reviews.copy()
    df["year"] = pd.to_datetime(df["review_date"]).dt.year
    df["_rank"] = hash_rank(df["review_id"], seed)
    picks = []
    for star in (1, 2, 3, 4, 5):
        g = df[df["rating"].astype(float) == star].sort_values(["year", "_rank"])
        g["_k"] = g.groupby("year").cumcount()  # round-robin across years
        picks.append(g.sort_values(["_k", "_rank"]).head(per_star))
    return pd.concat(picks).drop(columns=["_rank", "_k"]).reset_index(drop=True)


def _prf(pred: pd.Series, truth: pd.Series) -> tuple[float, float]:
    tp = int((pred & truth).sum())
    prec = tp / pred.sum() if pred.sum() else np.nan
    rec = tp / truth.sum() if truth.sum() else np.nan
    return prec, rec


def metrics(cand: pd.DataFrame, gold: pd.DataFrame, rating: pd.Series, name: str) -> dict:
    """cand/gold: indexed by review_id with tone (nullable) and is_product_review."""
    j = gold.join(cand, lsuffix="_gold", rsuffix="_cand", how="inner").join(rating)
    both = j.dropna(subset=["tone_gold", "tone_cand"])
    g, c = both["tone_gold"].astype(float), both["tone_cand"].astype(float)
    c_int = c.round().clip(-2, 2).astype(int)
    seller_pred = ~j["is_product_review_cand"].astype(bool)
    seller_true = ~j["is_product_review_gold"].astype(bool)
    prec, rec = _prf(seller_pred, seller_true)
    return {
        "scorer": name,
        "n": len(j),
        "n_tone_pairs": len(both),
        "exact_agreement": float((c_int == g.astype(int)).mean()),
        "within_1": float(((c - g).abs() <= 1 + 1e-9).mean()),
        "qwk": float(
            cohen_kappa_score(g.astype(int), c_int, weights="quadratic", labels=[-2, -1, 0, 1, 2])
        ),
        "spearman_vs_stars": float(spearmanr(c, both["rating"]).statistic),
        "seller_only_precision": prec,
        "seller_only_recall": rec,
        "n_seller_only_gold": int(seller_true.sum()),
    }


def scores_frame(
    scores: pd.DataFrame, model_version: str | None = None, model_id: str | None = None
) -> pd.DataFrame:
    s = scores
    if model_version is not None:
        s = s[s["model_version"] == model_version]
    if model_id is not None:
        s = s[s["model_id"] == model_id]
    s = s.drop_duplicates("review_id", keep="first").set_index("review_id")
    out = pd.DataFrame(index=s.index)
    out["tone"] = pd.to_numeric(s["tone"], errors="coerce")
    out["is_product_review"] = s["is_product_review"].astype(str).str.lower().eq("true")
    return out
