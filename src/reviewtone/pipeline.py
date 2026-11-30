"""Pipeline steps. Each step reads/writes the standard files so it can be run on its own
(`rt <step>`) or chained (`make pilot`, `make all`)."""

from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path

import numpy as np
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


# ------------------------------------------------------------------------------ Phase 4
def load_reviews(
    tickers: list[str] | None = None, columns: list[str] | None = None
) -> pd.DataFrame:
    r = pd.read_parquet(PATHS.processed / "reviews.parquet", columns=columns)
    if tickers:
        r = r[r["ticker"].isin(tickers)]
    return r.reset_index(drop=True)


def step_validate(gold_ticker: str = "LOGI", retest: bool = True) -> pd.DataFrame:
    """Build the gold set, label it with the gold model, score it with each candidate model,
    and write outputs/scorer_validation.{csv,md} + outputs/gold_spotcheck.csv."""
    from reviewtone.score.base import Prompt, ScoreStore, get_scorer
    from reviewtone.score.runner import run_scoring, to_inputs
    from reviewtone.score.validate import add_baseline_tones, build_gold, metrics, scores_frame

    s = settings()["scoring"]
    reviews = load_reviews([gold_ticker])
    gold_path = PATHS.processed / "gold_set.parquet"
    if gold_path.exists():
        gold = pd.read_parquet(gold_path)
    else:
        gold = build_gold(reviews)
        gold.to_parquet(gold_path, index=False)
    # Seller-only check set: the star-stratified gold set contains (almost) no seller-only reviews,
    # so precision/recall is measured on 60 extra reviews that mention shipping/packaging/sellers.
    so_path = PATHS.processed / "gold_seller_check.parquet"
    if so_path.exists():
        so = pd.read_parquet(so_path)
    else:
        from reviewtone.sampling import hash_rank

        rx = r"\b(shipping|shipped|package|packaging|arrived|delivery|delivered|seller|wrong item|used item|box was|never received|missing)\b"
        cand = reviews[
            (reviews["title"].fillna("") + " " + reviews["body"].fillna("")).str.contains(
                rx, case=False
            )
            & ~reviews["review_id"].isin(gold["review_id"])
        ]
        cand = cand.assign(_r=hash_rank(cand["review_id"], 99)).sort_values("_r")
        so = cand[cand["body"].fillna("").str.len() < 400].head(60).drop(columns="_r")
        so.to_parquet(so_path, index=False)
    store = ScoreStore(PATHS.processed / "gold_scores.csv")
    prompt = Prompt.load()
    summaries = {}
    both_sets = pd.concat([gold, so], ignore_index=True)
    for model in [s["gold_model"], *s["candidate_models"]]:
        sc = get_scorer("claude_code", model, prompt)
        summaries[model] = run_scoring(both_sets, sc, store)
        log.info("%s: %s", model, summaries[model].line())
    allscores = store.load()
    g_all = scores_frame(allscores, model_id=s["gold_model"])
    g = g_all.loc[g_all.index.isin(gold["review_id"])]
    rating = both_sets.set_index("review_id")["rating"].astype(float)
    rows = []
    for model in s["candidate_models"]:
        cf = scores_frame(allscores, model_id=model)
        row = metrics(cf.loc[cf.index.isin(gold["review_id"])], g, rating, f"claude_code:{model}")
        so_row = metrics(cf, g_all, rating, "x")  # seller-only P/R on gold + check set
        row.update(
            seller_only_precision=so_row["seller_only_precision"],
            seller_only_recall=so_row["seller_only_recall"],
            n_seller_only_gold=so_row["n_seller_only_gold"],
        )
        rows.append(row)
    base = add_baseline_tones(gold).set_index("review_id")
    for name, col in (("stars (rating−3)", "tone_stars"), ("vader (2×compound)", "tone_vader")):
        cand = pd.DataFrame({"tone": base[col].round().clip(-2, 2), "is_product_review": True})
        rows.append(metrics(cand, g, rating, name))
    res = pd.DataFrame(rows)

    retest_line = ""
    if retest:
        rt_path = PATHS.processed / "retest_scores.csv"
        sc = get_scorer("claude_code", s["bulk_model"], prompt)
        if not rt_path.exists():
            sub = gold.head(s["retest_size"])
            inputs = to_inputs(sub)
            out = []
            for i in range(0, len(inputs), s["batch_size"]):
                b = sc.score_batch(inputs[i : i + s["batch_size"]])
                out += [
                    {"review_id": r.id, "tone": r.tone, "is_product_review": r.is_product_review}
                    for r in b.results
                ]
            pd.DataFrame(out).to_csv(rt_path, index=False)
        r2 = pd.read_csv(rt_path, dtype={"review_id": str}).set_index("review_id")
        r1 = scores_frame(allscores, model_id=s["bulk_model"]).loc[r2.index]
        both = r1.join(r2, rsuffix="_2").dropna(subset=["tone", "tone_2"])
        same = float((both["tone"] == both["tone_2"]).mean())
        same_cls = float((r1["is_product_review"] == r2["is_product_review"].astype(bool)).mean())
        retest_line = (
            f"Test-retest ({s['bulk_model']}, {len(r2)} gold reviews scored twice, cache bypassed): "
            f"identical tone {same:.1%} of {len(both)} pairs; identical product/seller-only class {same_cls:.1%}."
        )

    # scorer choice: pre-registered rule
    q = {r["scorer"]: r["qwk"] for r in rows}
    haiku, sonnet = (
        q.get(f"claude_code:{s['candidate_models'][0]}"),
        q.get(f"claude_code:{s['candidate_models'][1]}"),
    )
    chosen = (
        s["candidate_models"][1]
        if sonnet is not None and haiku is not None and sonnet - haiku > 0.05
        else s["candidate_models"][0]
    )
    res.to_csv(PATHS.outputs / "scorer_validation.csv", index=False)
    lines = [
        "# Scorer validation",
        "",
        f"Gold set: {len(gold)} {gold_ticker} reviews (40 per star rating, spread across "
        f"{gold['review_date'].str[:4].nunique()} years), labelled by `{s['gold_model']}` with "
        f"`prompts/tone_v1.md` (sha256 `{prompt.sha256[:12]}…`). Gold: "
        f"{int((~g['is_product_review']).sum())} seller-only in the star-stratified set "
        f"({int((~g_all['is_product_review']).sum())} incl. check set), tone distribution "
        + ", ".join(f"{int(k):+d}: {v}" for k, v in g["tone"].value_counts().sort_index().items())
        + ".",
        "",
        "| Scorer | n | exact | within ±1 | QWK | Spearman vs stars | seller-only P | seller-only R |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        lines.append(
            f"| {r['scorer']} | {r['n_tone_pairs']} | {r['exact_agreement']:.1%} | {r['within_1']:.1%} | "
            f"{r['qwk']:.3f} | {r['spearman_vs_stars']:.3f} | {r['seller_only_precision']:.2f} | {r['seller_only_recall']:.2f} |"
        )
    lines += [
        "",
        retest_line,
        "",
        f"**Bulk scorer (pre-registered rule: Haiku unless Sonnet's QWK is > 0.05 higher): `{chosen}`.** "
        "Chosen on these numbers only; no outcome data had been pulled.",
        "",
        "Stars and VADER rows are reference points: stars can't detect seller-only reviews (precision is n/a).",
        "",
        "List-price-equivalent CLI cost of validation calls: "
        + ", ".join(
            f"{m} ${allscores.loc[allscores['model_id'] == m, 'cost_usd'].sum():.2f}"
            for m in summaries
        )
        + " (billed to the Claude subscription, not API credit).",
        "",
        f"Seller-only precision/recall are measured on the gold set plus a {len(so)}-review check set of "
        "reviews mentioning shipping/packaging/sellers (gold labels by the same gold model).",
    ]
    _write_md(PATHS.outputs / "scorer_validation.md", "\n".join(lines))
    (PATHS.cache / "chosen_scorer.json").write_text(json.dumps({"model": chosen}))

    # spot-check file for the owner (contains review text -> gitignored)
    spot = gold.sample(n=s["gold_spotcheck"], random_state=1).merge(
        allscores[allscores["model_id"] == s["gold_model"]][
            ["review_id", "tone", "is_product_review", "seller_only_reason", "tags", "rationale"]
        ],
        on="review_id",
        how="left",
    )
    spot["your_tone"] = ""
    spot["your_is_product_review"] = ""
    spot[
        [
            "review_id",
            "review_date",
            "rating",
            "title",
            "body",
            "tone",
            "is_product_review",
            "seller_only_reason",
            "tags",
            "rationale",
            "your_tone",
            "your_is_product_review",
        ]
    ].to_csv(PATHS.outputs / "gold_spotcheck.csv", index=False)
    return res


# ------------------------------------------------------------------------------ sampling / scoring
SAMPLE_START = date(2016, 1, 1)  # secondary window starts 2017; 4 baseline quarters before it


def step_sample(tickers: list[str] | None = None) -> pd.DataFrame:
    from reviewtone.aggregate import assign_quarters
    from reviewtone.sampling import population_counts, sample_company_quarters

    cols = [
        "review_id",
        "ticker",
        "company",
        "brand",
        "product_family",
        "parent_asin",
        "asin",
        "review_date",
        "rating",
        "title",
        "body",
        "verified_purchase",
        "helpful_votes",
        "source",
    ]
    r = assign_quarters(load_reviews(tickers, cols), calendars())
    r = r[pd.to_datetime(r["period_end"]) >= pd.Timestamp(SAMPLE_START)]
    cutoff, monthly = coverage_cutoff(load_reviews(None, ["review_date"]))
    monthly.to_csv(PATHS.outputs / "monthly_review_counts.csv", index=False)
    pop = population_counts(r)
    pop.to_csv(PATHS.processed / "population_counts.csv", index=False)
    sample = sample_company_quarters(r)
    sample.to_parquet(PATHS.processed / "scoring_sample.parquet", index=False)
    (PATHS.cache / "cutoff.json").write_text(json.dumps({"cutoff": cutoff.isoformat()}))
    return sample


def chosen_model() -> str:
    p = PATHS.cache / "chosen_scorer.json"
    return json.loads(p.read_text())["model"] if p.exists() else settings()["scoring"]["bulk_model"]


def step_score(tickers: list[str] | None = None, limit: int | None = None) -> str:
    from reviewtone.score.base import ScoreStore, get_scorer
    from reviewtone.score.runner import cost_gate, run_scoring

    sample = pd.read_parquet(PATHS.processed / "scoring_sample.parquet")
    if tickers:
        sample = sample[sample["ticker"].isin(tickers)]
    sc = get_scorer("claude_code", chosen_model())
    store = ScoreStore()
    todo = store.missing(sc, sample["review_id"].astype(str))
    # list-price-equivalent per review measured on the gold run (Haiku ≈ $0.0006/review incl. overhead)
    gold = (
        pd.read_csv(PATHS.processed / "gold_scores.csv")
        if (PATHS.processed / "gold_scores.csv").exists()
        else None
    )
    per = gold.loc[gold["model_id"] == sc.model, "cost_usd"].mean() if gold is not None else 0.001
    msg = cost_gate(len(todo) * float(per), billed=False)
    summary = run_scoring(sample, sc, store, limit=limit)
    return msg + "\n" + summary.line()


def scored_sample(tickers: list[str] | None = None) -> pd.DataFrame:
    """Sample joined to bulk LLM scores + stars/VADER baselines."""
    from reviewtone.aggregate import assign_quarters
    from reviewtone.score.base import Prompt, ScoreStore, get_scorer
    from reviewtone.score.validate import add_baseline_tones

    sample = pd.read_parquet(PATHS.processed / "scoring_sample.parquet")
    if tickers:
        sample = sample[sample["ticker"].isin(tickers)]
    sc = get_scorer("claude_code", chosen_model(), Prompt.load())
    scores = ScoreStore().load()
    scores = scores[
        (scores["model_version"] == sc.model_version)
        & (scores["prompt_sha256"] == sc.prompt.sha256)
    ]
    scores = scores.drop_duplicates("review_id", keep="first")
    df = sample.merge(
        scores[
            ["review_id", "tone", "is_product_review", "seller_only_reason", "tags", "confidence"]
        ],
        on="review_id",
        how="inner",
    )
    df["is_product_review"] = df["is_product_review"].astype(str).str.lower().eq("true")
    df["tone_llm"] = pd.to_numeric(df["tone"], errors="coerce")
    vader_cache = PATHS.cache / "vader.parquet"
    if vader_cache.exists():
        v = pd.read_parquet(vader_cache)
        need = df[~df["review_id"].isin(v["review_id"])]
    else:
        v, need = pd.DataFrame(columns=["review_id", "vader_compound"]), df
    if len(need):
        nv = add_baseline_tones(need)[["review_id", "vader_compound"]]
        v = pd.concat([v, nv], ignore_index=True)
        v.to_parquet(vader_cache, index=False)
    df = df.merge(v, on="review_id", how="left")
    df["tone_stars"] = df["rating"].astype(float) - 3
    df["tone_vader"] = 2 * df["vader_compound"]
    # period_* columns were serialised; recompute quarter fields to keep types clean
    df = assign_quarters(
        df.drop(
            columns=[
                "fiscal_year",
                "fiscal_quarter",
                "quarter_key",
                "quarter_label",
                "period_start",
                "period_end",
                "q_index",
            ]
        ),
        calendars(),
    )
    return df


def get_cutoff() -> date:
    return date.fromisoformat(json.loads((PATHS.cache / "cutoff.json").read_text())["cutoff"])


def step_aggregate(tickers: list[str] | None = None) -> pd.DataFrame:
    from reviewtone.aggregate import aggregate_all

    df = scored_sample(tickers)
    pop = pd.read_csv(PATHS.processed / "population_counts.csv")
    q = aggregate_all(df, cutoff=get_cutoff(), population=pop)
    q.to_csv(PATHS.processed / "quarterly_tone.csv", index=False)
    # aggregate-only copy for the public repo (no review text in it)
    q[q["level"].isin(["company", "product_family"])].to_csv(
        PATHS.outputs / "quarterly_tone.csv", index=False
    )
    return q


# ------------------------------------------------------------------------------ Phase 1 verification (SEC)
def _filer_type(f: pd.DataFrame) -> str:
    """Current annual-report form: whichever of 10-K / 20-F was filed most recently."""
    ann = f[f["form"].isin(["10-K", "20-F"])]
    return "unknown" if ann.empty else str(ann.sort_values("filingDate").iloc[-1]["form"])


def step_universe_verify() -> pd.DataFrame:
    """Check CIK / filer type / FYE against EDGAR and every 10-K/10-Q period-of-report date against
    the generated fiscal calendar. Also searches the latest annual report for 'Amazon'."""
    import re

    from reviewtone.fiscal import verify_against_filings
    from reviewtone.outcomes.sec import SecClient, filings_frame

    sec = SecClient()
    tick = sec.company_tickers()
    rows, cal_rows = [], []
    for c in universe():
        sub = sec.submissions(c.cik)
        f = filings_frame(sub)
        filer = _filer_type(f)
        periodic = f[f["form"].isin(["10-Q", "10-K", "20-F"]) & f["reportDate"].notna()]
        ends = [d.date() for d in periodic["reportDate"]]
        cal = c.fiscal_calendar(date(2010, 1, 1), date(2027, 12, 31))
        bad = verify_against_filings(
            cal.quarters, [d for d in ends if d.year >= 2012], tolerance_days=0
        )
        exch = ",".join(sub.get("exchanges") or [])
        amazon_note = ""
        ann = f[f["form"].isin(["10-K", "20-F"])].sort_values("filingDate").tail(1)
        if len(ann):
            a = ann.iloc[0]
            try:
                html = sec.document(c.cik, a["accessionNumber"], a["primaryDocument"]).decode(
                    "utf-8", "ignore"
                )
                text = re.sub(r"<[^>]+>", " ", html)
                text = re.sub(r"&#160;|&nbsp;", " ", text)
                text = re.sub(r"\s+", " ", text)
                hits = [m.start() for m in re.finditer(r"Amazon", text)]
                snippets = [text[max(0, h - 160) : h + 200].strip() for h in hits[:3]]
                amazon_note = (
                    f"{len(hits)} mentions in {a['form']} filed {a['filingDate'].date()}"
                    + (": " + " … ".join(snippets) if snippets else "")
                )
            except Exception as e:  # noqa: BLE001
                amazon_note = f"annual report not parsed: {e}"
        t = tick.get(c.ticker, {})
        rows.append(
            {
                "ticker": c.ticker,
                "cik_config": c.cik,
                "cik_sec": t.get("cik_str"),
                "cik_ok": t.get("cik_str") == c.cik,
                "name_sec": sub.get("name"),
                "exchange_config": c.exchange,
                "exchange_sec": exch,
                "filer_type_config": c.filer_type,
                "filer_type_sec": filer,
                "filer_ok": filer == c.filer_type,
                "fye_config": c.fiscal_year_end,
                "fye_sec": sub.get("fiscalYearEnd"),
                "n_period_dates_checked": len([d for d in ends if d.year >= 2012]),
                "calendar_mismatches": ";".join(map(str, bad)),
                "calendar_ok": not bad,
                "first_filing": f["filingDate"].min().date(),
                "amazon_exposure_note": amazon_note[:1500],
            }
        )
        for q in cal.quarters:
            if date(2015, 1, 1) <= q.period_end <= date(2027, 12, 31):
                cal_rows.append(
                    {
                        "ticker": c.ticker,
                        "fiscal_year": q.fiscal_year,
                        "fiscal_quarter": q.fiscal_quarter,
                        "label": q.label,
                        "period_start": q.period_start,
                        "period_end": q.period_end,
                        "matches_filing": q.period_end in set(ends),
                    }
                )
    out = pd.DataFrame(rows)
    out.to_csv(PATHS.outputs / "universe_verification.csv", index=False)
    pd.DataFrame(cal_rows).to_csv(PATHS.config / "fiscal_calendars.csv", index=False)
    _append_sources(sec.log)
    return out


def _append_sources(entries: list[dict]) -> None:
    if not entries:
        return
    p = PATHS.outputs / "sources.csv"
    df = pd.DataFrame(entries)
    if p.exists():
        df = pd.concat([pd.read_csv(p), df], ignore_index=True).drop_duplicates("url", keep="first")
    df.to_csv(p, index=False)


# ------------------------------------------------------------------------------ Phase 6 outcomes
def step_outcomes(tickers: list[str] | None = None, refresh: bool = False) -> dict:
    from reviewtone.outcomes.earnings_dates import earnings_dates
    from reviewtone.outcomes.prices import download_prices
    from reviewtone.outcomes.sec import SecClient, filings_frame, quarterly_revenue, require_prereg

    require_prereg()
    sec = SecClient()
    revs, rests, earns = [], [], []
    for c in universe():
        if tickers and c.ticker not in tickers:
            continue
        cal = c.fiscal_calendar(date(2012, 1, 1), date(2027, 12, 31))
        try:
            facts = sec.company_facts(c.cik, refresh=refresh)
            r, rs = quarterly_revenue(facts, cal, c.ticker, c.company, c.cik)
            revs.append(r)
            rests.append(rs)
        except FileNotFoundError:
            log.warning("%s: no XBRL company facts", c.ticker)
        f = filings_frame(sec.submissions(c.cik, refresh=refresh))
        earns.append(earnings_dates(f, cal, c.ticker))
    revenue = pd.concat(revs, ignore_index=True)
    revenue.to_csv(PATHS.processed / "revenue.csv", index=False)
    revenue.drop(columns="q_index").to_csv(PATHS.outputs / "revenue.csv", index=False)
    pd.concat(rests, ignore_index=True).to_csv(
        PATHS.outputs / "revenue_restatements.csv", index=False
    )
    earn = pd.concat(earns, ignore_index=True)
    earn.to_csv(PATHS.processed / "earnings_dates.csv", index=False)
    earn.to_csv(PATHS.outputs / "earnings_dates.csv", index=False)
    etfs = sorted({c.sector_etf for c in universe()} | {settings()["prices"]["market"]})
    prices = download_prices([c.ticker for c in universe()] + etfs)
    prices.to_csv(PATHS.processed / "prices.csv", index=False)
    _append_sources(
        sec.log
        + [
            {
                "url": "https://finance.yahoo.com (yfinance, auto_adjust=True)",
                "path": "data/raw/yfinance",
                "retrieved_at": pd.Timestamp.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        ]
    )
    return {"revenue_rows": len(revenue), "earnings_rows": len(earn), "price_rows": len(prices)}


# ------------------------------------------------------------------------------ Phase 7 evaluation
def outcomes_available() -> bool:
    return all(
        (PATHS.processed / f).exists() for f in ("revenue.csv", "earnings_dates.csv", "prices.csv")
    )


def step_evaluate() -> dict:
    from dataclasses import asdict  # noqa: F401

    from reviewtone.evaluate import build_evaluation, run_tests, verdict
    from reviewtone.outcomes.prices import returns_wide
    from reviewtone.outcomes.sec import require_prereg

    require_prereg()
    q = pd.read_csv(PATHS.processed / "quarterly_tone.csv", low_memory=False)
    revenue = pd.read_csv(PATHS.processed / "revenue.csv", parse_dates=["filed_date"])
    earnings = pd.read_csv(PATHS.processed / "earnings_dates.csv", parse_dates=["announce_date"])
    earnings["announce_date"] = earnings["announce_date"].dt.date
    revenue["filed_date"] = revenue["filed_date"].dt.date
    prices = pd.read_csv(PATHS.processed / "prices.csv")
    ret = returns_wide(prices)
    ev = build_evaluation(q, revenue, earnings, ret, get_cutoff())
    assert ev["lookahead_ok"].all(), (
        "look-ahead violation: an outcome was public before its signal date"
    )
    ev.to_csv(PATHS.processed / "evaluation.csv", index=False)
    ev.to_csv(PATHS.outputs / "evaluation.csv", index=False)
    misses = ev[(ev["status"] == "miss") & (ev["in_primary_eval"] | ev["in_secondary"])]
    misses.to_csv(PATHS.processed / "misses.csv", index=False)
    misses.to_csv(PATHS.outputs / "misses.csv", index=False)
    res = run_tests(ev)
    v = verdict(res)
    (PATHS.outputs / "test_results.json").write_text(
        json.dumps({**res, "verdict": v}, indent=2, default=str)
    )
    write_backtest_summary(ev, res, v)
    return v


def _fmt(x, d=3, pct=False):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "—"
    return f"{100 * x:.1f}%" if pct else f"{x:.{d}f}"


def write_backtest_summary(ev: pd.DataFrame, res: dict, v: dict) -> None:
    from statsmodels.stats.multitest import multipletests

    L = [
        "# Backtest summary",
        "",
        "_Research only — not investment advice._",
        "",
        f"**Verdict (pre-registered, primary window, Outcome A, LLM tone): {v['statement']}**",
        "",
        "Criterion checks: "
        + ", ".join(f"{k} = {'✅' if ok else '❌'}" for k, ok in v["checks"].items()),
        "",
        "## Coverage of the evaluation",
        "",
    ]
    for w, col in (
        ("primary (8 held-out quarters / company)", "in_primary_eval"),
        ("secondary (2017 → cutoff)", "in_secondary"),
    ):
        d = ev[(ev["measure"] == "llm") & ev[col]]
        L.append(
            f"- **{w}**: {len(d)} company-quarters; status counts: "
            + ", ".join(f"{k} {n}" for k, n in d["status"].value_counts().items())
        )
    L += [
        "",
        "## Outcome A — 2×2, hit rate vs base rate",
        "",
        "| measure | window | eligible w/ outcome | swings | hits | misses | false neg | hit rate [95% Wilson] | base rate | Fisher p (>) | OR |",
        "|---|---|---:|---:|---:|---:|---:|---|---:|---:|---:|",
    ]
    for r in res["two_by_two"]:
        ci = r["hit_ci"]
        L.append(
            f"| {r['measure']} | {r['window']} | {r['n_eligible']} | {r['n_swings']} | {r['hits']} | {r['misses']} | {r['false_neg']} | "
            f"{_fmt(r['hit_rate'], pct=True)} [{_fmt(ci[0], pct=True)}, {_fmt(ci[1], pct=True)}] | {_fmt(r['base_rate'], pct=True)} | "
            f"{_fmt(r['fisher_p_greater'])} | {_fmt(r['odds_ratio'], 2)} |"
        )
    L += [
        "",
        "## Spearman ρ(delta, outcome)",
        "",
        "| measure | window | outcome | ρ | p | n |",
        "|---|---|---|---:|---:|---:|",
    ]
    sp = pd.DataFrame(res["spearman"])
    # Holm across the secondary outcomes (B, C=CAR) for the llm measure, per window
    for w in sp["window"].unique():
        m = (
            (sp["measure"] == "llm")
            & (sp["window"] == w)
            & sp["outcome"].isin(["outcome_b_surprise", "car_m1_p1"])
            & sp["p"].notna()
        )
        if m.sum():
            sp.loc[m, "p_holm"] = multipletests(sp.loc[m, "p"], method="holm")[1]
    for _, r in sp.iterrows():
        holm = f" (Holm {_fmt(r.get('p_holm'))})" if pd.notna(r.get("p_holm", np.nan)) else ""
        L.append(
            f"| {r['measure']} | {r['window']} | {r['outcome']} | {_fmt(r['rho'])} | {_fmt(r['p'])}{holm} | {r['n']} |"
        )
    L += [
        "",
        "## Pooled OLS with company FE: A_change ~ delta + Δmean_stars + log(n)",
        "",
        "| measure | window | n | clusters | coef(delta) | cluster t | wild-cluster p |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for r in res["ols"]:
        L.append(
            f"| {r['measure']} | {r['window']} | {r['n']} | {r['clusters']} | {_fmt(r['coef'], 4)} | {_fmt(r['t'], 2)} | {_fmt(r['p_wild'])} |"
        )
    L += [
        "",
        "## Permutation (delta shuffled within company, 10,000×) and placebo (delta_{t+2})",
        "",
        "| measure | window | ρ | permutation p | placebo hit rate | placebo base | placebo swings | placebo ρ | placebo p |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for pr, pl in zip(res["permutation"], res["placebo"], strict=True):
        L.append(
            f"| {pr['measure']} | {pr['window']} | {_fmt(pr['rho'])} | {_fmt(pr['p_perm'])} | {_fmt(pl['hit_rate'], pct=True)} | "
            f"{_fmt(pl['base_rate'], pct=True)} | {pl['n_swings']} | {_fmt(pl['rho'])} | {_fmt(pl['p'])} |"
        )
    L += [
        "",
        "## Power",
        "",
        "With at most 12 companies × 8 held-out quarters (fewer after the min_n rule and unavailable outcomes), a hit-rate",
        "difference of 10–15 pp cannot be distinguished from zero; Wilson intervals above are correspondingly wide.",
        "Treat every number here as low-power evidence.",
        "",
        "Every miss is listed in `misses.csv` and in REPORT.md.",
    ]
    _write_md(PATHS.outputs / "backtest_summary.md", "\n".join(L))


# ------------------------------------------------------------------------------ Phase 8 outputs
def step_report_outputs() -> dict:
    """Charts + dashboard from whatever stages are complete."""
    from reviewtone import charts
    from reviewtone.dashboard import build_dashboard

    q = pd.read_csv(PATHS.processed / "quarterly_tone.csv", low_memory=False)
    products = pd.read_csv(PATHS.processed / "products.csv", dtype=str)
    pop = pd.read_csv(PATHS.processed / "population_counts.csv")
    ev = revenue = prices = None
    verdict_text = ""
    if (PATHS.processed / "evaluation.csv").exists():
        ev = pd.read_csv(PATHS.processed / "evaluation.csv")
        revenue = pd.read_csv(PATHS.processed / "revenue.csv")
        prices = pd.read_csv(PATHS.processed / "prices.csv")
        tr = PATHS.outputs / "test_results.json"
        if tr.exists():
            verdict_text = json.loads(tr.read_text())["verdict"]["statement"]
    made = []
    for c in universe():
        made += [
            charts.tone_chart(q, c.ticker),
            charts.delta_chart(q, c.ticker),
            charts.counts_chart(q, c.ticker),
        ]
        if prices is not None:
            made.append(charts.price_chart(prices, ev, c.ticker))
    if ev is not None:
        from reviewtone.outcomes.prices import returns_wide

        made += [charts.scatter_chart(ev, "primary"), charts.scatter_chart(ev, "secondary")]
        p, es = charts.event_study(returns_wide(prices), ev)
        es.to_csv(PATHS.outputs / "event_study.csv", index=False)
        made.append(p)
    dash = build_dashboard(q, products, pop, get_cutoff(), ev, revenue, prices, verdict_text)
    return {"charts": len(made), "dashboard": dash}
