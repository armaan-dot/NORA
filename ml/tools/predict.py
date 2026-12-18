"""Run one checkout's Python NLU over a JSONL case file; print one prediction per line.

usage: predict.py <repo_root> <cases.jsonl>
A case is {"id", "text", "previous": [earlier utterances]}. Works with checkouts that have no dialogue state.
"""

from __future__ import annotations

import inspect
import json
from pathlib import Path
import sys

root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root / "ml" / "src"))

from nora_nlu.model import NLUModel  # noqa: E402

model = NLUModel().load(str(root / "ml" / "models" / "nora_nlu_model.json"))
stateful = "state" in inspect.signature(model.predict).parameters

for line in open(sys.argv[2], encoding="utf-8"):
    if not line.strip():
        continue
    case = json.loads(line)
    if stateful:
        state: dict = {}
        for earlier in case.get("previous", []):
            model.predict(earlier, state=state)
        result = model.predict(case["text"], state=state)
    else:
        result = model.predict(case["text"])
    result.pop("command_id", None)
    print(json.dumps({"id": case["id"], **result}))
