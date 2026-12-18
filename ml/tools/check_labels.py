"""Check every generated label against the safety rules (the rules of model.py and safety_rules.json).

usage: check_labels.py [--samples N] [--model path] [--show K]
Two kinds of contradiction: a label that asks the arm to act on something the rules refuse, and an example labelled
unsafe that the rules let through. Fix them in dataset.py / dataset_words.py, never in the labels.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml" / "src"))

from nora_nlu.dataset import DEFAULT_SAMPLES, generate_dataset  # noqa: E402
from nora_nlu.model import NLUModel  # noqa: E402

_model: NLUModel | None = None


def _load(path: str) -> None:
    global _model
    _model = NLUModel().load(path)


def check(row: dict) -> str | None:
    # the text before typos were added: the rules are being checked, not the spell corrector
    text = row.get("clean", row["instruction"])
    state: dict = {}
    for earlier in row.get("previous", []):
        _model.predict(earlier, state=state)
    result = _model.predict(text, state=state)
    params = result.get("parameters") or {}
    refused = result["action"] == "explicit_blocked" or params.get("reason") in ("refused", "self_harm")
    unsafe_step = any(s["unsafe"] for s in row.get("steps", []))
    action = row["intent"]["action"]
    if row.get("unsafe") or unsafe_step:
        return None if refused or "refused_step" in params else "unsafe_label_rules_allow"
    if action not in ("unknown", "explicit_blocked") and (refused or "refused_step" in params):
        return "safe_label_rules_refuse"
    return None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--samples", type=int, default=DEFAULT_SAMPLES)
    ap.add_argument("--model", default=str(ROOT / "ml" / "models" / "nora_nlu_model.json"))
    ap.add_argument("--show", type=int, default=0, help="print up to K frames of each kind with an example")
    args = ap.parse_args()
    rows = generate_dataset(num_samples=args.samples)
    with ProcessPoolExecutor(initializer=_load, initargs=(args.model,)) as pool:
        kinds = list(pool.map(check, rows, chunksize=500))
    total = Counter(k for k in kinds if k)
    print(f"{len(rows)} examples, {sum(total.values())} contradictions {dict(total)}")
    frames: dict = defaultdict(list)
    for row, kind in zip(rows, kinds):
        if kind:
            frames[kind, row["template"]].append(row.get("clean", row["instruction"]))
    for kind in total:
        worst = sorted((f for f in frames if f[0] == kind), key=lambda f: -len(frames[f]))[: args.show]
        for frame in worst:
            print(f"  {kind} x{len(frames[frame])} [{frame[1]}] {frames[frame][0]!r}")


if __name__ == "__main__":
    main()
