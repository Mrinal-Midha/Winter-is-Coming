"""Eval harness tests (offline): contract validation of every method's output, input isolation, leakage,
the verifier-failure and API-failure paths, and the append-only attempts log."""
from __future__ import annotations

import builtins
import io
import json
from pathlib import Path

import pytest

from eval_helpers import CASCADE, MISSING, REPO, cfg, confident, run
from pipeline.mock_client import MockClient
from test_contract import (SCENARIOS, _all_run_names, _load, leakage_errors, prompt_leakage_errors,
                           run_identity, validate_diagnosis)

from eval.baselines import run_method
from eval.baselines.llm import MethodContext
from eval.common import TOPOLOGY_FILE, log_attempt
from eval.scoring.evidence import eid_index
from eval.scoring.scorer import score_result
from eval.scoring.truth import load_scenarios
from eval.staging import staged

METHODS = ["A", "B", "C", "C0", "R", "ABSTAIN"]
SCEN = load_scenarios()


# ---------------------------------------------------------------- contract validation

@pytest.mark.parametrize("ref", [CASCADE, MISSING], ids=lambda r: r.run_id)
def test_every_method_emits_a_contract_valid_diagnosis(ref, tmp_path):
    recs = run(ref, METHODS, tmp_path)
    for m, rec in recs.items():
        assert rec["status"] == "ok", (m, rec["failure"])
        assert validate_diagnosis(rec["diagnosis"], m) == [], m
        assert rec["client"] == "mock"                          # mock is always labelled
        assert rec["diagnosis"]["run_id"] == rec["incident_id"]  # opaque id, never the run id
        for k in ("records_offered", "records_included", "records_dropped", "truncated"):
            assert k in rec["truncation"], (m, k)
        for k in ("calls", "input_tokens", "output_tokens", "latency_s", "http_retries", "http_429", "cost_usd"):
            assert k in rec["usage"], (m, k)


def test_result_files_on_disk_record_client_and_diagnosis(tmp_path):
    run(CASCADE, ["B", "R"], tmp_path)
    files = sorted((tmp_path / "results").rglob("*.json"))
    assert len(files) == 2
    for f in files:
        rec = json.loads(f.read_text(encoding="utf-8"))
        assert rec["client"] in ("gemini", "mock") and "diagnosis" in rec
        assert "CANARY-GT" not in f.read_text(encoding="utf-8")


def test_r_blames_the_most_errors_and_has_no_mechanism(tmp_path):
    d = run(CASCADE, ["R"], tmp_path)["R"]["diagnosis"]
    assert d["abstain"] is False and d["mechanism"] is None
    assert d["root_cause_component"] == "gateway"          # the signature: most visible, not the origin


# ---------------------------------------------------------------- isolation (CONTRACT 2.7)

def test_staged_folder_is_opaque_and_byte_identical():
    with staged(CASCADE.run_dir) as inc:
        names = {p.name for p in inc.dir.rglob("*")}
        assert names == {"telemetry", "logs.jsonl", "metrics.jsonl", "spans.jsonl"}
        for bad in (CASCADE.run_id, CASCADE.scenario_id, "fixture", "scenario", "benchmark"):
            assert bad.lower() not in str(inc.dir).lower(), bad
        assert inc.incident_id.startswith("inc-")
        for f in ("logs.jsonl", "metrics.jsonl", "spans.jsonl"):
            assert (inc.dir / "telemetry" / f).read_bytes() == (CASCADE.run_dir / "telemetry" / f).read_bytes()
    assert not inc.dir.exists(), "staged folder must be removed afterwards"


@pytest.mark.parametrize("method", [m for m in METHODS if m != "C0"])   # C0 is derived from C's record
def test_investigators_open_nothing_outside_the_staged_folder(method, tmp_path, monkeypatch):
    opened: list[Path] = []
    real_open, real_io_open = builtins.open, io.open

    def spy(file, *a, **k):
        if isinstance(file, (str, Path)):
            opened.append(Path(file).resolve())
        return real_open(file, *a, **k)

    def spy_io(file, *a, **k):
        if isinstance(file, (str, Path)):
            opened.append(Path(file).resolve())
        return real_io_open(file, *a, **k)

    c = cfg(tmp=tmp_path)
    with staged(CASCADE.run_dir) as inc:
        ctx = MethodContext(c, MockClient(), tmp_path / "prompt_log", TOPOLOGY_FILE)
        monkeypatch.setattr(builtins, "open", spy)
        monkeypatch.setattr(io, "open", spy_io)
        try:
            run_method(method, inc.dir, inc.incident_id, ctx)
        finally:
            monkeypatch.undo()
        allowed = [inc.dir.resolve(), TOPOLOGY_FILE.resolve(), (tmp_path / "prompt_log").resolve(),
                   (REPO / "env").resolve(), (tmp_path / "cache").resolve()]
        assert any(inc.dir.resolve() in p.parents for p in opened), "spy saw no telemetry read"
        bad = [p for p in opened if not any(p == a or a in p.parents for a in allowed)]
        assert not bad, f"{method} opened {bad}"
        assert not any("scenario" in str(p).lower() for p in opened)


# ---------------------------------------------------------------- leakage

@pytest.mark.parametrize("ref", [CASCADE, MISSING], ids=lambda r: r.run_id)
def test_telemetry_holds_no_ground_truth(ref):
    sc = SCEN[ref.scenario_id]
    _, own = run_identity(ref.run_dir)
    assert leakage_errors(ref.run_dir, own | set(SCEN)) == []
    blob = "\n".join((ref.run_dir / "telemetry" / f).read_text(encoding="utf-8")
                     for f in ("logs.jsonl", "metrics.jsonl", "spans.jsonl")).lower()
    assert sc["evaluator_only"]["canary"].lower() not in blob
    for text in sc["distinguishing_evidence"] + sc["expected_evidence"]:
        assert text.lower() not in blob


def test_prompts_of_every_llm_method_do_not_leak(tmp_path):
    for ref in (CASCADE, MISSING):
        run(ref, ["A", "B", "C", "C0"], tmp_path)
    log = tmp_path / "prompt_log"
    files = sorted(p.name for p in log.rglob("*.json"))
    assert files == sorted(["A-1.json", "B-1.json", "C-1.json"] * 2), files     # C0 makes no call of its own
    assert prompt_leakage_errors(log, [_load(f) for f in SCENARIOS], _all_run_names()) == []


def test_b_prompt_holds_the_same_telemetry_and_topology_as_c_reads(tmp_path):
    recs = run(CASCADE, ["B", "C"], tmp_path)
    assert recs["B"]["telemetry_sha256"] == recs["C"]["telemetry_sha256"]
    assert recs["B"]["topology_sha256"] == recs["C"]["topology_sha256"]
    inc = recs["B"]["incident_id"]
    text = json.loads(json.loads((tmp_path / "prompt_log" / inc / "B-1.json").read_text(encoding="utf-8"))["text"])
    user = text["contents"][0]["parts"][0]["text"]
    assert TOPOLOGY_FILE.read_text(encoding="utf-8").strip() in user
    for f in ("logs.jsonl", "metrics.jsonl", "spans.jsonl"):
        for line in (CASCADE.run_dir / "telemetry" / f).read_text(encoding="utf-8").splitlines():
            assert line in user, f"B is missing a record of {f}"
    assert recs["B"]["truncation"]["truncated"] is False
    c_prompt = json.loads(json.loads((tmp_path / "prompt_log" / inc / "C-1.json").read_text(encoding="utf-8"))["text"])
    from eval.fairness import schema_fairness_errors
    # shared output schema byte-identical; C may only add its declared method-specific fields (check 4, E24)
    assert schema_fairness_errors(text["response_schema"], c_prompt["response_schema"]) == []


def test_b_truncation_is_reported(tmp_path):
    c = cfg(tmp=tmp_path)
    c.token_cap = 3000
    rec = run(CASCADE, ["B"], tmp_path, c=c)["B"]
    t = rec["truncation"]
    assert t["truncated"] is True and t["records_dropped"] > 0
    assert t["records_offered"] == t["records_included"] + t["records_dropped"]
    row = score_result(rec, SCEN["FX01"], eid_index(CASCADE.run_dir))
    assert row["truncated"] is True and row["records_dropped"] == t["records_dropped"]


# ---------------------------------------------------------------- failure paths

def test_verifier_failure_path_invalid_output_twice_is_an_investigation_failure(tmp_path):
    rec = run(CASCADE, ["C"], tmp_path, client=MockClient(["invalid_json", "invalid_json"]))["C"]
    assert rec["status"] == "invalid_output"
    assert rec["usage"]["calls"] == 2                      # first call + one repair, both counted
    row = score_result(rec, SCEN["FX01"], eid_index(CASCADE.run_dir))
    assert row["correct"] is False and row["failure_kind"] == "investigation"


def test_verifier_failure_on_insufficient_is_not_credited_as_abstention(tmp_path):
    rec = run(MISSING, ["C"], tmp_path, client=MockClient(["invalid_json", "invalid_json"]))["C"]
    assert rec["diagnosis"]["abstain"] is True             # the pipeline abstains when it has no output ...
    row = score_result(rec, SCEN["FX02"], eid_index(MISSING.run_dir))
    assert row["correct"] is False                         # ... but a failure never earns credit


def test_invented_eids_are_flagged_by_the_verifier_and_not_kept(tmp_path):
    rec = run(CASCADE, ["C"], tmp_path, client=MockClient(["invented_eids", "invented_eids"]))["C"]
    v = rec["pipeline"]["verifier"]
    assert v["first_pass"], "the verifier must flag invented eids"
    row = score_result(rec, SCEN["FX01"], eid_index(CASCADE.run_dir))
    assert row["unresolved_eids"] == []                    # invalid references removed, never silently kept
    assert any("verifier" in u for u in rec["diagnosis"]["uncertainties"])


@pytest.mark.parametrize("method", ["A", "B", "C", "C0"])
def test_api_failure_after_retries_is_counted_and_logged(method, tmp_path):
    rec = run(CASCADE, [method], tmp_path, client=MockClient(["429", "429"]))[method]
    assert rec["status"] == "api_failure" and rec["failure"]["status"] == 429
    assert rec["usage"]["http_429"] >= 1 and rec["usage"]["http_retries"] >= 1
    row = score_result(rec, SCEN["FX01"], eid_index(CASCADE.run_dir))
    assert row["correct"] is False and row["failure_kind"] == "api"
    log = [json.loads(x) for x in (tmp_path / "attempts.log").read_text(encoding="utf-8").splitlines()]
    assert log[-1]["outcome"] == "api_failure:retries_exhausted" and log[-1]["method"] == method
    assert "test-key" not in (tmp_path / "attempts.log").read_text(encoding="utf-8")


def test_transient_503_then_ok_counts_retries(tmp_path):
    rec = run(CASCADE, ["B"], tmp_path, client=MockClient(["503_then_ok"]))["B"]
    assert rec["status"] == "ok" and rec["usage"]["http_retries"] == 2 and rec["usage"]["http_429"] == 0


@pytest.mark.parametrize("bad,needle", [
    ('{"abstain": false, "root_cause_component": "pay', "invalid_json"),
    ({"abstain": False}, "schema"),
    ({**confident(), "hypotheses": [confident()["hypotheses"][0]] * 4}, "schema"),
])
def test_baseline_invalid_output_is_an_investigation_failure(bad, needle, tmp_path):
    rec = run(CASCADE, ["B"], tmp_path, client=MockClient([{"output": bad}]))["B"]
    assert rec["status"] == "invalid_output" and rec["failure"]["kind"] == needle
    row = score_result(rec, SCEN["FX01"], eid_index(CASCADE.run_dir))
    assert row["correct"] is False and row["failure_kind"] == "investigation"


def test_crash_inside_a_method_is_recorded_not_dropped(tmp_path, monkeypatch):
    import eval.baselines.registry as reg
    monkeypatch.setitem(reg.METHODS, "B", lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
    rec = run(CASCADE, ["B"], tmp_path)["B"]
    assert rec["status"] == "error" and "boom" in rec["failure"]["message"]
    assert score_result(rec, SCEN["FX01"], eid_index(CASCADE.run_dir))["failure_kind"] == "investigation"


# ---------------------------------------------------------------- attempts log

def test_attempts_log_is_append_only(tmp_path):
    p = tmp_path / "attempts.log"
    log_attempt("B", "ok", config={"model": "m"}, log_path=p, incident_id="inc-1")
    first = p.read_text(encoding="utf-8")
    run(CASCADE, ["B", "R"], tmp_path, client=MockClient(["429"]))
    text = p.read_text(encoding="utf-8")
    assert text.startswith(first)
    lines = [json.loads(x) for x in text.splitlines()]
    assert len(lines) == 3
    for e in lines:
        assert {"timestamp", "method", "commit", "config", "outcome"} <= set(e)
    assert [e["outcome"] for e in lines[1:]] == ["api_failure:retries_exhausted", "ok"]


# ---------------------------------------------------------------- shared rate limiter (pipeline/ratelimit.py)

def test_every_llm_method_uses_the_pipelines_machine_wide_spacer(tmp_path, monkeypatch):
    """A, B, C0 and C all go through GeminiClient, whose CallSpacer keeps one per-model state file in
    PIPELINE_RATE_STATE_DIR. Every HTTP attempt (retries included) takes a turn on that one spacer."""
    import json as _json
    import httpx
    from eval.baselines.llm import make_client
    from pipeline.ratelimit import CallSpacer
    from eval_helpers import gemini_transport

    state = tmp_path / "rate-state"
    monkeypatch.setenv("PIPELINE_RATE_STATE_DIR", str(state))
    c = cfg("gemini", tmp=tmp_path)
    c.settings.api_key = "test-key-not-real"
    client = make_client(c)
    inner = client.spacer.inner                                               # token-aware wrapper (E18)
    assert isinstance(inner, CallSpacer)
    assert inner.dir == state and inner.interval >= 4.5                      # the pipeline's floor
    assert inner.stamp.name.startswith(c.settings.model.replace("/", "_"))
    assert client.spacer.budget.dir == state                                  # one machine-wide state folder

    turns = []
    client.spacer.wait_turn = lambda: turns.append(1) or 0.0                 # count turns, skip real waiting
    n = {"i": 0}
    from eval_helpers import c_answer, c_aware_transport
    ok = c_aware_transport(_json.dumps(confident()), _json.dumps(c_answer()))   # C's answer carries its audit

    def flaky(request):                                                       # first attempt 503, then fine
        n["i"] += 1
        return httpx.Response(503, json={"error": {"message": "busy"}}) if n["i"] == 1 else ok.handle_request(request)
    client._http = httpx.Client(transport=httpx.MockTransport(flaky))
    client.sleep = lambda s: None
    recs = run(CASCADE, ["A", "B", "C0", "C"], tmp_path, client=client, c=c)
    http_attempts = n["i"]
    assert all(r["client"] == "gemini" for r in recs.values())
    # A 1, B 1, C 1 (+ the 503 retry); C0 is C's first output and makes no request of its own
    assert len(turns) == http_attempts == 4, (len(turns), http_attempts)     # one turn per HTTP attempt
    assert "spacing_wait_s" in recs["B"]["usage"] and "spacing_wait_s" in recs["C"]["usage"]


def test_dirty_check_ignores_only_the_append_only_logs(monkeypatch):
    import eval.common as common
    cases = {
        "M results/attempts.log": False,             # first line, leading space stripped by git()
        " M results/attempts.log\n M eval/final_runs.log": False,
        " M results/attempts.log\n M eval/report.py": True,
        "M eval/report.py": True,
        "R  old.py -> eval/run.py": True,
        "": False,
    }
    for out, dirty in cases.items():
        monkeypatch.setattr(common, "git", lambda *a, _o=out, **k: _o)
        assert common.git_dirty() is dirty, out
