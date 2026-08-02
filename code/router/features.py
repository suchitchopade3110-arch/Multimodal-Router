"""Signal scoring (spec §5). These are INPUTS the LLM reasons over, not answers,
and none are output columns. Keep the math rough — don't over-tune weights.
"""

from dataclasses import dataclass

from .data_loader import MessageContext
from . import config


@dataclass
class Features:
    relationship_strength: float   # 0..1
    interruption_cost: float       # 0..1
    priority_score: int            # 0..100 (internal tiebreaker + digest ranking)


def compute_features(ctx: MessageContext, evidence: list[dict]) -> Features:
    rs = _relationship_strength(ctx, evidence)
    ic = _interruption_cost(ctx)
    ps = _priority_score(ctx, rs)
    return Features(rs, ic, ps)


_URGENCY_HINTS = (
    "urgent", "asap", "today", "now", "immediately", "deadline",
    "expire", "last chance", "please respond", "by tomorrow",
)


def _relationship_strength(ctx: MessageContext, evidence: list[dict]) -> float:
    """Reply frequency + speed to this sender, shared groups/role, open history."""
    base = 0.15 if ctx.sender.get("is_first_contact") else 0.45

    if evidence:
        opens = sum(e.get("message_opened", 0) for e in evidence)
        replies = sum(e.get("message_replied", 0) for e in evidence)
        n = len(evidence)
        engagement = (opens + replies) / (2 * n)
        base = 0.3 * base + 0.7 * engagement

    if ctx.group.get("role") == "admin":
        base = min(1.0, base + 0.2)

    return max(0.0, min(1.0, base))


def _interruption_cost(ctx: MessageContext) -> float:
    """DND position + today's notification load (daily_notification_summary)."""
    cost = 0.3
    if ctx.user.get("dnd_now"):
        cost += 0.3
    load = ctx.user.get("notifications_sent_today", 0) or 0
    cost += min(0.4, load / 10.0)
    return max(0.0, min(1.0, cost))


def _priority_score(ctx: MessageContext, relationship_strength: float) -> int:
    """Rough 0..100 blend of relationship, sender-relevance, historical engagement
    with this message_type, and urgency/deadline keywords. Tiebreaker only."""
    score = relationship_strength * 50

    text = (ctx.raw.get("message_text") or "").lower()
    if any(hint in text for hint in _URGENCY_HINTS):
        score += 25

    if ctx.conversation_type == "business":
        score -= 10
    if ctx.forwarded_count > config.FORWARD_DAMPEN_COUNT:
        score -= 20

    return int(max(0, min(100, round(score))))
