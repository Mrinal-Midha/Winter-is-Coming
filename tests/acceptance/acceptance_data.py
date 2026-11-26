"""Stored REAL-client results used by the data-driven acceptance checks. Mock results are never used here."""
from __future__ import annotations

from pathlib import Path

from eval.common import RESULTS
from eval.freeze import completed_final_runs
from eval.report import load_results
from eval.scoring.truth import load_scenarios

SCEN = load_scenarios()


def real_results(*buckets: str) -> list[dict]:
    out = []
    for b in buckets:
        if b.startswith("final") and not completed_final_runs(reserve=b.endswith("reserve")):
            continue                     # test-split data counts only from a logged --final run
        out += [r for r in load_results(RESULTS / b) if r.get("client") == "gemini"]
    return out


def by_class(results: list[dict], cls: str, method: str = "C") -> list[dict]:
    return [r for r in results if r["method"] == method and r["scenario_id"] in SCEN
            and SCEN[r["scenario_id"]]["diagnosability"] == cls]
