"""Scenario exclusions (docs/RESULTS_READING_RULE.md section 9.3). The list lives in eval/exclusions.json, is
tracked in git, is hashed into eval/manifest.json at the freeze (so --final refuses if it changes afterwards),
and starts empty.

Each entry: {"scenario_id", "category", "reason", "decided_by", "date"}. The category must be one of the validity
defects that 9.3 allows. Exclusions are decided from telemetry and ground-truth validity only, never from method
outputs, are finalized before the final run, apply equally to every method, and an excluded scenario is never
regenerated or replaced. The report still shows the excluded scenarios' results, separately.
"""
from __future__ import annotations

import json
from pathlib import Path

from .common import REPO

EXCLUSIONS_FILE = REPO / "eval" / "exclusions.json"
CATEGORIES = {
    "missing_or_corrupted_telemetry": "missing or corrupted essential telemetry",
    "contradictory_timestamps": "contradictory timestamps or impossible event relationships",
    "invalid_distinguishing_eids": "invalid or nonexistent distinguishing eids",
    "label_not_observable": "a diagnosable label for which no available evidence uniquely distinguishes the declared mechanism",
    "inconsistent_ground_truth": "ground-truth metadata inconsistent with the observations",
}
REQUIRED = ("scenario_id", "category", "reason", "decided_by", "date")


class ExclusionError(ValueError):
    pass


def validate(entries, known_ids: set[str]) -> list[dict]:
    if not isinstance(entries, list):
        raise ExclusionError("eval/exclusions.json must hold a JSON list")
    seen, out = set(), []
    for i, e in enumerate(entries):
        if not isinstance(e, dict) or any(not isinstance(e.get(k), str) or not e[k].strip() for k in REQUIRED):
            raise ExclusionError(f"exclusion {i}: needs non-empty {', '.join(REQUIRED)}")
        if e["category"] not in CATEGORIES:
            raise ExclusionError(f"exclusion {i}: category {e['category']!r} is not an allowed validity defect "
                                 f"(RESULTS_READING_RULE 9.3): {sorted(CATEGORIES)}")
        if e["scenario_id"] not in known_ids:
            raise ExclusionError(f"exclusion {i}: unknown scenario id {e['scenario_id']!r}")
        if e["scenario_id"] in seen:
            raise ExclusionError(f"exclusion {i}: {e['scenario_id']} is listed twice")
        seen.add(e["scenario_id"])
        out.append({k: e[k] for k in REQUIRED})
    return out


def load(known_ids: set[str], path: Path | None = None) -> list[dict]:
    p = Path(path or EXCLUSIONS_FILE)
    if not p.is_file():
        return []
    return validate(json.loads(p.read_text(encoding="utf-8")), known_ids)
