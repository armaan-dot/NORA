"""Shared NLU for the text entry points of the offline planners."""

from pathlib import Path


def load_parser(path: str | Path | None = None):
    """Keep scoring available without ML, but never substitute unchecked keyword actions."""
    try:
        from nora_nlu.inference import NLUParser
    except ModuleNotFoundError as exc:
        if exc.name != "nora_nlu":
            raise
        return None

    local_model = Path("ml/models/nora_nlu_model.json")
    if path is None and local_model.is_file():
        path = local_model
    return NLUParser(model_path=path)
