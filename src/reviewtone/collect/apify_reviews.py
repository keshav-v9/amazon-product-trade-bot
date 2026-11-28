"""Phase 3B: recent/live reviews via an Apify Amazon-reviews actor.

STATUS: not exercised in this build. No APIFY_TOKEN was available, so no actor was chosen or
tested and data/access_log.csv has no entries (see DECISIONS.md D-003, outputs/limitations.md).

How it is meant to run once a token exists:
  1. Pick one well-maintained actor in the Apify Store; set `apify.actor_id` in settings.yaml.
  2. `rt apify-test` runs it on the M510 (B003NR57BY) only and appends a row to
     data/access_log.csv (actor, version, input, n returned, earliest/latest date, whether
     most-recent sort and star filters work, cap per listing, cost, errors).
  3. Raw dataset items are saved unmodified under data/raw/apify/{YYYY-MM-DD}/{run_id}.json and
     normalised to the reviews.csv schema (source="apify"), US reviews only.
Field names differ between actors; `FIELD_MAP` must be checked against the chosen actor's output
during step 2 before any data is used.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
from datetime import UTC, date, datetime

import pandas as pd

from reviewtone.config import PATHS, settings
from reviewtone.schemas import REVIEW_COLUMNS

FIELD_MAP = {  # actor field -> our field (verify against the chosen actor)
    "reviewId": "review_id",
    "id": "review_id",
    "date": "review_date",
    "reviewDate": "review_date",
    "rating": "rating",
    "ratingScore": "rating",
    "title": "title",
    "reviewTitle": "title",
    "text": "body",
    "reviewDescription": "body",
    "isVerified": "verified_purchase",
    "verified": "verified_purchase",
    "isVine": "vine",
    "helpful": "helpful_votes",
    "variant": "variant_text",
    "country": "country",
    "reviewedIn": "country",
}


class ApifyUnavailable(RuntimeError):
    pass


def _client():
    tok = os.environ.get("APIFY_TOKEN", "").strip()
    actor = (settings().get("apify") or {}).get("actor_id")
    if not tok:
        raise ApifyUnavailable("APIFY_TOKEN not set")
    if not actor:
        raise ApifyUnavailable(
            "settings.yaml apify.actor_id not set (choose and test an actor first)"
        )
    from apify_client import ApifyClient

    return ApifyClient(tok), actor


def fetch(asins: list[str], since: date | None, max_items: int = 500) -> tuple[list[dict], dict]:
    client, actor = _client()
    run_input = {"asins": asins, "sort": "recent", "maxReviews": max_items, "country": "US"}
    run = client.actor(actor).call(run_input=run_input)
    items = list(client.dataset(run["defaultDatasetId"]).iterate_items())
    out = PATHS.raw / "apify" / date.today().isoformat()
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{run['id']}.json").write_text(json.dumps(items))
    return items, {
        "actor": actor,
        "run_id": run["id"],
        "input": run_input,
        "usage_usd": run.get("usageTotalUsd"),
    }


def normalize(items: list[dict], meta: dict, products: pd.DataFrame) -> pd.DataFrame:
    rows = []
    prod = products.drop_duplicates("parent_asin").set_index("parent_asin")
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    for it in items:
        r = {FIELD_MAP[k]: v for k, v in it.items() if k in FIELD_MAP}
        country = str(r.get("country", "US"))
        if "united states" not in country.lower() and country != "US":
            continue
        pa = it.get("parentAsin") or it.get("asin")
        if pa not in prod.index:
            continue
        p = prod.loc[pa]
        rid = (
            r.get("review_id")
            or hashlib.sha256(
                f"{pa}|{r.get('review_date')}|{r.get('title')}|{r.get('body')}".encode()
            ).hexdigest()[:24]
        )
        rows.append(
            {
                **{c: pd.NA for c in REVIEW_COLUMNS},
                **r,
                "review_id": f"az_{rid}",
                "source": "apify",
                "source_url": f"https://www.amazon.com/product-reviews/{pa}",
                "actor_name": meta["actor"],
                "actor_run_id": meta["run_id"],
                "company": p["company"],
                "ticker": p["ticker"],
                "brand": p["brand"],
                "product_family": p["product_family"],
                "parent_asin": pa,
                "asin": it.get("asin", pa),
                "country": "US",
                "retrieved_at": now,
                "raw_ref": f"apify/{date.today()}/{meta['run_id']}.json",
                "text_sha256": hashlib.sha256(
                    f"{r.get('title', '')}\n{r.get('body', '')}".encode()
                ).hexdigest(),
            }
        )
    return pd.DataFrame(rows, columns=REVIEW_COLUMNS)


def log_access(row: dict) -> None:
    p = PATHS.data / "access_log.csv"
    new = not p.exists()
    with open(p, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(row))
        if new:
            w.writeheader()
        w.writerow(row)
