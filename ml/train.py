"""Train script for NORA Natural Language Understanding (NLU) model.

Usage:
    python ml/train.py
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

# Ensure src is on sys.path
sys.path.insert(0, str(Path(__file__).parent / "src"))

from nora_nlu.dataset import (  # noqa: E402
    DEFAULT_SAMPLES, NEED_TERMS_FILE, generate_dataset, load_meaning, validation_split,
)
from nora_nlu.model import NLUModel  # noqa: E402


# Keeps the model file and the web model small (under 1.5 MB, JSON parse about 10 ms); 5000 already costs dev accuracy.
MAX_FEATURES = 7000


def train(dataset: list[dict], max_features: int = MAX_FEATURES) -> NLUModel:
    """Fit, then keep the most frequent words and word pairs.

    Every known word is also a word the spell corrector leaves alone, so words that only exist because of the
    generator's typos are dropped: all parts of a feature must occur in text without noise.
    """
    model = NLUModel()
    model.fit(dataset)
    # the needs sentences name many things the sim has no other words for: they teach the object scorer, not the
    # list of object names
    model.known_objects = sorted({str(r["intent"]["target_object"]) for r in dataset
                                  if r["intent"].get("target_object") and r.get("group") != "meaning"})
    model.fit_needs(load_meaning(), json.loads(NEED_TERMS_FILE.read_text(encoding="utf-8")))
    # "left" / "right" are directions, not places: as known places they would match the "right" of "right now"
    model.known_locations = [name for name in model.known_locations if name not in ("left", "right")]
    clean: set[str] = set()
    seen: dict[str, int] = {}
    for row in dataset:
        clean.update(NLUModel._tokenize(row.get("clean", row["instruction"])))
        for token in set(NLUModel._tokenize(row["instruction"])):
            seen[token] = seen.get(token, 0) + 1
    usable = [t for t in model.vocabulary if seen[t] >= 2 and all(p in clean for p in re.split(r"(?<=[^_])_(?=[^_])", t))]
    keep = sorted(usable, key=lambda t: (-seen[t], t))[:max_features]
    model.vocabulary = {t: i for i, t in enumerate(keep)}
    model.idf = {t: round(model.idf[t], 4) for t in keep}
    model.action_feature_weights = {a: {t: round(w[t], 4) for t in keep} for a, w in model.action_feature_weights.items()}
    return model


def save_compact(model: NLUModel, path: Path) -> None:
    """The same keys as NLUModel.save, without indentation."""
    model.save(path)
    path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")), separators=(",", ":")), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description="Train the NORA NLU model.")
    ap.add_argument("--output", type=Path, default=Path(__file__).parent / "models" / "nora_nlu_model.json",
                    help="where to write the model JSON (default: the committed ml/models file)")
    ap.add_argument("--seed", type=int, default=42, help="dataset seed")
    ap.add_argument("--samples", type=int, default=DEFAULT_SAMPLES, help="dataset size before duplicates are removed")
    args = ap.parse_args()

    print("=" * 60)
    print("NORA NLU Model Training")
    print("=" * 60)

    # 1. Generate dataset (including direct and commonsense examples)
    print("1. Generating dataset with direct & commonsense intents...")
    stats: dict = {}
    dataset = generate_dataset(num_samples=args.samples, seed=args.seed, stats=stats)
    print(f"   Total unique training examples: {len(dataset)}")
    print(f"   Rejected candidates: {stats['rejected']}  short of quota: {stats['short']}")

    # 2. Train model
    print("\n2. Training Statistical ML Intent & Slot Model...")
    model = train(dataset)
    print(f"   Vocabulary size: {len(model.vocabulary)}")
    print(f"   Known objects: {len(model.known_objects)}")
    print(f"   Known locations: {len(model.known_locations)}")

    # 3. Validation evaluation
    print("\n3. Evaluating on fresh examples (same generator, another seed)...")
    candidates = generate_dataset(num_samples=1500, seed=args.seed + 1000)
    val_data = validation_split(dataset, candidates)
    print(f"   Removed {len(candidates) - len(val_data)} training overlaps, kept {len(val_data)} examples")
    if not val_data:
        raise ValueError("No independent validation examples remain")
    correct_actions = sum(model.predict(s["instruction"])["action"] == s["intent"]["action"] for s in val_data)
    accuracy = correct_actions / len(val_data)
    print(f"   Validation Action Accuracy: {accuracy * 100:.2f}% ({correct_actions}/{len(val_data)})")

    # 4. Save trained model
    output_path = args.output
    output_path.parent.mkdir(parents=True, exist_ok=True)
    save_compact(model, output_path)
    print(f"\n4. Successfully saved trained model to: {output_path.resolve()}")

    # 5. Benchmark sample predictions
    test_queries = [
        "give me the glass",
        "I am thirsty",
        "I am hungry",
        "I need food",
        "I am going to play",
        "I am bored",
        "pick up the scissors",
        "hand me the stapler",
        "pick up the red cube from the table",
        "put the green block in the bin",
        "open the gripper",
        "close gripper tightly",
        "go home",
        "move to coordinates 0.3, 0.1, 0.5",
    ]
    print("\n5. Sample Benchmark Predictions:")
    print("-" * 60)
    for q in test_queries:
        res = model.predict(q)
        print(f"Query  : '{q}'")
        print(f"Result : action={res['action']}, object={res['target_object']}, loc={res['target_location']}, conf={res['confidence']}")
        print("-" * 60)

    print("\nTraining complete! The model is ready to run without external dependencies.")


if __name__ == "__main__":
    main()
