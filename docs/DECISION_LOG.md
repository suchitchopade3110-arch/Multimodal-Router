# Decision log — Message Notification Router

## 0. Event rules (stated before building)
- AI use: any IDE / AI assistant / tool allowed (AGENTS.md rule 2). Solo authorship.
- Prepared code: repo already contains a pipeline from earlier commits (aae6307, 9e91d0f).
  Treated as existing participant code; every change from here is recorded below.
- Secrets from env only; transcript = %USERPROFILE%\hackerrank_orchestrate_august26\log.txt.
- Deadline: not configured (README/problem statement give none; event named "August 2026").

## 1. Contract (quoted from problem_statement.md)
- One row "for every row in dataset/messages.csv" -> 110 rows, 110 unique message_ids.
  (File has 265 physical lines: message_text contains newlines. Always parse CSV, never count lines.)
- Columns, in order: `message_id,action,message_type,reason,confidence,evidence_message_ids`
- action ∈ {notify, digest, mute}
- message_type ∈ {personal, urgent, event, payment, business_update, promotion, greeting,
  forward, spam, scam, unknown}
- reason: "short human-readable explanation"
- confidence: "number from 0 to 1"
- evidence_message_ids: "semicolon-separated historical message IDs ... write `none` if no
  useful historical message exists"
- Scored: "correctness of action", "correctness of message_type", "usefulness and consistency
  of reason", "whether evidence_message_ids point to relevant historical messages",
  "reasonable confidence calibration". All five columns besides message_id are scored.
- Sort order: not specified -> keep messages.csv order.
- "Risky messages should use mute with ... scam or spam."
- Submit: code.zip (runnable, prompts/configs, README), output.csv, chat transcript (log.txt).

## 2. Five questions
1. **One row / scored columns:** one incoming message for one receiving user; action and
   message_type are exact-match; reason, evidence, confidence are graded on quality.
2. **Code alone vs model:**
   - Code: all joins (user, group membership, business, user-business history, daily load),
     verified flag, official vs sender domain, promo opt-out, group muted, DND window,
     first contact, forwarded_count, past reactions (opened/replied/dismissed/muted/reported),
     candidate evidence retrieval, final action rules, validation.
   - Model: what the message *is* (type), direct ask / deadline / safety urgency,
     scam/credential language, what an image poster or voice note says, the reason text.
3. **Evidence:** historical message ids for this user from the same sender / business /
   group, plus text-similar ones. Code checks: id exists in message_history, belongs to
   this user, was in the retrieved set. In the sample, 28/30 rows cite 1–2 ids, 2 cite `none`
   (both first-contact personal messages) -> retrieval recall is measurable on the sample.
4. **Media / lookups:** messages.csv has 15 image + 8 voice rows (23/110); sample has 5 + 3.
   Voice rows have empty message_text, so without the audio they are undecidable.
   No long documents. 12 CSV lookups.
5. **Labelled set:** sample_messages.csv already gives 30 labelled rows (no id overlap with
   messages.csv). Use it as the dev set. Baselines on it: always-`digest` = 11/30 (0.37)
   action; always-`promotion` = 6/30 (0.20) type.

## 3. Assessment of existing pipeline (no edits made)
Ranked by expected score impact:
1. **No model has ever run.** No API key env var is set and no .env exists. The current
   dataset/output.csv is 100% the offline stub (reasons read "Offline heuristic stub:
   priority_score=..."). Submitting it as-is would score badly on reason and type.
2. **Failures are hidden.** gemini_call.decide catches every exception and silently returns
   the stub (gemini_call.py:139-142). A quota error would produce a plausible-looking row.
   No retry/backoff, no disk cache, no trace. Model id `gemini-2.0-flash` may be retired.
3. **Media ignored.** pipeline.py:27 `media_bytes = None  # TODO`. 23/110 rows affected,
   8 voice rows have no text at all.
4. **Model decides the action freely**, then caps only ratchet down. Skill design is
   "model describes (booleans/enums), code decides".
5. **Gates destroy message_type and evidence.** A4 (muted group) and A6 (DND) hard-code
   `unknown`; every gated row gets evidence `none` (pipeline.py:22). Sample: muted scam /
   promo rows all cite evidence. A6 turns every quiet-hours message into digest/unknown
   unless an emergency keyword matches.
6. **Substring keyword lists** (config.py:33-41, features.py:25): "pay" matches "repay",
   "now" matches "know", "sale" matches "wholesale", "qr" any word containing qr.
7. **No validator / no scorer baseline / no trace file.** main.py only asserts row count.
8. **No README or requirements file** for the submission package.

## 4. Open decision for the user
Which model/provider key is available? Gemini takes image+audio natively in one call
(fits the existing code); Claude/OpenAI would need a separate ASR step for voice notes.

## 5. Decisions so far
| # | Decision | Rejected | Evidence | Effect |
|---|---|---|---|---|
| D1 | Provider = Gemini (user choice 2026-12-08) | Claude/OpenAI + separate ASR | Only Gemini takes image+audio in the same call; code already targets it | Keep gemini_call.py, fix it |
| D2 | Dev set = sample_messages.csv (30 rows) | Hand-labelling messages.csv | 30 labels already exist, no id overlap | Scorer runs on sample |

## 6. Run r00 — existing pipeline, offline stub (no key)  [runs/r00_stub/]
- Sample: action 13/30 = 0.43 (baseline always-digest 0.37); type 6/30 = 0.20 (baseline always-promotion 0.20).
- Calibration: 24 rows at conf 0.75 are 29% right -> confidence is not calibrated.
- Evidence recall vs gold ids: 21/31 (measured, r00). Misses are of two kinds:
  - same sender but older than the 5 most recent (sample_msg_001, 002, 003) -> retrieval ranks by recency only;
  - gold evidence from a *different* sender in the same group with similar text (sample_msg_019 scam) -> no group-level similarity tier.
- sample_msg_052 (gold mute/scam): first-contact gate A2 did not fire because the sender has 2 prior messages,
  both themselves credential asks. "First contact" is the wrong trigger; the sender's own history is the evidence.
- Config mismatch: main.py docstring says GEMINI_API_KEY, config.py reads GEMINI_API_KEY_1..4 only.
| D3 | Model = gemini-3.5-flash via Gemini Developer API (chosen) | gemini-2.0-flash (not listed for key), gemini-2.5-flash (404 "no longer available"), Vertex express (401, key not accepted) | Probe 2026-12-08: model list + one schema-constrained call with vn_001.mp3 -> valid JSON transcript, 17.7s | Config updated |
| D4 | Key from git-ignored .env via a 10-line loader in config.py; real env vars win | python-dotenv dependency | Negative control: .env hidden -> 0 keys loaded | Key never printed or logged |

Note: ~18 s/call measured on one probe -> 140 rows serial ≈ 40 min; disk cache is required before repeated runs.

## 7. Change C1 — reliable model call (gemini_call.py rewrite, runner.py, trace)
Record: metric = no silent fallbacks + media actually sent; should fix all stub-masked rows and 23 media rows;
could break nothing in scoring logic (prompt/gates/caps unchanged except one media line); cost ≈140 calls once, then cached.
- Retry 408/409/429/5xx, capped 30 s, 4 attempts; per-day quota -> no retry, all later rows flagged.
- Disk cache .llm_cache/ keyed by model + schema + temperature + prompt + media sha256.
- Failed/invalid model output -> flagged fallback row (reason starts "fallback:"), run continues.
- runner.py: 4 workers, per-row try/except, trace JSONL written as rows finish, input order kept.
- Evaluation strips label columns before routing (labels can't leak into inputs).
Negative controls (2026-12-08): no key -> identical to r00 (0.43/0.20, 0 flagged); bogus model -> 3/3 flagged with the 404 in trace.

## 8. Run r01 — first live run, sample (30)  [runs/r01_live/]
- action 25/30 = 0.83, type 16/30 = 0.53 overall, but 8/30 are flagged fallbacks (quota).
- On the 22 rows the model answered: action 22/22, type 15/22, 14 rows cite evidence vs 22 in gold.
- **Blocker (measured):** free tier quota = 20 requests / day / project / model
  (quotaId GenerateRequestsPerDayPerProjectPerModel-FreeTier, retryDelay 66929 s ≈ 18.6 h).
  19 rows cached; 110 messages + 11 remaining sample rows need ~120 more calls.
- Trace gap found and fixed: quota rows recorded "quota_exhausted" without the API detail.
| D5 | Model = gemini-3.5-flash-lite (user choice after quota block) | billing, batching, waiting | r02 sample: 0 flagged; on 22 rows both answered, lite action 19 vs flash 22, type 15 vs 15 | 3 rows of action quality traded for a run that completes |

## 9. Run r02 — flash-lite, sample + all messages  [runs/r02_lite/]
- Sample: action 25/30 = 0.83, type 22/30 = 0.73, 0 flagged, calibration gap 0.08.
- messages.csv: 110 rows, 1 per-minute 429 (msg_106) exhausted retries -> flagged; rerun filled it from the API,
  other 109 from cache. Final: 0 fallbacks; header, id order, uniqueness, enums, confidence range all checked.
  Banked as runs/r02_lite/output.csv = current safe fallback.
- Paths: llm 75 (3 capped by B7, 1 by B8), gates 35 (A4 muted group 14, A1 scam domain 7, A6 DND 6, A5 opt-out 5, A2 2).
- Media: only 14/23 media rows reached the model; 9 were short-circuited by gates before the model saw them.
- 20/110 rows typed `unknown` — all from gates A4/A6, which hard-code the type.
- Wrong-by-inspection: msg_048 — model reason says "demands immediate payment via QR ... under the guise of an admin
  notice, matching previously reported suspicious payment requests" yet action=notify, type=urgent.
  The model is choosing the action itself and contradicts its own reasoning -> argues for "model describes, code decides".

## 10. Codex review 1 (dispatch ctx_4c54be28ed40) -> change C3
Fixed: #1 offline-stub rows now flagged ("fallback: offline stub ..."), #2 strict _parse (evidence list[str], numeric
non-bool confidence, str reason), #4 atomic cache write (tmp + os.replace) and unreadable entry = miss, #7 retry every 5xx
except 501, #8 whole trace line redacted.
Rejected: #3 mime not in cache key (bytes hash already pins the file; fixing would re-spend 14 calls),
#5 multi-key quota fallthrough (single key; late callers still flagged), #6 text-based daily-quota detection
(real error carries quotaId ...PerDay...; worst case 3 bounded retries then flagged).
Negative controls (re-ran Codex's cases): 5/5 malformed responses rejected, valid one accepted; 501 not retried,
505/599 retried; corrupt cache entry -> miss + refetch, no tmp files left; sentinel key -> [REDACTED].
No-key run now reports 27/30 flagged (3 rows decided by gates). Cached sample r03: 0.83 / 0.73, unchanged -> no regression.
Separate finding to schedule: duplicate messages (msg_052/076, msg_051/024) differ only in created_at; prompt has no
timestamp and no repeat signal.

## 11. Change C4 — model describes (type + scam_signals / safety_emergency / needs_attention_now), code decides (rules.py)
Record: metric action on sample (25/30); should fix 009, 043, 047, 050 (+004?); could break the "needs attention" rows;
cost ~27 sample + ~75 full calls (prompt changed). Rules designed while reading the sample -> sample score is optimistic.
Rules (first match): R1 scam/spam -> mute; R2 emergency -> notify; R3 >50% of >=3 same-sender history dismissed/muted/reported,
or business dismissed>=3 & >opened -> mute (cites those ids); R4 promotion + opt-out -> mute;
R5 needs_attention_now & personal-ish type -> notify (business only if verified, known, transactional); R6 digest.
Run r04: action 28/30 (+3: fixed 009, 043, 047, 050; broke 041), type 20/30 (-2: fixed 011; broke 002, 005, 006, 012).
Noise r04b (same config, empty cache): 0/30 rows differ -> both deltas are real, not noise.
Verdict by the keep rule: FAILS (previously-correct rows broke). Type breaks all drift to urgent/business_update,
consistent with the new prompt stressing deadlines and giving no type definitions.

## 12. Change C5 — one-line definition per message_type in the prompt (on top of C4)  [runs/r05_typedefs/]
Record: metric type on sample (C4: 20/30, r03: 22/30); keep C4+C5 if type >= 22 and action >= 28, else revert both.
Sample: action 29/30, type 24/30 (vs r03: +4 actions [004, 009, 043, 047, 050 fixed; 005 broke], +2 types
[010, 011, 041, 044 fixed; 001, 003 broke urgent->event]). One transient 503 on 001 -> flagged, rerun filled it.
KEPT by the pre-stated criterion. Strict "no break" rule still not met (3 breaks); accepted because the net is +6 row-scores.
Contamination note: the `event` definition lists "outage" and "departure time"; I had read sample reasons (school-bus
departure) before writing it, so the definitions are not fully independent of the sample. "outage" likely pulled
001 (water-tank cleaning) to event. Noise for C5 not re-measured (C4 config measured 0/30).
Full 110 vs r02: 17 actions changed (notify 34->23, mute 47->54, digest 29->33), 24 types changed. Read all 17:
- better: msg_048 (QR pay demand -> mute/scam), 018 (reward scam), 097 ("nothing urgent"), 094 and 084 (ignored /
  opted-out promos), 104 (seller with 5/5 ignored history), 065 (brand-mismatch scam);
- doubtful: msg_086 voice "change in airport pickup time" -> digest. Trace: model needs_attention_now=True, but
  R5 rejected the business because domain_mismatch=True although it is verified with a confirmed booking.
  The "not domain_mismatch" condition in _known_business is my own addition; gate A1 only treats mismatch as risky
  when the sender is unverified -> inconsistent rule (code error, first wrong step = rules._known_business).
- doubtful, model judgment: msg_083 coworker voice "feedback before lunch" -> needs_attention_now=False;
  msg_004 health update -> False; msg_105 forwarded "stop all tablets" health tip -> digest (was mute).

## 13. Change C6 — drop domain_mismatch from rules._known_business  [runs/r06_domain/]
Record: fixes an inconsistency (A1 treats mismatch as risky only for unverified senders); predicted effect msg_086 -> notify,
no sample change; cost 0 calls (rules only, all cached).
Result: sample unchanged (29/30, 24/30, 0 rows differ); messages: exactly 1 row changed (msg_086 digest -> notify); 0 API calls.
Kept as a bug fix, not as a score gain: it does not meet the ">= 3 rows" bar and was never claimed to; the sample has
no verified-mismatch business row that needs attention, so the sample cannot measure it.

## 14. Change C7 — gates A4 (muted group) and A6 (DND) become post-model caps  [runs/r07_gatecaps/]
Record: metric type on sample (24/30), should fix 013 / 045 types and let 9 media rows reach the model; could break
muted-group rows where the model claims urgency; cost ~2 sample + ~20 full calls. A3 keyword override retired.
Muted group: mute unless model says safety_emergency or (needs_attention_now and type=urgent). DND: notify -> digest unless emergency.
First two attempts: both new sample calls (013, 045) -> 503 "high demand"; the cap still muted the flagged rows, so action
stayed right. A plain "Reply OK" call also 503s -> service-wide outage, not this change. Background job waits up to 30 min.
Background wait job: 6 min of 503s, then died on httpx.ReadError (WinError 10053, local connection abort) because the
poll script only caught APIError. Model answered again shortly after; reran in foreground.
Result r07: sample action 29/30 (=), type 25/30 (+1: 045 unknown->promotion; 013 unknown->forward, gold greeting,
text says "Forwarding because..."), 0 breaks, 0 flagged.
Full 110 vs r06: type `unknown` 20 -> 0; media rows that reached the model 14 -> 20 of 23; rows with evidence `none`
62 -> 44; 2 actions changed, both digest -> mute/scam (msg_070 Hinglish "OTP leak, open link", msg_016 "account blocked
unless you login at account-login.in") — the old DND gate had routed these scams to digest before the model saw them.
Muted-group override to notify fired 0 times; muted_group cap 3, dnd cap 1.
KEPT: no break anywhere; sample gain is only +1 (below the 3-row bar), kept for the structural fix (scams no longer
masked by DND; types no longer forced) which the full-set diff shows directly but labels cannot score.
New gap found: call_model retries only APIError; a network error (httpx.ReadError etc.) is not retried — the runner
still flags the row (row_error), so it is visible, not silent.

## 15. Change C8 — retry network errors (httpx.TransportError) in call_model
Record: metric = no fallback rows from transient network drops; breaks nothing (no prompt/key change); cost 0 calls.
Controls (fake client, sleeps stubbed): network error then success -> answer after 2 calls; network error every time ->
4 attempts then RuntimeError -> flagged fallback row; API 400 -> 1 call, not retried. Cached sample: 29/30, 25/30, 0 flagged (unchanged).

## 16. Change C9 — evidence retrieval: similarity-ranked sender history + same-group look-alikes  [runs/r09_retrieval/]
Record: metric = gold evidence recall in candidates (21/31) and gold ids cited; could break ignored-history mutes and
model judgments (prompt evidence changes); cost ~28 sample calls. GROUP_K=2 chosen, not swept.
Candidate recall (code only): 21/31 -> 28/31 (misses: 001, and voice/image rows 042, 044 with no text to match).
First attempt: action 29 -> 26. Trace: 014/047 lost the ignored-history mute.
Detour (rejected): computed ignored-history from the sender's 5 most recent messages -> still lost 014/047; their senders
have only 2 and 1 past messages. The old code had fallen back to *similar messages from anyone*, which is what the labels
describe ("repeatedly dismissed similar marketing messages"). Code-only comparison of the rule over all 30 rows:
old fires on 7, sender-recent on 5 (misses 014, 047), new similarity retrieval on 8 = all 5 gold non-scam mutes + 020/043/052
(all gold mute as scam/spam) and 0 rows that should not be muted -> rule reads the full similarity retrieval.
Final r09 (cached, 0 new calls after the first run): action 28/30 (-1: 004), type 25/30 (=: 013 fixed, 005 broke),
evidence gold ids cited 10/31 -> 17/31, precision 0.28 -> 0.40, rows citing none 12 -> 9 (gold has 2).
004 diagnosis: retrieved the SAME 4 messages as r07, only in a different order; the model flipped needs_attention_now
True -> False. That is prompt-order sensitivity of the model, not a retrieval error.
Full 110 (r09): 3 attempts; first 4 then 2 rows flagged `quota_exhausted` (msg_046, msg_027) -> flash-lite daily free
quota is used up (~400 calls today by my count; exact limit unknown because QuotaExhausted text is cut at 300 chars,
which dropped the quotaId — small trace gap to fix). msg_046 is an OTP scam that the fallback routed to digest, so this
output must not ship: dataset/output.csv restored to the committed r07 output (0 fallbacks). runs/r09_retrieval/output.csv
keeps the partial result for review only.
108 answered rows vs r07: 6 actions changed (2 are the flagged rows), evidence `none` 44 -> 36, 15 types changed.
- msg_025 Amazon "order ... reach the local hub today" digest -> notify (same pattern as sample 004, gold notify) — better.
- msg_004 Apollo health update digest -> notify (same pattern as sample 005, gold notify) — likely better.
- msg_006 society "Maintenance closes at 5 PM today" digest -> notify/event — plausible.
- msg_049 Shopee "return pickup today 2-5 PM" mute/scam -> notify. Checked img_007 myself: a JioMart paper bag, i.e. a
  photo of the parcel, while the sender is verified Shopee with matching domain shopee.sg and a 3120-day-old account.
  The earlier scam call rested only on "brand in photo differs" — weak; notify is defensible, not certain.
- msg_103 personal "kept the jacket aside, collect by 6 PM" notify/personal -> digest/promotion — debatable.
Status: C9 code NOT committed yet; waiting for quota reset to fill 2 rows and re-validate.

## 17. Packaging (2026-12-08)
- code/README.md (setup, run, design, results, limits) and code/requirements.txt (pip --dry-run resolves; documented
  evaluation command reproduces r09 0.93 / 0.83 from cache).
- Root README.md had an unresolved merge conflict committed in e533268 (starter README vs a one-line
  "# Multimodal-Router" stub). Kept the starter README, removed markers and stub, added a pointer to code/README.md.
- C9 code committed with runs/r09_retrieval as a PARTIAL full run (2 quota-flagged rows); dataset/output.csv stays r07.
