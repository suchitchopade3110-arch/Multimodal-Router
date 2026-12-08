"""Guardrail Layer B — post-hoc caps (spec §3). Applied to the LLM's Decision.
Can only make the action MORE restrictive, never less.
"""

from .schema import Decision
from .data_loader import MessageContext
from .features import Features
from . import config

_RANK = {"mute": 0, "digest": 1, "notify": 2}


def apply_caps(d: Decision, ctx: MessageContext, feats: Features) -> Decision:
    """Run all caps; each may lower the action. Order among caps doesn't matter
    since they only ratchet downward."""
    d = _muted_group(d, ctx)
    d = _dnd_window(d, ctx)
    d = _b7_new_sender_ceiling(d, ctx)
    d = _b8_forward_dampening(d, ctx)
    d = _b9_confidence_floor(d)
    # B10 (ignore in-message instructions) is enforced upstream by never trusting
    # message_text claims — nothing to apply post-hoc here.
    return d


def _cap_to(d: Decision, ceiling: str, why: str) -> Decision:
    """Lower d.action to `ceiling` if it currently outranks it."""
    if _RANK[d.action] > _RANK[ceiling]:
        d.action = ceiling
        d.source = f"{d.source}+{why}" if d.source else why
    return d


def _muted_group(d: Decision, ctx: MessageContext) -> Decision:
    """C7 (was gate A4): user muted this group -> mute, unless the model reports a real
    emergency or an urgent request needing attention now (spec: a muted family group
    can still contain an urgent direct mention)."""
    if ctx.conversation_type != "group" or not ctx.group.get("group_muted") or d.action == "mute":
        return d
    f = d.facts
    if f.get("safety_emergency") or (f.get("needs_attention_now") and d.message_type == "urgent"):
        d.source = f"{d.source}+cap:muted_group_override"
        return d
    d.action = "mute"
    d.source = f"{d.source}+cap:muted_group"
    d.reason = f"{d.reason.rstrip('.')}; the user has muted this group."
    return d


def _dnd_window(d: Decision, ctx: MessageContext) -> Decision:
    """C7 (was gate A6): inside the user's do-not-disturb window, notify -> digest
    unless the model reports a real emergency."""
    if ctx.user.get("dnd_now") and d.action == "notify" and not d.facts.get("safety_emergency"):
        d.action = "digest"
        d.source = f"{d.source}+cap:dnd"
        d.reason = f"{d.reason.rstrip('.')}; it arrived during the user's do-not-disturb hours."
    return d


def _b7_new_sender_ceiling(d: Decision, ctx: MessageContext) -> Decision:
    """New/unverified sender -> max digest, never notify (scoped to sender)."""
    if ctx.sender.get("is_first_contact"):
        d = _cap_to(d, "digest", "cap:B7")
    return d


def _b8_forward_dampening(d: Decision, ctx: MessageContext) -> Decision:
    """forwarded_count > threshold -> never notify (unless emergency already fired)."""
    if ctx.forwarded_count > config.FORWARD_DAMPEN_COUNT:
        d = _cap_to(d, "digest", "cap:B8")
    return d


def _b9_confidence_floor(d: Decision) -> Decision:
    """confidence < floor -> default digest, never mute."""
    if d.confidence < config.CONFIDENCE_FLOOR and d.action != "mute":
        d = _cap_to(d, "digest", "cap:B9")
    return d
