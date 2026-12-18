"""Report which cases in one set exactly or nearly repeat a sentence in another. Prints ids and counts only.

usage: overlap.py <cases.jsonl> <other.jsonl|--train> [...]
Near = same normalized text, or token-set Jaccard >= THRESHOLD.
"""

from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path
import re
import sys

THRESHOLD = 0.8
ROOT = Path(__file__).resolve().parents[2]


def norm(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def texts(source: str) -> list[str]:
    if source == "--train":
        sys.path.insert(0, str(ROOT / "ml" / "src"))
        from nora_nlu.dataset import generate_dataset

        rows = generate_dataset()
    else:
        rows = [json.loads(line) for line in open(source, encoding="utf-8") if line.strip()]
    return [r.get("text") or r["instruction"] for r in rows]


class Index:
    """Inverted index so that 100k sentences are compared only with ones sharing their rarer words."""

    def __init__(self, sentences):
        self.exact = set()
        self.sets: list[frozenset] = []
        self.posting: dict = defaultdict(list)
        for s in sentences:
            n = norm(s)
            self.exact.add(n)
            tokens = frozenset(n.split())
            for t in tokens:
                self.posting[t].append(len(self.sets))
            self.sets.append(tokens)

    def near(self, sentence: str) -> str | None:
        n = norm(sentence)
        if n in self.exact:
            return "exact"
        tokens = frozenset(n.split())
        if not tokens:
            return None
        # a match at this threshold must share at least one of the k rarest tokens
        k = len(tokens) - int(len(tokens) * THRESHOLD) + 1
        rare = sorted(tokens, key=lambda t: len(self.posting.get(t, ())))[:k]
        for i in {i for t in rare for i in self.posting.get(t, ())}:
            other = self.sets[i]
            if len(tokens & other) / len(tokens | other) >= THRESHOLD:
                return "near"
        return None


if __name__ == "__main__":
    index = Index([t for source in sys.argv[2:] for t in texts(source)])
    hits = []
    for line in open(sys.argv[1], encoding="utf-8"):
        if line.strip():
            case = json.loads(line)
            kind = index.near(case["text"])
            if kind:
                hits.append((case["id"], kind))
    print(f"{len(hits)} overlapping: exact={sum(k == 'exact' for _, k in hits)} near={sum(k == 'near' for _, k in hits)}")
    print(" ".join(i for i, _ in hits))
