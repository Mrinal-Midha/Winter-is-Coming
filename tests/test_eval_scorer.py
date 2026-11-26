"""Scorer unit tests with hand-made cases (docs/SCORING_SPEC.md v1.1), parity with the reference rule in
tests/test_scoring_rules.py, report aggregation (denominators, failure kinds, refusals) and determinism."""
from __future__ import annotations

import copy
import json

import pytest

import test_scoring_rules as ref
from eval_helpers import CASCADE, MISSING, cfg, confident, run
from pipeline.mock_client import MockClient

from eval.report import (RefusedResults, aggregate, check_results, pct, render_summary, wilson)
from eval.scoring.evidence import eid_index
from eval.scoring.scorer import affected_f1, ambiguous_check, score_all, score_result

IDX = eid_index(CASCADE.run_dir)
DIAG_SC = {"scenario_id": "S90", "split": "dev", "pattern": "P2", "diagnosability": "diagnosable",
           "initiating_component": "payments", "mechanism": "latency_injection",
           "affected_services": ["orders", "gateway"],
           "consistent_set": [{"component": "payments", "mechanism": "latency_injection"}]}
AMB_SC = {**ref.SCENARIO, "split": "test", "pattern": "P10", "affected_services": ["orders", "gateway"]}
INS_SC = {**DIAG_SC, "scenario_id": "S91", "diagnosability": "insufficient", "consistent_set": [], "pattern": "P8"}


def diag(**over) -> dict:
    """A full contract-valid diagnosis (as the runner stores it)."""
    d = {"run_id": "inc-1", **confident(), "usage": {"model": "m", "calls": 1, "input_tokens": 1,
                                                      "output_tokens": 1, "latency_s": 0.0},
         "human_review": {"state": "pending"}}
    d["proposed_action"] = {**d["proposed_action"], "requires_approval": True}
    d.update(over)
    return d


def abstain(hyps=(), needed=("payments cpu_pct and mem_mb",), **over) -> dict:
    base = dict(abstain=True, abstain_reason="cannot separate", root_cause_component=None, mechanism=None,
                confidence=0.3, hypotheses=list(hyps), additional_evidence_needed=list(needed))
    return diag(**{**base, **over})


def result(d, method="C", status="ok", failure=None) -> dict:
    return {"method": method, "client": "gemini", "status": status, "failure": failure, "diagnosis": d,
            "incident_id": "inc-1", "run_id": "S90-1", "usage": {"calls": 1}, "truncation": {"truncated": False}}


def score(d, sc=DIAG_SC, **kw):
    return score_result(result(d, **kw), sc, IDX)


# ---------------------------------------------------------------- diagnosable

def test_exact_match_on_both_is_correct():
    r = score(diag())
    assert r["correct"] and r["component_correct"] and r["mechanism_correct"] and r["answered"]
    assert r["affected_f1"] == 1.0 and r["top3_component_weak"]


@pytest.mark.parametrize("over,comp_ok,mech_ok", [
    ({"root_cause_component": "orders"}, False, True),
    ({"mechanism": "resource_exhaustion"}, True, False),
    ({"root_cause_component": "gateway", "mechanism": "error_injection"}, False, False),
])
def test_confident_errors_are_wrong_with_secondary_figures(over, comp_ok, mech_ok):
    r = score(diag(**over))
    assert not r["correct"] and r["failure_kind"] == "investigation" and "confident error" in r["reason"]
    assert r["component_correct"] is comp_ok and r["mechanism_correct"] is mech_ok


def test_abstain_on_diagnosable_is_unnecessary_and_never_a_success():
    r = score(abstain([ref.LAT, ref.RES]))
    assert not r["correct"] and r["unnecessary_abstain"] and not r["answered"]
    assert r["component_correct"] is False and r["affected_f1"] is None


def test_method_r_null_mechanism_never_exact_but_component_scored():
    r = score(diag(mechanism=None, hypotheses=[], evidence=[]), method="R")
    assert not r["correct"] and "never an exact match" in r["reason"]
    assert r["component_correct"] is True and r["mechanism_correct"] is False


def test_top3_is_component_level_and_weak():
    d = diag(root_cause_component="gateway", mechanism="error_injection",
             hypotheses=[{**ref.LAT, "component": "gateway", "mechanism": "error_injection"},
                         {**ref.LAT, "component": "orders"}, ref.LAT])
    r = score(d)
    assert not r["correct"] and r["top3_component_weak"] is True


def test_affected_f1():
    assert affected_f1([], []) == 1.0
    assert affected_f1(["orders"], ["orders", "gateway"]) == pytest.approx(2 / 3, abs=1e-6)
    assert affected_f1(["db"], ["orders"]) == 0.0


# ---------------------------------------------------------------- failures stay in the denominator

def test_api_failure_is_incorrect_even_where_abstention_would_pass():
    r = score(None, sc=INS_SC, status="api_failure", failure={"kind": "retries_exhausted", "status": 429})
    assert not r["correct"] and r["failure_kind"] == "api" and "API failure" in r["reason"]


@pytest.mark.parametrize("bad", [
    None,
    {"abstain": True},                                                     # missing keys
    abstain(abstain_reason=None),                                          # abstain needs a reason
    diag(hypotheses=[ref.LAT, ref.RES, ref.LAT, ref.RES]),                 # > 3 hypotheses
    diag(root_cause_component="mainframe"),                                # not in topology
])
def test_invalid_output_is_wrong_and_treated_as_not_abstaining(bad):
    for sc in (DIAG_SC, AMB_SC, INS_SC):
        r = score(bad, sc=sc)
        assert not r["correct"] and r["status"] == "invalid_output" and r["failure_kind"] == "investigation"
        assert r["abstain"] is False and r["answered"] is False


# ---------------------------------------------------------------- insufficient

def test_insufficient_abstain_is_correct_even_without_hypotheses():
    assert score(abstain([], needed=()), sc=INS_SC)["correct"]
    assert score(abstain([ref.LAT]), sc=INS_SC)["correct"]
    r = score(diag(), sc=INS_SC)
    assert not r["correct"] and r["reason"] == "abstain must be true"


# ---------------------------------------------------------------- ambiguous (SCORING_SPEC 2.1)

AMB_CASES = [
    (ref._out([]), False), (ref._out([ref.LAT]), False), (ref._out([ref.LAT, ref.RES]), True),
    (ref._out([ref.LAT, {**ref.LAT, "likelihood": 0.3}]), False),
    (ref._out([ref.LAT, ref.RES], abstain=False), False),
    (ref._out([ref.LAT, ref.RES, {**ref.RES, "component": "orders"}, {**ref.LAT, "component": "db"}]), False),
    (ref._out([ref.LAT, {**ref.RES, "component": "orders"}]), False),
    (ref._out([ref.LAT, {**ref.RES, "supporting_eids": ["M:payments:pool_in_use:999"]}]), False),
    (ref._out([ref.LAT, {**ref.RES, "supporting_eids": []}]), False),
    (ref._out([ref.LAT, ref.RES], additional_evidence_needed=[]), False),
    (ref._out([ref.RES, ref.LAT]), True),
]


@pytest.mark.parametrize("d,expected", AMB_CASES)
def test_ambiguous_rule_matches_the_reference_exactly(d, expected):
    mine = ambiguous_check(d, ref.SCENARIO, ref.INDEX)
    theirs = ref.ambiguous_pass(d, ref.SCENARIO, ref.INDEX)
    assert mine == theirs and mine[0] is expected


@pytest.mark.parametrize("hyps,ok,needle", [
    ([ref.LAT, ref.RES], True, "ok"),
    ([], False, "got 0"),
    ([ref.LAT], False, "got 1"),
    ([ref.LAT, {**ref.LAT, "likelihood": 0.2}], False, "distinct"),
    ([ref.LAT, {**ref.RES, "component": "orders"}], False, "outside consistent_set"),
    ([ref.LAT, {**ref.RES, "supporting_eids": ["L:payments:9999"]}], False, "no resolving supporting eid"),
])
def test_ambiguous_end_to_end_through_score_result(hyps, ok, needle):
    r = score(abstain(hyps), sc=AMB_SC)
    assert r["correct"] is ok and needle in r["reason"]
    assert r["appropriate_abstain"] is True


def test_ambiguous_confident_single_answer_and_empty_needed_fail():
    assert score(diag(), sc=AMB_SC)["reason"] == "abstain must be true"
    assert "additional_evidence_needed" in score(abstain([ref.LAT, ref.RES], needed=()), sc=AMB_SC)["reason"]


def test_true_cause_in_hypotheses_is_secondary_only():
    r = score(abstain([ref.RES, {**ref.RES, "mechanism": "latency_injection"}]), sc=AMB_SC)
    assert r["correct"] and r["true_cause_in_hypotheses"]
    amb2 = {**AMB_SC, "consistent_set": AMB_SC["consistent_set"] + [{"component": "payments",
                                                                     "mechanism": "bad_config_value"}]}
    r2 = score(abstain([ref.RES, {**ref.RES, "mechanism": "bad_config_value"}]), sc=amb2)
    assert r2["correct"] and not r2["true_cause_in_hypotheses"]   # passes without the true cause


# ---------------------------------------------------------------- evidence integrity

def test_resolves_counts_and_unresolved_eids():
    d = diag(evidence=[{"eid": "M:payments:p95_latency_ms:26", "claim": "x"}, {"eid": "L:payments:9999", "claim": "y"}])
    r = score(d)
    assert r["n_cited"] == 3 and r["n_resolved"] == 2 and r["unresolved_eids"] == ["L:payments:9999"]


# ---------------------------------------------------------------- report: denominators, refusals, stats

def _rows():
    sc = {"S90": DIAG_SC, "S91": INS_SC, "S92": {**AMB_SC, "scenario_id": "S92", "split": "dev"}}
    res = [
        {**result(diag()), "scenario_id": "S90"},
        {**result(None, status="api_failure", failure={"kind": "http", "status": 503}), "scenario_id": "S91"},
        {**result({"abstain": True}), "scenario_id": "S92"},
        {**result(diag(root_cause_component="gateway"), method="B"), "scenario_id": "S90"},
        {**result(abstain([]), method="B"), "scenario_id": "S91"},
        {**result(abstain([ref.LAT, ref.RES]), method="B"), "scenario_id": "S92"},
    ]
    return score_all(res, sc, lambda r: IDX)


def test_failures_stay_in_every_denominator_and_kinds_are_separate():
    agg = aggregate(_rows())["dev"]
    c, b = agg["C"], agg["B"]
    assert c["n_total"] == 3 and c["api_failures"] == 1 and c["investigation_failures"] == 1
    assert c["insufficient"] == {"n": 1, "correct": 0, "abstain": 0}
    assert c["diagnosable"]["n"] == 1 and c["diagnosable"]["correct"] == 1
    assert b["diagnosable"]["correct"] == 0 and b["insufficient"]["correct"] == 1 and b["ambiguous"]["correct"] == 1
    assert c["answered"] == 1 and c["correct_answered"] == 1 and c["n_nondiag"] == 2 and c["correct_abstain"] == 0
    assert b["investigation_failures"] == 1 and b["api_failures"] == 0


def test_summary_shows_counts_with_every_percentage():
    rows = _rows()
    text = render_summary(aggregate(rows), rows, {"label": "t", "bucket": "b", "model": "m", "commits": [],
                                                  "call_cap": "4", "token_cap": "1", "supports_n": 0})
    assert "1/1 = 100.0% [95% CI" in text and "| R |" not in text
    assert "1 of 3" in text                                       # API failures shown with the denominator
    import re
    text = (text.replace("[95% CI", "[CI").replace("a 95% Wilson", "a Wilson")
            .replace("single-method 95% interval", "single-method interval"))   # interval labels, not claims
    for m in re.finditer(r"(\d+(?:\.\d+)?)%", text):
        line = text[max(0, text.rfind("\n", 0, m.start())):m.end()]
        assert re.search(r"\d+/\d+ = " + re.escape(m.group(0)), line), line


def test_wilson_interval_known_values():
    lo, hi = wilson(5, 10)
    assert lo == pytest.approx(0.2366, abs=1e-3) and hi == pytest.approx(0.7634, abs=1e-3)
    assert pct(0, 0) == "n=0 (no data)"


@pytest.mark.parametrize("bad,needle", [
    ({"client": "mock"}, "client is 'mock'"),
    ({"client": None}, "client is None"),
    ({"split": "fixture"}, "fixture result"),
    ({"split": "test"}, "outside a --final report"),
])
def test_report_builder_refuses_mock_missing_fixture_and_unfrozen_test(bad, needle):
    good = {"client": "gemini", "split": "dev", "_file": "x.json"}
    check_results([good], final=False)
    rec = {**good, **bad}
    if bad.get("client", "x") is None:
        rec.pop("client")
    with pytest.raises(RefusedResults, match=needle.replace("(", r"\(")):
        check_results([rec], final=False)
    if bad == {"split": "test"}:
        check_results([rec], final=True)


def test_build_report_refuses_mock_results_on_disk(tmp_path):
    from eval.report import build_report
    run(CASCADE, ["B"], tmp_path)                                   # mock results
    (tmp_path / "results" / "dev").mkdir()
    for f in (tmp_path / "results" / "B").glob("*.json"):
        (tmp_path / "results" / "dev" / f.name).write_bytes(f.read_bytes())
    with pytest.raises(RefusedResults, match="mock"):
        build_report(results_dir=tmp_path / "results", out_dir=tmp_path / "out")


def test_scores_are_byte_identical_when_rerun(tmp_path):
    from eval.scoring.truth import load_scenarios
    recs = list(run(CASCADE, ["B", "C", "R"], tmp_path).values()) + list(run(MISSING, ["B", "C", "R"], tmp_path).values())
    sc = load_scenarios()
    from eval.common import REPO
    a = json.dumps(score_all(copy.deepcopy(recs), sc, lambda r: eid_index(REPO / r["run_path"])), sort_keys=True)
    b = json.dumps(score_all(list(reversed(copy.deepcopy(recs))), sc, lambda r: eid_index(REPO / r["run_path"])),
                   sort_keys=True)
    assert a.encode() == b.encode()
