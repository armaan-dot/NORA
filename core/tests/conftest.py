"""Put the trained parser on the path; without it AffordanceWorkflow uses a fallback that finds no target object."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ml" / "src"))
