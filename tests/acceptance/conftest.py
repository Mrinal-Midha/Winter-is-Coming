"""Make the repo root and tests/ importable for the acceptance checks (docs/ACCEPTANCE.md)."""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
for p in (REPO, REPO / "tests"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
