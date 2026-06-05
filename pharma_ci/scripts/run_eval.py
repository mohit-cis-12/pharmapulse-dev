"""Eval harness — score the AI pipeline against a labeled set.

Runs the REAL production functions (``app.llm.relevance_gate`` and
``app.llm.enrich``) over a labeled JSONL set and reports:

* Relevance gate — precision / recall / F1 / accuracy (the Stage-C cost lever).
* Event-type classification accuracy (on items expected relevant).
* Indication overlap (Jaccard) on those items.

Exits non-zero when below thresholds, so it can gate any prompt/model change
(Plan.txt CSF #5: "run on every prompt or model change. No exceptions.").

Run (inside the backend container, which has the LLM keys + app modules):
    docker compose exec -T api python scripts/run_eval.py

Env overrides: EVAL_FILE, REL_F1_MIN (default 0.80), EVT_ACC_MIN (default 0.70).
"""
from __future__ import annotations

import json
import os
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.llm import enrich, relevance_gate  # noqa: E402

EVAL_FILE = os.environ.get(
    "EVAL_FILE", str(Path(__file__).resolve().parent.parent / "eval" / "eval_set.jsonl")
)
REL_F1_MIN = float(os.environ.get("REL_F1_MIN", "0.80"))
EVT_ACC_MIN = float(os.environ.get("EVT_ACC_MIN", "0.70"))


def _load(path: str) -> list[dict]:
    items: list[dict] = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            items.append(json.loads(line))
    return items


def _jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b) if (a | b) else 0.0


def main() -> int:
    items = _load(EVAL_FILE)
    print(f"\nEval set: {EVAL_FILE}  ({len(items)} labeled items)\n" + "-" * 72)

    tp = fp = tn = fn = 0
    evt_total = evt_correct = 0
    ind_scores: list[float] = []
    models = Counter()

    for it in items:
        title = it.get("title", "")
        body = it.get("body", "")
        exp_rel = bool(it.get("expected_relevant"))

        rg = relevance_gate(title, body)
        got_rel = bool(rg.get("relevant"))
        models[rg.get("model", "?")] += 1

        if exp_rel and got_rel:
            tp += 1
        elif exp_rel and not got_rel:
            fn += 1
        elif (not exp_rel) and got_rel:
            fp += 1
        else:
            tn += 1

        mark = "ok " if got_rel == exp_rel else "XX "
        extra = ""
        if exp_rel and it.get("expected_event_type"):
            en = enrich(title, body)
            got_evt = (en.get("event_type") or "").lower()
            exp_evt = it["expected_event_type"].lower()
            evt_total += 1
            evt_ok = got_evt == exp_evt
            if evt_ok:
                evt_correct += 1
            extra = f" | evt exp={exp_evt} got={got_evt} {'ok' if evt_ok else 'XX'}"
            if it.get("expected_indications"):
                got_ind = {x.lower() for x in (en.get("indications") or [])}
                exp_ind = {x.lower() for x in it["expected_indications"]}
                ind_scores.append(_jaccard(got_ind, exp_ind))
        print(f"  {mark} rel exp={int(exp_rel)} got={int(got_rel)}  {title[:54]:54}{extra}")

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
    accuracy = (tp + tn) / len(items) if items else 0.0
    evt_acc = evt_correct / evt_total if evt_total else 0.0
    ind_avg = sum(ind_scores) / len(ind_scores) if ind_scores else 0.0

    print("-" * 72)
    print("RELEVANCE GATE  "
          f"precision={precision:.2f} recall={recall:.2f} f1={f1:.2f} acc={accuracy:.2f}"
          f"  (tp={tp} fp={fp} tn={tn} fn={fn})")
    print(f"EVENT TYPE      accuracy={evt_acc:.2f}  ({evt_correct}/{evt_total})")
    print(f"INDICATIONS     avg Jaccard={ind_avg:.2f}  (n={len(ind_scores)})")
    print(f"MODELS USED     {dict(models)}")

    results = {
        "eval_file": EVAL_FILE,
        "n": len(items),
        "relevance": {"precision": precision, "recall": recall, "f1": f1, "accuracy": accuracy,
                       "tp": tp, "fp": fp, "tn": tn, "fn": fn},
        "event_type_accuracy": evt_acc,
        "event_type_n": evt_total,
        "indication_jaccard": ind_avg,
        "models": dict(models),
    }
    out = Path(EVAL_FILE).resolve().parent / "last_results.json"
    out.write_text(json.dumps(results, indent=2))
    print(f"\nWrote {out}")

    passed = f1 >= REL_F1_MIN and (evt_total == 0 or evt_acc >= EVT_ACC_MIN)
    print(f"\nRESULT: {'PASS' if passed else 'FAIL'} "
          f"(thresholds: relevance F1>={REL_F1_MIN}, event-type acc>={EVT_ACC_MIN})")
    if "heuristic-fallback" in models:
        print("WARNING: some calls used the heuristic fallback — the configured "
              "model wasn't reachable, so these metrics don't reflect the real LLM.")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
