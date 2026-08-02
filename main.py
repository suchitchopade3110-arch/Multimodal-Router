"""Batch runner: route every row of sample_messages.csv through the pipeline
and write predictions to dataset/output.csv in the exact required schema.

    python main.py                      # runs on sample_messages.csv
    INPUT_CSV=messages python main.py   # or any table name under DATASET_DIR

Column order written (spec): message_id, action, message_type,
reason, confidence, evidence_message_ids
"""

import csv
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "code"))

from router import config
from router.data_loader import load_all, build_context
from router.retrieval import EvidenceRetriever
from router.pipeline import route_message

OUTPUT_COLUMNS = [
    "message_id", "action", "message_type",
    "reason", "confidence", "evidence_message_ids",
]


def run() -> None:
    input_name = os.environ.get("INPUT_CSV", "messages")
    tables = load_all(config.DATASET_DIR)

    if input_name not in tables:
        raise SystemExit(f"Input table '{input_name}.csv' not found in {config.DATASET_DIR}")

    rows = tables[input_name]
    retriever = EvidenceRetriever(tables["message_history"], tables["message_events"])

    # Few-shot pool = the labeled sample set, minus the row being scored (no leakage).
    labeled = tables.get("sample_messages")
    pool = labeled.to_dict("records") if labeled is not None else []

    out_rows = []
    for rec in rows.to_dict("records"):
        ctx = build_context(rec, tables)
        few_shot = [r for r in pool if str(r.get("message_id")) != ctx.message_id]
        result = route_message(ctx, retriever, few_shot=few_shot).model_dump()
        out_rows.append({col: result.get(col, "") for col in OUTPUT_COLUMNS})

    out_path = os.path.abspath(config.OUTPUT_PATH)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=OUTPUT_COLUMNS)
        w.writeheader()
        w.writerows(out_rows)

    print(f"Pipeline execution complete. Wrote {len(out_rows)} rows to {out_path}")


if __name__ == "__main__":
    run()
