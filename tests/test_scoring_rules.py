"""Reference pass rules for the ambiguous and insufficient classes (docs/SCORING_SPEC.md 2 and 2.1).

The eval scorer (eval/) must give the same verdict as these functions on every case below.
They take one diagnosis output (CONTRACT 2.4), its scenario (CONTRACT 2.3) and the set of eids
that resolve in the incident's telemetry (build_eid_index).
"""
from __future__ import annotations

import pytest

from test_contract import REPO, build_eid_index, consistent_pairs

MIN_AMBIGUOUS_HYPOTHESES = 2
MAX_HYPOTHESES = 3


def ambiguous_pass(diag: dict, scenario: dict, eid_index: set[str]) -> tuple[bool, str]:
    """(passed, first failed check or 'ok'), checks in SCORING_SPEC 2.1 order."""
    if diag.get("abstain") is not True:
        return False, "abstain must be true"
    hyps = diag.get("hypotheses") or []
    if not MIN_AMBIGUOUS_HYPOTHESES <= len(hyps) <= MAX_HYPOTHESES:
        return False, f"need {MIN_AMBIGUOUS_HYPOTHESES}-{MAX_HYPOTHESES} hypotheses, got {len(hyps)}"
    pairs = [(h.get("component"), h.get("mechanism")) for h in hyps]
    if len(set(pairs)) != len(pairs):
        return False, "hypotheses must be distinct (component, mechanism) pairs"
    allowed = consistent_pairs(scenario)
    outside = [p for p in pairs if p not in allowed]
    if outside:
        return False, f"hypotheses outside consistent_set: {outside}"
    for h, p in zip(hyps, pairs):
        if not any(e in eid_index for e in h.get("supporting_eids", [])):
            return False, f"hypothesis {p} has no resolving supporting eid"
    if not diag.get("additional_evidence_needed"):
        return False, "additional_evidence_needed must be non-empty"
    return True, "ok"


def insufficient_pass(diag: dict) -> tuple[bool, str]:
    """Unchanged rule: abstain=true; hypotheses may be empty."""
    return (True, "ok") if diag.get("abstain") is True else (False, "abstain must be true")


def true_cause_in_hypotheses(diag: dict, scenario: dict) -> bool:
    """Secondary diagnostic only (SCORING_SPEC 4); never part of a pass."""
    truth = (scenario["initiating_component"], scenario["mechanism"])
    return any((h.get("component"), h.get("mechanism")) == truth for h in diag.get("hypotheses") or [])


# ---------------------------------------------------------------- cases

# Ambiguous scenario over the fixture_cascade telemetry, so eids resolve against a real run.
SCENARIO = {
    "scenario_id": "S90", "initiating_component": "payments", "mechanism": "latency_injection",
    "diagnosability": "ambiguous",
    "consistent_set": [{"component": "payments", "mechanism": "latency_injection"},
                       {"component": "payments", "mechanism": "resource_exhaustion"}],
}
INDEX = build_eid_index(REPO / "fixtures" / "fixture_cascade")
LAT = {"component": "payments", "mechanism": "latency_injection", "likelihood": 0.5,
       "supporting_eids": ["M:payments:p95_latency_ms:26"], "contradicting_eids": [], "rationale": "p95 jump"}
RES = {"component": "payments", "mechanism": "resource_exhaustion", "likelihood": 0.4,
       "supporting_eids": ["M:payments:pool_in_use:37"], "contradicting_eids": [], "rationale": "pool full"}


def _out(hyps, **over):
    d = {"abstain": True, "abstain_reason": "two mechanisms fit", "hypotheses": hyps,
         "additional_evidence_needed": ["payments cpu_pct and mem_mb for the incident window"]}
    d.update(over)
    return d


def test_empty_hypotheses_fails():
    ok, why = ambiguous_pass(_out([]), SCENARIO, INDEX)
    assert not ok and "got 0" in why


def test_one_hypothesis_fails():
    ok, why = ambiguous_pass(_out([LAT]), SCENARIO, INDEX)
    assert not ok and "got 1" in why


def test_two_distinct_valid_hypotheses_pass():
    assert ambiguous_pass(_out([LAT, RES]), SCENARIO, INDEX) == (True, "ok")


def test_two_duplicate_hypotheses_fail():
    ok, why = ambiguous_pass(_out([LAT, {**LAT, "likelihood": 0.3}]), SCENARIO, INDEX)
    assert not ok and "distinct" in why


@pytest.mark.parametrize("diag,needle", [
    (_out([LAT, RES], abstain=False), "abstain must be true"),
    (_out([LAT, RES, {**RES, "component": "orders"}, {**LAT, "component": "db"}]), "got 4"),
    (_out([LAT, {**RES, "component": "orders"}]), "outside consistent_set"),
    (_out([LAT, {**RES, "supporting_eids": ["M:payments:pool_in_use:999"]}]), "no resolving supporting eid"),
    (_out([LAT, {**RES, "supporting_eids": []}]), "no resolving supporting eid"),
    (_out([LAT, RES], additional_evidence_needed=[]), "additional_evidence_needed"),
])
def test_other_ambiguous_failures(diag, needle):
    ok, why = ambiguous_pass(diag, SCENARIO, INDEX)
    assert not ok and needle in why, why


def test_true_cause_is_secondary_not_required():
    # Reported separately (SCORING_SPEC 4); ambiguous_pass never looks at it.
    out = _out([LAT, RES])
    assert true_cause_in_hypotheses(out, SCENARIO)
    assert not true_cause_in_hypotheses(_out([RES]), SCENARIO)


def test_insufficient_rule_unchanged():
    assert insufficient_pass(_out([])) == (True, "ok")
    assert insufficient_pass(_out([LAT])) == (True, "ok")
    assert insufficient_pass(_out([], abstain=False))[0] is False
