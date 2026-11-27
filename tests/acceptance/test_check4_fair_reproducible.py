"""ACCEPTANCE check 4: fair, reproducible evaluation (docs/ACCEPTANCE.md).

Offline parts use the REAL GeminiClient behind a fake HTTP transport, so the response cache is the real one.
A fresh live Gemini re-run is expected to vary; that variance is reported, not hidden.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from acceptance_data import real_results
from eval_helpers import CASCADE, MISSING, REPO, cfg, confident, failing_transport, gemini_transport, real_client, run
from eval.freeze import build_manifest, final_guard, log_final
from eval.report import build_report
from eval.scoring.evidence import eid_index
from eval.scoring.scorer import score_all
from eval.scoring.truth import load_scenarios


def test_b_and_c_read_identical_data_with_the_same_model_and_schema(tmp_path):
    c = cfg("gemini", tmp=tmp_path)
    calls: list = []
    client = real_client(c, gemini_transport(json.dumps(confident()), calls))
    recs = run(CASCADE, ["B", "C"], tmp_path, client=client, c=c)
    b, cc = recs["B"], recs["C"]
    assert b["client"] == cc["client"] == "gemini"
    assert b["incident_id"] == cc["incident_id"] and b["telemetry_sha256"] == cc["telemetry_sha256"]
    assert b["topology_sha256"] == cc["topology_sha256"]
    assert b["config"]["model"] == cc["config"]["model"]
    schemas = {json.dumps(x["generationConfig"]["responseSchema"], sort_keys=True) for x in calls}
    temps = {x["generationConfig"]["temperature"] for x in calls}
    assert len(schemas) == 1 and len(temps) == 1, "B and C must use the same output schema and temperature"


def test_rerun_from_the_response_cache_reproduces_identical_outputs(tmp_path):
    c = cfg("gemini", tmp=tmp_path)
    c.settings.use_cache = True
    first = run(CASCADE, ["B", "C"], tmp_path / "1", c=c,
                client=real_client(c, gemini_transport(json.dumps(confident()))))
    again = run(CASCADE, ["B", "C"], tmp_path / "2", c=c, client=real_client(c, failing_transport()))
    for m in ("B", "C"):
        assert again[m]["diagnosis"] == first[m]["diagnosis"], m
        assert again[m]["usage"]["cache_hits"] >= 1


def test_scorer_rerun_on_stored_outputs_is_byte_identical(tmp_path):
    recs = list(run(CASCADE, ["B", "C", "R"], tmp_path).values()) + list(run(MISSING, ["B", "C", "R"], tmp_path).values())
    stored = tmp_path / "stored.json"
    stored.write_text(json.dumps(recs), encoding="utf-8")
    sc = load_scenarios()
    a = json.dumps(score_all(json.loads(stored.read_text(encoding="utf-8")), sc, lambda r: eid_index(REPO / r["run_path"])),
                   sort_keys=True, indent=1)
    b = json.dumps(score_all(json.loads(stored.read_text(encoding="utf-8")), sc, lambda r: eid_index(REPO / r["run_path"])),
                   sort_keys=True, indent=1)
    assert a.encode() == b.encode()


def _git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd,
                          capture_output=True, text=True, check=True).stdout


@pytest.fixture
def frozen_repo(tmp_path):
    """A minimal repo copy with one scenario + one benchmark run, frozen and tagged like the real thing."""
    r = tmp_path / "repo"
    for rel in ("docs/SCORING_SPEC.md", "docs/topology.json"):
        (r / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / rel, r / rel)
    for pat in ("eval/*.py", "eval/scoring/*.py", "eval/baselines/*.py", "pipeline/*.py"):
        for f in REPO.glob(pat):
            (r / f.relative_to(REPO)).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, r / f.relative_to(REPO))
    # A stand-in for docs/RESULTS_READING_RULE.md (the real doc reaches wt-eval only with the final merge).
    (r / "docs" / "RESULTS_READING_RULE.md").write_text("# stand-in reading rule for the freeze test\n", encoding="utf-8")
    (r / "eval" / "exclusions.json").write_text("[]\n", encoding="utf-8")
    sc = json.loads((CASCADE.run_dir / "scenario.json").read_text(encoding="utf-8"))
    sc.update(scenario_id="S01", split="dev")
    (r / "scenarios").mkdir()
    (r / "scenarios" / "S01.json").write_text(json.dumps(sc), encoding="utf-8")
    shutil.copytree(CASCADE.run_dir / "telemetry", r / "benchmark" / "S01-7" / "telemetry")
    c = cfg("gemini", tmp=tmp_path)
    m = build_manifest(c, repo=r)
    (r / "eval" / "manifest.json").write_text(json.dumps(m, indent=1), encoding="utf-8")
    _git(r, "init", "-q")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "freeze")
    _git(r, "tag", "eval-freeze")
    return r, c


def _guard(r, c):
    return final_guard(c, repo=r, manifest_path=r / "eval" / "manifest.json", final_log=r / "eval" / "final_runs.log")[0]


def test_manifest_holds_every_hash_and_final_accepts_an_unchanged_tree(frozen_repo):
    r, c = frozen_repo
    m = json.loads((r / "eval" / "manifest.json").read_text(encoding="utf-8"))
    assert set(m["benchmark_telemetry"]) == {f"benchmark/S01-7/telemetry/{f}" for f in
                                            ("logs.jsonl", "metrics.jsonl", "spans.jsonl")}
    assert set(m["scenarios"]) == {"scenarios/S01.json"}
    for k in ("scoring_spec_sha256", "results_reading_rule_sha256", "exclusions_sha256", "scorer_code", "model", "temperature", "prompts", "topology_sha256",
              "ranking_weights_and_thresholds", "token_cap_A_B", "call_cap_C", "benchmark_tree_sha256", "git_commit"):
        assert m.get(k) not in (None, "", {}), k
    assert _guard(r, c) == []


@pytest.mark.parametrize("change,needle", [
    (lambda r: (r / "scenarios" / "S01.json").write_text("{}", encoding="utf-8"), "scenarios: scenarios/S01.json changed"),
    (lambda r: (r / "benchmark/S01-7/telemetry/logs.jsonl").open("a").write("x\n"), "benchmark_telemetry"),
    (lambda r: (r / "docs" / "SCORING_SPEC.md").open("a").write("x"), "scoring_spec_sha256"),
    (lambda r: (r / "docs" / "RESULTS_READING_RULE.md").open("a").write("x"), "results_reading_rule_sha256"),
    (lambda r: (r / "docs" / "RESULTS_READING_RULE.md").unlink(), "docs/RESULTS_READING_RULE.md is missing"),
    (lambda r: (r / "docs" / "RESULTS_READING_RULE.md").open("a").write("\n## 10. A later addendum\n"),
     "results_reading_rule_sha256"),
    (lambda r: (r / "eval" / "exclusions.json").write_text('[{"scenario_id": "S01"}]', encoding="utf-8"),
     "exclusions_sha256"),
    (lambda r: (r / "eval" / "scoring" / "scorer.py").open("a").write("#"), "scorer_code"),
    (lambda r: shutil.copytree(r / "benchmark" / "S01-7", r / "benchmark" / "S02-7"), "is new"),
])
def test_final_refuses_when_any_frozen_file_differs(frozen_repo, change, needle):
    r, c = frozen_repo
    change(r)
    problems = _guard(r, c)
    assert any(needle in p for p in problems), problems


def test_final_refuses_a_changed_model_and_a_second_final_on_the_same_set(frozen_repo):
    r, c = frozen_repo
    c.settings.model = "some-other-model"
    assert any(p.startswith("model:") for p in _guard(r, c))
    c.settings.model = json.loads((r / "eval" / "manifest.json").read_text(encoding="utf-8"))["model"]
    log_final("completed", [], path=r / "eval" / "final_runs.log")
    assert any("already completed" in p for p in _guard(r, c))


def test_report_and_audit_refuse_mock_results(tmp_path):
    from eval.report import RefusedResults
    run(CASCADE, ["C"], tmp_path)
    (tmp_path / "results" / "final").mkdir()
    for f in (tmp_path / "results" / "C").glob("*.json"):
        shutil.copyfile(f, tmp_path / "results" / "final" / f.name)
    with pytest.raises(RefusedResults):
        build_report(final=True, results_dir=tmp_path / "results", out_dir=tmp_path / "out")


def test_stored_real_b_and_c_results_share_inputs():
    rs = real_results("dev", "final")
    pairs = {}
    for r in rs:
        if r["method"] in ("B", "C"):
            pairs.setdefault(r["scenario_id"], {})[r["method"]] = r
    pairs = {k: v for k, v in pairs.items() if len(v) == 2}
    if not pairs:
        pytest.skip("no real B and C results stored yet")
    for sid, v in pairs.items():
        assert v["B"]["telemetry_sha256"] == v["C"]["telemetry_sha256"], sid
        assert v["B"]["topology_sha256"] == v["C"]["topology_sha256"], sid
        assert v["B"]["config"]["model"] == v["C"]["config"]["model"], sid


def test_freeze_without_the_reading_rule_records_no_hash_and_final_refuses(frozen_repo):
    r, c = frozen_repo
    (r / "docs" / "RESULTS_READING_RULE.md").unlink()
    m = build_manifest(c, repo=r)
    assert m["results_reading_rule_sha256"] is None
    (r / "eval" / "manifest.json").write_text(json.dumps(m, indent=1), encoding="utf-8")
    problems = _guard(r, c)
    assert any("manifest has no SHA-256 of docs/RESULTS_READING_RULE.md" in p for p in problems), problems
