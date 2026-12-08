"""Types and the one central validation point (spec §1 enforcement).

`Decision` is the internal representation passed between stages.
`OutputRow` is the validated, on-disk shape. Enum + evidence checks live ONLY
here — no other stage re-implements them.
"""

from dataclasses import dataclass, field
from typing import Optional

from pydantic import BaseModel, ValidationError, field_validator

from . import config


@dataclass
class Decision:
    """Internal, pre-validation. Carries provenance so every row is auditable."""
    action: str
    message_type: str
    reason: str
    confidence: float
    evidence_message_ids: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)   # e.g. "scam", "alert"
    source: str = ""                                  # e.g. "gate:A1", "llm", "cap:B7"
    facts: dict = field(default_factory=dict)         # model-described booleans (C4)


class OutputRow(BaseModel):
    """Validated output. Bad enum/evidence -> raise, caller falls back."""
    message_id: str
    action: str
    message_type: str
    reason: str
    confidence: float
    evidence_message_ids: str   # "none" or "id;id;id"

    @field_validator("action")
    @classmethod
    def _action_enum(cls, v: str) -> str:
        if v not in config.ACTIONS:
            raise ValueError(f"invalid action: {v!r}")
        return v

    @field_validator("message_type")
    @classmethod
    def _type_enum(cls, v: str) -> str:
        if v not in config.MESSAGE_TYPES:
            raise ValueError(f"invalid message_type: {v!r}")
        return v

    @field_validator("reason")
    @classmethod
    def _reason_nonempty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("reason must be non-empty")
        return v.strip()


def finalize(message_id: str, decision: Decision, retrieved_ids: set[str]) -> OutputRow:
    """Turn a Decision into a validated OutputRow.

    - Drops any evidence ID not in `retrieved_ids` (hallucination guard, spec §1).
    - Enforces the scam invariant one last time (spec §2 rule 3).
    - On validation failure, fall back to unknown/digest rather than crashing.
    """
    kept_ids = [i for i in decision.evidence_message_ids if i in retrieved_ids]
    evidence_str = ";".join(kept_ids) if kept_ids else "none"

    action = decision.action
    if "scam" in decision.flags and action == "notify":
        action = "mute"

    confidence = max(0.0, min(1.0, decision.confidence))

    try:
        return OutputRow(
            message_id=message_id,
            action=action,
            message_type=decision.message_type,
            reason=decision.reason,
            confidence=confidence,
            evidence_message_ids=evidence_str,
        )
    except ValidationError:
        return OutputRow(
            message_id=message_id,
            action="digest",
            message_type="unknown",
            reason="fallback: decision failed validation",
            confidence=0.5,
            evidence_message_ids="none",
        )
