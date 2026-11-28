"""Scorer using the Anthropic Message Batches API (needs ANTHROPIC_API_KEY).

Not used for the published results (the run used the Claude Code CLI scorer, see DECISIONS.md),
but kept so the pipeline can run in CI or for anyone with an API key. Temperature 0, structured
JSON via a forced tool call, pydantic validation, and per-item retry on invalid output.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Sequence

from pydantic import ValidationError

from reviewtone.config import settings
from reviewtone.schemas import ToneBatch, tone_batch_json_schema
from reviewtone.score.base import Prompt, ReviewInput, ScoredBatch, Scorer

# USD per million tokens (batch API = 50% of list). Used only for the pre-run cost estimate.
PRICES = {
    "claude-haiku-5-5": (0.5, 2.5),
    "claude-sonnet-5-5": (1.5, 7.5),
    "claude-opus-5-5": (2.5, 12.5),
}


class ClaudeApiScorer(Scorer):
    name = "claude_api"

    def __init__(self, model: str, prompt: Prompt):
        super().__init__(model, prompt)
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise RuntimeError("ANTHROPIC_API_KEY not set")
        import anthropic

        self.client = anthropic.Anthropic()
        self.max_chars = settings()["sampling"]["max_body_chars"]

    @property
    def model_version(self) -> str:
        return self.model

    def _request(self, custom_id: str, reviews: Sequence[ReviewInput]) -> dict:
        payload = [r.payload(self.max_chars) for r in reviews]
        return {
            "custom_id": custom_id,
            "params": {
                "model": self.model,
                "max_tokens": 4096,
                "temperature": 0,
                "system": self.prompt.text,
                "tools": [
                    {
                        "name": "submit_scores",
                        "description": "Submit tone scores",
                        "input_schema": tone_batch_json_schema(),
                    }
                ],
                "tool_choice": {"type": "tool", "name": "submit_scores"},
                "messages": [
                    {
                        "role": "user",
                        "content": "Reviews:\n" + json.dumps(payload, ensure_ascii=False),
                    }
                ],
            },
        }

    def score_batch(self, reviews: Sequence[ReviewInput]) -> ScoredBatch:
        batch = self.client.messages.batches.create(requests=[self._request("b0", reviews)])
        while batch.processing_status != "ended":
            time.sleep(10)
            batch = self.client.messages.batches.retrieve(batch.id)
        for res in self.client.messages.batches.results(batch.id):
            if res.result.type != "succeeded":
                raise RuntimeError(f"batch item failed: {res.result.type}")
            msg = res.result.message
            block = next(b for b in msg.content if b.type == "tool_use")
            try:
                parsed = ToneBatch.model_validate(block.input)
            except ValidationError as e:
                raise RuntimeError(f"invalid JSON from model: {e.errors()[:3]}") from e
            pin, pout = PRICES.get(self.model, (0, 0))
            cost = (msg.usage.input_tokens * pin + msg.usage.output_tokens * pout) / 1e6
            return ScoredBatch(parsed.results, msg.model, msg.model, cost)
        raise RuntimeError("empty batch result")
