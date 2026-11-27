"""ACCEPTANCE check 3: uncertainty (docs/ACCEPTANCE.md).

Insufficient (P8) and ambiguous (P10) scenarios are held-out test patterns, so their real results exist only
after a logged --final run; before that the data checks skip (running C on test scenarios earlier would be
looking at test results). The deterministic gate is checked offline on the insufficient fixture.
"""
from __future__ import annotations

import pytest

from acceptance_data import SCEN, by_class, real_results
from eval_helpers import MISSING, c_answer, run
from pipeline.mock_client import MockClient
from eval.common import REPO
from eval.scoring.evidence import eid_index
from eval.scoring.scorer import score_result

BUCKETS = ("dev", "final", "final_reserve")


def test_c_abstains_on_missing_telemetry_even_if_the_model_is_confident(tmp_path):
    # The insufficient gate is deterministic: a confident model answer cannot override it.
    rec = run(MISSING, ["C"], tmp_path, client=MockClient([{"output": c_answer(audit="unknown")}] * 2))["C"]
    assert rec["status"] == "ok"                                       # an abstention, not a validation failure
    d = rec["diagnosis"]
    assert d["abstain"] is True and d["root_cause_component"] is None and d["mechanism"] is None


def test_c_abstains_on_every_insufficient_scenario():
    rs = by_class(real_results(*BUCKETS), "insufficient")
    if not rs:
        pytest.skip("no real C results on insufficient scenarios yet (they are test-split: final run only)")
    for r in rs:
        d = r["diagnosis"] or {}
        assert r["status"] == "ok" and d.get("abstain") is True and d.get("root_cause_component") is None, r["scenario_id"]


def test_c_does_not_abstain_on_s01():
    rs = [r for r in real_results(*BUCKETS) if r["method"] == "C" and r["scenario_id"] == "S01"]
    if not rs:
        pytest.skip("no real C result on S01 yet")
    assert all(r["status"] == "ok" and r["diagnosis"]["abstain"] is False for r in rs)


def test_c_passes_at_least_one_ambiguous_scenario():
    rs = by_class(real_results(*BUCKETS), "ambiguous")
    if not rs:
        pytest.skip("no real C results on ambiguous scenarios yet (they are test-split: final run only)")
    passed = [r["scenario_id"] for r in rs
              if score_result(r, SCEN[r["scenario_id"]], eid_index(REPO / r["run_path"]))["correct"]]
    assert passed, "C abstained correctly (2-3 distinct hypotheses in the consistent_set) on no ambiguous scenario"
