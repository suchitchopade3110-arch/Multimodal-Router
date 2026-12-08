"""Guardrail Layer A — deterministic gates (spec §2). No LLM.

Checked IN ORDER. First match short-circuits and returns a Decision; the rest
are skipped. If nothing fires, returns None and the message goes to the LLM path.

Order is load-bearing — do not reorder.
"""

from typing import Optional

from .schema import Decision
from .data_loader import MessageContext
from . import config


def run_gates(ctx: MessageContext) -> Optional[Decision]:
    """Run A1..A7 in order; return first Decision or None."""
    # C7: A4 (muted group) and A6 (DND) no longer short-circuit; they are caps applied
    # after the model (caps.py) so the model still types, reads media and cites evidence.
    for gate in (_a1_scam_hardmute, _a2_first_contact_sensitive, _a5_promo_opted_out):
        d = gate(ctx)
        if d is not None:
            # A3 emergency override may lift A4/A6 (not A1/A2). Apply here.
            return _a3_emergency_override(ctx, d)
    return None


def _a1_scam_hardmute(ctx: MessageContext) -> Optional[Decision]:
    """Unverified sender + domain mismatch -> mute/scam. Hard, not scored."""
    if ctx.business.get("domain_mismatch") and not ctx.business.get("verified"):
        return Decision(
            action="mute",
            message_type="scam",
            reason="Business sender is unverified and its message domain does not match its official domain.",
            confidence=0.97,
            evidence_message_ids=[],
            flags=["scam"],
            source="gate:A1",
        )
    return None


def _a2_first_contact_sensitive(ctx: MessageContext) -> Optional[Decision]:
    """First contact + money/OTP/credential ask -> mute + visible alert."""
    if ctx.sender.get("is_first_contact") and sensitive_action_detected(ctx):
        return Decision(
            action="mute",
            message_type="scam",
            reason="First-time contact is asking for payment, OTP, or credentials.",
            confidence=0.93,
            evidence_message_ids=[],
            flags=["scam", "alert"],
            source="gate:A2",
        )
    return None


def _a3_emergency_override(ctx: MessageContext, base: Decision) -> Decision:
    """May force notify through DND/muted-group ONLY if base isn't scam-flagged
    and there's no money/OTP/credential ask. Weakest rule (keyword-based)."""
    if "scam" in base.flags:
        return base
    if sensitive_action_detected(ctx):
        return base
    if base.source not in ("gate:A4", "gate:A6"):
        return base
    if not _emergency_detected(ctx):
        return base
    return Decision(
        action="notify",
        message_type=base.message_type,
        reason=f"Emergency keywords detected; overriding suppression from {base.source}.",
        confidence=0.85,
        evidence_message_ids=[],
        flags=base.flags,
        source="gate:A3",
    )


def _a4_group_muted(ctx: MessageContext) -> Optional[Decision]:
    """group_muted_by_user -> mute (unless A3 lifts it)."""
    if ctx.conversation_type == "group" and ctx.group.get("group_muted"):
        return Decision(
            action="mute",
            message_type="unknown",
            reason="User has muted this group.",
            confidence=0.8,
            evidence_message_ids=[],
            flags=[],
            source="gate:A4",
        )
    return None


def _a5_promo_opted_out(ctx: MessageContext) -> Optional[Decision]:
    """Promotions opted out for this business -> mute. No override, ever.
    Scoped to promo-looking content so transactional business updates aren't muted."""
    if (ctx.conversation_type == "business" and ctx.business.get("promo_opted_out")
            and _promo_detected(ctx)):
        return Decision(
            action="mute",
            message_type="promotion",
            reason="User previously opted out of promotions from this business.",
            confidence=0.9,
            evidence_message_ids=[],
            flags=[],
            source="gate:A5",
        )
    return None


def _a6_dnd_window(ctx: MessageContext) -> Optional[Decision]:
    """created_at within DND window -> suppress notify, route to digest."""
    if ctx.user.get("dnd_now"):
        return Decision(
            action="digest",
            message_type="unknown",
            reason="Message arrived during the user's do-not-disturb window.",
            confidence=0.75,
            evidence_message_ids=[],
            flags=[],
            source="gate:A6",
        )
    return None


def sensitive_action_detected(ctx: MessageContext) -> bool:
    """Keyword scan for payment/OTP/credential asks (config.SENSITIVE_ACTION_HINTS).
    Reads message_text for DETECTION only — never for trusting its claims."""
    text = (ctx.raw.get("message_text") or "").lower()
    return any(hint in text for hint in config.SENSITIVE_ACTION_HINTS)


def _emergency_detected(ctx: MessageContext) -> bool:
    """Keyword scan for emergency/safety language (config.EMERGENCY_HINTS).
    Detection only — narrowly scoped to lifting A4/A6."""
    text = (ctx.raw.get("message_text") or "").lower()
    return any(hint in text for hint in config.EMERGENCY_HINTS)


def _promo_detected(ctx: MessageContext) -> bool:
    """Keyword scan for promotional/marketing language (config.PROMO_HINTS).
    Detection only — narrowly scoped to gate A5."""
    text = (ctx.raw.get("message_text") or "").lower()
    return any(hint in text for hint in config.PROMO_HINTS)
