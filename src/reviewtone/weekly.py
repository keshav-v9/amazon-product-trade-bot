"""Phase 9: weekly update (`rt weekly`).

Append-only by construction:
  * raw dumps go to dated folders and are never rewritten;
  * new review rows are appended to data/processed/live_reviews.csv with a run_id; existing rows
    are never edited (a correction is a new row with `supersedes=<review_id>`);
  * signals_log.csv and live_scorecard.csv are append-only; a rerun on the same day appends
    nothing new (keys: run_date+ticker+quarter, ticker+quarter+outcome);
  * derived files (aggregates, charts, dashboard) are regenerated from the append-only sources.
Exits non-zero on failure (the CLI wraps this).
"""

from __future__ import annotations

import csv
import logging
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd

from reviewtone.config import PATHS, settings, universe

log = logging.getLogger("reviewtone.weekly")

SIGNAL_COLUMNS = [
    "run_date",
    "ticker",
    "fiscal_quarter",
    "status",
    "n",
    "mean_tone",
    "baseline",
    "delta",
    "eligible",
    "negative_swing",
    "source",
]
SCORECARD_COLUMNS = [
    "graded_on",
    "ticker",
    "fiscal_quarter",
    "signal_date",
    "delta",
    "negative_swing",
    "yoy_t",
    "yoy_t1",
    "decelerated",
    "result",
    "filed_t1",
]


def append_rows(path: Path, rows: list[dict], columns: list[str], key: list[str]) -> int:
    """Append rows whose key is not already present. Never rewrites existing lines."""
    existing = set()
    if path.exists():
        old = pd.read_csv(path, dtype=str)
        existing = set(map(tuple, old[key].astype(str).to_numpy()))
    new = [r for r in rows if tuple(str(r[k]) for k in key) not in existing]
    if not new:
        return 0
    write_header = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        if write_header:
            w.writeheader()
        w.writerows(new)
    return len(new)


def run(today: date | None = None, skip_outcomes: bool = False) -> dict:
    from reviewtone.collect import apify_reviews
    from reviewtone.pipeline import step_aggregate

    today = today or date.today()
    run_id = today.isoformat()
    notes, errors, report = [], [], {"run_id": run_id}

    # 1-2. new live reviews (Apify) — append-only
    live_path = PATHS.processed / "live_reviews.csv"
    try:
        products = pd.read_csv(PATHS.processed / "products.csv", dtype=str)
        tracked = (
            products[products["notes"].str.contains("priority", na=False)]["parent_asin"]
            .unique()
            .tolist()
        )
        watermark = None
        if live_path.exists():
            watermark = (
                pd.to_datetime(pd.read_csv(live_path, usecols=["review_date"])["review_date"])
                .max()
                .date()
            )
        items, meta = apify_reviews.fetch(tracked, since=watermark)
        df = apify_reviews.normalize(items, meta, products)
        df["run_id"] = run_id
        df["supersedes"] = ""
        n_new = append_rows(live_path, df.to_dict("records"), [*df.columns], ["review_id"])
        notes.append(
            f"Apify: {len(items)} items, {n_new} new US reviews appended (watermark {watermark})."
        )
        report["cost_usd"] = meta.get("usage_usd")
    except apify_reviews.ApifyUnavailable as e:
        notes.append(
            f"Live reviews skipped: {e}. Live history therefore has 0 quarters — too short for any signal."
        )
    except Exception as e:  # noqa: BLE001
        errors.append(f"apify: {e}")

    # 3-4. aggregates from append-only sources (backtest sample; live once it exists)
    q = step_aggregate()
    comp = q[(q["measure"] == "llm") & (q["level"] == "company")]
    rows = [
        {
            "run_date": run_id,
            "ticker": r["ticker"],
            "fiscal_quarter": r["quarter_key"],
            "status": "provisional" if r["provisional"] else "final",
            "n": int(r["n_product_reviews"]),
            "mean_tone": r["mean_tone"],
            "baseline": r["baseline"],
            "delta": r["delta"],
            "eligible": bool(r["eligible"]),
            "negative_swing": bool(r["negative_swing"] and r["eligible"]),
            "source": "mcauley_2023",
        }
        for _, r in comp.sort_values("q_index").groupby("ticker").tail(2).iterrows()
    ]
    report["signals_appended"] = append_rows(
        PATHS.processed / "signals_log.csv",
        rows,
        SIGNAL_COLUMNS,
        ["run_date", "ticker", "fiscal_quarter", "source"],
    )

    # 6. grade live signals whose outcome has arrived (kept separate from the backtest)
    if not skip_outcomes:
        try:
            report["graded"] = grade_live(run_id)
        except Exception as e:  # noqa: BLE001
            errors.append(f"edgar: {e}")
    # 7. derived outputs
    try:
        from reviewtone.pipeline import step_report_outputs

        step_report_outputs()
    except Exception as e:  # noqa: BLE001
        errors.append(f"outputs: {e}")
    write_run_notes(today, report, notes, errors)
    report["errors"] = errors
    return report


def grade_live(run_id: str) -> int:
    """Grade logged live signals (source != backtest) whose t+1 revenue is now filed."""
    sig_path = PATHS.processed / "signals_log.csv"
    rev_path = PATHS.processed / "revenue.csv"
    if not sig_path.exists() or not rev_path.exists():
        return 0
    from reviewtone.pipeline import step_outcomes

    step_outcomes(refresh=True)
    sig = pd.read_csv(sig_path)
    live = sig[(sig["source"] == "apify") & (sig["status"] == "final") & sig["eligible"]]
    rev = pd.read_csv(rev_path)
    rows = []
    for _, s in live.drop_duplicates(["ticker", "fiscal_quarter"]).iterrows():
        y, qn = int(s["fiscal_quarter"][:4]), int(s["fiscal_quarter"][-1])
        i = y * 4 + qn - 1
        r = rev[rev["ticker"] == s["ticker"]].set_index("q_index")
        if i not in r.index or i + 1 not in r.index:
            continue
        yt, yt1 = r.loc[i, "yoy_growth"], r.loc[i + 1, "yoy_growth"]
        dec = bool(yt1 < yt)
        res = (
            ("hit" if dec else "miss")
            if s["negative_swing"]
            else ("false_negative" if dec else "true_negative")
        )
        rows.append(
            {
                "graded_on": run_id,
                "ticker": s["ticker"],
                "fiscal_quarter": s["fiscal_quarter"],
                "signal_date": "",
                "delta": s["delta"],
                "negative_swing": s["negative_swing"],
                "yoy_t": yt,
                "yoy_t1": yt1,
                "decelerated": dec,
                "result": res,
                "filed_t1": r.loc[i + 1, "filed_date"],
            }
        )
    return append_rows(
        PATHS.processed / "live_scorecard.csv",
        rows,
        SCORECARD_COLUMNS,
        ["ticker", "fiscal_quarter"],
    )


def write_run_notes(today: date, report: dict, notes: list[str], errors: list[str]) -> Path:
    p = PATHS.runs / f"{today.isoformat()}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# Weekly run {today.isoformat()}",
        "",
        f"Generated {datetime.now(UTC):%Y-%m-%d %H:%M UTC}.",
        "",
        "## What changed",
        *[f"- {n}" for n in notes],
        f"- signals_log rows appended: {report.get('signals_appended', 0)}",
        f"- live signals graded: {report.get('graded', 0)}",
        "",
        "## Cost",
        f"- Apify: {report.get('cost_usd') or 0}",
        "- Scoring: Claude Code CLI (subscription)",
        "",
        "## Errors",
        *([f"- {e}" for e in errors] or ["- none"]),
        "",
        "## Honest status",
        "- The backtest data ends at the McAuley crawl (cutoff "
        f"{settings()['windows'].get('cutoff', 'see cache/cutoff.json')}); weekly runs cannot extend it.",
        "- Live history needs ≥ 5 complete quarters with n ≥ 30 before the first live signal can be eligible.",
    ]
    p.write_text("\n".join(lines) + "\n")
    return p


def tracked_companies() -> list[str]:
    return [c.ticker for c in universe()]
