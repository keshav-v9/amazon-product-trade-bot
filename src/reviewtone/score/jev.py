"""Jev (TypeSafe AI) scorer — interface placeholder.

The spec prefers Jev when a TYPESAFE_API_KEY or OPENROUTER_API_KEY is present. No key was
available for this run, so the request/response mapping could not be tested against the live API.
Rather than ship untested request code, this class refuses to run and tells you why; the planned
mapping is documented here so it can be implemented and validated on the gold set:

* tone           -> one Score question over the five rubric levels (−2..+2), take the argmax and
                    keep the level probabilities as `confidence`
* is_product     -> one boolean question ("Is this review only about seller/shipping?")
* each tag       -> one probability question per tag; tag applied when p >= 0.5
* model_version  -> pin the exact Jev version string returned by the API on every score

See outputs/limitations.md ("Scorer").
"""

from __future__ import annotations

import os
from collections.abc import Sequence

from reviewtone.score.base import Prompt, ReviewInput, ScoredBatch, Scorer


class JevScorer(Scorer):
    name = "jev"

    def __init__(self, model: str, prompt: Prompt):
        super().__init__(model, prompt)
        if not (os.environ.get("TYPESAFE_API_KEY") or os.environ.get("OPENROUTER_API_KEY")):
            raise RuntimeError("Jev needs TYPESAFE_API_KEY or OPENROUTER_API_KEY")
        raise NotImplementedError(
            "Jev mapping not implemented: no API key was available to validate it. "
            "Implement per the module docstring and validate on the gold set before use."
        )

    @property
    def model_version(self) -> str:  # pragma: no cover
        raise NotImplementedError

    def score_batch(self, reviews: Sequence[ReviewInput]) -> ScoredBatch:  # pragma: no cover
        raise NotImplementedError
