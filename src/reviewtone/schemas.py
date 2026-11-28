"""Typed records shared across the pipeline."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

TAGS = (
    "defect_failure",
    "quality_decline",
    "durability",
    "price_value",
    "performance_features",
    "ease_of_use",
    "battery_power",
    "customer_support",
    "counterfeit_suspected",
    "other",
)
SELLER_REASONS = (
    "shipping_delay",
    "packaging_damage",
    "wrong_or_used_item",
    "missing_parts_or_item",
    "seller_conduct",
    "amazon_logistics",
    "other",
)
Tag = Literal[TAGS]  # type: ignore[valid-type]
SellerReason = Literal[SELLER_REASONS]  # type: ignore[valid-type]


class ToneResult(BaseModel):
    """One scored review, as returned by any scorer."""

    id: str
    tone: int | None = Field(default=None, ge=-2, le=2)
    confidence: float = Field(ge=0.0, le=1.0)
    is_product_review: bool
    seller_only_reason: SellerReason | None = None
    tags: list[Tag] = Field(default_factory=list)
    rationale: str = ""

    @field_validator("rationale")
    @classmethod
    def _cap_words(cls, v: str) -> str:
        words = v.split()
        return " ".join(words[:20])

    @field_validator("tags")
    @classmethod
    def _dedupe_tags(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(v))

    @model_validator(mode="after")
    def _consistent(self) -> ToneResult:
        if self.is_product_review:
            if self.tone is None:
                raise ValueError("product review must have a tone")
            self.seller_only_reason = None
        else:
            self.tone = None
            if self.seller_only_reason is None:
                self.seller_only_reason = "other"
        return self


class ToneBatch(BaseModel):
    results: list[ToneResult]


def tone_batch_json_schema() -> dict:
    """JSON schema handed to the model (kept explicit rather than pydantic-generated so the
    contract the model sees is stable and readable)."""
    return {
        "type": "object",
        "properties": {
            "results": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "tone": {"type": ["integer", "null"], "minimum": -2, "maximum": 2},
                        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                        "is_product_review": {"type": "boolean"},
                        "seller_only_reason": {
                            "type": ["string", "null"],
                            "enum": [*SELLER_REASONS, None],
                        },
                        "tags": {"type": "array", "items": {"type": "string", "enum": list(TAGS)}},
                        "rationale": {"type": "string"},
                    },
                    "required": [
                        "id",
                        "tone",
                        "confidence",
                        "is_product_review",
                        "seller_only_reason",
                        "tags",
                        "rationale",
                    ],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["results"],
        "additionalProperties": False,
    }


REVIEW_COLUMNS = [
    "review_id",
    "source",
    "source_url",
    "actor_name",
    "actor_run_id",
    "company",
    "ticker",
    "brand",
    "product_family",
    "parent_asin",
    "asin",
    "review_date",
    "country",
    "rating",
    "title",
    "body",
    "verified_purchase",
    "vine",
    "helpful_votes",
    "variant_text",
    "retrieved_at",
    "raw_ref",
    "text_sha256",
]

SCORE_COLUMNS = [
    "review_id",
    "scorer",
    "model_id",
    "model_version",
    "prompt_version",
    "prompt_sha256",
    "tone",
    "confidence",
    "is_product_review",
    "seller_only_reason",
    "tags",
    "rationale",
    "scored_at",
    "cost_usd",
]
