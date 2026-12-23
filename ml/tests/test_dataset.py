"""Regression tests for training and validation separation."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from nora_nlu import dataset  # noqa: E402


def test_validation_excludes_training_variants_and_needs(monkeypatch):
    monkeypatch.setattr(dataset, "load_meaning", lambda: [{"text": "my phone needs charging"}])
    training = [{"instruction": "pikk up the blue cup", "clean": "pick up the blue cup"}]
    fresh = {"instruction": "open the gripper"}
    candidates = [
        {"instruction": "PIKK up the blue cup!"},
        {"instruction": "please pick up the blue cup"},
        {"instruction": "grab dat mug", "clean": "pick up the blue cup"},
        {"instruction": "my phone needs charging"},
        fresh,
    ]
    assert dataset.validation_split(training, candidates) == [fresh]
