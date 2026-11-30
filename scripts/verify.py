#!/usr/bin/env python
"""'Before you say it's done' checks -> outputs/verification.md

1. Trace 10 random scored reviews end to end: raw gz line -> normalized row -> score -> fiscal quarter
   (text is hashed, not printed, so the output can be committed).
2. Recompute quarterly_tone from the cached sample + scores and confirm it is identical.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections import defaultdict

import pandas as pd

from reviewtone.config import PATHS
from reviewtone.pipeline import calendars, scored_sample, step_aggregate


def trace(n: int = 10, seed: int = 11) -> list[str]:
    df = scored_sample().sample(n=n, random_state=seed)
    reviews = pd.read_parquet(
        PATHS.processed / "reviews.parquet", columns=["review_id", "raw_ref", "text_sha256"]
    )
    df = df.merge(reviews, on="review_id")
    want = defaultdict(list)
    for _, r in df.iterrows():
        path, q = r["raw_ref"].split("#")
        kv = dict(x.split("=") for x in q.split("&"))
        want[path].append((kv["user_id"], int(kv["timestamp"]), r))
    lines = [
        "| review_id | raw file | raw line found | text sha matches | rating | tone (llm) | product? | review date | fiscal quarter |",
        "|---|---|---|---|---:|---:|---|---|---|",
    ]
    cals = calendars()
    for path, items in want.items():
        keys = {(u.encode(), str(ts).encode()): r for u, ts, r in items}
        found = {}
        proc = subprocess.Popen(
            ["gzip", "-dc", str(PATHS.raw / path)], stdout=subprocess.PIPE, bufsize=1 << 20
        )
        for line in proc.stdout:
            for (u, ts), r in keys.items():
                if u in line and ts in line:
                    found[r["review_id"]] = json.loads(line)
            if len(found) == len(keys):
                proc.kill()
                break
        proc.wait()
        for (_u, _ts), r in keys.items():
            raw = found.get(r["review_id"])
            sha_ok = (
                raw is not None
                and hashlib.sha256(
                    ((raw.get("title") or "") + "\n" + (raw.get("text") or "")).encode()
                ).hexdigest()
                == r["text_sha256"]
            )
            q = cals[r["ticker"]].quarter_of(pd.Timestamp(r["review_date"]).date())
            lines.append(
                f"| {r['review_id']} | {path.split('/')[-1]} | {'yes' if raw else 'NO'} | {'yes' if sha_ok else 'NO'} | "
                f"{raw['rating'] if raw else '—'} | {r['tone_llm'] if pd.notna(r['tone_llm']) else 'null'} | "
                f"{r['is_product_review']} | {r['review_date']} | {r['ticker']} {q.label} (= {r['quarter_label']}) |"
            )
    return lines


def rerun_identical() -> str:
    before = pd.read_csv(PATHS.processed / "quarterly_tone.csv", low_memory=False)
    after = step_aggregate()
    after = pd.read_csv(PATHS.processed / "quarterly_tone.csv", low_memory=False)
    try:
        pd.testing.assert_frame_equal(before, after)
        return f"Re-aggregated {len(after):,} quarterly rows from the cached sample + scores: **identical**."
    except AssertionError as e:
        return f"Re-aggregation DIFFERS: {str(e)[:300]}"


if __name__ == "__main__":
    out = [
        "# Verification",
        "",
        "## 10 reviews traced raw → normalized → score → quarter",
        "",
        *trace(),
        "",
        "## Rerun from cache",
        "",
        rerun_identical(),
        "",
    ]
    (PATHS.outputs / "verification.md").write_text("\n".join(out) + "\n")
    print("\n".join(out))
