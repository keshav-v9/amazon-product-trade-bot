"""Scorer that runs Claude through the local Claude Code CLI in headless mode.

`claude -p --json-schema ...` returns schema-validated structured output and bills the user's
Claude subscription rather than an API key. Each call:

* runs in an empty temp directory with `--setting-sources ""` and `--tools ""`, so no project
  files, hooks or tools influence scoring;
* replaces Claude Code's system prompt with the versioned rubric (`--system-prompt`);
* is validated again with pydantic and must return exactly the ids it was given.

Limitation (logged in DECISIONS.md): the CLI does not expose `temperature`, so scores are not
guaranteed deterministic. We cache every score and measure test-retest agreement instead.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from functools import cached_property
from pathlib import Path

from pydantic import ValidationError

from reviewtone.config import settings
from reviewtone.schemas import ToneBatch, tone_batch_json_schema
from reviewtone.score.base import Prompt, ReviewInput, ScoredBatch, Scorer

INSTRUCTIONS = (
    "\n\n---\nYou will receive a JSON array of reviews. Score every review using the rubric above "
    "and return exactly one result per review id, via the structured output. Do not skip any id."
)


class ScorerError(RuntimeError):
    pass


def claude_bin() -> str:
    for cand in (
        os.environ.get("CLAUDE_BIN"),
        shutil.which("claude"),
        str(Path.home() / ".local/bin/claude"),
    ):
        if cand and Path(cand).exists():
            return cand
    raise ScorerError("Claude Code CLI not found; set CLAUDE_BIN")


class ClaudeCodeScorer(Scorer):
    name = "claude_code"

    def __init__(self, model: str, prompt: Prompt, timeout_s: int = 600):
        super().__init__(model, prompt)
        self.timeout_s = timeout_s
        self.max_chars = settings()["sampling"]["max_body_chars"]
        self._workdir = tempfile.mkdtemp(prefix="rt-claude-")

    @cached_property
    def cli_version(self) -> str:
        out = subprocess.run(
            [claude_bin(), "--version"], capture_output=True, text=True, check=True
        )
        return out.stdout.strip().split()[0]

    @property
    def model_version(self) -> str:
        # Model ids for this family carry no date suffix; pin the id + the CLI build that served it.
        return f"{self.model}@claude-code-{self.cli_version}"

    def _run(self, user_msg: str) -> dict:
        cmd = [
            claude_bin(),
            "-p",
            "--model",
            self.model,
            "--system-prompt",
            self.prompt.text + INSTRUCTIONS,
            "--tools",
            "",
            "--setting-sources",
            "",
            "--no-session-persistence",
            "--output-format",
            "json",
            "--json-schema",
            json.dumps(tone_batch_json_schema()),
        ]
        proc = subprocess.run(
            cmd,
            input=user_msg,
            capture_output=True,
            text=True,
            cwd=self._workdir,
            timeout=self.timeout_s,
        )
        if proc.returncode != 0:
            raise ScorerError(
                f"claude exited {proc.returncode}: {proc.stderr[-500:] or proc.stdout[-500:]}"
            )
        try:
            out = json.loads(proc.stdout)
        except json.JSONDecodeError as e:
            raise ScorerError(f"non-JSON CLI output: {proc.stdout[-300:]}") from e
        if out.get("is_error"):
            raise ScorerError(f"CLI error: {out.get('result')!r} {out.get('api_error_status')}")
        return out

    def score_batch(self, reviews: Sequence[ReviewInput]) -> ScoredBatch:
        payload = [r.payload(self.max_chars) for r in reviews]
        user_msg = "Reviews:\n" + json.dumps(payload, ensure_ascii=False)
        out = self._run(user_msg)
        try:
            batch = ToneBatch.model_validate(out.get("structured_output"))
        except ValidationError as e:
            raise ScorerError(f"schema validation failed: {e.errors()[:3]}") from e
        want = [r.id for r in reviews]
        got = [r.id for r in batch.results]
        if sorted(got) != sorted(want):
            raise ScorerError(
                f"id mismatch: missing={set(want) - set(got)} extra={set(got) - set(want)}"
            )
        usage = out.get("modelUsage") or {}
        served = max(usage, key=lambda k: usage[k].get("outputTokens", 0)) if usage else self.model
        if served != self.model:
            raise ScorerError(f"requested {self.model} but CLI served {served}")
        return ScoredBatch(
            results=batch.results,
            model_id=served,
            model_version=self.model_version,
            cost_usd=float(out.get("total_cost_usd") or 0.0),
        )
