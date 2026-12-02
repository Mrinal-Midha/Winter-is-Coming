"""Dev mode opens only the scenarios in eval/dev_scenarios.json; --final is unchanged (DECISIONS E36). Offline.

The spy records every file the code under test opens (builtins.open, io.open and pathlib's read/open helpers),
so a held-out scenario file or held-out telemetry being read in dev mode fails the test."""
from __future__ import annotations

import builtins
import hashlib
import io
import json
import shutil
from contextlib import contextmanager
from pathlib import Path

import pytest

from eval_helpers import REPO  # noqa: F401  (sets sys.path)
from eval import dev_split
from eval.run import select_runs

DEV = [f"S{i:02d}" for i in range(1, 11)]
ALL_SCENARIO_FILES = {p.resolve() for p in (REPO / "scenarios").rglob("*.json")}
DEV_FILES = {(REPO / "scenarios" / f"{s}.json").resolve() for s in DEV}


@contextmanager
def opened_files(monkeypatch):
    seen: set[Path] = set()
    real_open, real_io_open = builtins.open, io.open
    real_rt, real_rb, real_popen = Path.read_text, Path.read_bytes, Path.open

    def note(p):
        try:
            seen.add(Path(p).resolve())
        except (TypeError, OSError):
            pass

    def spy_open(f, *a, **k):
        note(f)
        return real_open(f, *a, **k)

    def spy_io_open(f, *a, **k):
        note(f)
        return real_io_open(f, *a, **k)

    def spy_rt(self, *a, **k):
        note(self)
        return real_rt(self, *a, **k)

    def spy_rb(self, *a, **k):
        note(self)
        return real_rb(self, *a, **k)

    def spy_popen(self, *a, **k):
        note(self)
        return real_popen(self, *a, **k)

    monkeypatch.setattr(builtins, "open", spy_open)
    monkeypatch.setattr(io, "open", spy_io_open)
    monkeypatch.setattr(Path, "read_text", spy_rt)
    monkeypatch.setattr(Path, "read_bytes", spy_rb)
    monkeypatch.setattr(Path, "open", spy_popen)
    try:
        yield seen
    finally:
        monkeypatch.undo()


def _held_out_reads(seen: set[Path]) -> list[str]:
    """Scenario files outside the dev list, and anything inside a non-dev benchmark run folder."""
    bad = [p for p in seen if p in ALL_SCENARIO_FILES and p not in DEV_FILES]
    bench = (REPO / "benchmark").resolve()
    for p in seen:
        try:
            run = p.relative_to(bench).parts[0]
        except (ValueError, IndexError):
            continue
        if run.split("-")[0] not in DEV:
            bad.append(p)
    return sorted(str(p) for p in bad)


# ---------------------------------------------------------------- the list

def test_dev_scenarios_file_lists_exactly_s01_to_s10():
    assert dev_split.dev_ids() == DEV
    assert json.loads((REPO / "eval" / "dev_scenarios.json").read_text(encoding="utf-8")) == DEV


def test_dev_list_refuses_a_listed_file_that_is_not_a_dev_scenario(tmp_path):
    (tmp_path / "scenarios").mkdir()
    (tmp_path / "scenarios" / "X1.json").write_text(json.dumps({"scenario_id": "X1", "split": "test"}),
                                                     encoding="utf-8")
    with pytest.raises(dev_split.DevSplitError):
        dev_split.load_dev_scenarios(tmp_path, ids=["X1"])
    with pytest.raises(dev_split.DevSplitError):
        dev_split.load_dev_scenarios(tmp_path, ids=["X2"])        # missing file


# ---------------------------------------------------------------- dev runner and dev report

def test_dev_run_selection_opens_only_the_listed_dev_scenarios(monkeypatch):
    with opened_files(monkeypatch) as seen:
        refs = select_runs("dev")
    assert sorted(r.scenario_id for r in refs) == DEV and {r.split for r in refs} == {"dev"}
    assert {p for p in seen if p in ALL_SCENARIO_FILES} == DEV_FILES
    assert _held_out_reads(seen) == []


def test_dev_run_selection_is_the_same_runs_as_before():
    """The dev runs are exactly what the previous selection (every scenario loaded, split == dev) returned."""
    from eval.scoring.truth import benchmark_runs
    old = [r for r in benchmark_runs("benchmark") if r.split == "dev" and not r.reserve]
    new = select_runs("dev")
    key = lambda r: (str(r.run_dir), r.run_id, r.scenario_id, r.split, r.reserve, r.source)
    assert [key(r) for r in new] == [key(r) for r in old]


def _copy_dev_results(tmp_path) -> Path:
    src = REPO / "results" / "dev"
    if not any(src.rglob("*.json")):
        pytest.skip("no stored dev results to build a dev report from")
    shutil.copytree(src, tmp_path / "res" / "dev")
    return tmp_path / "res"


def test_dev_report_opens_only_the_listed_dev_scenarios_even_with_held_out_exclusions(tmp_path, monkeypatch):
    from eval import exclusions, report
    res = _copy_dev_results(tmp_path)
    ex = tmp_path / "exclusions.json"           # an exclusion list naming held-out ids, as main's does
    ex.write_text(json.dumps([{"scenario_id": "S19", "category": "label_not_observable", "reason": "r",
                               "decided_by": "x", "date": "2026-12-02"}]), encoding="utf-8")
    monkeypatch.setattr(exclusions, "EXCLUSIONS_FILE", ex)
    with opened_files(monkeypatch) as seen:
        out = report.build_report(final=False, results_dir=res, out_dir=tmp_path / "out")
    assert out.is_file()
    assert {p for p in seen if p in ALL_SCENARIO_FILES} <= DEV_FILES
    assert _held_out_reads(seen) == []


def test_dev_report_refuses_results_outside_the_dev_list(tmp_path):
    from eval import report
    res = _copy_dev_results(tmp_path)
    f = next((res / "dev").rglob("*.json"))
    rec = json.loads(f.read_text(encoding="utf-8"))
    rec["scenario_id"] = "S11"
    f.write_text(json.dumps(rec), encoding="utf-8")
    with pytest.raises(report.RefusedResults, match="outside eval/dev_scenarios.json"):
        report.build_report(final=False, results_dir=res, out_dir=tmp_path / "out")


# ---------------------------------------------------------------- --final is unchanged

def test_final_selection_still_loads_every_held_out_scenario(monkeypatch):
    with opened_files(monkeypatch) as seen:
        refs = select_runs("final")
    assert ALL_SCENARIO_FILES <= seen                     # every scenario file, held-out and reserve included
    assert {"dev", "test"} <= {r.split for r in refs} and not any(r.reserve for r in refs)
    from eval.scoring.truth import benchmark_runs
    assert [r.run_id for r in refs] == [r.run_id for r in benchmark_runs("benchmark") if not r.reserve]


def test_final_report_still_loads_every_scenario(tmp_path, monkeypatch):
    from eval import report
    calls = []
    real = report.load_scenarios
    monkeypatch.setattr(report, "load_scenarios", lambda *a, **k: calls.append(1) or real(*a, **k))
    (tmp_path / "res" / "final").mkdir(parents=True)
    report.build_report(final=True, results_dir=tmp_path / "res", out_dir=tmp_path / "out",
                        final_log=tmp_path / "none.log")
    assert calls == [1]


# Scorer, prompts, thresholds' consumers, shared block and manifest logic: byte-identical to before E36
# (line endings normalized, as git stores them). Updating a pin needs a DECISIONS entry.
UNCHANGED = {
    "eval/scoring/__init__.py": "bc47a8b6bd31f0069185bc336e56a4eb0ac47662a052e506562262d34924186d",
    "eval/scoring/evidence.py": "853dfcb6bcaa4175288e9c5b8fe8ab24431d9e2d2f3e92dbcc7325fbc5c48f94",
    "eval/scoring/scorer.py": "7f415960765bf27d2c3c198e845a8e6070ec4acd3a42019e69d4efe4d7fae9e3",
    "eval/scoring/truth.py": "44aab09bc3d3b7d31ee8d8f856e96437c85d6a85ffd9f26e1512a7c44c868fb5",
    "eval/freeze.py": "974a6171b6b84d5516803d050d9cfda3942c11ccac9383ca0cd18a070095d892",   # E37: + test_contract.py
    "eval/baselines/__init__.py": "b80ae2fa204f05274febb221c91375f11442b1125a68d7538dba18798f03e7b8",
    "eval/baselines/bplus.py": "784512418ba687b0d8cfd1c6680ad5487cf2745c6c2b89f38f1cac681749ecaa",
    "eval/baselines/llm.py": "82d51fcfad1aee70397f449bcc9df71c1dd62fcac62dd2e2ffd06b91ca96bc58",
    "eval/baselines/prompts.py": "5d2fd4b87aeed9b2877578ab308b35a49eb11d6b420ad81c70aa79e2c7a6c11e",
    "eval/baselines/registry.py": "49a01228e87d82975582e40028712dfeb9bfdea995ec8c786a3438da68cbcf3e",
    "shared/definitions.py": "f2264438a3c81b17c5dac607457db40205223e39087f711ce02af9e55163e466",
    "shared/mechanism_definitions.txt": "a11f1c89ececa4ff23dfae0885391a7002771affb758d2a2b985ad10bd1d88af",
}
MANIFEST_KEYS = ['benchmark_telemetry', 'benchmark_tree_sha256', 'call_cap_C', 'exclusions_sha256', 'final_set',
                 'git_commit', 'harness_code', 'manifest_version', 'max_http_retries', 'max_output_tokens', 'model',
                 'params_sha256', 'pipeline_code', 'prompts', 'ranking_weights_and_thresholds',
                 'results_reading_rule_sha256', 'scenarios', 'scenarios_tree_sha256', 'scorer_code',
                 'scoring_spec_sha256', 'temperature', 'thinking_level', 'token_cap_A_B', 'topology_sha256']


def test_scoring_prompts_shared_block_and_manifest_logic_are_unchanged():
    for rel, want in UNCHANGED.items():
        got = hashlib.sha256((REPO / rel).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        assert got == want, f"{rel} changed"
    from eval.common import EvalConfig
    from eval.freeze import build_manifest
    m = build_manifest(EvalConfig.load(client="mock"))
    assert sorted(m) == MANIFEST_KEYS
    assert set(m["scenarios"]) == {p.relative_to(REPO).as_posix() for p in (REPO / "scenarios").rglob("*.json")}
    assert "eval/dev_split.py" in m["harness_code"]       # the new module is frozen with the harness


def test_importing_the_contract_validator_reads_no_scenario_file(monkeypatch):
    """The scorer and runner import tests/test_contract.py for validate_diagnosis; that import must not read any
    scenario file (its parametrized cases are built at pytest collection only)."""
    import importlib.util
    with opened_files(monkeypatch) as seen:
        spec = importlib.util.spec_from_file_location("_e36_contract_probe", REPO / "tests" / "test_contract.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    assert callable(mod.validate_diagnosis)
    assert [p for p in seen if p in ALL_SCENARIO_FILES] == []
    assert [p for p in seen if "fixtures" in p.parts or "benchmark" in p.parts] == []


def test_offline_dev_run_end_to_end_opens_only_dev_scenarios(tmp_path, monkeypatch):
    """A dev run as the runner does it (selection, staging, every method, schema check, result write), with the
    mock client and a fresh validator import, opens no held-out or reserve scenario file and no held-out run."""
    from eval.run import run_incident
    from eval.scoring import scorer
    from eval_helpers import cfg
    from pipeline.mock_client import MockClient
    scorer._contract.cache_clear()
    with opened_files(monkeypatch) as seen:
        ref = select_runs("dev")[0]
        recs = run_incident(ref, ["A", "B", "B+", "C", "C0", "R", "ABSTAIN"], cfg(tmp=tmp_path), tmp_path / "dev",
                            prompt_log_dir=tmp_path / "pl", attempts_log=tmp_path / "a.log", client=MockClient())
    assert len(recs) == 7
    assert {p for p in seen if p in ALL_SCENARIO_FILES} <= DEV_FILES
    assert _held_out_reads(seen) == []
