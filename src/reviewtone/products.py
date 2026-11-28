"""Phase 2: map each company's Amazon listings to products.csv.

Discovery source for the backtest is the McAuley Lab Amazon Reviews 2023 item metadata (its
`store` field is the brand storefront name). Matching is by *exact* store name from
config/universe.yaml - never substring - so "Shark Industrial" or "SharkBite" can't leak into
SharkNinja. A broad prefix scan (`scan_candidates`) exists only to help curate those exact names
and to quantify what was left out (outputs/catalog_gaps.md).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import pandas as pd

from reviewtone.config import PATHS, Company, settings, universe

META_COLUMNS = {
    "parent_asin": "VARCHAR",
    "store": "VARCHAR",
    "title": "VARCHAR",
    "main_category": "VARCHAR",
    "categories": "JSON",
    "average_rating": "VARCHAR",
    "rating_number": "VARCHAR",
    "details": "JSON",
}

PRODUCT_COLUMNS = [
    "company",
    "ticker",
    "brand",
    "product_family",
    "parent_asin",
    "asin",
    "variant",
    "title",
    "url",
    "category",
    "is_official_store",
    "seller_of_record",
    "rating_count_at_discovery",
    "avg_rating_at_discovery",
    "discovery_source",
    "retrieved_at",
    "notes",
]


def mcauley_dir(snapshot: str | None = None) -> Path:
    base = PATHS.raw / "mcauley"
    if snapshot:
        return base / snapshot
    dated = sorted(
        p for p in base.iterdir() if p.is_dir() and re.match(r"\d{4}-\d{2}-\d{2}$", p.name)
    )
    if not dated:
        raise FileNotFoundError(
            f"no McAuley snapshot under {base}; run scripts/download_mcauley.sh"
        )
    return dated[-1]


def meta_files(snapshot: str | None = None) -> list[Path]:
    return sorted((mcauley_dir(snapshot) / "meta_categories").glob("meta_*.jsonl.gz"))


def _read_meta_sql(path: Path) -> str:
    cols = ", ".join(f"'{k}': '{v}'" for k, v in META_COLUMNS.items())
    return (
        f"read_json('{path}', format='newline_delimited', columns={{{cols}}}, "
        "maximum_object_size=67108864, ignore_errors=true)"
    )


def _slim_select(path: Path) -> str:
    cat = path.name.removeprefix("meta_").removesuffix(".jsonl.gz")
    return f"""
        select parent_asin, store,
               details->>'$.Brand' as brand_detail,
               title, main_category,
               categories::VARCHAR as categories,
               try_cast(average_rating as double) as average_rating,
               try_cast(rating_number as bigint) as rating_number,
               details->>'$."Model Name"' as model_name,
               coalesce(details->>'$."Item model number"', details->>'$."Model Number"') as model,
               details->>'$."Date First Available"' as date_first_available,
               '{cat}' as category_file
        from {_read_meta_sql(path)}
    """


def scan_candidates(
    prefix_regex: str, out: Path | None = None, snapshot: str | None = None
) -> pd.DataFrame:
    """Items whose lower(store) starts with any candidate brand token (curation aid)."""
    con = duckdb.connect()
    frames = []
    for f in meta_files(snapshot):
        q = f"select * from ({_slim_select(f)}) where regexp_matches(lower(store), ?)"
        frames.append(con.execute(q, [prefix_regex]).df())
    df = pd.concat(frames, ignore_index=True)
    if out:
        df.to_parquet(out, index=False)
    return df


def extract_universe_meta(
    companies: list[Company] | None = None, snapshot: str | None = None
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Exact-store-name match of every metadata file against the universe.

    Returns (matched, rejected). Split/licensed brand names are resolved with each brand's
    category/title rules; listings that still match two companies are rejected as ambiguous.
    """
    companies = companies or universe()
    rows = []
    for c in companies:
        for b in c.brands:
            for s in b.stores:
                rows.append((s, c.ticker, b.name))
    lookup = pd.DataFrame(rows, columns=["store", "ticker", "brand"])
    con = duckdb.connect()
    con.register("lookup", lookup)
    frames = []
    for f in meta_files(snapshot):
        q = f"select m.*, l.ticker, l.brand from ({_slim_select(f)}) m join lookup l using (store)"
        frames.append(con.execute(q).df())
    df = pd.concat(frames, ignore_index=True)

    brands = {(c.ticker, b.name): b for c in companies for b in c.brands}
    df["admitted"] = [
        brands[(t, b)].admits(cf, title)
        for t, b, cf, title in zip(
            df["ticker"], df["brand"], df["category_file"], df["title"], strict=True
        )
    ]
    rejected = df.loc[~df["admitted"]].assign(reject_reason="brand_rule")
    df = df.loc[df["admitted"]]
    n_comp = df.groupby("parent_asin")["ticker"].transform("nunique")
    ambiguous = df.loc[n_comp > 1].assign(reject_reason="ambiguous_company")
    df = df.loc[n_comp == 1]
    rejected = pd.concat([rejected, ambiguous], ignore_index=True)
    return df.drop(columns="admitted").reset_index(drop=True), rejected.drop(columns="admitted")


# ---------------------------------------------------------------- product families

# A consumer model token mixes letters and digits and is >= 3 chars: M510, MK270, H390, G502.
_MODEL_TOKEN = re.compile(r"\b(?=[A-Za-z]*\d)(?=\d*[A-Za-z])[A-Za-z0-9]{3,12}\b")
_NOISE = re.compile(
    r"\(discontinued by manufacturer\)|\b\d+(\.\d+)?\s?-?(fl\.?\s?oz|oz|ounces?|ml|l|lbs?|ct|count|"
    r"pack|pk|pcs|pieces?|inch|in|ft|feet|qt|quarts?|cups?|w|watts?|v|volts?|mah|gb|tb|hz|mm|cm|g|kg|"
    r"rolls?|sheets?|loads?|wipes?|bags?|gallons?|gal)\b|\bpack of \d+\b|\b\d+x\b|\b\d{3}-\d{4,7}\b",
    re.I,
)


def _is_missing(v: object) -> bool:
    return (
        v is None
        or (isinstance(v, float) and v != v)
        or str(v).strip().lower() in {"", "nan", "none", "n/a", "na"}
    )


def family_key(brand: str, title: str | None, model_name: str | None = None) -> str:
    """Collapse re-listings of the same product (colors, pack sizes, duplicate listings).

    Priority: a consumer model token in the title (M510, MK270), else the listing's "Model Name"
    detail, else the first five words of the title with sizes / counts / part numbers removed.
    Retailer part numbers (910-002235) are SKU-level - one per color - so they are not used.
    """
    t = _NOISE.sub(" ", title or "")
    tok = _MODEL_TOKEN.search(t)
    if tok:
        return f"{brand}|model:{tok.group(0).lower()}"
    if not _is_missing(model_name):
        m = re.sub(r"[^a-z0-9]+", "-", str(model_name).lower()).strip("-")
        if 2 <= len(m) <= 40:
            return f"{brand}|name:{m}"
    words = [
        w for w in re.findall(r"[a-z0-9]+", t.lower()) if w not in {"the", "and", "with", "for"}
    ]
    return f"{brand}|title:{'-'.join(words[:5])}"


def family_table(meta: pd.DataFrame) -> pd.DataFrame:
    """Families ranked by rating volume, flagged with the spec's priority rule
    (>= coverage_target of company rating volume, capped at max_per_company families)."""
    s = settings()["families"]
    fam = (
        meta.groupby(["ticker", "product_family"], as_index=False)
        .agg(
            ratings=("rating_number", "sum"),
            n_listings=("parent_asin", "nunique"),
            example_title=("title", "first"),
        )
        .sort_values(["ticker", "ratings", "product_family"], ascending=[True, False, True])
    )
    fam["company_ratings"] = fam.groupby("ticker")["ratings"].transform("sum")
    fam["cum_share_before"] = (fam.groupby("ticker")["ratings"].cumsum() - fam["ratings"]) / fam[
        "company_ratings"
    ]
    fam["rank"] = fam.groupby("ticker").cumcount() + 1
    fam["priority"] = (
        (fam["cum_share_before"] < s["coverage_target"])
        & (fam["rank"] <= s["max_per_company"])
        & (fam["ratings"] > 0)
    )
    return fam.reset_index(drop=True)


def build_products(
    meta: pd.DataFrame, priority_only: bool = False
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (products, family table).

    For the McAuley backtest every matched listing is kept (`priority_only=False`): scoring cost
    is controlled by sampling reviews per company-quarter, not by listing count, and dropping the
    long tail would bias tone toward best-sellers. The spec's 80%/50-family priority set is still
    computed and flagged (`notes` contains 'priority'); it drives live (Apify) collection, where
    cost does scale with listings. See DECISIONS.md D-010.
    """
    meta = meta.dropna(subset=["parent_asin"]).copy()
    meta["rating_number"] = meta["rating_number"].fillna(0).astype("int64")
    # Same parent_asin can appear in two category files; keep the record with most ratings.
    meta = meta.sort_values(
        ["rating_number", "parent_asin"], ascending=[False, True]
    ).drop_duplicates("parent_asin")
    meta["product_family"] = [
        family_key(b, t, m)
        for b, t, m in zip(meta["brand"], meta["title"], meta["model_name"], strict=True)
    ]
    fam = family_table(meta)
    sel = meta.merge(fam[["ticker", "product_family", "priority"]], on=["ticker", "product_family"])
    if priority_only:
        sel = sel.loc[sel["priority"]]
    comp = {c.ticker: c.company for c in universe()}
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    products = pd.DataFrame(
        {
            "company": sel["ticker"].map(comp),
            "ticker": sel["ticker"],
            "brand": sel["brand"],
            "product_family": sel["product_family"],
            "parent_asin": sel["parent_asin"],
            "asin": sel[
                "parent_asin"
            ],  # McAuley meta is parent-level; child ASINs come with reviews
            "variant": pd.NA,
            "title": sel["title"],
            "url": "https://www.amazon.com/dp/" + sel["parent_asin"],
            "category": sel["main_category"].fillna(sel["category_file"]),
            "is_official_store": pd.NA,  # not observable in McAuley metadata
            "seller_of_record": pd.NA,
            "rating_count_at_discovery": sel["rating_number"],
            "avg_rating_at_discovery": sel["average_rating"],
            "discovery_source": "mcauley_2023_meta:" + sel["category_file"],
            "retrieved_at": now,
            "notes": "store="
            + sel["store"]
            + ";model="
            + sel["model"].fillna("").astype(str)
            + sel["priority"].map({True: ";priority", False: ""}),
        }
    )[PRODUCT_COLUMNS].sort_values(["ticker", "product_family", "parent_asin"])
    return products.reset_index(drop=True), fam
