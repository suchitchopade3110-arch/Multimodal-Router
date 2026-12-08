"""Per-message orchestration. This is the spine — the fixed order the whole
design depends on. Read top-to-bottom, it IS the pipeline:

    gates (Layer A) --short-circuit--> done
        else: retrieve -> features -> Gemini (+media) -> caps (Layer B) -> validate -> row

Every stage writes what it did into `trace` (one JSON line per row).
"""

from typing import Optional

from .schema import OutputRow, finalize
from .data_loader import MessageContext
from .retrieval import EvidenceRetriever
from .features import compute_features
from .gates import run_gates
from .caps import apply_caps
from .rules import decide_action
from . import gemini_call


def route_message(ctx: MessageContext, retriever: EvidenceRetriever,
                  few_shot: list[dict], trace: Optional[dict] = None) -> OutputRow:
    trace = trace if trace is not None else {}
    trace["message_id"] = ctx.message_id

    # --- Layer A: deterministic, may short-circuit ---
    decision = run_gates(ctx)
    if decision is not None:
        trace["path"] = decision.source
        trace["flags"] = trace.get("flags", []) + decision.flags
        return finalize(ctx.message_id, decision, retrieved_ids=set())

    # --- Undecided middle: retrieve -> score -> one Gemini call ---
    evidence = retriever.retrieve(ctx)
    feats = compute_features(ctx, evidence)
    trace["retrieved"] = [e["message_id"] for e in evidence]
    trace["features"] = vars(feats)
    decision = gemini_call.decide(ctx, feats, evidence, few_shot, trace=trace)
    trace["model_decision"] = {"type": decision.message_type, "facts": decision.facts,
                               "conf": decision.confidence, "source": decision.source}
    if decision.source == "llm":          # flagged fallbacks / stub keep their own action
        decision = decide_action(decision, ctx, evidence)

    # --- Layer B: post-hoc caps (ratchet down only) ---
    decision = apply_caps(decision, ctx, feats)
    trace["path"] = decision.source
    trace["flags"] = trace.get("flags", []) + decision.flags

    return finalize(ctx.message_id, decision, retrieved_ids=EvidenceRetriever.ids(evidence))
