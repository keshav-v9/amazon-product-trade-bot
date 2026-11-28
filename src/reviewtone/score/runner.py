"""Batch scoring with caching, retries, batch-splitting on failure, and cost gating."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field

import pandas as pd

from reviewtone.config import settings
from reviewtone.score.base import ReviewInput, Scorer, ScoreStore

log = logging.getLogger("reviewtone.score")


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class RunSummary:
    requested: int = 0
    cached: int = 0
    scored: int = 0
    failed: list[str] = field(default_factory=list)
    cost_usd: float = 0.0
    calls: int = 0
    seconds: float = 0.0

    def line(self) -> str:
        return (
            f"requested={self.requested} cached={self.cached} scored={self.scored} failed={len(self.failed)} "
            f"calls={self.calls} cost_usd(list-equivalent)={self.cost_usd:.4f} secs={self.seconds:.0f}"
        )


def cost_gate(
    estimate_usd: float, billed: bool, approve: bool = False, spent_so_far: float = 0.0
) -> str:
    """Stop paid runs above budget unless explicitly approved. Subscription-billed CLI runs
    (`billed=False`) only log the list-price-equivalent estimate."""
    b = settings()["budget"]
    msg = f"cost estimate ${estimate_usd:.2f} (per-run budget ${b['per_run_usd']:.2f}, total ${b['total_usd']:.2f})"
    if not billed:
        msg += " — Claude Code CLI bills the subscription, not API credit; logged, not gated"
    elif (
        estimate_usd > b["per_run_usd"] or spent_so_far + estimate_usd > b["total_usd"]
    ) and not approve:
        raise BudgetExceeded(msg + " — rerun with --approve to proceed")
    log.info(msg)
    return msg


def to_inputs(df: pd.DataFrame) -> list[ReviewInput]:
    return [
        ReviewInput(str(i), str(t) if pd.notna(t) else "", str(b) if pd.notna(b) else "")
        for i, t, b in zip(df["review_id"], df["title"], df["body"], strict=True)
    ]


def _score_with_split(
    scorer: Scorer, batch: Sequence[ReviewInput], retries: int, on_call: Callable[[], None]
):
    """Try a batch up to `retries` times; then split it in half and recurse. Returns (results, failed_ids)."""
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            on_call()
            return [scorer.score_batch(batch)], []
        except Exception as e:  # noqa: BLE001 - any scorer error is retried, then split
            last_err = e
            log.warning(
                "batch of %d failed (attempt %d/%d): %s",
                len(batch),
                attempt + 1,
                retries,
                str(e)[:200],
            )
            time.sleep(2 * (attempt + 1))
    if len(batch) == 1:
        log.error("giving up on %s: %s", batch[0].id, last_err)
        return [], [batch[0].id]
    mid = len(batch) // 2
    a, fa = _score_with_split(scorer, batch[:mid], retries, on_call)
    b, fb = _score_with_split(scorer, batch[mid:], retries, on_call)
    return a + b, fa + fb


def run_scoring(
    df: pd.DataFrame,
    scorer: Scorer,
    store: ScoreStore,
    batch_size: int | None = None,
    parallel: int | None = None,
    limit: int | None = None,
) -> RunSummary:
    s = settings()["scoring"]
    batch_size = batch_size or s["batch_size"]
    parallel = parallel or s["parallel_calls"]
    t0 = time.time()
    summary = RunSummary(requested=len(df))
    todo_ids = set(store.missing(scorer, df["review_id"].astype(str)))
    todo = df[df["review_id"].astype(str).isin(todo_ids)]
    if limit is not None:
        todo = todo.head(limit)
    summary.cached = len(df) - len(todo_ids)
    inputs = to_inputs(todo)
    batches = [inputs[i : i + batch_size] for i in range(0, len(inputs), batch_size)]
    calls = [0]

    def bump() -> None:
        calls[0] += 1

    done = 0
    with ThreadPoolExecutor(max_workers=parallel) as ex:
        futs = [ex.submit(_score_with_split, scorer, b, s["max_retries"], bump) for b in batches]
        for fut in as_completed(futs):
            results, failed = fut.result()
            for r in results:
                store.append(scorer, r)
                summary.scored += len(r.results)
                summary.cost_usd += r.cost_usd
            summary.failed += failed
            done += 1
            if done % 25 == 0 or done == len(batches):
                log.info(
                    "scored %d/%d batches (%d reviews, $%.3f list-eq)",
                    done,
                    len(batches),
                    summary.scored,
                    summary.cost_usd,
                )
    summary.calls = calls[0]
    summary.seconds = time.time() - t0
    return summary
