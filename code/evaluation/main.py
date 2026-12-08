"""Evaluation (spec §9). Runs the SAME pipeline against the 30 labeled rows in
sample_messages.csv and prints one report. Re-run on every rule/prompt change.

Usage:
    python code/evaluation/main.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # make `router` importable

from router import config
import os

from router.data_loader import load_all
from router.runner import run_rows


def evaluate() -> None:
    tables = load_all(config.DATASET_DIR)
    labeled = tables["sample_messages"]        # held-out set; few-shot disabled here
    run_dir = sys.argv[1] if len(sys.argv) > 1 else os.path.join("runs", "latest")
    golds = labeled.to_dict("records")
    # Inputs only: strip label columns so nothing downstream can see them.
    inputs = [{k: v for k, v in g.items()
               if k not in ("action", "message_type", "reason", "confidence", "evidence_message_ids")}
              for g in golds]
    preds = run_rows(inputs, tables, few_shot=[],
                     trace_path=os.path.join(run_dir, "trace_sample.jsonl"))
    n_fallback = sum(1 for p in preds if p["reason"].startswith("fallback:"))
    print(f"flagged fallback rows: {n_fallback}/{len(preds)}")

    # report all five criteria:
    action_acc = _action_accuracy_and_confusion(preds, golds)   # 1: exact match + confusion matrix
    type_acc = _message_type_accuracy(preds, golds)             # 2: exact match, per-type
    reason_ok = _reason_sanity(preds)                           # 3: non-empty, concrete, consistent
    evidence_valid = _evidence_validity(preds, tables)          # 4: exists + retrieved; overlap w/ labels
    calibration_gap = _confidence_calibration(preds, golds)     # 5: confidence vs correctness
    _print_disagreements(preds, golds)                          # list the rows that differ

    print(
        f"\nSUMMARY: n={len(preds)} action_acc={action_acc:.2f} "
        f"message_type_acc={type_acc:.2f} reason_ok_rate={reason_ok:.2f} "
        f"evidence_valid_rate={evidence_valid:.2f} calibration_gap={calibration_gap:.2f}"
    )


def _action_accuracy_and_confusion(preds, golds):
    n = len(preds)
    correct = sum(1 for p, g in zip(preds, golds) if p["action"] == g["action"])
    confusion = {}
    for p, g in zip(preds, golds):
        key = (g["action"], p["action"])
        confusion[key] = confusion.get(key, 0) + 1

    print("=== 1. Action accuracy + confusion matrix (gold -> pred) ===")
    acc = correct / n if n else 0.0
    print(f"accuracy: {correct}/{n} = {acc:.2f}")
    for (gold_a, pred_a), count in sorted(confusion.items()):
        print(f"  gold={gold_a:8s} pred={pred_a:8s} count={count}")
    return acc


def _message_type_accuracy(preds, golds):
    n = len(preds)
    correct = sum(1 for p, g in zip(preds, golds) if p["message_type"] == g["message_type"])
    per_type = {}
    for p, g in zip(preds, golds):
        t = g["message_type"]
        stats = per_type.setdefault(t, [0, 0])
        stats[1] += 1
        if p["message_type"] == t:
            stats[0] += 1

    print("\n=== 2. message_type accuracy (overall + per-type) ===")
    acc = correct / n if n else 0.0
    print(f"overall accuracy: {correct}/{n} = {acc:.2f}")
    for t, (right, total) in sorted(per_type.items()):
        print(f"  {t:16s} {right}/{total} = {right/total:.2f}")
    return acc


def _reason_sanity(preds):
    print("\n=== 3. Reason sanity (non-empty, minimally concrete) ===")
    ok = 0
    for p in preds:
        reason = (p.get("reason") or "").strip()
        if reason and len(reason) >= 10:
            ok += 1
        else:
            print(f"  WEAK reason on {p['message_id']}: {reason!r}")
    rate = ok / len(preds) if preds else 0.0
    print(f"ok_rate: {ok}/{len(preds)} = {rate:.2f}")
    return rate


def _evidence_validity(preds, tables):
    print("\n=== 4. Evidence validity (ids exist in message_history) ===")
    known_ids = set(tables["message_history"]["message_id"])
    valid = 0
    total_with_evidence = 0
    for p in preds:
        raw = p.get("evidence_message_ids", "none")
        if raw == "none" or not raw:
            continue
        ids = raw.split(";")
        total_with_evidence += 1
        if all(i in known_ids for i in ids):
            valid += 1
        else:
            print(f"  BAD evidence on {p['message_id']}: {ids}")
    rate = valid / total_with_evidence if total_with_evidence else 1.0
    print(f"valid_rate: {valid}/{total_with_evidence} = {rate:.2f} "
          f"({len(preds) - total_with_evidence} rows cited no evidence)")
    return rate


def _confidence_calibration(preds, golds):
    print("\n=== 5. Confidence calibration (bucketed accuracy vs mean confidence) ===")
    buckets = {"low(<0.5)": [], "mid(0.5-0.8)": [], "high(>=0.8)": []}
    for p, g in zip(preds, golds):
        conf = p["confidence"]
        correct = int(p["action"] == g["action"])
        if conf < 0.5:
            buckets["low(<0.5)"].append((conf, correct))
        elif conf < 0.8:
            buckets["mid(0.5-0.8)"].append((conf, correct))
        else:
            buckets["high(>=0.8)"].append((conf, correct))

    gap_total, gap_n = 0.0, 0
    for name, vals in buckets.items():
        if not vals:
            print(f"  {name:14s} n=0")
            continue
        mean_conf = sum(v[0] for v in vals) / len(vals)
        acc = sum(v[1] for v in vals) / len(vals)
        print(f"  {name:14s} n={len(vals):3d} mean_confidence={mean_conf:.2f} accuracy={acc:.2f}")
        gap_total += abs(mean_conf - acc) * len(vals)
        gap_n += len(vals)
    return gap_total / gap_n if gap_n else 0.0


def _print_disagreements(preds, golds):
    print("\n=== Disagreements (gold vs predicted) ===")
    n_shown = 0
    for p, g in zip(preds, golds):
        if p["action"] != g["action"] or p["message_type"] != g["message_type"]:
            print(
                f"  {p['message_id']}: gold=({g['action']}, {g['message_type']}) "
                f"pred=({p['action']}, {p['message_type']}) reason={p['reason']!r}"
            )
            n_shown += 1
    if n_shown == 0:
        print("  (none)")


if __name__ == "__main__":
    evaluate()
