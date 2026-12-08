# Message Notification Router — solution

Routes every message in `dataset/messages.csv` to `notify`, `digest` or `mute`, with a
`message_type`, a short reason, a confidence and the historical message ids used as evidence.

The core rule of the design: **the model describes, code decides.** Gemini reads each
message (text, image or voice note) and returns its type plus three yes/no facts.
Deterministic code then picks the action from those facts and the user's own data.

## Setup

```bash
pip install -r code/requirements.txt
```

Put a Gemini API key in a `.env` file at the repo root (git-ignored; never committed):

```text
GEMINI_API_KEY_1=<your key>
```

A real environment variable with the same name takes priority over `.env`.
Optional: `GEMINI_MODEL` (default `gemini-3.5-flash-lite`), `ROUTER_WORKERS` (default 4),
`LLM_CACHE_DIR` (default `.llm_cache`), `DATASET_DIR` (default `dataset`).

## Run (from the repo root)

```bash
# Route all messages -> dataset/output.csv, trace -> runs/latest/trace_messages.jsonl
python code/main.py [run_dir]

# Score against the 30 labelled rows in sample_messages.csv
python code/evaluation/main.py [run_dir]
```

Responses are cached on disk, so a rerun with unchanged prompts makes no API calls.
Without a key the pipeline still runs on a rule-based stub, and every such row is
marked: its reason starts with `fallback:` and the run prints the count.

## How a message is routed

```text
load CSVs -> join context (user, group membership, business, user-business history, daily load)
  -> hard gates (code only, first match wins)
       A1 unverified business + sender domain != official domain -> mute / scam
       A2 first-contact sender + OTP / payment / credential ask  -> mute / scam
       A5 promotional wording after the user opted out of this business -> mute / promotion
  -> retrieve evidence: the sender's history ranked by text similarity, plus up to two
     similar messages from other members of the same group
  -> ONE Gemini call (strict JSON schema, temperature 0, image/audio attached):
       message_type, scam_signals, safety_emergency, needs_attention_now,
       reason, confidence, evidence_message_ids
  -> code rules (risk first, first match wins)          code/router/rules.py
       R1 scam signals / scam / spam                 -> mute
       R2 real emergency                             -> notify
       R3 most similar past messages were dismissed,
          muted or reported (cites those ids)        -> mute
       R4 promotion after opt-out                    -> mute
       R5 needs attention now, from a person, or from a
          verified business the user actually uses   -> notify
       R6 everything else                            -> digest
  -> caps (can only lower):                              code/router/caps.py
       muted group -> mute unless emergency / urgent request;
       do-not-disturb hours -> notify becomes digest unless emergency;
       first-contact sender, forwarded more than 5 times, or model confidence
       below 0.75 -> at most digest
  -> validate (enums, confidence 0-1, evidence ids must have been retrieved) -> CSV row
```

Message text and media are treated as untrusted data: the prompt marks them as such,
and an attempt to instruct the router counts as a scam signal.

## Reliability

- Retries 408/409/429, every 5xx except 501, and network errors, with a capped wait.
  A per-day quota error is not retried; every later row is marked as a fallback.
- Any failed or malformed model answer becomes a marked fallback row and the run
  continues; one bad row never stops the run.
- Atomic disk cache keyed by model + schema + prompt + media hash.
- One trace line per row (`runs/<run>/trace_*.jsonl`): retrieved ids, model answer,
  rule path, caps, final row. The API key is redacted from every trace line.

## Results on the 30 labelled rows (`sample_messages.csv`)

| Run | What changed | Action | Type |
|---|---|---|---|
| baseline | always the most common label | 0.37 | 0.20 |
| r00 | original code, offline stub | 0.43 | 0.20 |
| r02 | live model (flash-lite) picks the action | 0.83 | 0.73 |
| r05 | model describes, code decides + type definitions | 0.97 | 0.80 |
| r07 | muted-group / DND become caps after the model | 0.97 | 0.83 |
| r09 | similarity + same-group evidence retrieval | 0.93 | 0.83 |

r09 also raised the gold evidence ids actually cited from 10/31 to 17/31.
Every run, its scores, traces and outputs are under `runs/`; the reasoning behind each
change (and the ones rejected) is in `docs/DECISION_LOG.md`.

## Known limits

- The rules and type definitions were written while reading the 30 labelled rows, so
  the sample scores are optimistic. Each change was also checked by reading every row
  whose action changed on the 110 unlabelled messages.
- `needs_attention_now` is unstable for business updates: one labelled row flipped when
  the same four evidence messages arrived in a different order.
- The free Gemini tier allows only a limited number of requests per model per day;
  a full run needs about 110 calls when the prompt changes.
- Images and voice notes without text cannot be matched to history by similarity.
- The prompt has no timestamp and no "this exact message was sent before" signal.
