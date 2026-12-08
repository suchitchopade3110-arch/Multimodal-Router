"""CLI entry point. Loads the dataset, routes every message, writes output.csv.

Usage:
    put GEMINI_API_KEY_1=... in .env (repo root), then: python code/main.py
"""

import csv

from router import config
import os
import sys

from router.data_loader import load_all
from router.runner import run_rows

OUTPUT_COLUMNS = [
    "message_id", "action", "message_type", "reason", "confidence", "evidence_message_ids",
]


def load_few_shot(tables) -> list[dict]:
    """A few sample_messages.csv rows for tone/format only — NEVER a lookup table."""
    sample = tables["sample_messages"]
    examples = []
    for action in ("notify", "digest", "mute"):
        rows = sample[sample["action"] == action]
        if not rows.empty:
            row = rows.iloc[0]
            examples.append({
                "action": row["action"],
                "message_type": row["message_type"],
                "reason": row["reason"],
            })
    return examples


def main() -> None:
    run_dir = sys.argv[1] if len(sys.argv) > 1 else os.path.join("runs", "latest")
    tables = load_all(config.DATASET_DIR)
    few_shot = load_few_shot(tables)

    rows = run_rows(tables["messages"].to_dict("records"), tables, few_shot,
                    trace_path=os.path.join(run_dir, "trace_messages.jsonl"))
    n_fallback = sum(1 for r in rows if r["reason"].startswith("fallback:"))
    print(f"flagged fallback rows: {n_fallback}/{len(rows)}")

    # One row per input message — no drops, no dupes (spec §1).
    assert len(rows) == len(tables["messages"]), "row count must match messages.csv"

    with open(config.OUTPUT_PATH, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=OUTPUT_COLUMNS)
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {len(rows)} rows -> {config.OUTPUT_PATH}")


if __name__ == "__main__":
    main()
