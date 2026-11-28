"""Pluggable scorer interface + the append-only score cache.

A score is identified by (review_id, scorer, model_version, prompt_sha256). `ScoreStore.missing`
returns only the reviews that have no score under the current key, so re-running never pays twice
and changing the rubric (new hash) or model (new version) re-scores deliberately, never silently.
"""

from __future__ import annotations

import csv
import hashlib
import threading
from abc import ABC, abstractmethod
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from reviewtone.config import PATHS, settings
from reviewtone.schemas import SCORE_COLUMNS, ToneResult


@dataclass(frozen=True)
class Prompt:
    version: str
    text: str

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode()).hexdigest()

    @classmethod
    def load(cls, path: str | Path | None = None) -> Prompt:
        p = Path(path or PATHS.root / settings()["scoring"]["prompt_file"])
        return cls(version=p.stem, text=p.read_text())


@dataclass(frozen=True)
class ReviewInput:
    id: str
    title: str
    body: str

    def payload(self, max_chars: int) -> dict[str, str]:
        body = self.body or ""
        if len(body) > max_chars:
            body = body[:max_chars] + " …[truncated]"
        return {"id": self.id, "title": self.title or "", "body": body}


@dataclass
class ScoredBatch:
    results: list[ToneResult]
    model_id: str
    model_version: str
    cost_usd: float


class Scorer(ABC):
    name: str = "base"

    def __init__(self, model: str, prompt: Prompt):
        self.model = model
        self.prompt = prompt

    @property
    @abstractmethod
    def model_version(self) -> str:
        """Exact, pinned model identifier recorded with every score."""

    @abstractmethod
    def score_batch(self, reviews: Sequence[ReviewInput]) -> ScoredBatch:
        """Score one batch. Must return exactly one result per input id, or raise."""

    def key(self) -> tuple[str, str, str]:
        return (self.name, self.model_version, self.prompt.sha256)


class ScoreStore:
    """Append-only CSV of scores (data/processed/scores.csv by default)."""

    def __init__(self, path: Path | None = None):
        self.path = path or PATHS.processed / "scores.csv"
        self._lock = threading.Lock()

    def load(self) -> pd.DataFrame:
        if not self.path.exists():
            return pd.DataFrame(columns=SCORE_COLUMNS)
        return pd.read_csv(
            self.path, dtype={"review_id": str, "tags": str, "seller_only_reason": str}
        )

    def done_ids(self, scorer: str, model_version: str, prompt_sha: str) -> set[str]:
        df = self.load()
        m = (
            (df["scorer"] == scorer)
            & (df["model_version"] == model_version)
            & (df["prompt_sha256"] == prompt_sha)
        )
        return set(df.loc[m, "review_id"].astype(str))

    def missing(self, scorer: Scorer, ids: Iterable[str]) -> list[str]:
        done = self.done_ids(*scorer.key())
        return [i for i in ids if i not in done]

    def append(self, scorer: Scorer, batch: ScoredBatch) -> None:
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        per = batch.cost_usd / max(len(batch.results), 1)
        rows = [
            {
                "review_id": r.id,
                "scorer": scorer.name,
                "model_id": batch.model_id,
                "model_version": batch.model_version,
                "prompt_version": scorer.prompt.version,
                "prompt_sha256": scorer.prompt.sha256,
                "tone": "" if r.tone is None else r.tone,
                "confidence": round(r.confidence, 4),
                "is_product_review": r.is_product_review,
                "seller_only_reason": r.seller_only_reason or "",
                "tags": ";".join(r.tags),
                "rationale": r.rationale,
                "scored_at": now,
                "cost_usd": round(per, 6),
            }
            for r in batch.results
        ]
        with self._lock:
            new = not self.path.exists()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", newline="") as f:
                w = csv.DictWriter(f, fieldnames=SCORE_COLUMNS)
                if new:
                    w.writeheader()
                w.writerows(rows)


def get_scorer(
    name: str | None = None, model: str | None = None, prompt: Prompt | None = None
) -> Scorer:
    s = settings()["scoring"]
    name = name or s["scorer"]
    model = model or s["bulk_model"]
    prompt = prompt or Prompt.load()
    if name == "claude_code":
        from reviewtone.score.claude_code import ClaudeCodeScorer

        return ClaudeCodeScorer(model, prompt)
    if name == "claude_api":
        from reviewtone.score.claude import ClaudeApiScorer

        return ClaudeApiScorer(model, prompt)
    if name == "jev":
        from reviewtone.score.jev import JevScorer

        return JevScorer(model, prompt)
    raise ValueError(f"unknown scorer {name}")
