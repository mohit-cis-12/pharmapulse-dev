# Eval harness

Scores the AI pipeline against a **labeled** set so you can safely change
prompts or models (Plan.txt CSF #5: *"200 labeled articles from week 1, run on
every prompt change. No exceptions."*).

## Files
- `eval_set.jsonl` — the labeled gold set (one JSON object per line). Ships with
  ~26 confidently-labeled seed examples; **grow it toward 200** with real,
  human-labeled articles.
- `last_results.json` — metrics from the most recent run (git-ignored noise; fine to delete).

## Label schema (one line per article)
```json
{"id":"...", "title":"...", "body":"...",
 "expected_relevant": true,
 "expected_event_type": "regulatory_approval|regulatory_action|clinical_readout|trial_update|pipeline_update|ma_licensing|commercial_launch|safety_signal|other",
 "expected_indications": ["MASH"|"AUD"|"ALD"|"Other"],
 "expected_priority": "high|medium|low"}
```
For negatives (off-topic / stock / earnings / lifestyle) set
`"expected_relevant": false` and omit the rest.

## Run it
Inside the backend container (it has the LLM keys + app modules):
```
docker compose exec -T api python scripts/run_eval.py
```
Reports relevance precision/recall/F1, event-type accuracy, indication overlap,
and **which model answered** (so a heuristic-fallback — i.e. the configured
model wasn't reachable — is obvious). Exits non-zero below thresholds
(`REL_F1_MIN`, default 0.80; `EVT_ACC_MIN`, default 0.70) so it can gate changes.

## Grow the set
```
docker compose exec -T api python scripts/export_eval_candidates.py   # -> eval/candidates.jsonl
```
Label the candidates by hand, then append the good rows to `eval_set.jsonl`.
A natural source of new labels is the **Review Queue** (every approve/reject/edit
is a human judgment).
