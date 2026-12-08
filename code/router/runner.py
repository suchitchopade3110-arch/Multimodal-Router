"""Run the pipeline over many rows: bounded concurrency, per-row error isolation,
one trace line per row written as each row finishes, results in input order."""

import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor

from .data_loader import build_context
from .pipeline import route_message
from .retrieval import EvidenceRetriever
from .gemini_call import _redact

# chosen: 4 parallel calls; ~18s/call measured on one probe -> ~10 min for 140 rows.
# 429s are retried in gemini_call, so a too-high value costs time, not rows.
WORKERS = int(os.environ.get("ROUTER_WORKERS", "4"))


def run_rows(rows: list[dict], tables: dict, few_shot: list[dict], trace_path: str) -> list[dict]:
    retriever = EvidenceRetriever(tables["message_history"], tables["message_events"])
    os.makedirs(os.path.dirname(trace_path) or ".", exist_ok=True)
    lock = threading.Lock()
    trace_file = open(trace_path, "w", encoding="utf-8")

    def one(row: dict) -> dict:
        trace: dict = {"message_id": row.get("message_id", "")}
        try:
            ctx = build_context(row, tables)
            out = route_message(ctx, retriever, few_shot, trace=trace).model_dump()
        except Exception as e:  # one bad row never stops the run
            trace.setdefault("flags", []).append("row_error")
            trace["error"] = f"{type(e).__name__}: {e}"[:300]
            out = {"message_id": row.get("message_id", ""), "action": "digest",
                   "message_type": "unknown", "reason": "fallback: row failed in pipeline.",
                   "confidence": 0.3, "evidence_message_ids": "none"}
        trace["final"] = out
        with lock:
            trace_file.write(_redact(json.dumps(trace, default=str)) + "\n")
            trace_file.flush()
        return out

    try:
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            results = list(pool.map(one, rows))   # map keeps input order
    finally:
        trace_file.close()
    return results
