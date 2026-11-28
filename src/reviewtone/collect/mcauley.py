"""Phase 3A: McAuley Lab Amazon Reviews 2023 -> normalized reviews.

Review files are 0.3-8 GB gzipped JSONL. DuckDB streams them and keeps only rows whose
parent_asin is in products.csv, so no file is ever loaded whole into memory. The per-category
filtered extracts are cached under data/cache/mcauley_extract/ (derived, re-creatable from raw).

The dataset has no review id. We use review_id = 'mc_' + sha256(user_id | timestamp | title |
body)[:24]. The spec suggests asin+date+title+body; we drop the ASIN because Amazon shares one
review pool across child ASINs *and* across duplicate parent listings (e.g. four M185 parent
ASINs carry ~60k ratings each), so the same review appears under several ASINs. user_id plus the
millisecond timestamp keeps two different people writing "Great!" on one day apart
(DECISIONS.md D-012). Duplicates keep the row from the parent listing with the most ratings.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from reviewtone.config import PATHS, universe
from reviewtone.products import mcauley_dir
from reviewtone.schemas import REVIEW_COLUMNS

REVIEW_JSON_COLUMNS = {
    "rating": "DOUBLE",
    "title": "VARCHAR",
    "text": "VARCHAR",
    "asin": "VARCHAR",
    "parent_asin": "VARCHAR",
    "user_id": "VARCHAR",
    "timestamp": "BIGINT",
    "helpful_vote": "BIGINT",
    "verified_purchase": "BOOLEAN",
}


def review_files(snapshot: str | None = None) -> list[Path]:
    return sorted((mcauley_dir(snapshot) / "review_categories").glob("*.jsonl.gz"))


def extract_dir() -> Path:
    d = PATHS.cache / "mcauley_extract"
    d.mkdir(parents=True, exist_ok=True)
    return d


def extract_category(path: Path, parent_asins: pd.Series, force: bool = False) -> Path:
    """Stream-filter one category file to the selected parent ASINs. Cached by asin-set hash.

    The file is streamed through `gzip -dc`; each line's parent_asin is located with a byte search
    and checked against a set, so the file is never held in memory and only matching lines are
    JSON-parsed. DuckDB's JSON reader (~20 h projected) and BSD `grep -F` with 90k patterns were
    both far slower on these files (DECISIONS.md D-014).
    """
    asins = sorted(set(parent_asins.dropna().astype(str)))
    tag = hashlib.sha256("\n".join(asins).encode()).hexdigest()[:10]
    out = extract_dir() / f"{path.name.removesuffix('.jsonl.gz')}__{tag}.parquet"
    if out.exists() and not force:
        return out
    keep = {a.encode() for a in asins}
    key = b'"parent_asin": "'
    rows = []
    # `gzip -dc` decompresses in a separate process; Python only does a byte search per line and
    # json-parses the (rare) matching lines.
    with subprocess.Popen(
        ["gzip", "-dc", str(path)], stdout=subprocess.PIPE, bufsize=1 << 20
    ) as proc:
        for line in proc.stdout:
            i = line.find(key)
            if i < 0:
                continue
            j = i + len(key)
            if line[j : line.find(b'"', j)] in keep:
                r = json.loads(line)
                rows.append({k: r.get(k) for k in REVIEW_JSON_COLUMNS})
    if proc.returncode != 0:
        raise RuntimeError(f"gzip failed on {path}")
    df = pd.DataFrame(rows, columns=list(REVIEW_JSON_COLUMNS))
    df = df.astype(
        {"rating": "float64", "timestamp": "int64", "helpful_vote": "int64"}, errors="ignore"
    )
    tmp = out.with_suffix(".tmp.parquet")
    df.to_parquet(tmp, index=False)
    tmp.rename(out)
    return out


def review_id(user_id: str, ts: int, title: str, body: str) -> str:
    key = "|".join([user_id or "", str(ts), title or "", body or ""])
    return "mc_" + hashlib.sha256(key.encode()).hexdigest()[:24]


def normalize(extracts: list[Path], products: pd.DataFrame, snapshot_dir: Path) -> pd.DataFrame:
    """Combine extracts, attach company/brand/family, apply brand date bounds, dedupe."""
    frames = []
    for p in extracts:
        df = pd.read_parquet(p)
        df["category_file"] = p.name.split("__")[0]
        frames.append(df)
    raw = (
        pd.concat(frames, ignore_index=True)
        if frames
        else pd.DataFrame(columns=[*REVIEW_JSON_COLUMNS, "category_file"])
    )
    prod = products.drop_duplicates("parent_asin")[
        ["parent_asin", "company", "ticker", "brand", "product_family", "rating_count_at_discovery"]
    ]
    df = raw.merge(prod, on="parent_asin", how="inner")
    df["review_dt"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df["review_date"] = df["review_dt"].dt.date

    # brand ownership windows (acquisitions / divestitures)
    bounds = {}
    for c in universe():
        for b in c.brands:
            bounds[(c.ticker, b.name)] = (b.since, b.until)
    keep = []
    for t, b, d in zip(df["ticker"], df["brand"], df["review_date"], strict=True):
        since, until = bounds.get((t, b), (None, None))
        keep.append((since is None or d >= since) and (until is None or d <= until))
    df = df.loc[keep].copy()

    df["review_id"] = [
        review_id(u, ts, t, x)
        for u, ts, t, x in zip(df["user_id"], df["timestamp"], df["title"], df["text"], strict=True)
    ]
    df = df.sort_values(
        ["rating_count_at_discovery", "parent_asin"], ascending=[False, True]
    ).drop_duplicates("review_id")
    rel = (
        snapshot_dir.relative_to(PATHS.raw)
        if snapshot_dir.is_relative_to(PATHS.raw)
        else snapshot_dir
    )
    retrieved = datetime.fromtimestamp(snapshot_dir.stat().st_mtime, UTC).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    out = pd.DataFrame(
        {
            "review_id": df["review_id"],
            "source": "mcauley_2023",
            "source_url": "https://amazon-reviews-2023.github.io/",
            "actor_name": pd.NA,
            "actor_run_id": pd.NA,
            "company": df["company"],
            "ticker": df["ticker"],
            "brand": df["brand"],
            "product_family": df["product_family"],
            "parent_asin": df["parent_asin"],
            "asin": df["asin"],
            "review_date": df["review_date"].astype(str),
            "country": "US",
            "rating": df["rating"],
            "title": df["title"],
            "body": df["text"],
            "verified_purchase": df["verified_purchase"],
            "vine": pd.NA,
            "helpful_votes": df["helpful_vote"],
            "variant_text": pd.NA,
            "retrieved_at": retrieved,
            "raw_ref": [
                f"{rel}/review_categories/{c}.jsonl.gz#user_id={u}&timestamp={ts}"
                for c, u, ts in zip(
                    df["category_file"], df["user_id"], df["timestamp"], strict=True
                )
            ],
            "text_sha256": [
                hashlib.sha256(((t or "") + "\n" + (b or "")).encode()).hexdigest()
                for t, b in zip(df["title"], df["text"], strict=True)
            ],
        }
    )[REVIEW_COLUMNS]
    return out.sort_values(["ticker", "review_date", "review_id"]).reset_index(drop=True)


def collect(
    products: pd.DataFrame,
    snapshot: str | None = None,
    categories: list[str] | None = None,
    workers: int = 4,
) -> pd.DataFrame:
    from concurrent.futures import ProcessPoolExecutor

    snap = mcauley_dir(snapshot)
    files = review_files(snapshot)
    if categories:
        files = [f for f in files if f.name.removesuffix(".jsonl.gz") in categories]
    # largest files first so the pool stays busy
    files = sorted(files, key=lambda f: f.stat().st_size, reverse=True)
    asins = products["parent_asin"]
    with ProcessPoolExecutor(max_workers=workers) as ex:
        extracts = list(ex.map(extract_category, files, [asins] * len(files)))
    return normalize(extracts, products, snap)
