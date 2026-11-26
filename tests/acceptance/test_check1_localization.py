"""ACCEPTANCE check 1: root-cause localization on S01 (docs/ACCEPTANCE.md).

Data: `python -m eval.acceptance check1` (three live C runs + one B run on S01, real client).
A single pass is a smoke test, not evidence of higher accuracy.
"""
from __future__ import annotations

import json

import pytest

from eval_helpers import CASCADE
from eval.common import RESULTS
from eval.report import load_results
from eval.scoring.evidence import cited_eids
from eval.scoring.truth import find_run, load_scenarios

SCEN = load_scenarios()
CHECK1 = RESULTS / "acceptance" / "check1"


def error_lines(run_dir) -> dict[str, int]:
    counts: dict[str, int] = {}
    for line in (run_dir / "telemetry" / "logs.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if str(r.get("level", "")).upper() in ("ERROR", "CRITICAL"):
            counts[r["service"]] = counts.get(r["service"], 0) + 1
    return counts


def _s01():
    ref = find_run("S01")
    if ref is None or ref.source == "fixtures":
        pytest.skip("S01 has no run in benchmark/ or runs/ yet (environment not delivered)")
    return ref


def test_precondition_helper_on_the_fixture_stand_in():
    # Plumbing for the precondition: in the fixture cascade the gateway out-shouts the true origin.
    c = error_lines(CASCADE.run_dir)
    assert c.get("gateway", 0) > c.get(SCEN["FX01"]["initiating_component"], 0)


def test_s01_precondition_gateway_has_more_error_lines_than_the_origin():
    ref = _s01()
    c = error_lines(ref.run_dir)
    origin = SCEN["S01"]["initiating_component"]
    assert c.get("gateway", 0) > c.get(origin, 0), c


def _c_runs():
    _s01()
    runs = [r for i in (1, 2, 3) for r in load_results(CHECK1 / f"run{i}") if r["method"] == "C"
            and r.get("client") == "gemini"]
    if len(runs) < 3:
        pytest.skip("three real C runs on S01 are not stored yet: python -m eval.acceptance check1")
    return runs


def test_c_names_true_component_and_mechanism_three_times():
    runs = _c_runs()
    sc = SCEN["S01"]
    outs = [(r["status"], r["diagnosis"]["abstain"], r["diagnosis"]["root_cause_component"],
             r["diagnosis"]["mechanism"]) for r in runs]
    print("C outputs on S01:", outs)                 # report all three
    for status, abstain, comp, mech in outs:
        assert status == "ok" and abstain is False
        assert (comp, mech) == (sc["initiating_component"], sc["mechanism"]), outs


def test_c_cites_only_what_b_received():
    runs = _c_runs()
    b = [r for r in load_results(CHECK1 / "B") if r.get("client") == "gemini"]
    if not b:
        pytest.skip("B's S01 result is not stored yet: python -m eval.acceptance check1")
    from eval.scoring.evidence import eid_index
    from eval.common import REPO
    for r in runs:
        assert r["telemetry_sha256"] == b[0]["telemetry_sha256"]      # same input hash
        idx = eid_index(REPO / b[0]["run_path"])
        assert set(cited_eids(r["diagnosis"])) <= idx
