"""Action rules (change C4): the model DESCRIBES (type + three booleans), code DECIDES.

Checked in order, risk first, first match wins. Each rule names the structured
data it used, and rules that rely on history cite the history ids they read.
Caps (caps.py) still run afterwards and can only lower the action.
"""

from .schema import Decision
from .data_loader import MessageContext

# chosen: "most past messages from this sender were dismissed/muted/reported".
IGNORED_RATE = 0.5
MIN_HISTORY = 3          # chosen: don't call 1-2 messages a "pattern"
TRANSACTIONAL = {"business_update", "event", "payment"}
NOTIFY_TYPES = {"urgent", "personal", "event", "payment", "business_update"}


def _int(v) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def ignored_history(ctx: MessageContext, evidence: list[dict]) -> tuple[bool, list[str], str]:
    """Does this user habitually ignore this sender? Uses reactions to retrieved
    same-sender history, and for businesses the user_business_history counters."""
    # C9: `evidence` is the similarity-ranked retrieval (sender first, then look-alikes from
    # the group / user history): the signal is "similar messages were ignored" (measured:
    # sender-only recency missed sample 014 and 047, whose senders have 1-2 past messages).
    ignored = [e for e in evidence
               if e.get("notification_dismissed") or e.get("muted_after_message") or e.get("message_reported")]
    if len(evidence) >= MIN_HISTORY and len(ignored) / len(evidence) > IGNORED_RATE:
        return True, [e["message_id"] for e in ignored], (
            f"the user dismissed, muted or reported {len(ignored)} of the last {len(evidence)} similar messages")
    if ctx.conversation_type == "business":
        dismissed = _int(ctx.business.get("messages_dismissed_30d"))
        opened = _int(ctx.business.get("messages_opened_30d"))
        if dismissed >= MIN_HISTORY and dismissed > opened:
            return True, [], f"the user dismissed {dismissed} and opened {opened} messages from this business in 30 days"
    return False, [], ""


def _known_business(ctx: MessageContext) -> bool:
    """Verified business the user has an actual relationship with.
    C6: domain mismatch is NOT checked here; like gate A1, it only signals risk when
    the sender is also unverified (and that case never reaches this rule)."""
    return (ctx.business.get("verified") is True
            and bool(ctx.business.get("why_user_knows_account")))


def decide_action(d: Decision, ctx: MessageContext, evidence: list[dict]) -> Decision:
    f = d.facts

    def set_(action, rule, why="", ids=None, mtype=None):
        d.action = action
        d.source = f"{d.source}>{rule}"
        if mtype:
            d.message_type = mtype
        if why:
            d.reason = f"{d.reason.rstrip('.')}; {why}."
        if ids:
            d.evidence_message_ids = list(dict.fromkeys(list(d.evidence_message_ids) + ids))
        return d

    # R1 risk first: scam / spam always mute.
    if f.get("scam_signals") or d.message_type == "scam":
        if "scam" not in d.flags:
            d.flags.append("scam")
        return set_("mute", "R1:scam", mtype="scam" if d.message_type not in ("scam", "spam") else None)
    if d.message_type == "spam":
        return set_("mute", "R1:spam")

    # R2 real emergency interrupts.
    if f.get("safety_emergency"):
        return set_("notify", "R2:emergency")

    # R3 user habitually ignores this sender -> mute.
    ign, ids, why = ignored_history(ctx, evidence)
    if ign:
        return set_("mute", "R3:ignored_history", why, ids)

    # R4 promotions after an opt-out -> mute.
    if d.message_type == "promotion" and ctx.business.get("promo_opted_out"):
        return set_("mute", "R4:promo_opt_out", "the user opted out of promotions from this business")

    # R5 interrupt only for something that needs attention now, from a trusted source.
    if f.get("needs_attention_now") and d.message_type in NOTIFY_TYPES:
        if ctx.conversation_type != "business":
            return set_("notify", "R5:needs_attention")
        if d.message_type in TRANSACTIONAL and _known_business(ctx):
            return set_("notify", "R5:known_business")

    # R6 everything else that is safe -> digest.
    return set_("digest", "R6:default")
