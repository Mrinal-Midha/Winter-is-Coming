"""Unit tests for the investigation pipeline (method C). Offline: the LLM is a fake or a mocked transport.

Required by the brief:
  - the verifier rejects an invented eid
  - abstention triggers on fixture_missing
  - ranking prefers payments over gateway on fixture_cascade
Fixtures are plumbing data only; nothing here tunes thresholds on them.
"""
from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from pipeline.api import Store, create_app
from pipeline.bundle import bundle_eids, build_bundle
from pipeline.collector import load_run, redact_text
from pipeline.config import Settings, load_topology
from pipeline.gemini import GeminiClient, LLMError, LLMResult
from pipeline.graph import build_graph
from pipeline.investigate import client_label, investigate
from pipeline.mock_client import MockClient
from pipeline.onset import analyze
from pipeline.ranking import error_count_ranking, missing_data_gate, rank_candidates
from pipeline.verifier import check_citations

from test_contract import build_eid_index, validate_diagnosis, diagnosis_eid_violations

REPO = Path(__file__).resolve().parents[1]
CASCADE = REPO / "fixtures" / "fixture_cascade"
MISSING = REPO / "fixtures" / "fixture_missing"


def settings(tmp_path=None, **kw) -> Settings:
    s = Settings.load(**{"use_cache": False, "min_call_interval_s": 0.0, **kw})
    s.model = s.model or "test-model"
    if tmp_path is not None:
        s.cache_dir = tmp_path / "cache"
    return s


def stages(run_dir):
    s = settings()
    tel = load_run(run_dir)
    g = build_graph(tel, load_topology())
    an = analyze(tel, s.params)
    c = rank_candidates(an, g)
    return s, tel, g, an, c, missing_data_gate(c, an, g)


def FakeLLM(*outputs):
    """The deterministic mock client (pipeline.mock_client) scripted with exact outputs."""
    return MockClient([{"output": o} for o in outputs])


def cascade_answer(**over) -> dict:
    d = {
        "abstain": False, "abstain_reason": None, "root_cause_component": "payments", "mechanism": "latency_injection",
        "affected_components": ["orders", "gateway"], "confidence": 0.85,
        "hypotheses": [
            {"component": "payments", "mechanism": "latency_injection", "likelihood": 0.8,
             "supporting_eids": ["M:payments:p95_latency_ms:26", "L:payments:8"], "contradicting_eids": [],
             "rationale": "payments p95 rose first and its spans stay ok; orders times out calling payments"},
            {"component": "payments", "mechanism": "resource_exhaustion", "likelihood": 0.1,
             "supporting_eids": ["M:payments:pool_in_use:37"], "contradicting_eids": ["M:payments:p95_latency_ms:26"],
             "rationale": "payments pool saturates, but only after its latency rose"}],
        "evidence": [{"eid": "M:payments:p95_latency_ms:26", "claim": "payments p95 jumped to 812ms at 10:00:30"},
                     {"eid": "L:orders:10", "claim": "orders timed out calling payments"}],
        "uncertainties": [], "additional_evidence_needed": [],
        "proposed_action": {"description": "inspect payments", "dry_run_command": "kubectl describe deploy payments"},
    }
    d.update(over)
    return d


# ------------------------------------------------------------------ required tests

def test_ranking_prefers_payments_over_gateway_on_fixture_cascade():
    _, tel, _, an, cands, gate = stages(CASCADE)
    order = [c.service for c in cands]
    assert order[0] == "payments"
    assert order.index("payments") < order.index("gateway")
    # The trap: counting errors would blame gateway, and payments logs no ERROR at all.
    assert error_count_ranking(tel)[0][0] == "gateway"
    assert "payments" not in dict(error_count_ranking(tel))
    # Time-aware reason: payments' onset is not after any caller's, and its callers are explained by it.
    by = {c.service: c for c in cands}
    assert not by["payments"].explained_by and not by["payments"].callers_before
    assert "payments" in by["gateway"].explained_by and "payments" in by["orders"].explained_by
    assert not gate.insufficient


def test_verifier_rejects_invented_eid():
    s, tel, g, an, cands, gate = stages(CASCADE)
    bundle = build_bundle(tel, an, g, cands, gate, s.params, "inc-test")
    beids = bundle_eids(bundle, tel)
    out = cascade_answer(evidence=[{"eid": "L:gateway:999", "claim": "gateway crashed"},           # does not exist
                                   {"eid": "L:payments:10", "claim": "payments timed out"},        # line 10 is orders
                                   {"eid": "M:payments:p95_latency_ms:26", "claim": "payments p95 rose"}])
    v = check_citations(out, tel, beids, g.services)
    kinds = {(x.eid, x.kind) for x in v}
    assert ("L:gateway:999", "unresolved_eid") in kinds
    assert ("L:payments:10", "unresolved_eid") in kinds
    assert not any(x.eid == "M:payments:p95_latency_ms:26" for x in v)

    # End to end: the invented eid survives the repair retry -> removed, flagged, confidence downgraded.
    bad = cascade_answer(evidence=out["evidence"])
    rec = investigate(CASCADE, settings=settings(), client=FakeLLM(bad, bad))
    d = rec["diagnosis"]
    assert rec["verifier"]["first_pass"] and rec["verifier"]["final"]
    assert all(e["eid"] != "L:gateway:999" for e in d["evidence"])
    assert any("L:gateway:999" in u for u in d["uncertainties"])
    assert d["confidence"] < 0.85
    assert diagnosis_eid_violations(d, CASCADE) == []          # nothing unresolvable is ever emitted


def test_abstention_triggers_on_fixture_missing():
    _, _, g, _, cands, gate = stages(MISSING)
    assert g.unobserved_services == ["payments"]
    assert gate.insufficient and "payments" in gate.blind_spots
    # Even a confident model answer (using eids that exist in this run) cannot override the gate.
    confident = {
        "abstain": False, "abstain_reason": None, "root_cause_component": "orders", "mechanism": "latency_injection",
        "affected_components": ["gateway"], "confidence": 0.9,
        "hypotheses": [{"component": "orders", "mechanism": "latency_injection", "likelihood": 0.9,
                        "supporting_eids": ["M:orders:p95_latency_ms:17"], "contradicting_eids": [],
                        "rationale": "orders p95 rose first"}],
        "evidence": [{"eid": "M:orders:p95_latency_ms:17", "claim": "orders p95 rose to 380ms"}],
        "uncertainties": [], "additional_evidence_needed": [],
        "proposed_action": {"description": "x", "dry_run_command": "kubectl get pods"}}
    rec = investigate(MISSING, settings=settings(), client=FakeLLM(confident))
    d = rec["diagnosis"]
    assert d["abstain"] is True and d["root_cause_component"] is None and d["mechanism"] is None
    assert "payments" in d["abstain_reason"] and "insufficient" in d["abstain_reason"]
    assert d["confidence"] <= 0.4
    assert any("payments" in x for x in d["additional_evidence_needed"])
    assert validate_diagnosis(d) == []


# ------------------------------------------------------------------ further checks

def test_eids_match_the_shared_contract_index():
    for run in (CASCADE, MISSING):
        assert set(load_run(run).index) == build_eid_index(run)


def test_graph_tolerates_orphans_and_missing_services():
    _, _, g, _, _, _ = stages(MISSING)
    assert {o["eid"] for o in g.orphan_spans} == {"S:s6", "S:s12", "S:s18", "S:s24", "S:s30", "S:s36"}
    assert all("payments" in o["likely_unobserved_parents"] for o in g.orphan_spans)


def test_graph_handles_service_with_no_telemetry_files(tmp_path):
    run = tmp_path / "r" / "telemetry"
    run.mkdir(parents=True)
    (run / "logs.jsonl").write_text(
        '{"ts":"2026-01-01T10:00:00.000Z","service":"gateway","level":"INFO","msg":"up","trace_id":"","request_id":"","extra":{}}\n')
    tel = load_run(run.parent)
    assert set(tel.missing_files) == {"metrics.jsonl", "spans.jsonl"}
    g = build_graph(tel, load_topology())
    an = analyze(tel, settings().params)
    gate = missing_data_gate(rank_candidates(an, g), an, g)
    assert gate.insufficient                      # no anomaly at all -> abstain


def test_diagnosis_on_cascade_is_valid_and_correct_with_good_answer():
    llm = FakeLLM(cascade_answer())
    rec = investigate(CASCADE, settings=settings(), client=llm)
    d = rec["diagnosis"]
    assert validate_diagnosis(d) == [] and rec["schema_errors"] == []
    assert (d["abstain"], d["root_cause_component"], d["mechanism"]) == (False, "payments", "latency_injection")
    assert d["usage"]["calls"] == 1 and d["usage"]["input_tokens"] > 0 and rec["client"] == "mock"
    assert rec["verifier"]["consistency"] == []
    assert d["proposed_action"]["requires_approval"] is True


def test_prompt_never_contains_ground_truth_or_run_id():
    llm = FakeLLM(cascade_answer())
    investigate(CASCADE, settings=settings(), client=llm, run_id="S01-7")
    # The user content (the bundle) must be clean. The system prompt legitimately names the mechanism enum
    # (e.g. latency_injection) because the output schema requires it; it contains no run or scenario data.
    text = json.dumps([p["contents"] for p in llm.calls]).lower()
    assert "fixture" not in llm.calls[0]["system"].lower() and "s01" not in llm.calls[0]["system"].lower()
    scenario = json.loads((CASCADE / "scenario.json").read_text())
    for needle in ["fixture_cascade", "s01-7", scenario["scenario_id"].lower(), "scenario", "inject",
                   "initiating_component", "consistent_set", "distinguishing_evidence", "expected_evidence"]:
        assert needle not in text, needle


def test_ambiguous_hypotheses_force_abstention_with_competitors_listed():
    amb = cascade_answer(confidence=0.5, hypotheses=[
        {"component": "payments", "mechanism": "latency_injection", "likelihood": 0.45,
         "supporting_eids": ["M:payments:p95_latency_ms:26"], "contradicting_eids": [], "rationale": "payments slow"},
        {"component": "payments", "mechanism": "resource_exhaustion", "likelihood": 0.4,
         "supporting_eids": ["M:payments:pool_in_use:37"], "contradicting_eids": [], "rationale": "payments pool full"}])
    d = investigate(CASCADE, settings=settings(), client=FakeLLM(amb))["diagnosis"]
    assert d["abstain"] and "ambiguous" in d["abstain_reason"]
    assert len(d["hypotheses"]) == 2 and d["additional_evidence_needed"]
    assert validate_diagnosis(d) == []


def test_consistency_violation_is_recorded():
    wrong = cascade_answer(root_cause_component="gateway", mechanism="error_injection",
                           affected_components=["orders", "payments"], hypotheses=[
        {"component": "gateway", "mechanism": "error_injection", "likelihood": 0.9,
         "supporting_eids": ["L:gateway:11"], "contradicting_eids": [], "rationale": "gateway logs the most errors"}])
    rec = investigate(CASCADE, settings=settings(), client=FakeLLM(wrong))
    kinds = {c["kind"] for c in rec["verifier"]["consistency"]}
    assert "affected_not_upstream" in kinds          # orders/payments are not callers of gateway
    assert rec["diagnosis"]["confidence"] < 0.9


def test_call_cap_includes_repair_retry():
    bad = cascade_answer(evidence=[{"eid": "L:gateway:999", "claim": "gateway"}])
    llm = FakeLLM(bad, bad)
    rec = investigate(CASCADE, settings=settings(max_calls=1), client=llm)
    assert rec["diagnosis"]["usage"]["calls"] == 1 and rec["budget_cap_hit"]
    assert len(llm.calls) == 1


def test_unparsable_output_gets_one_repair_then_abstains():
    llm = FakeLLM("not json", "still not json")
    rec = investigate(CASCADE, settings=settings(), client=llm)
    assert len(llm.calls) == 2
    assert rec["diagnosis"]["abstain"] and validate_diagnosis(rec["diagnosis"]) == []


def test_redaction():
    s, n = redact_text("login failed password=hunter2 token: abc.def key AIza" + "x" * 35 + " mail a.b@example.com")
    assert "hunter2" not in s and "abc.def" not in s and "AIza" not in s and "example.com" not in s and n >= 4


# ------------------------------------------------------------------ Gemini client: retries, failure, cache

def _ok_response():
    return {"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 30, "thoughtsTokenCount": 10},
            "modelVersion": "test-model"}


def test_client_retries_429_then_succeeds_and_caches(tmp_path):
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        assert "key=" not in str(req.url)            # the key travels in a header only
        if calls["n"] <= 2:
            return httpx.Response(429, json={"error": {"message": "quota", "details": [{"retryDelay": "1s"}]}})
        return httpx.Response(200, json=_ok_response())

    s = settings(tmp_path, api_key="k", use_cache=True)
    slept = []
    c = GeminiClient(s, transport=httpx.MockTransport(handler), sleep=slept.append)
    r = c.generate("sys", [{"role": "user", "parts": [{"text": "hi"}]}], None)
    assert r.http_attempts == 3 and len(slept) == 2 and r.output_tokens == 40 and not r.cached
    r2 = c.generate("sys", [{"role": "user", "parts": [{"text": "hi"}]}], None)
    assert r2.cached and calls["n"] == 3
    assert (r2.input_tokens, r2.output_tokens, r2.http_attempts) == (120, 40, 3)   # original usage kept
    cached = next((tmp_path / "cache").glob("*.json")).read_text()
    assert '"k"' not in cached


def test_client_gives_clear_failure_after_bounded_retries(tmp_path):
    s = settings(tmp_path, api_key="k", max_http_retries=2)
    c = GeminiClient(s, transport=httpx.MockTransport(lambda r: httpx.Response(503, json={"error": {"message": "busy"}})),
                     sleep=lambda _: None)
    with pytest.raises(LLMError) as ei:
        c.generate("sys", [{"role": "user", "parts": [{"text": "hi"}]}], None)
    assert ei.value.kind == "retries_exhausted" and ei.value.attempts == 3 and ei.value.status == 503


def test_client_does_not_retry_400(tmp_path):
    n = {"n": 0}

    def h(r):
        n["n"] += 1
        return httpx.Response(400, json={"error": {"message": "bad schema"}})
    c = GeminiClient(settings(tmp_path, api_key="k"), transport=httpx.MockTransport(h), sleep=lambda _: None)
    with pytest.raises(LLMError) as ei:
        c.generate("s", [{"role": "user", "parts": [{"text": "x"}]}], None)
    assert n["n"] == 1 and ei.value.status == 400


def test_pipeline_failure_state_is_clear():
    class Down:
        def generate(self, *a):
            raise LLMError("retries_exhausted", "busy", 503, 5)
    rec = investigate(CASCADE, settings=settings(), client=Down())
    assert rec["status"] == "failed" and rec["diagnosis"]["usage"]["failed"] is True
    assert rec["diagnosis"]["abstain"] and validate_diagnosis(rec["diagnosis"]) == []


def test_thinking_level_is_configurable(tmp_path):
    s = settings(tmp_path, api_key="k", thinking_level="low")
    body = GeminiClient(s).build_body("s", [], None)
    assert body["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "low"}
    s.thinking_level = ""
    assert "thinkingConfig" not in GeminiClient(s).build_body("s", [], None)["generationConfig"]


# ------------------------------------------------------------------ API

def test_api_review_and_action_decisions_are_logged_and_never_executed(tmp_path):
    store = Store(tmp_path / "state")
    app = create_app(store=store, settings_factory=lambda: settings(),
                     client_factory=lambda s: FakeLLM(cascade_answer()))
    api = TestClient(app)
    rec = api.post("/investigate", json={"run": "fixture_cascade", "sync": True}).json()
    iid = rec["id"]
    assert rec["status"] == "completed" and rec["diagnosis"]["root_cause_component"] == "payments"
    assert api.get(f"/investigations/{iid}").json()["diagnosis"]["human_review"]["state"] == "pending"

    r = api.post(f"/investigations/{iid}/actions/a1/decision", json={"decision": "approve", "reviewer": "ana"})
    assert r.status_code == 200 and r.json()["status"] == "approved" and r.json()["executed"] is False
    assert api.post(f"/investigations/{iid}/actions/a1/decision",
                    json={"decision": "block", "reviewer": "ana"}).status_code == 409

    assert api.post(f"/investigations/{iid}/review", json={"decision": "correct", "reviewer": "ana",
                    "correction": {"component": "nope", "mechanism": "latency_injection"}}).status_code == 422
    r = api.post(f"/investigations/{iid}/review", json={"decision": "confirm", "reviewer": "ana", "note": "ok"})
    assert r.json()["human_review"]["state"] == "confirmed"
    d = api.get(f"/investigations/{iid}").json()["diagnosis"]
    assert d["human_review"]["state"] == "confirmed" and validate_diagnosis(d) == []

    log = [json.loads(x) for x in (tmp_path / "state" / "decisions.jsonl").read_text().splitlines()]
    assert [(e["type"], e["decision"]) for e in log] == [("action", "approve"), ("review", "confirm")]
    assert api.post("/investigate", json={"run": "../env"}).status_code == 400
    assert api.post("/investigate", json={"run": "nope"}).status_code == 404


def test_consistency_flags_root_whose_onset_is_after_an_affected_service():
    from pipeline.verifier import check_consistency
    _, _, g, an, _, _ = stages(CASCADE)
    an.tolerance_s = 0.0
    kinds = {v.kind for v in check_consistency("orders", ["gateway"], an, g)}
    assert kinds == set()                                     # orders 10:00:30 precedes gateway 10:00:37.5
    an.services["orders"].onset_t = an.services["gateway"].onset_t + 5
    assert "onset_after_affected" in {v.kind for v in check_consistency("orders", ["gateway"], an, g)}
    assert "root_without_anomaly" in {v.kind for v in check_consistency("db", [], an, g)}


# ------------------------------------------------------------------ mock client (CONTRACT 2.8) and isolation (2.7)

def test_mock_ok_is_deterministic_and_labelled_mock():
    a = investigate(CASCADE, settings=settings(), client=MockClient())
    b = investigate(CASCADE, settings=settings(), client=MockClient())
    assert a["client"] == "mock" and a["diagnosis"]["usage"]["model"] == "mock"
    assert json.dumps(a["diagnosis"]) == json.dumps(b["diagnosis"])
    assert a["diagnosis"]["root_cause_component"] == "payments" and validate_diagnosis(a["diagnosis"]) == []


@pytest.mark.parametrize("step,status", [("429", 429), ("503", 503)])
def test_mock_simulated_http_failures_give_clear_failure_state(step, status):
    rec = investigate(CASCADE, settings=settings(), client=MockClient([step]))
    assert rec["status"] == "failed" and rec["failure"]["status"] == status
    assert rec["failure"]["kind"] == "retries_exhausted" and rec["diagnosis"]["usage"]["http_retries"] == 4
    assert rec["diagnosis"]["abstain"] and validate_diagnosis(rec["diagnosis"]) == []


def test_mock_transient_503_then_ok_reports_retries():
    rec = investigate(CASCADE, settings=settings(), client=MockClient(["503_then_ok"]))
    assert rec["status"] == "completed" and rec["diagnosis"]["usage"]["http_retries"] == 2
    assert rec["llm_calls"][0]["retry_log"][0]["status"] == 503


def test_mock_invalid_json_is_repaired():
    rec = investigate(CASCADE, settings=settings(), client=MockClient(["invalid_json", "ok"]))
    assert [v["kind"] for v in rec["verifier"]["first_pass"]] == ["unparsable_output"]
    assert rec["verifier"]["final"] == [] and rec["diagnosis"]["usage"]["calls"] == 2
    assert rec["diagnosis"]["root_cause_component"] == "payments"


def test_mock_invented_eids_are_caught_then_repaired():
    rec = investigate(CASCADE, settings=settings(), client=MockClient(["invented_eids", "ok"]))
    flagged = {v["eid"] for v in rec["verifier"]["first_pass"] if v["kind"] == "unresolved_eid"}
    assert {"L:payments:99999", "M:nosuch:p95_latency_ms:1"} <= flagged
    assert rec["verifier"]["final"] == [] and diagnosis_eid_violations(rec["diagnosis"], CASCADE) == []


def test_mock_on_missing_abstains():
    d = investigate(MISSING, settings=settings(), client=MockClient())["diagnosis"]
    assert d["abstain"] and "payments" in d["abstain_reason"]


def test_client_label_is_gemini_only_for_the_real_client(tmp_path):
    assert client_label(GeminiClient(settings(tmp_path, api_key="k"))) == "gemini"
    assert client_label(MockClient()) == "mock"
    assert client_label(object()) == "mock"            # anything that is not the real client counts as mock


def test_cli_result_file_records_client(tmp_path):
    from pipeline.cli import main
    out = tmp_path / "result.json"
    assert main([str(CASCADE), "--mock-script", "ok", "--out", str(out), "--no-cache"]) == 0
    res = json.loads(out.read_text())
    assert res["client"] == "mock" and "diagnosis" in res and validate_diagnosis(res["diagnosis"]) == []


def test_prompt_log_matches_contract_format(tmp_path):
    rec = investigate(CASCADE, settings=settings(), client=MockClient(["invalid_json", "ok"]),
                      prompt_log_dir=tmp_path / "prompt_log")
    files = sorted((tmp_path / "prompt_log" / rec["incident_id"]).glob("*.json"))
    assert [f.name for f in files] == ["C-1.json", "C-2.json"]
    import hashlib
    for f in files:
        r = json.loads(f.read_text(encoding="utf-8"))
        assert set(r) == {"incident_id", "method", "call_index", "sha256", "text"} and r["method"] == "C"
        assert r["sha256"] == hashlib.sha256(r["text"].encode("utf-8")).hexdigest()
        # no scenario-revealing names (CONTRACT 2.7); the shared mechanism block legitimately says "scenario"
        assert "fixture_cascade" not in r["text"] and "scenario.json" not in r["text"] and "scenarios/" not in r["text"]


def test_investigator_reads_only_the_staged_folder_topology_and_config(tmp_path, monkeypatch):
    """CONTRACT 2.7: stage telemetry in an opaque folder; the pipeline may open nothing else except
    docs/topology.json and configuration (env/.env)."""
    import builtins
    import io
    import shutil
    staged = tmp_path / "inc-3f9a"
    shutil.copytree(CASCADE / "telemetry", staged / "telemetry")
    s = settings()
    opened = []
    real_open, real_io_open = builtins.open, io.open

    def spy(f, *a, **k):
        opened.append(str(f))
        return real_open(f, *a, **k)

    def spy_io(f, *a, **k):
        opened.append(str(f))
        return real_io_open(f, *a, **k)
    monkeypatch.setattr(builtins, "open", spy)
    monkeypatch.setattr(io, "open", spy_io)
    rec = investigate(staged, settings=s, client=MockClient())
    monkeypatch.undo()
    allowed = (str(staged), str(Path(s.topology_path)), str(REPO / "env" / ".env"))
    bad = [p for p in opened if not p.startswith(allowed)]
    assert not bad, bad
    assert any(p.endswith("logs.jsonl") for p in opened)      # the spy really saw the reads
    assert rec["run_id"] == "inc-3f9a" and rec["diagnosis"]["root_cause_component"] == "payments"


def test_retry_resends_the_identical_request_body(tmp_path):
    """Regression: a retry once sent the previous error text instead of the request."""
    seen = []

    def handler(req):
        seen.append(req.content)
        if len(seen) == 1:
            return httpx.Response(503, json={"error": {"message": "busy"}})
        if len(seen) == 2:
            raise httpx.ConnectTimeout("slow")
        return httpx.Response(200, json=_ok_response())
    c = GeminiClient(settings(tmp_path, api_key="k"), transport=httpx.MockTransport(handler), sleep=lambda _: None)
    r = c.generate("sys", [{"role": "user", "parts": [{"text": "hi"}]}], None)
    assert len(seen) == 3 and seen[0] == seen[1] == seen[2]
    assert json.loads(seen[2])["contents"][0]["parts"][0]["text"] == "hi"
    assert r.retry_log[0]["body"] and "busy" in r.retry_log[0]["body"]


def test_daily_quota_429_fails_fast_without_burning_retries(tmp_path):
    n = {"n": 0}

    def h(r):
        n["n"] += 1
        return httpx.Response(429, json={"error": {"message": "per day limit", "details": [
            {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "67366s"}]}})
    slept = []
    c = GeminiClient(settings(tmp_path, api_key="k"), transport=httpx.MockTransport(h), sleep=slept.append)
    with pytest.raises(LLMError) as ei:
        c.generate("s", [{"role": "user", "parts": [{"text": "x"}]}], None)
    assert ei.value.kind == "quota_exhausted" and n["n"] == 1 and slept == []



def test_call_spacer_enforces_minimum_interval_across_instances(tmp_path):
    from pipeline.ratelimit import CallSpacer
    now = {"t": 1000.0}
    waits = []

    def sleep(x):
        waits.append(round(x, 3))
        now["t"] += x
    a = CallSpacer("m", 4.5, tmp_path, sleep=sleep, clock=lambda: now["t"])
    b = CallSpacer("m", 4.5, tmp_path, sleep=sleep, clock=lambda: now["t"])     # a second "process"
    assert a.wait_turn() == 0.0
    now["t"] += 1.0
    assert b.wait_turn() == pytest.approx(3.5)        # b waits for a's request
    now["t"] += 10.0
    assert a.wait_turn() == 0.0                         # enough time passed
    assert waits == [3.5]
    assert not (tmp_path / "m.lock").exists()


def test_env_cannot_lower_the_interval_below_the_floor(monkeypatch):
    monkeypatch.setenv("PIPELINE_MIN_CALL_INTERVAL_S", "1")
    assert Settings.load().min_call_interval_s == 4.5
    monkeypatch.setenv("PIPELINE_MIN_CALL_INTERVAL_S", "6")
    assert Settings.load().min_call_interval_s == 6.0


def test_every_http_attempt_waits_for_its_turn(tmp_path):
    turns = []

    class Spy:
        def wait_turn(self):
            turns.append(1)
            return 0.0
    n = {"n": 0}

    def h(r):
        n["n"] += 1
        return httpx.Response(503, json={"error": {"message": "busy"}}) if n["n"] < 3 else httpx.Response(200, json=_ok_response())
    c = GeminiClient(settings(tmp_path, api_key="k"), transport=httpx.MockTransport(h), sleep=lambda _: None, spacer=Spy())
    c.generate("s", [{"role": "user", "parts": [{"text": "x"}]}], None)
    assert len(turns) == 3 == n["n"]


# ------------------------------------------------------------------ DECISIONS C1: span onset at observable time

def _span_run(tmp_path, spans):
    """Minimal run: one gateway INFO log for the window start, plus the given spans."""
    tdir = tmp_path / "inc-span" / "telemetry"
    tdir.mkdir(parents=True)
    (tdir / "logs.jsonl").write_text(
        '{"ts":"2026-01-01T10:00:00.000Z","service":"gateway","level":"INFO","msg":"up","trace_id":"","request_id":"","extra":{}}\n'
        '{"ts":"2026-01-01T10:01:00.000Z","service":"gateway","level":"INFO","msg":"up","trace_id":"","request_id":"","extra":{}}\n')
    (tdir / "metrics.jsonl").write_text("")
    lines = []
    for sid, parent, svc, op, start, dur, status in spans:
        lines.append(json.dumps({"trace_id": "t", "span_id": sid, "parent_span_id": parent, "service": svc,
                                 "operation": op, "start_ts": start, "duration_ms": dur, "status": status}))
    (tdir / "spans.jsonl").write_text("\n".join(lines) + "\n")
    return tdir.parent


BASE_SPANS = [  # baseline: normal call durations
    ("b1", None, "orders", "create", "2026-01-01T10:00:01.000Z", 100, "ok"),
    ("b2", "b1", "payments", "charge", "2026-01-01T10:00:01.010Z", 80, "ok"),
]


def test_span_anomaly_is_stamped_at_end_by_default(tmp_path):
    # orders' span STARTS first (it is the caller) but payments' slow span ENDS first.
    run = _span_run(tmp_path, BASE_SPANS + [
        ("x1", None, "orders", "create", "2026-01-01T10:00:40.000Z", 3000, "timeout"),
        ("x2", "x1", "payments", "charge", "2026-01-01T10:00:40.010Z", 2500, "ok"),
    ])
    tel = load_run(run)
    p = settings().params
    assert p["span_onset_time"] == "end"
    an = analyze(tel, p)
    assert an.services["payments"].signals["span"]["t"] == pytest.approx(tel.index["S:x2"]["t_end"])
    assert an.services["orders"].signals["span"]["t"] == pytest.approx(tel.index["S:x1"]["t_end"])
    assert an.onset_of("payments") < an.onset_of("orders")          # callee observable before caller

    p_old = {**p, "span_onset_time": "start"}                        # c-v1 behaviour, kept reproducible
    old = analyze(tel, p_old)
    assert old.onset_of("orders") < old.onset_of("payments")         # the start-time bias towards callers


def test_span_joins_baseline_only_if_it_ended_before_the_cutoff(tmp_path):
    # Window 10:00:00-10:01:00 -> baseline cutoff 10:00:15. Span s starts in the baseline but ends after it.
    run = _span_run(tmp_path, BASE_SPANS + [
        ("s", None, "payments", "charge", "2026-01-01T10:00:14.000Z", 5000, "ok"),
    ])
    tel = load_run(run)
    p = settings().params
    an = analyze(tel, p)
    assert an.baseline_end == pytest.approx(tel.window_start + 15)
    # "end": not part of the baseline, judged as an anomaly candidate (5000 ms vs 80 ms median), stamped at its end
    assert [(s["eid"], s["t"]) for s in an.anomalous_spans] == [("S:s", pytest.approx(tel.index["S:s"]["t_end"]))]
    # "start": it counted as baseline traffic and was never judged
    old = analyze(tel, {**p, "span_onset_time": "start"})
    assert old.anomalous_spans == []


def test_span_onset_time_rejects_unknown_mode(tmp_path):
    run = _span_run(tmp_path, BASE_SPANS)
    with pytest.raises(ValueError):
        analyze(load_run(run), {**settings().params, "span_onset_time": "middle"})


def test_fixture_cascade_gateway_span_signal_uses_end_time():
    tel = load_run(CASCADE)
    an = analyze(tel, settings().params)
    assert an.services["gateway"].signals["span"]["eid"] == "S:s13"
    assert an.services["gateway"].signals["span"]["t"] == pytest.approx(tel.index["S:s13"]["t"] + 1.010)


# ------------------------------------------------------------------ shared mechanism definitions (DECISIONS C8)

def test_c_prompt_embeds_the_shared_block_byte_for_byte_and_no_other_mechanism_text():
    from shared.definitions import RECORDED_SHA256, definitions_bytes, definitions_sha256, mechanism_definitions
    from pipeline.prompt import PROMPT_VERSION, SYSTEM, SYSTEM_RULES
    block = mechanism_definitions()
    assert definitions_sha256() == RECORDED_SHA256 and block.encode("utf-8") == definitions_bytes()
    assert SYSTEM == SYSTEM_RULES + block and SYSTEM.count(block) == 1
    assert PROMPT_VERSION == "c-v1-sd1.1"
    removed = ["Mechanisms (exactly one is the origin's):", "a pool filling up because calls got slow",
               "its request_rate drops", "while its own requests", "without a latency rise first",
               "configuration-related log lines", "runs out FIRST"]
    assert not [r for r in removed if r in SYSTEM]
    # the rules part names no mechanism at all: the shared block is the only mechanism text
    from pipeline.config import MECHANISMS
    assert not [m for m in MECHANISMS if m in SYSTEM_RULES]
    # and the request C actually sends carries the block exactly once
    llm = FakeLLM(cascade_answer())
    investigate(CASCADE, settings=settings(), client=llm)
    assert llm.calls and all(c["system"].count(block) == 1 and c["system"] == SYSTEM for c in llm.calls)
