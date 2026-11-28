"""Pipeline steps. Each step reads/writes the standard files so it can be run on its own
(`rt <step>`) or chained (`make pilot`, `make all`)."""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

import pandas as pd

from reviewtone.config import PATHS, settings, universe

log = logging.getLogger("reviewtone")


def _tickers(tickers: list[str] | None) -> list[str]:
    return tickers or [c.ticker for c in universe()]


def _write_md(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip() + "\n")


# ------------------------------------------------------------------------------ Phase 2
def step_products(snapshot: str | None = None) -> pd.DataFrame:
    from reviewtone.products import build_products, extract_universe_meta, scan_candidates

    PATHS.ensure()
    meta, rejected = extract_universe_meta(snapshot=snapshot)
    meta.to_parquet(PATHS.cache / "universe_meta.parquet", index=False)
    rejected.to_parquet(PATHS.cache / "universe_meta_rejected.parquet", index=False)
    products, fam = build_products(meta)
    products.to_csv(PATHS.processed / "products.csv", index=False)
    fam.to_csv(PATHS.outputs / "product_families.csv", index=False)

    cand_path = PATHS.cache / "meta_candidates.parquet"
    if cand_path.exists():
        candidates = pd.read_parquet(cand_path)
    else:
        rx = (
            (PATHS.cache / "candidate_regex.txt").read_text()
            if (PATHS.cache / "candidate_regex.txt").exists()
            else None
        )
        candidates = scan_candidates(rx, out=cand_path, snapshot=snapshot) if rx else pd.DataFrame()
    _write_catalog_gaps(products, fam, rejected, candidates)
    return products


def _write_catalog_gaps(
    products: pd.DataFrame, fam: pd.DataFrame, rejected: pd.DataFrame, candidates: pd.DataFrame
) -> None:
    lines = [
        "# Catalog gaps",
        "",
        "What could not be found or mapped, and roughly how large each gap is. Sizes use the McAuley",
        "metadata `rating_number` (lifetime rating count at crawl time, 2023) as the volume proxy.",
        "",
        "## Discovery source",
        "",
        "- **Only the McAuley Lab Amazon Reviews 2023 item metadata was used for discovery.** The spec also",
        "  lists brand storefronts, Amazon search and an Apify product/search actor. No `APIFY_TOKEN` was",
        "  available for this run, and scraping Amazon directly would breach the project's data-access rules,",
        "  so products launched after the 2023 crawl, or never crawled, are missing. Storefront URLs are",
        "  unverified for the same reason.",
        "- McAuley metadata has no seller-of-record, so `is_official_store` and `seller_of_record` are blank and",
        "  third-party resellers listing under the brand's store name cannot be separated.",
        "- Category files used: "
        + ", ".join(sorted(products["discovery_source"].str.split(":").str[1].unique()))
        + ".",
        "  Brands that sell mainly in other categories (e.g. Grocery, Automotive, Industrial) are under-covered.",
        "",
        "## Coverage by company",
        "",
        "| Ticker | Listings | Families | Ratings (all matched) | Priority families | Priority share of ratings | Long-tail families |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for t, g in fam.groupby("ticker"):
        pri = g[g["priority"]]
        n_list = products.loc[products["ticker"] == t, "parent_asin"].nunique()
        share = pri["ratings"].sum() / max(g["ratings"].sum(), 1)
        lines.append(
            f"| {t} | {n_list:,} | {len(g):,} | {int(g['ratings'].sum()):,} | {len(pri)} | {share:.0%} | {len(g) - len(pri):,} |"
        )
    lines += [
        "",
        "Priority set = families ranked by ratings until ≥80% of company volume or 50 families (the spec's",
        "rule). All matched listings, not just the priority set, feed the McAuley backtest (DECISIONS.md D-010).",
        "",
        "## Brands with no matched listings",
        "",
    ]
    matched = set(zip(products["ticker"], products["brand"], strict=True))
    missing = [
        (c.ticker, b.name, ", ".join(b.stores))
        for c in universe()
        for b in c.brands
        if (c.ticker, b.name) not in matched
    ]
    lines += [f"- {t}: **{b}** (store names tried: {s})" for t, b, s in missing] or ["- none"]
    lines += [
        "",
        "## Listings excluded by split/licensed-brand rules",
        "",
        "| Ticker | Brand rule | Reason | Listings | Ratings |",
        "|---|---|---|---:|---:|",
    ]
    if len(rejected):
        r = (
            rejected.groupby(["ticker", "brand", "reject_reason"])
            .agg(n=("parent_asin", "nunique"), ratings=("rating_number", "sum"))
            .reset_index()
        )
        for _, x in r.sort_values("ratings", ascending=False).iterrows():
            lines.append(
                f"| {x.ticker} | {x.brand} | {x.reject_reason} | {x.n:,} | {int(x.ratings or 0):,} |"
            )
    lines += [
        "",
        "Rejected listings under a shared store name belong to the other owner of that brand name",
        "(e.g. Revlon cosmetics → Revlon, Inc.; Braun kitchen → De'Longhi; Honeywell thermostats → Resideo;",
        "BLACK+DECKER tools → Stanley Black & Decker) or matched no rule for either company.",
        "",
    ]
    if len(candidates):
        used = {s for c in universe() for b in c.brands for s in b.stores}
        near = (
            candidates[~candidates["store"].isin(used)]
            .groupby("store")["rating_number"]
            .sum()
            .sort_values(ascending=False)
        )
        lines += [
            "## Similar store names deliberately NOT mapped (ambiguous / different company)",
            "",
            "Top 40 by rating volume among store names sharing a prefix with a basket brand:",
            "",
        ]
        lines += [f"- {s}: {int(v):,} ratings" for s, v in near.head(40).items()]
    disc = products["title"].fillna("").str.contains("Discontinued by Manufacturer", case=False)
    lines += [
        "",
        "## Discontinued products",
        "",
        f"{int(disc.sum()):,} matched listings carry 'Discontinued by Manufacturer'. They stay in: their reviews",
        "were written while the product was sold.",
    ]
    _write_md(PATHS.outputs / "catalog_gaps.md", "\n".join(lines))


# ------------------------------------------------------------------------------ Phase 3
def step_collect_mcauley(
    tickers: list[str] | None = None, snapshot: str | None = None
) -> pd.DataFrame:
    from reviewtone.collect.mcauley import collect

    products = pd.read_csv(PATHS.processed / "products.csv", dtype=str)
    all_products = products
    if tickers:
        products = products[products["ticker"].isin(tickers)]
    # Extract with the full basket's ASIN set so per-company runs share one cached extract.
    reviews = collect(all_products, snapshot=snapshot)
    if tickers:
        reviews = reviews[reviews["ticker"].isin(tickers)]
    reviews.to_parquet(PATHS.processed / "reviews.parquet", index=False)
    reviews.to_csv(PATHS.processed / "reviews.csv", index=False)
    return reviews


def calendars() -> dict:  # noqa: D103
    return {c.ticker: c.fiscal_calendar(date(1995, 1, 1), date(2030, 12, 31)) for c in universe()}


def coverage_cutoff(reviews: pd.DataFrame) -> tuple[date, pd.DataFrame]:
    """Pre-registered rule: last month whose basket-wide count is >= threshold x median of the
    preceding `lookback` months. Returns (cutoff = last day of that month, monthly counts)."""
    w = settings()["windows"]
    m = pd.to_datetime(reviews["review_date"]).dt.to_period("M").value_counts().sort_index()
    m = m.reindex(pd.period_range(m.index.min(), m.index.max(), freq="M"), fill_value=0)
    ok = []
    for i, n in enumerate(m.to_numpy()):
        prev = m.iloc[max(0, i - w["coverage_lookback_months"]) : i]
        ok.append(len(prev) >= 6 and n >= w["coverage_threshold"] * prev.median())
    monthly = pd.DataFrame({"month": m.index.astype(str), "n_reviews": m.values, "complete": ok})
    # cutoff: last month before the first failing month among the final stretch
    last_ok = None
    for p, good in zip(m.index, ok, strict=True):
        if p.year >= 2015 and good:
            last_ok = p
        elif p.year >= 2015 and last_ok is not None and not good:
            break
    cutoff = last_ok.to_timestamp(how="end").date()
    return cutoff, monthly
