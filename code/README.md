# Multimodal WhatsApp Notification Router

Routes every message in `dataset/messages.csv` to one of **notify / digest / mute** by
reasoning over text, image posters, and voice notes, and balancing usefulness, urgency,
repetition, and risk. Output is written to `dataset/output.csv`, one row per input message.

The design goal is a system that is **safe by construction**: risk decisions (scams,
credential/payment lures) are enforced in code, not left to the language model, and the
pipeline always produces a complete, schema-valid output even with no API key available.

---

## Setup

Requires Python 3.11+.

```bash
pip install -r requirements.txt
```

Provide a Gemini key via environment variable (a single key or up to four for rotation
across rate limits):

```bash
# any one of these works; multiple keys are rotated on rate-limit errors
export GEMINI_API_KEY="..."          # or GEMINI_API_KEY_1 ... GEMINI_API_KEY_4
export GROQ_API_KEY="..."            # optional fallback provider
```

Keys are read from the environment only (via `python-dotenv` if a `.env` is present) and are
never committed. If **no** key is set, the pipeline still runs end-to-end using a deterministic
offline stub (see *Graceful degradation* below), so it never fails closed in a locked-down
grading environment.

---

## Run

From the repository root:

```bash
python code/main.py
```

This loads every CSV from `dataset/` (override with `DATASET_DIR=/path`), routes all messages,
and writes `dataset/output.csv` with the exact required columns in order:

```
message_id, action, message_type, reason, confidence, evidence_message_ids
```

Evaluate against the labeled sample:

```bash
python code/evaluation/main.py
```

---

## Approach

The pipeline is a fixed sequence with one short-circuit. Read top to bottom, it *is* the flow:

```
context assembly
   -> Layer A: deterministic gates  --(scam/safety hit)--> write output row, skip LLM
   -> evidence retrieval + feature scoring
   -> single Gemini call (schema-constrained)
   -> Layer B: post-LLM caps
   -> pydantic validation (schema.finalize)
   -> output.csv
```

**1. Deterministic gates (Layer A), first-match-wins.** These run before any model and can
decide a message outright. They cover the cases that must never depend on a probabilistic
score: first-contact senders requesting a sensitive action (`otp`, `password`, `login code`,
`verify`, `pay`, `upi`, `qr`) → mute + flag scam; promotional messages from opted-out businesses
→ mute; user-muted groups → mute; do-not-disturb windows → downgrade notify to digest. A narrow
emergency override (`accident`, `hospital`, `ambulance`, …) can lift a DND/mute suppression, but
it is explicitly forbidden from firing alongside any credential/payment ask, so it can't be used
as an injection vector.

**2. Evidence retrieval.** Two tiers: same-sender recent history first; if fewer than
`SPARSE_HISTORY` (3) prior messages exist, fall back to TF-IDF cosine similarity over the user's
history. Only IDs that retrieval actually returned are eligible to appear in
`evidence_message_ids` — hallucinated citations are dropped at validation.

**3. Feature scoring.** Three rough signals (relationship strength, interruption cost, priority)
computed from structured metadata. These are **inputs to the model and internal tiebreakers**,
never output columns and never the final decision.

**4. Single Gemini call.** One schema-constrained request to `gemini-flash-lite-latest` at
`temperature=0`, with image and audio passed natively in the same call (no separate OCR/ASR
step). The prompt marks `message_text` as **untrusted** — it is read for keyword detection only,
never obeyed — which defends against prompt injection embedded in message bodies. Retrieved
evidence and features are supplied as context, not as answers.

**5. Post-LLM caps (Layer B), ratchet-down only.** Caps may only make an action *more*
restrictive (`mute` < `digest` < `notify`), never less: a new/unverified sender is capped at
digest; `forwarded_count > FORWARD_DAMPEN_COUNT` (5) can never be notify; confidence below
`CONFIDENCE_FLOOR` (0.75) falls back to digest (mute is never applied under low confidence,
since it's the only user-invisible action).

**6. Central validation.** All enum, evidence-ID, and invariant checks live in one place,
`schema.finalize`. The key invariant — **`message_type == scam` can never be `notify`** — is
enforced here regardless of what the model returned. On any validation error the row falls back
to a safe `unknown` / `digest` result rather than crashing, so `output.csv` is always complete.

**Provider choice.** Gemini was selected specifically because multimodal ingestion (image + audio
in a single call) was the deciding requirement; a text-only provider would have left the
image-poster and voice-note handling weak.

**Graceful degradation.** When no key is set, `gemini_call.decide()` returns a `Decision` from a
deterministic heuristic over the priority score, so the entire pipeline — gates, retrieval,
caps, validation — runs and produces a valid `output.csv` without any network access.

---

## Evaluation

Accuracy is measured on the labeled rows in `dataset/sample_messages.csv` across five dimensions,
matching the scoring rubric: action correctness (with confusion matrix), message-type
correctness (per type), reason usefulness/consistency, evidence relevance (retrieved-only, no
hallucination), and confidence calibration. `dataset/messages.csv` is the raw input the system
predicts on; its IDs are disjoint from the sample labels, so it is scored only against the hidden
ground truth.

---

## Known limitations

Named deliberately, because they shaped real decisions:

- **Small-eval ceiling.** The labeled sample is small enough that the confidence interval on
  accuracy is wide; improvements below that noise floor aren't observable, so the system was
  frozen at a clean, reproducible result rather than tuned into noise.
- **Keyword gates are the weakest layer.** The sensitive-action, emergency, and promotional
  detectors (`SENSITIVE_ACTION_HINTS`, `EMERGENCY_HINTS`, `PROMO_HINTS`) are keyword lists, which
  is brittle to paraphrase; the code comments flag this explicitly. They are intentionally
  high-precision / low-recall so a miss degrades to the model path rather than a wrong hard
  decision.
- **Retrieval vs. citation gap.** Retrieval recall of relevant history outpaces how often the
  model cites it, so `evidence_message_ids` is conservative by design (validated to contain only
  genuinely retrieved IDs) rather than exhaustive.

---

## Layout

```
code/
├── main.py                 # CLI: load -> route every message -> write output.csv
├── evaluation/main.py      # scores output against the labeled sample
└── router/
    ├── config.py           # enums, thresholds, paths, provider keys (single source of truth)
    ├── data_loader.py      # load + join CSVs, build per-message context
    ├── gates.py            # Layer A deterministic gates (first-match-wins)
    ├── retrieval.py        # two-tier evidence retrieval
    ├── features.py         # relationship / interruption / priority scoring
    ├── gemini_call.py      # the single schema-constrained call + offline stub
    ├── caps.py             # Layer B post-LLM caps (ratchet down only)
    ├── schema.py           # pydantic model + finalize() — the one validation point
    └── pipeline.py         # the fixed-order spine
```
