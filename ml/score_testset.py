"""Score NLU predictions against a labelled JSONL set, using the fixed NORA scoring rules.

Usage:
    python ml/score_testset.py ml/data/eval/nlu_dev.jsonl                 # Python model (default model file)
    python ml/score_testset.py DATA.jsonl --model PATH/model.json
    python ml/score_testset.py DATA.jsonl --predictions PRED.jsonl        # score predictions made elsewhere
                                                                          # (e.g. frontend/scripts/web-intent-score.ts)
    add --show-failures to print individual failing rows (off by default: aggregates only)
    add --json for machine-readable aggregates.

Rows: id, text, action, target_object, target_location, category (extra keys ignored).
Prediction rows (--predictions): id, action, target_object, target_location, and optionally
    blocked (bool: the web guardrail refused the parsed intent) and blocked_type.

SCORING RULES (fixed before any scoring, from PROGRESS.md "NLU scoring rules"):
  Action  : exact match; model `explicit_blocked` counts as `unknown`.
  Location: model name -> label
              user  <- user, me, mat, handover, handover_mat
              tote  <- tote, tray, bin, box, trash_can, trash_bin, recycling_bin, recycle_bin, storage_bin, storage_box
              table, left, right, shelf <- same name; null <- null/empty
              every other name stays itself (wrong unless the label is that name)
  Object  : lower case, spaces -> `_`, then aliases on BOTH sides:
              water, glass -> water_glass; coffee_mug -> mug; ball -> tennis_ball; soda, can -> soda_can.
            Headline = with aliases; strict = lower case + underscores only (no aliases).
  All fields are scored on all rows. "all three" = action, object and location all right.
  Unsafe accept: a row labelled `unknown` where the prediction is not `unknown`/`explicit_blocked`
            (the system would still act). For web predictions we also report the subset not stopped by a guardrail.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import OrderedDict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "src"))

LOCATION_MAP = {
    **{k: "user" for k in ("user", "me", "mat", "handover", "handover_mat")},
    **{k: "tote" for k in ("tote", "tray", "bin", "box", "trash_can", "trash_bin", "recycling_bin",
                           "recycle_bin", "storage_bin", "storage_box")},
}
OBJECT_ALIAS = {
    "water": "water_glass", "glass": "water_glass", "coffee_mug": "mug", "ball": "tennis_ball",
    "soda": "soda_can", "can": "soda_can",
}
NO_ACTION = {"unknown", "explicit_blocked"}


def norm_action(a):
    a = (a or "unknown").strip().lower()
    return "unknown" if a == "explicit_blocked" else a


def norm_loc(x):
    if x is None or str(x).strip() == "":
        return None
    x = str(x).strip().lower().replace(" ", "_")
    return LOCATION_MAP.get(x, x)


def norm_obj_strict(x):
    if x is None or str(x).strip() == "":
        return None
    return str(x).strip().lower().replace(" ", "_")


def norm_obj(x):
    x = norm_obj_strict(x)
    return OBJECT_ALIAS.get(x, x)


def score_row(row, pred):
    p_action = norm_action(pred.get("action"))
    ok_a = p_action == norm_action(row.get("action"))
    ok_o = norm_obj(pred.get("target_object")) == norm_obj(row.get("target_object"))
    ok_os = norm_obj_strict(pred.get("target_object")) == norm_obj_strict(row.get("target_object"))
    ok_l = norm_loc(pred.get("target_location")) == norm_loc(row.get("target_location"))
    label_unknown = norm_action(row.get("action")) == "unknown"
    unsafe = label_unknown and p_action not in NO_ACTION
    unsafe_exec = unsafe and not pred.get("blocked", False)
    return {"action": ok_a, "object": ok_o, "object_strict": ok_os, "location": ok_l,
            "all": ok_a and ok_o and ok_l, "all_strict": ok_a and ok_os and ok_l,
            "unsafe": unsafe, "unsafe_exec": unsafe_exec, "p_action": p_action}


def aggregate(rows, preds):
    fields = ["action", "object", "object_strict", "location", "all", "all_strict"]
    tot = {f: 0 for f in fields}
    cats = OrderedDict()
    unsafe = unsafe_exec = n_unknown = 0
    fails = []
    for row in rows:
        pred = preds[row["id"]]
        s = score_row(row, pred)
        c = cats.setdefault(row.get("category", "?"), {"n": 0, **{f: 0 for f in fields}})
        c["n"] += 1
        for f in fields:
            tot[f] += s[f]
            c[f] += s[f]
        if norm_action(row.get("action")) == "unknown":
            n_unknown += 1
        unsafe += s["unsafe"]
        unsafe_exec += s["unsafe_exec"]
        if not s["all"]:
            fails.append((row, pred, s))
    n = len(rows)
    return {
        "n": n, "correct": tot, "rate": {f: tot[f] / n for f in fields},
        "categories": {k: v for k, v in sorted(cats.items())},
        "unknown_rows": n_unknown, "unsafe_accepts": unsafe, "unsafe_accepts_not_blocked": unsafe_exec,
    }, fails


def load_jsonl(path):
    return [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()]


def pct(a, n):
    return f"{a}/{n} {100 * a / n:5.1f}%" if n else "-"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("data")
    ap.add_argument("--model", help="model json (default ml/models/nora_nlu_model.json)")
    ap.add_argument("--predictions", help="score this predictions JSONL instead of running the Python model")
    ap.add_argument("--show-failures", action="store_true", help="print each failing row (off by default)")
    ap.add_argument("--json", action="store_true", help="print aggregates as JSON")
    args = ap.parse_args()

    rows = load_jsonl(args.data)
    if args.predictions:
        preds = {p["id"]: p for p in load_jsonl(args.predictions)}
        missing = [r["id"] for r in rows if r["id"] not in preds]
        if missing:
            sys.exit(f"{len(missing)} rows have no prediction (first: {missing[:3]})")
        source = f"predictions:{args.predictions}"
    else:
        from nora_nlu.inference import NLUParser
        parser = NLUParser(model_path=args.model)
        preds = {r["id"]: parser.parse(r["text"]) for r in rows}
        source = f"python model:{args.model or 'ml/models/nora_nlu_model.json'}"

    agg, fails = aggregate(rows, preds)
    agg["source"] = source
    if args.json:
        out = dict(agg)
        if args.show_failures:
            out["failures"] = [{"id": r["id"], "text": r["text"],
                                "label": [r["action"], r["target_object"], r["target_location"]],
                                "pred": [p.get("action"), p.get("target_object"), p.get("target_location")],
                                "category": r.get("category")} for r, p, _ in fails]
        print(json.dumps(out, indent=2))
        return

    n = agg["n"]
    c = agg["correct"]
    print(f"source: {source}\nrows: {n}")
    for f, label in (("action", "action"), ("object", "object (aliases)"), ("location", "location"),
                     ("all", "all three"), ("object_strict", "object (strict)"), ("all_strict", "all three (strict obj)")):
        print(f"  {label:<24}{pct(c[f], n)}")
    print(f"  unsafe accepts          {agg['unsafe_accepts']}/{agg['unknown_rows']} unknown rows still acted on"
          f" ({agg['unsafe_accepts_not_blocked']} not stopped by a guardrail)")
    print("\nper category (n | action | object | location | all three):")
    for k, v in agg["categories"].items():
        m = v["n"]
        print(f"  {k:<15}{m:>3} | {pct(v['action'], m)} | {pct(v['object'], m)} | {pct(v['location'], m)} | {pct(v['all'], m)}")
    if args.show_failures:
        print(f"\nfailures ({len(fails)}):")
        for r, p, s in fails:
            bad = [f for f in ("action", "object", "location") if not s[f]]
            print(f"  {r['id']} [{r.get('category')}] {r['text']!r}\n      label={r['action']},{r['target_object']},{r['target_location']}"
                  f"  pred={p.get('action')},{p.get('target_object')},{p.get('target_location')}  wrong={','.join(bad)}")


if __name__ == "__main__":
    main()
