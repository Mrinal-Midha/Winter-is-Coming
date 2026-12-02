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
import copy

from eval_helpers import (CASCADE, MISSING, REPO, c_answer, c_aware_transport, cfg, confident, failing_transport,
                          is_c_request, real_client, run)
from eval.fairness import C_SPECIFIC_FIELDS, schema_fairness_errors, shared_part
from pipeline.prompt import response_schema
from eval.freeze import build_manifest, final_guard, log_final
from eval.report import build_report
from eval.scoring.evidence import eid_index
from eval.scoring.scorer import score_all
from eval.scoring.truth import load_scenarios


def _fair_run(tmp_path):
    c = cfg("gemini", tmp=tmp_path)
    calls: list = []
    client = real_client(c, c_aware_transport(json.dumps(confident()), json.dumps(c_answer()), calls))
    return run(CASCADE, ["A", "B", "C"], tmp_path, client=client, c=c), calls


def test_b_and_c_read_identical_data_with_the_same_model_and_settings(tmp_path):
    recs, calls = _fair_run(tmp_path)
    b, cc = recs["B"], recs["C"]
    assert b["client"] == cc["client"] == "gemini"
    assert b["incident_id"] == cc["incident_id"] and b["telemetry_sha256"] == cc["telemetry_sha256"]
    assert b["topology_sha256"] == cc["topology_sha256"]
    assert b["config"]["model"] == cc["config"]["model"]
    gen = [{k: v for k, v in x["generationConfig"].items() if k != "responseSchema"} for x in calls]
    assert all(g == gen[0] for g in gen), "A, B and C must use the same temperature and generation settings"


def test_final_diagnosis_schema_is_identical_for_a_b_and_c(tmp_path):
    from eval.baselines.llm import DIAGNOSIS_KEYS
    from eval.scoring.scorer import schema_errors
    recs, _ = _fair_run(tmp_path)
    for m in ("A", "B", "C"):
        d = recs[m]["diagnosis"]
        assert list(d) == DIAGNOSIS_KEYS and schema_errors(d) == [], m       # CONTRACT 2.4, exact key set
        assert not set(C_SPECIFIC_FIELDS) & set(d), m                       # the audit never reaches a diagnosis


def test_shared_request_schema_is_byte_identical_between_b_and_c(tmp_path):
    _, calls = _fair_run(tmp_path)
    c_schemas = [x["generationConfig"]["responseSchema"] for x in calls if is_c_request(x)]
    ab_schemas = [x["generationConfig"]["responseSchema"] for x in calls if not is_c_request(x)]
    assert c_schemas and len(ab_schemas) == 2
    a_schema, b_schema = ab_schemas
    assert schema_fairness_errors(b_schema, c_schemas[0], a_schema) == []
    assert json.dumps(b_schema).encode() == json.dumps(response_schema(list(b_schema["properties"]["root_cause_component"]["enum"]))).encode()
    added = set(c_schemas[0]["properties"]) - set(b_schema["properties"])
    assert added <= set(C_SPECIFIC_FIELDS)                                  # c-v1: nothing added; c-v3: the audit


def _b_schema():
    return response_schema(["gateway", "orders", "payments", "inventory", "db"])


def _c_schema_with_audit():
    s = _b_schema()
    s["properties"]["alternatives_audit"] = {"type": "array", "items": {"type": "object"}}
    s["required"] = s["required"] + ["alternatives_audit"]
    return s


def test_fairness_check_accepts_identical_and_declared_c_specific_schemas():
    assert schema_fairness_errors(_b_schema(), _b_schema(), _b_schema()) == []
    assert schema_fairness_errors(_b_schema(), _c_schema_with_audit(), _b_schema()) == []
    assert json.dumps(shared_part(_c_schema_with_audit())).encode() == json.dumps(_b_schema()).encode()


def _one_byte_change(s):
    s["properties"]["hypotheses"]["maxItems"] = 4                               # 3 -> 4: a single byte
    return s


def _undeclared_field(s):
    s["properties"]["extra_hint"] = {"type": "string"}
    return s


def _undeclared_required(s):
    s["required"] = s["required"] + ["evidence_rank"]
    return s


def _reordered(s):
    s["properties"] = dict(reversed(list(s["properties"].items())))       # same content, different bytes
    return s


@pytest.mark.parametrize("change,needle", [
    (_one_byte_change, "not byte-identical"),
    (_undeclared_field, "undeclared fields ['extra_hint']"),
    (_undeclared_required, "requires undeclared fields ['evidence_rank']"),
    (_reordered, "not byte-identical"),
])
def test_fairness_check_fails_on_any_other_difference(change, needle):
    for base in (_b_schema, _c_schema_with_audit):
        errs = schema_fairness_errors(_b_schema(), change(base()))
        assert any(needle in e for e in errs), (base.__name__, errs)


def test_fairness_check_fails_if_a_and_b_differ():
    errs = schema_fairness_errors(_b_schema(), _b_schema(), _one_byte_change(_b_schema()))
    assert any("A's request schema is not byte-identical" in e for e in errs)


def test_rerun_from_the_response_cache_reproduces_identical_outputs(tmp_path):
    c = cfg("gemini", tmp=tmp_path)
    c.settings.use_cache = True
    first = run(CASCADE, ["B", "C"], tmp_path / "1", c=c,
                client=real_client(c, c_aware_transport(json.dumps(confident()), json.dumps(c_answer()))))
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
    for pat in ("eval/*.py", "eval/scoring/*.py", "eval/baselines/*.py", "pipeline/*.py", "tests/test_contract.py"):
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
    (lambda r: (r / "tests" / "test_contract.py").open("a").write("#"), "scorer_code: tests/test_contract.py changed"),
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


def _with_audit_field(s):
    s["properties"]["alternatives_audit"] = {"type": "array", "items": {"type": "object"}}
    s["required"] = s["required"] + ["alternatives_audit"]
    return s


@pytest.mark.parametrize("who", ["A", "B", "A and B"])
def test_fairness_check_fails_if_a_or_b_gains_the_c_only_field(who):
    """alternatives_audit is C's alone (E24-E26): A's or B's request schema must never carry it."""
    a = _with_audit_field(_b_schema()) if "A" in who else _b_schema()
    b = _with_audit_field(_b_schema()) if "B" in who else _b_schema()
    for c in (_b_schema(), _c_schema_with_audit()):
        errs = schema_fairness_errors(b, c, a)
        assert errs, (who, c is _b_schema)
        assert any("not byte-identical" in e for e in errs), errs
        for name in ("A", "B"):
            if name in who:
                assert any(f"{name}'s request schema carries a C-only field ['alternatives_audit']" in e
                           for e in errs), errs


def test_fairness_check_fails_if_c_changes_a_shared_field_while_adding_the_audit():
    c = _c_schema_with_audit()
    c["properties"]["confidence"] = {"type": "number", "minimum": 0}            # shared field altered
    assert any("not byte-identical" in e for e in schema_fairness_errors(_b_schema(), c, _b_schema()))


def test_freeze_records_the_contract_validator_hash(frozen_repo):
    """DECISIONS E37: the scorer's validator (tests/test_contract.py) is hashed with the scorer code."""
    import hashlib
    r, c = frozen_repo
    m = json.loads((r / "eval" / "manifest.json").read_text(encoding="utf-8"))
    want = hashlib.sha256((r / "tests" / "test_contract.py").read_bytes()).hexdigest()
    assert m["scorer_code"]["tests/test_contract.py"] == want
    assert any(k.startswith("eval/scoring/") for k in m["scorer_code"])
