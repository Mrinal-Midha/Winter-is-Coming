"""C0 in standard runs, saved repair records, and the "Verifier effect" figures (offline, mock client)."""
from __future__ import annotations

import json

import pytest

from eval_helpers import CASCADE, MISSING, confident, run
from pipeline.mock_client import MockClient

from eval.common import DEFAULT_METHODS, REPO
from eval.report import newcombe_diff, render_summary, aggregate, render_verifier_effect, verifier_effect
from eval.run import repairs_dir
from eval.scoring.evidence import eid_index
from eval.scoring.scorer import score_all
from eval.scoring.truth import load_scenarios

SCEN = load_scenarios()


def _score(recs):
    return score_all(recs, SCEN, lambda r: eid_index(REPO / r["run_path"]))


def test_c0_is_part_of_every_standard_and_final_run(monkeypatch):
    """--dev and --final both take --methods' default, which is DEFAULT_METHODS."""
    import eval.run as r
    monkeypatch.setattr(r, "select_runs", lambda *a, **k: [])       # stop right after argument parsing
    monkeypatch.setattr(r, "log_attempt", lambda *a, **k: None)
    assert "C0" in DEFAULT_METHODS
    assert r.main(["--dev", "--client", "mock"]) == 2              # no runs: refuses, but parsed the defaults
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--methods", default=",".join(DEFAULT_METHODS))
    assert "C0" in ap.parse_args([]).methods.split(",")


def test_repaired_incident_is_saved_in_full(tmp_path):
    rec = run(CASCADE, ["C"], tmp_path, client=MockClient(["invented_eids", "ok"]))["C"]
    d = repairs_dir(tmp_path / "results") / rec["incident_id"]
    names = sorted(p.name for p in d.iterdir())
    assert names == ["1_original_output.json", "2_verifier_rejection.json", "3_repair_call_2.json",
                     "4_final_output.json"], names
    first = json.loads((d / "1_original_output.json").read_text(encoding="utf-8"))
    assert "99999" in first["response_text"]                              # the pre-verification output
    rej = json.loads((d / "2_verifier_rejection.json").read_text(encoding="utf-8"))
    assert rej["first_pass_violations"] and rej["repaired"] is True
    rep = json.loads((d / "3_repair_call_2.json").read_text(encoding="utf-8"))
    assert rep["prompt_log_record"]["call_index"] == 2 and "failed automatic verification" in rep["prompt_log_record"]["text"]
    fin = json.loads((d / "4_final_output.json").read_text(encoding="utf-8"))
    assert fin["diagnosis"] == rec["diagnosis"] and fin["client"] == "mock"
    assert d.relative_to(tmp_path).parts[0] == "repairs"                  # next to the buckets, not .pipeline/


def test_no_repair_folder_when_no_repair_call(tmp_path):
    rec = run(CASCADE, ["C"], tmp_path, client=MockClient(["ok"]))["C"]
    assert not (repairs_dir(tmp_path / "results") / rec["incident_id"]).exists()


def test_verifier_effect_citations_repairs_cost_and_accuracy(tmp_path):
    recs = [run(CASCADE, ["C"], tmp_path / "c", client=MockClient(["invented_eids", "ok"]))["C"],
            run(CASCADE, ["C0"], tmp_path / "c0", client=MockClient(["invented_eids"]))["C0"]]
    ve = verifier_effect(recs, _score(recs), lambda r: eid_index(REPO / r["run_path"]))["fixture"]
    assert ve["citations"]["C"]["before"] == (1, 1) and ve["citations"]["C"]["after"] == (0, 1)
    assert ve["citations"]["C0"]["before"] == ve["citations"]["C0"]["after"] == (1, 1)   # no verifier
    assert ve["c"]["repair_calls"] == 1 and ve["c"]["incidents_repaired"] == 1
    assert ve["c"]["changed"] == 0 and ve["c"]["comparable"] == 1        # same answer, only citations fixed
    assert ve["cost"]["n_pairs"] == 1 and ve["cost"]["C"]["calls"] == 2 and ve["cost"]["C0"]["calls"] == 1
    assert ve["cost"]["repair_calls_only"]["calls"] == 1
    acc = ve["accuracy"]["diagnosable"]
    assert acc["C"][1] == acc["C0"][1] == 1 and acc["pairs"] == 1


def test_verifier_effect_counts_a_changed_diagnosis(tmp_path):
    # A confident answer on missing telemetry: the citations fail, a repair is made, and the gate abstains.
    rec = run(MISSING, ["C"], tmp_path, client=MockClient([{"output": confident()}] * 2))["C"]
    c = verifier_effect([rec], _score([rec]), lambda r: eid_index(REPO / r["run_path"]))["fixture"]["c"]
    assert c["changed"] == 1 and c["comparable"] == 1
    assert c["changed_with_repair"] == 1 and c["changed_with_gate"] == 1


def test_failed_first_call_is_not_counted_as_comparable(tmp_path):
    rec = run(CASCADE, ["C"], tmp_path, client=MockClient(["429"]))["C"]
    c = verifier_effect([rec], _score([rec]), lambda r: eid_index(REPO / r["run_path"]))["fixture"]["c"]
    assert c["comparable"] == 0 and c["changed"] == 0 and c["n"] == 1


def test_newcombe_matches_the_published_example():
    d, lo, hi = newcombe_diff(56, 70, 48, 80)          # Newcombe (1998), method 10
    assert d == pytest.approx(0.2) and lo == pytest.approx(0.0524, abs=1e-3) and hi == pytest.approx(0.3339, abs=1e-3)
    d, lo, hi = newcombe_diff(5, 10, 5, 10)
    assert d == 0 and lo < 0 < hi
    assert all(x != x for x in newcombe_diff(0, 0, 1, 2))


def test_summary_has_the_verifier_effect_section_with_counts(tmp_path):
    recs = [run(CASCADE, ["C"], tmp_path / "c", client=MockClient(["invented_eids", "ok"]))["C"],
            run(CASCADE, ["C0"], tmp_path / "c0", client=MockClient(["invented_eids"]))["C0"]]
    rows = _score(recs)
    ve = verifier_effect(recs, rows, lambda r: eid_index(REPO / r["run_path"]))
    text = render_summary(aggregate(rows), rows, {"label": "t", "bucket": "b", "model": "m", "commits": [],
                                                  "call_cap": "4", "token_cap": "1", "supports_n": 0}, ve)
    assert "## Verifier effect (C vs C0)" in text and "C minus C0" in text
    assert "1/1 = 100.0%" in text and "0/1 = 0.0%" in text and "Repair calls made by C: 1" in text
    assert "No C or C0 results yet" in "\n".join(render_verifier_effect({}))
