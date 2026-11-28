"""Phase 7: pre-registered evaluation (see PREREGISTRATION.md).

One row per (measure, company, fiscal quarter) in evaluation.csv. Status of each quarter:
  insufficient_data  - not eligible under the min_n rule (never a hit or a miss)
  provisional        - quarter not complete
  outcome_unavailable- eligible, but the outcome is not (yet) reported
  hit / miss         - negative swing followed / not followed by deceleration (Outcome A)
  false_negative     - deceleration with no swing;  true_negative - neither
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd
from scipy.stats import fisher_exact, spearmanr

from reviewtone.config import settings
from reviewtone.fiscal import first_trading_day_after

# ------------------------------------------------------------------------------ statistics


def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    if n == 0:
        return (np.nan, np.nan)
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (c - h, c + h)


def spearman(x: pd.Series, y: pd.Series) -> tuple[float, float, int]:
    m = x.notna() & y.notna()
    if m.sum() < 4:
        return (np.nan, np.nan, int(m.sum()))
    r = spearmanr(x[m], y[m])
    return (float(r.statistic), float(r.pvalue), int(m.sum()))


def _fe_design(df: pd.DataFrame, x_cols: list[str], cluster: str) -> tuple[np.ndarray, list[str]]:
    dummies = pd.get_dummies(df[cluster], prefix="fe", drop_first=False, dtype=float)
    X = pd.concat([df[x_cols].astype(float), dummies], axis=1)
    return X.to_numpy(), list(X.columns)


def _cluster_t(X: np.ndarray, y: np.ndarray, groups: np.ndarray, j: int) -> tuple[float, float]:
    XtX_inv = np.linalg.pinv(X.T @ X)
    b = XtX_inv @ X.T @ y
    u = y - X @ b
    meat = np.zeros((X.shape[1], X.shape[1]))
    for g in np.unique(groups):
        s = X[groups == g].T @ u[groups == g]
        meat += np.outer(s, s)
    G, n, k = len(np.unique(groups)), len(y), X.shape[1]
    adj = G / (G - 1) * (n - 1) / max(n - k, 1) if G > 1 else 1.0
    V = adj * XtX_inv @ meat @ XtX_inv
    se = math.sqrt(V[j, j]) if V[j, j] > 0 else np.nan
    return float(b[j]), float(b[j] / se) if se and not np.isnan(se) else np.nan


def ols_fe_wild_cluster(
    df: pd.DataFrame,
    y: str,
    x: str,
    controls: list[str],
    cluster: str = "ticker",
    reps: int = 9999,
    seed: int = 7,
) -> dict:
    """OLS with company fixed effects, cluster-robust t, and a restricted wild-cluster bootstrap
    (Rademacher weights; full enumeration when 2^G <= reps) for H0: coef(x) = 0."""
    d = df[[y, x, *controls, cluster]].dropna()
    out = {
        "n": len(d),
        "clusters": d[cluster].nunique(),
        "coef": np.nan,
        "t": np.nan,
        "p_wild": np.nan,
    }
    if len(d) < 8 or d[cluster].nunique() < 3:
        return out
    groups = d[cluster].to_numpy()
    X, _ = _fe_design(d, [x, *controls], cluster)
    yv = d[y].to_numpy(float)
    coef, t = _cluster_t(X, yv, groups, 0)
    Xr = X[:, 1:]
    br = np.linalg.pinv(Xr.T @ Xr) @ Xr.T @ yv
    fit_r, u_r = Xr @ br, yv - Xr @ br
    G = np.unique(groups)
    gidx = np.searchsorted(G, groups)
    if 2 ** len(G) <= reps:
        W = np.array(list(itertools.product([-1.0, 1.0], repeat=len(G))))
    else:
        W = np.random.default_rng(seed).choice([-1.0, 1.0], size=(reps, len(G)))
    ts = np.array([_cluster_t(X, fit_r + w[gidx] * u_r, groups, 0)[1] for w in W])
    ts = ts[~np.isnan(ts)]
    out.update(
        coef=coef, t=t, p_wild=float(np.mean(np.abs(ts) >= abs(t) - 1e-12)) if len(ts) else np.nan
    )
    return out


def permutation_spearman(
    df: pd.DataFrame, x: str, y: str, reps: int = 10000, seed: int = 7
) -> dict:
    d = df[[x, y, "ticker"]].dropna()
    if len(d) < 4:
        return {"rho": np.nan, "p_perm": np.nan, "n": len(d)}
    obs = spearmanr(d[x], d[y]).statistic
    rng = np.random.default_rng(seed)
    yv = d[y].to_numpy()
    groups = [np.flatnonzero(d["ticker"].to_numpy() == t) for t in d["ticker"].unique()]
    xv = d[x].to_numpy().copy()
    null = np.empty(reps)
    for i in range(reps):
        xp = xv.copy()
        for g in groups:
            xp[g] = rng.permutation(xv[g])
        null[i] = spearmanr(xp, yv).statistic
    return {
        "rho": float(obs),
        "p_perm": float(np.mean(np.abs(null) >= abs(obs) - 1e-12)),
        "n": len(d),
    }


# ------------------------------------------------------------------------------ assembly


def build_evaluation(
    qt: pd.DataFrame,
    revenue: pd.DataFrame,
    earnings: pd.DataFrame,
    ret: pd.DataFrame | None,
    cutoff: date,
    excluded: dict[str, str] | None = None,
) -> pd.DataFrame:
    """qt: company-level quarterly_tone rows (all measures)."""
    from reviewtone.outcomes.prices import event_returns

    excluded = excluded or {}
    s = settings()
    trading_days = [d.date() for d in ret.index] if ret is not None else None
    rev = revenue.set_index(["ticker", "q_index"])
    ern = earnings.set_index(["ticker", "quarter_key"]) if len(earnings) else None
    rows = []
    q = qt[qt["level"] == "company"].copy()
    for (m, t), g in q.groupby(["measure", "ticker"]):
        g = g.sort_values("q_index")
        by_idx = g.set_index("q_index")
        stars_base = {}
        for i in g["q_index"]:
            prior = [by_idx["mean_stars"].get(i - j) for j in range(1, 5)]
            stars_base[i] = (
                np.mean(prior) if all(p is not None and pd.notna(p) for p in prior) else np.nan
            )
        # primary window: 12 most recent complete fiscal quarters ending <= cutoff
        complete = g[pd.to_datetime(g["period_end"]).dt.date <= cutoff]["q_index"]
        last = complete.max() if len(complete) else None
        for _, r in g.iterrows():
            i = r["q_index"]
            pe = pd.Timestamp(r["period_end"]).date()
            sig = first_trading_day_after(pe, trading_days)

            def rv(k, col, t=t):
                try:
                    return rev.loc[(t, k), col]
                except KeyError:
                    return np.nan

            yoy_t, yoy_t1 = rv(i, "yoy_growth"), rv(i + 1, "yoy_growth")
            trail = [rv(i - j, "yoy_growth") for j in range(1, 5)]
            trail_mean = np.mean(trail) if all(pd.notna(x) for x in trail) else np.nan
            row = {
                "measure": m,
                "ticker": t,
                "quarter_key": r["quarter_key"],
                "quarter_label": r["quarter_label"],
                "q_index": i,
                "period_end": pe,
                "signal_date": sig,
                "n_population": r.get("n_population", np.nan),
                "n_records": r["n_records"],
                "n_product_reviews": r["n_product_reviews"],
                "n_seller_only": r["n_seller_only"],
                "mean_tone": r["mean_tone"],
                "baseline": r["baseline"],
                "delta": r["delta"],
                "delta_weighted": r["delta_weighted"],
                "fe_delta": r.get("fe_delta", np.nan),
                "eligible": bool(r["eligible"]),
                "provisional": bool(r["provisional"]),
                "sparse_reason": r["sparse_reason"],
                "negative_swing": bool(r["negative_swing"]) and bool(r["eligible"]),
                "mean_stars": r["mean_stars"],
                "d_mean_stars": r["mean_stars"] - stars_base.get(i, np.nan),
                "log_n": np.log(r["n_product_reviews"]) if r["n_product_reviews"] > 0 else np.nan,
                "yoy_t": yoy_t,
                "yoy_t1": yoy_t1,
                "filed_t": rv(i, "filed_date"),
                "filed_t1": rv(i + 1, "filed_date"),
                "outcome_a_decel": (yoy_t1 < yoy_t)
                if pd.notna(yoy_t) and pd.notna(yoy_t1)
                else np.nan,
                "outcome_a_change": yoy_t1 - yoy_t,
                "outcome_b_surprise": yoy_t - trail_mean,
                "outcome_b_below": (yoy_t < trail_mean)
                if pd.notna(yoy_t) and pd.notna(trail_mean)
                else np.nan,
                "in_primary": last is not None and last - 11 <= i <= last,
                "in_primary_eval": last is not None and last - 7 <= i <= last,
                "in_secondary": pe >= date.fromisoformat(s["windows"]["secondary_start"])
                and pe <= cutoff,
                "excluded_reason": excluded.get(t, ""),
            }
            row["delta_t2"] = by_idx["delta"].get(i + 2, np.nan)
            row["eligible_t2"] = bool(by_idx["eligible"].get(i + 2, False))
            e = None
            if ern is not None and (t, r["quarter_key"]) in ern.index:
                e = ern.loc[(t, r["quarter_key"])]
            row["announce_date"] = e["announce_date"] if e is not None else pd.NaT
            if e is not None and ret is not None:
                ev = event_returns(ret, t, sig, e["announce_date"], bool(e["after_close"]))
                row.update(
                    car_m1_p1=ev["car_m1_p1"], drift=ev["drift"], beta=ev["beta"], day0=ev["day0"]
                )
            else:
                row.update(car_m1_p1=np.nan, drift=np.nan, beta=np.nan, day0=pd.NaT)
            rows.append(row)
    ev = pd.DataFrame(rows)
    ev["status"] = np.select(
        [
            ev["provisional"],
            ~ev["eligible"],
            ev["excluded_reason"] != "",
            ev["outcome_a_decel"].isna(),
            ev["negative_swing"] & (ev["outcome_a_decel"] == True),  # noqa: E712
            ev["negative_swing"] & (ev["outcome_a_decel"] == False),  # noqa: E712
            ~ev["negative_swing"] & (ev["outcome_a_decel"] == True),
        ],  # noqa: E712
        [
            "provisional",
            "insufficient_data",
            "excluded",
            "outcome_unavailable",
            "hit",
            "miss",
            "false_negative",
        ],
        default="true_negative",
    )
    ev["lookahead_ok"] = [
        all(pd.isna(d) or sig < pd.Timestamp(d).date() for d in (f1, ft, d0))
        for sig, f1, ft, d0 in zip(
            ev["signal_date"], ev["filed_t1"], ev["filed_t"], ev["announce_date"], strict=True
        )
    ]
    return ev


@dataclass
class TestResult:
    measure: str
    window: str
    n_eligible: int
    n_swings: int
    hits: int
    misses: int
    false_neg: int
    true_neg: int
    hit_rate: float
    hit_ci: tuple
    base_rate: float
    fisher_p_greater: float
    odds_ratio: float


def two_by_two(
    d: pd.DataFrame, measure: str, window: str, swing_col: str = "negative_swing"
) -> TestResult:
    d = d[d["outcome_a_decel"].notna()]
    sw = d[swing_col].astype(bool)
    dec = d["outcome_a_decel"].astype(bool)
    a, b = int((sw & dec).sum()), int((sw & ~dec).sum())
    c, e = int((~sw & dec).sum()), int((~sw & ~dec).sum())
    if (a + b) and (c + e):
        orat, p = fisher_exact([[a, b], [c, e]], alternative="greater")
    else:
        orat, p = np.nan, np.nan
    n = a + b + c + e
    return TestResult(
        measure,
        window,
        n,
        a + b,
        a,
        b,
        c,
        e,
        a / (a + b) if a + b else np.nan,
        wilson(a, a + b),
        (a + c) / n if n else np.nan,
        float(p),
        float(orat),
    )


def run_tests(ev: pd.DataFrame, reps_perm: int | None = None, reps_boot: int | None = None) -> dict:
    s = settings()["evaluation"]
    reps_perm = reps_perm or s["permutations"]
    reps_boot = reps_boot or s["bootstrap_reps"]
    windows = {"primary": ev["in_primary_eval"], "secondary": ev["in_secondary"]}
    results = {"two_by_two": [], "spearman": [], "ols": [], "permutation": [], "placebo": []}
    for m in sorted(ev["measure"].unique()):
        for wname, wmask in windows.items():
            d = ev[(ev["measure"] == m) & wmask & ev["eligible"] & (ev["excluded_reason"] == "")]
            results["two_by_two"].append(two_by_two(d, m, wname).__dict__)
            for oc in ("outcome_a_change", "outcome_b_surprise", "car_m1_p1", "drift"):
                rho, p, n = spearman(d["delta"], d[oc])
                results["spearman"].append(
                    {"measure": m, "window": wname, "outcome": oc, "rho": rho, "p": p, "n": n}
                )
            o = ols_fe_wild_cluster(
                d,
                "outcome_a_change",
                "delta",
                ["d_mean_stars", "log_n"],
                reps=reps_boot,
                seed=s["random_seed"],
            )
            results["ols"].append({"measure": m, "window": wname, **o})
            pr = permutation_spearman(
                d, "delta", "outcome_a_change", reps=reps_perm, seed=s["random_seed"]
            )
            results["permutation"].append({"measure": m, "window": wname, **pr})
            dp = d[d["eligible_t2"]].assign(
                swing_t2=lambda x: x["delta_t2"] <= -settings()["signal"]["theta"] + 1e-9
            )
            tb = two_by_two(dp, m, wname, swing_col="swing_t2")
            rho, p, n = spearman(dp["delta_t2"], dp["outcome_a_change"])
            results["placebo"].append(
                {
                    "measure": m,
                    "window": wname,
                    "hit_rate": tb.hit_rate,
                    "base_rate": tb.base_rate,
                    "n_swings": tb.n_swings,
                    "fisher_p_greater": tb.fisher_p_greater,
                    "rho": rho,
                    "p": p,
                    "n": n,
                }
            )
    return results


def verdict(results: dict) -> dict:
    """Pre-registered success criterion (primary window, Outcome A, LLM tone)."""
    tb = {(r["measure"], r["window"]): r for r in results["two_by_two"]}
    ols = {(r["measure"], r["window"]): r for r in results["ols"]}
    llm, stars = tb.get(("llm", "primary")), tb.get(("stars", "primary"))
    o = ols.get(("llm", "primary"), {})
    checks = {}
    if llm and llm["n_swings"]:
        checks["hit_rate_minus_base_ge_10pp"] = llm["hit_rate"] - llm["base_rate"] >= 0.10
        checks["wilson_lower_above_base"] = llm["hit_ci"][0] > llm["base_rate"]
        checks["fisher_p_lt_0.05"] = llm["fisher_p_greater"] < 0.05
        checks["llm_hit_rate_gt_stars"] = bool(
            stars and stars["n_swings"] and llm["hit_rate"] > stars["hit_rate"]
        )
        checks["ols_delta_positive_p_wild_lt_0.05"] = bool(
            o.get("coef", np.nan) > 0 and o.get("p_wild", 1) < 0.05
        )
    else:
        checks["no_signals"] = False
    ok = bool(checks) and all(checks.values())
    return {
        "success": ok,
        "checks": checks,
        "statement": "Pre-registered criterion met."
        if ok
        else "No reliable evidence that negative swings in review tone precede revenue deceleration.",
    }
