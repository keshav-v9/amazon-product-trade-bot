"""Phase 8 static charts (PNG, outputs/charts/). The interactive versions live in the dashboard.

Palette (reference data-viz palette, light mode): tone = blue, baseline = neutral grey dashed,
negative swing = red (always with a text label/legend, never colour alone), seller-only = orange.
"""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from reviewtone.config import PATHS  # noqa: E402

BLUE, ORANGE, AQUA, RED, GREY, INK, INK2 = (
    "#257de0",
    "#f47230",
    "#00b894",
    "#ec4647",
    "#9c9c9c",
    "#191919",
    "#666666",
)
NOTE = "Research only — not investment advice."

plt.rcParams.update(
    {
        "figure.dpi": 110,
        "savefig.dpi": 140,
        "font.size": 9,
        "axes.edgecolor": "#cccccc",
        "axes.labelcolor": INK2,
        "xtick.color": INK2,
        "ytick.color": INK2,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "grid.color": "#eeeeee",
        "grid.linewidth": 0.8,
        "axes.titleweight": "bold",
        "axes.titlesize": 10,
        "legend.frameon": False,
    }
)


def _foot(fig) -> None:
    fig.text(0.01, 0.005, NOTE, fontsize=7, color=INK2)


def _company(q: pd.DataFrame, ticker: str, measure: str = "llm") -> pd.DataFrame:
    c = q[(q["measure"] == measure) & (q["level"] == "company") & (q["ticker"] == ticker)]
    return c.sort_values("q_index")


def tone_chart(q: pd.DataFrame, ticker: str, out_dir=None) -> str:
    c = _company(q, ticker)
    fam = q[(q["measure"] == "llm") & (q["level"] == "product_family") & (q["ticker"] == ticker)]
    top = fam.groupby("entity")["n_product_reviews"].sum().nlargest(3).index
    fig, ax = plt.subplots(figsize=(9, 3.6))
    x = c["quarter_label"]
    ax.plot(
        x,
        c["mean_tone"],
        color=BLUE,
        lw=2,
        marker="o",
        ms=4,
        label="Company mean tone (sampled product reviews)",
    )
    ax.plot(x, c["baseline"], color=GREY, lw=1.5, ls="--", label="Prior-4-quarter baseline")
    for k, f in enumerate(top):
        ff = fam[fam["entity"] == f].set_index("quarter_label").reindex(x)
        ax.plot(
            x,
            ff["mean_tone"],
            lw=1,
            alpha=0.5,
            color=[AQUA, "#6a4ce2", "#f2a600"][k],
            label=f"family: {f.split('|', 1)[-1][:28]}",
        )
    sw = c[c["signal_status"] == "negative_swing"]
    ax.scatter(
        sw["quarter_label"],
        sw["mean_tone"],
        s=60,
        color=RED,
        zorder=5,
        edgecolor="white",
        lw=1.5,
        label="Negative swing (eligible, Δ ≤ −0.25)",
    )
    ins = c[c["signal_status"] == "insufficient_data"]
    ax.scatter(
        ins["quarter_label"],
        ins["mean_tone"],
        s=40,
        facecolor="white",
        edgecolor=GREY,
        zorder=4,
        label="Insufficient data",
    )
    ax.set_title(f"{ticker}: review tone by fiscal quarter (−2…+2)")
    ax.set_ylabel("mean tone")
    ax.tick_params(axis="x", rotation=90, labelsize=7)
    ax.legend(fontsize=7, loc="lower left", ncol=2)
    _foot(fig)
    fig.tight_layout()
    path = (out_dir or PATHS.charts) / f"tone_{ticker}.png"
    fig.savefig(path)
    plt.close(fig)
    return str(path)


def delta_chart(q: pd.DataFrame, ticker: str, out_dir=None) -> str:
    c = _company(q, ticker)
    fig, ax = plt.subplots(figsize=(9, 3))
    colors = [
        RED
        if s == "negative_swing"
        else (GREY if s in ("insufficient_data", "provisional") else BLUE)
        for s in c["signal_status"]
    ]
    ax.bar(c["quarter_label"], c["delta"].fillna(0), color=colors, width=0.7)
    ax.axhline(-0.25, color=RED, lw=1, ls=":")
    ax.text(0, -0.25, " θ = −0.25", color=INK2, fontsize=7, va="bottom")
    ax.axhline(0, color="#cccccc", lw=1)
    ax.set_title(
        f"{ticker}: the negative swing — Δ = tone − baseline (red = eligible swing, grey = insufficient data)"
    )
    ax.tick_params(axis="x", rotation=90, labelsize=7)
    _foot(fig)
    fig.tight_layout()
    path = (out_dir or PATHS.charts) / f"delta_{ticker}.png"
    fig.savefig(path)
    plt.close(fig)
    return str(path)


def counts_chart(q: pd.DataFrame, ticker: str, out_dir=None) -> str:
    c = _company(q, ticker)
    fig, ax = plt.subplots(figsize=(9, 2.8))
    ax.bar(
        c["quarter_label"],
        c["n_product_reviews"],
        color=BLUE,
        width=0.7,
        label="Product reviews (scored sample)",
    )
    ax.bar(
        c["quarter_label"],
        c["n_seller_only"],
        bottom=c["n_product_reviews"],
        color=ORANGE,
        width=0.7,
        label="Seller/shipping-only",
        edgecolor="white",
        linewidth=1,
    )
    ax.axhline(30, color=INK2, lw=1, ls=":")
    ax.text(0, 30, " min_n = 30", fontsize=7, color=INK2, va="bottom")
    ax.set_title(f"{ticker}: scored reviews per quarter (sample cap 200; population in table)")
    ax.tick_params(axis="x", rotation=90, labelsize=7)
    ax.legend(fontsize=7, loc="upper left")
    _foot(fig)
    fig.tight_layout()
    path = (out_dir or PATHS.charts) / f"counts_{ticker}.png"
    fig.savefig(path)
    plt.close(fig)
    return str(path)


def scatter_chart(ev: pd.DataFrame, window: str = "secondary", out_dir=None) -> str:
    d = ev[
        (ev["measure"] == "llm")
        & ev["eligible"]
        & ev[f"in_{window}" if window == "secondary" else "in_primary_eval"]
    ]
    d = d.dropna(subset=["delta", "outcome_a_change"])
    fig, ax = plt.subplots(figsize=(6, 4.2))
    ax.scatter(
        d["delta"],
        d["outcome_a_change"] * 100,
        s=18,
        color=BLUE,
        alpha=0.7,
        edgecolor="white",
        lw=0.5,
    )
    if len(d) >= 5:
        x, y = d["delta"].to_numpy(), d["outcome_a_change"].to_numpy() * 100
        b, a = np.polyfit(x, y, 1)
        xs = np.linspace(x.min(), x.max(), 50)
        resid = y - (a + b * x)
        s = np.sqrt((resid**2).sum() / (len(x) - 2))
        se = s * np.sqrt(1 / len(x) + (xs - x.mean()) ** 2 / ((x - x.mean()) ** 2).sum())
        ax.plot(
            xs, a + b * xs, color=INK, lw=1.5, label=f"OLS fit (slope {b:.1f} pp per tone point)"
        )
        ax.fill_between(
            xs,
            a + b * xs - 1.96 * se,
            a + b * xs + 1.96 * se,
            color=GREY,
            alpha=0.25,
            label="95% CI",
        )
    ax.axvline(-0.25, color=RED, lw=1, ls=":")
    ax.set_xlabel("tone Δ in quarter t")
    ax.set_ylabel("YoY growth(t+1) − YoY growth(t), pp")
    ax.set_title(f"Tone Δ vs next-quarter revenue-growth change ({window} window, n={len(d)})")
    ax.legend(fontsize=7)
    _foot(fig)
    fig.tight_layout()
    path = (out_dir or PATHS.charts) / f"scatter_delta_vs_growth_{window}.png"
    fig.savefig(path)
    plt.close(fig)
    return str(path)


def price_chart(prices: pd.DataFrame, ev: pd.DataFrame, ticker: str, out_dir=None) -> str:
    p = prices[prices["ticker"] == ticker].copy()
    p["date"] = pd.to_datetime(p["date"])
    e = ev[(ev["measure"] == "llm") & (ev["ticker"] == ticker)]
    fig, ax = plt.subplots(figsize=(9, 3))
    ax.plot(p["date"], p["adj_close"], color=BLUE, lw=1.2, label=f"{ticker} adjusted close")
    sw = e[
        e["status"].isin(["hit", "miss", "outcome_unavailable", "excluded"]) & e["negative_swing"]
    ]
    for d in pd.to_datetime(sw["signal_date"]):
        ax.axvline(d, color=RED, lw=1.2, alpha=0.8)
    for d in pd.to_datetime(e["announce_date"].dropna()):
        ax.axvline(d, color=GREY, lw=0.6, ls=":", alpha=0.7)
    ax.plot([], [], color=RED, label="negative-swing signal date")
    ax.plot([], [], color=GREY, ls=":", label="earnings announcement")
    ax.set_title(f"{ticker}: price with tone signals")
    ax.legend(fontsize=7, loc="upper left")
    _foot(fig)
    fig.tight_layout()
    path = (out_dir or PATHS.charts) / f"price_{ticker}.png"
    fig.savefig(path)
    plt.close(fig)
    return str(path)


def event_study(
    ret: pd.DataFrame, ev: pd.DataFrame, window: int = 5, out_dir=None
) -> tuple[str, pd.DataFrame]:
    """Average cumulative abnormal return around day 0, negative-swing quarters vs all others."""
    from reviewtone.outcomes.prices import abnormal, market_model

    rows = []
    d = ev[(ev["measure"] == "llm") & ev["eligible"] & ev["day0"].notna()]
    for _, r in d.iterrows():
        mm = market_model(ret, r["ticker"], r["signal_date"])
        if mm is None:
            continue
        ar = abnormal(ret, r["ticker"], mm[0], mm[1])
        i0 = ret.index.get_loc(pd.Timestamp(r["day0"]))
        if i0 - window < 0 or i0 + window >= len(ret.index):
            continue
        seg = ar.iloc[i0 - window : i0 + window + 1].to_numpy()
        if np.isnan(seg).any():
            continue
        rows.append(
            {
                "group": "negative swing" if r["negative_swing"] else "all other eligible",
                "car": np.cumsum(seg),
            }
        )
    days = np.arange(-window, window + 1)
    fig, ax = plt.subplots(figsize=(6, 3.6))
    summary = []
    for g, col in (("negative swing", RED), ("all other eligible", BLUE)):
        arr = np.array([x["car"] for x in rows if x["group"] == g])
        if len(arr) == 0:
            continue
        m = arr.mean(0) * 100
        se = arr.std(0, ddof=1) / np.sqrt(len(arr)) * 100 if len(arr) > 1 else np.zeros_like(m)
        ax.plot(days, m, color=col, lw=2, label=f"{g} (n={len(arr)})")
        ax.fill_between(days, m - 1.96 * se, m + 1.96 * se, color=col, alpha=0.12)
        summary += [
            {"group": g, "day": int(k), "mean_car_pct": float(v), "n": len(arr)}
            for k, v in zip(days, m, strict=True)
        ]
    ax.axvline(0, color=GREY, lw=1, ls=":")
    ax.axhline(0, color="#cccccc", lw=1)
    ax.set_xlabel("trading days relative to earnings announcement")
    ax.set_ylabel("mean CAR, %")
    ax.set_title("Event study: CAR around announcements")
    ax.legend(fontsize=7)
    _foot(fig)
    fig.tight_layout()
    path = (out_dir or PATHS.charts) / "event_study.png"
    fig.savefig(path)
    plt.close(fig)
    return str(path), pd.DataFrame(summary)
