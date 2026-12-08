"""P1 tests: more dev incidents (S05 diagnosis, S10 abstention), failure wording (configuration vs provider),
the fresh synthetic incident flow, and a replay check of every dev incident S01-S10.

No live model calls anywhere: the mock client, cache replay with no key, or the REAL GeminiClient wired to an
in-process fake HTTP transport (httpx.MockTransport; nothing leaves the process, the key is a dummy string)."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from test_demo_server import DEMO_CACHE, REPO, SAVED_S06, env, make_app, start  # noqa: F401  (fixture reuse)
from test_frontend import NODE, run_logic

SAVED_S05 = "saved-inc-f993230dc7"          # results/dev/C, run S05-7 (dev): orders / error_injection, correct
SAVED_S10 = "saved-inc-eac16ce2cf"          # results/dev/C, run S10-7 (dev): insufficient evidence, C abstained
DEV_RUNS = [f"S{i:02d}-7" for i in range(1, 11)]
CONFIG_SENTENCE = "Configuration failure: no API key is set. No model call was made."
needs_node = pytest.mark.skipif(NODE is None, reason="node not installed")
needs_cache = pytest.mark.skipif(len(list(DEMO_CACHE.glob("*.json"))) < 10, reason="local dev cache not present (git-ignored)")


# ---------------------------------------------------------------- fake provider (in-process, no network)

def fake_gemini_transport(status: int = 200):
    """An httpx transport that answers like the Gemini API. 200: the mock client's canned diagnosis for the bundle in
    the request. Any other status: that HTTP error on every attempt. Counts the requests it received."""
    from pipeline.mock_client import MockClient
    seen = {"requests": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["requests"] += 1
        if status != 200:
            return httpx.Response(status, json={"error": {"code": status, "message": "simulated provider error"}})
        body = json.loads(req.content)
        r = MockClient().generate(body["systemInstruction"]["parts"][0]["text"], body["contents"],
                                  body["generationConfig"].get("responseSchema"))
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": r.text}]}, "finishReason": "STOP"}],
                                         "usageMetadata": {"promptTokenCount": r.input_tokens, "candidatesTokenCount": r.output_tokens},
                                         "modelVersion": "gemini-3.5-flash-lite"})
    return httpx.MockTransport(handler), seen


def make_fake_provider_app(tmp_path: Path, status: int = 200, generator=None):
    from demo import server
    from pipeline.gemini import GeminiClient
    transport, seen = fake_gemini_transport(status)

    def settings():
        s = server.demo_settings()
        s.client, s.api_key, s.min_call_interval_s = "gemini", "dummy-key-for-fake-transport", 0.0
        s.cache_dir = tmp_path / "fake_provider_cache"        # empty: every call is a miss
        return s

    def client(s):
        return GeminiClient(s, transport=transport, sleep=lambda _s: None)
    kw = {"generator": generator} if generator else {}
    return TestClient(server.create_demo_app(settings_factory=settings, client_factory=client, **kw)), seen


# ---------------------------------------------------------------- (1) a second incident and the abstention case

def test_s05_is_a_different_service_and_mechanism_from_s06(env):
    c = make_app()
    s06, s05 = c.get(f"/demo/incidents/{SAVED_S06}").json(), c.get(f"/demo/incidents/{SAVED_S05}").json()
    assert (s06["diagnosis"]["root_cause_component"], s06["diagnosis"]["mechanism"]) == ("payments", "process_crash")
    assert (s05["diagnosis"]["root_cause_component"], s05["diagnosis"]["mechanism"]) == ("orders", "error_injection")
    assert s05["run"] == "S05-7" and s05["incident_set"]["key"] == "dev"
    assert "not held-out evaluation" in s05["incident_set"]["label"]
    assert s05["evidence_check"]["unresolved"] == [] and s05["evidence_check"]["cited"] >= 1


def test_s10_abstention_record_carries_the_gates_that_fired(env):
    v = make_app().get(f"/demo/incidents/{SAVED_S10}").json()
    assert v["diagnosis"]["abstain"] is True and v["diagnosis"]["root_cause_component"] is None
    assert v["verifier"]["gates_fired"] == ["insufficient_evidence", "ambiguity_margin"]
    assert "inventory" in v["causal"]["topology"]["unobserved_services"]          # the service with no telemetry


@needs_node
def test_abstention_is_its_own_presentation_not_failed(env, tmp_path):
    samples = {"s10": make_app().get(f"/demo/incidents/{SAVED_S10}").json(),
               "s05": make_app().get(f"/demo/incidents/{SAVED_S05}").json()}
    if (DEMO_CACHE / "").is_dir() and len(list(DEMO_CACHE.glob("*.json"))) >= 10:
        samples["s10_cached"] = start(make_app("gemini", DEMO_CACHE), "S10-7").json()
    r = run_logic(samples, tmp_path)
    a = r["s10"]
    assert a["outcome"] == "abstained" and a["state"] == "replay" and a["badge"] == "Saved investigation replay"
    assert a["hero"] == "abstained" and a["layers"] == {"dependencies": True, "symptoms": True, "inferred": False}
    h = json.loads(a["heroText"])
    assert h["gates"] == ["insufficient_evidence", "ambiguity_margin"] and h["reason"].startswith("insufficient evidence")
    assert [(x["component"], x["mechanism"]) for x in h["hypotheses"]] == [("inventory", "process_crash"), ("inventory", "latency_injection")]
    assert "likelihood" not in h and "affected" not in h                 # no single answer is implied
    assert a["rootEids"] == [] and a["failure"] is None
    assert r["s05"]["outcome"] == "diagnosis" and r["s05"]["layers"]["inferred"] is True
    assert r["s05"]["rootEids"] and all(e.startswith(("L:orders", "M:orders", "S:")) for e in r["s05"]["rootEids"])
    if "s10_cached" in r:
        assert r["s10_cached"]["badge"] == "Cached model response" and r["s10_cached"]["outcome"] == "abstained"


# ---------------------------------------------------------------- (2) failure wording: configuration vs provider

@needs_node
def test_missing_key_reads_as_a_configuration_failure(env, tmp_path):
    v = start(make_app("gemini", tmp_path / "empty_cache"), "S05-7").json()
    assert v["failure"]["kind"] == "config" and v["execution"]["http_requests_sent"] == 0
    f = run_logic({"f": v}, tmp_path)["f"]
    assert f["failure"]["kind"] == "config" and f["failure"]["headline"] == "Configuration failure"
    assert f["failure"]["sentence"] == CONFIG_SENTENCE and f["banner"].startswith(CONFIG_SENTENCE)
    assert "Calls attempted 1 · responses received 0 · from cache 0 · HTTP requests sent 0" in f["banner"]
    assert "Provider" not in f["banner"] and "outage" not in f["banner"]


@needs_node
def test_provider_error_reads_differently_with_kind_and_attempts(env, tmp_path):
    c, seen = make_fake_provider_app(tmp_path, status=503)
    v = start(c, "S05-7", use_cache=False, confirm_live=True).json()
    assert v["status"] == "failed" and v["failure"]["kind"] == "retries_exhausted"
    attempts = v["failure"]["attempts"]
    assert attempts == seen["requests"] == v["execution"]["http_requests_sent"] == 5     # 1 + 4 retries
    f = run_logic({"f": v}, tmp_path)["f"]
    assert f["failure"]["kind"] == "provider" and f["failure"]["headline"] == "Provider error"
    assert f["failure"]["sentence"].startswith("Provider error (retries_exhausted, HTTP 503)")
    assert f"after {attempts} attempts" in f["failure"]["sentence"]
    assert f"HTTP requests sent {attempts}" in f["banner"] and "Configuration" not in f["banner"]


# ---------------------------------------------------------------- (3) fresh synthetic incident flow

def fake_generator(gen_id: str, spec: dict, seed: int) -> Path:
    """Stands in for env.run_scenario in tests (which starts five services for ~2 minutes): copies a fixture's
    telemetry into the demo state folder, where the real generator also puts its output."""
    from demo import server
    dest = server.state_dir() / "created" / gen_id
    shutil.copytree(REPO / "fixtures" / "fixture_cascade" / "telemetry", dest / "telemetry")
    return dest


def test_generator_offers_only_what_env_run_scenario_supports(env):
    from env.config import SERVICES
    o = make_app().get("/demo/generator").json()
    assert o["services"] == list(SERVICES)
    assert set(o["mechanisms"]) == {"latency_injection", "error_injection", "bad_config_value", "resource_exhaustion", "process_crash"}
    from env.injector import action_for                     # every offered parameter set is accepted by the injector
    from demo.server import generator_params
    for mech, m in o["mechanisms"].items():
        for svc in m["services"]:
            action_for(mech, generator_params(svc, mech))


@pytest.mark.parametrize("body", [{"component": "billing", "mechanism": "process_crash"},
                                  {"component": "orders", "mechanism": "disk_full"},
                                  {"component": "../S11-7", "mechanism": "process_crash"}])
def test_generator_rejects_anything_it_does_not_offer(env, body):
    from demo import server
    c = TestClient(server.create_demo_app(generator=fake_generator))
    assert c.post("/demo/generate", json={**body, "sync": True}).status_code == 404
    assert c.get("/demo/generate/" + "0" * 12).status_code == 404 and c.get("/demo/generate/..%2Fx").status_code == 404


def test_fresh_incident_is_registered_and_is_the_only_addition(env):
    from demo import server
    c = TestClient(server.create_demo_app(generator=fake_generator, settings_factory=_mock_settings))
    before = {r["run"] for r in c.get("/demo/incidents").json()["startable"]}
    g = c.post("/demo/generate", json={"component": "orders", "mechanism": "latency_injection", "sync": True}).json()
    assert g["status"] == "completed" and g["run"].startswith("created-") and g["params"] == {"delay_ms": 800}
    after = c.get("/demo/incidents").json()["startable"]
    assert {r["run"] for r in after} - before == {g["run"]} and before <= {r["run"] for r in after}
    new = next(r for r in after if r["run"] == g["run"])
    assert new["incident_set"]["key"] == "fresh" and new["injected_fault"]["mechanism"] == "latency_injection"
    # the registry points into the demo state folder; nothing is written under results/ or benchmark/
    reg = json.loads((server.state_dir() / "created_incidents.json").read_text(encoding="utf-8"))
    assert all(Path(p).resolve().is_relative_to(server.state_dir().resolve()) for p in reg.values())
    # everything else stays 404, before and after the creation
    for run in ["S11-7", "S22-7", "S23-7", "S28-7", "fixture_cascade", "../benchmark/S11-7", "created-" + "0" * 12,
                "created-../../benchmark/S11-7", g["run"] + "/../S11-7", str(server.state_dir() / "created")]:
        assert start(c, run).status_code == 404, run
    # mock investigation of the fresh incident: labelled Mock, never Fresh
    v = start(c, g["run"]).json()
    assert v["status"] == "completed" and v["mode"]["label"] == "Mock client (no model)"
    assert v["incident_set"]["key"] == "fresh" and v["injected_fault"]["component"] == "orders"
    assert "latency_injection" not in json.dumps(v.get("prompt") or {})       # the fault never reaches the prompt


def _mock_settings():
    from demo import server
    s = server.demo_settings()
    s.client, s.min_call_interval_s = "mock", 0.0
    return s


def test_fresh_incident_without_a_key_is_a_configuration_failure(env, tmp_path):
    from demo import server

    def settings():
        s = server.demo_settings()
        s.client, s.min_call_interval_s, s.cache_dir = "gemini", 0.0, tmp_path / "cache"
        return s
    c = TestClient(server.create_demo_app(settings_factory=settings, generator=fake_generator))
    assert c.get("/demo/incidents").json()["server"] == {"client": "gemini", "live_calls_possible": False}
    run = c.post("/demo/generate", json={"component": "db", "mechanism": "process_crash", "sync": True}).json()["run"]
    v = start(c, run).json()                                     # no confirmation needed: no call can be made
    assert v["status"] == "failed" and v["mode"]["label"] == "Failed" and v["failure"]["kind"] == "config"
    assert v["execution"]["http_requests_sent"] == 0


def test_fresh_incident_with_a_key_needs_confirmation_then_is_fresh(env, tmp_path):
    c, seen = make_fake_provider_app(tmp_path, status=200, generator=fake_generator)
    assert c.get("/demo/incidents").json()["server"]["live_calls_possible"] is True
    run = c.post("/demo/generate", json={"component": "payments", "mechanism": "error_injection", "sync": True}).json()["run"]
    n_live = len(c.get("/demo/incidents").json()["live"])
    r = start(c, run)                                            # no confirm_live: refused, nothing started or sent
    assert r.status_code == 409 and "one live model call" in r.json()["detail"]
    assert seen["requests"] == 0 and len(c.get("/demo/incidents").json()["live"]) == n_live
    assert start(c, "S05-7", use_cache=False).status_code == 409     # cache off with a key: also a live call
    v = start(c, run, confirm_live=True).json()
    assert v["status"] == "completed" and v["mode"]["label"] == "Fresh model execution"
    assert v["execution"]["http_requests_sent"] == seen["requests"] == 1 and v["execution"]["cache_hits"] == 0


@needs_node
def test_live_confirmation_rule_in_the_page(tmp_path):
    out = subprocess.run([NODE, "-e", """
      const fs=require('fs'),vm=require('vm');const h=fs.readFileSync(process.argv[1],'utf8');
      const m=h.match(/<script id="view-logic">([\\s\\S]*?)<\\/script>/);const c={module:{exports:{}}};vm.createContext(c);vm.runInContext(m[1],c);
      const VL=c.module.exports, live={client:'gemini',live_calls_possible:true}, nokey={client:'gemini',live_calls_possible:false};
      console.log(JSON.stringify([VL.needsLiveConfirm(live,'created-0123456789ab',true), VL.needsLiveConfirm(live,'S06-7',true),
        VL.needsLiveConfirm(live,'S06-7',false), VL.needsLiveConfirm(nokey,'created-0123456789ab',true),
        VL.needsLiveConfirm({client:'mock',live_calls_possible:false},'created-0123456789ab',false)]));""",
        str(REPO / "demo" / "static" / "index.html")], capture_output=True, text=True, encoding="utf-8", check=True)
    assert json.loads(out.stdout) == [True, False, True, False, False]


@pytest.mark.skipif(not __import__("os").environ.get("DEMO_RUN_GENERATOR"),
                    reason="set DEMO_RUN_GENERATOR=1: starts the five env services for about 2 minutes")
def test_real_env_generator_end_to_end_with_the_mock_client(env):
    from demo import server
    c = TestClient(server.create_demo_app(settings_factory=_mock_settings))
    g = c.post("/demo/generate", json={"component": "inventory", "mechanism": "latency_injection", "sync": True}).json()
    assert g["status"] == "completed", g
    folder = Path(json.loads((server.state_dir() / "created_incidents.json").read_text())[g["run"][len("created-"):]])
    assert (folder / "telemetry" / "logs.jsonl").is_file() and not (REPO / "runs" / f"demo-{g['id']}-7").exists()
    v = start(c, g["run"]).json()
    assert v["status"] == "completed" and v["mode"]["label"] == "Mock client (no model)"
    assert v["causal"]["symptoms"]["onsets"]


# ---------------------------------------------------------------- (4) reliable replay of every dev incident

@needs_cache
@pytest.mark.parametrize("run", DEV_RUNS)
def test_every_dev_incident_replays_from_the_cache(env, run, tmp_path):
    v = start(make_app("gemini", DEMO_CACHE), run).json()
    assert v["status"] == "completed", v.get("failure")
    assert v["mode"]["label"] == "Cached model response"
    assert v["execution"]["http_requests_sent"] == 0 and v["execution"]["cache_hits"] >= 1
    ec = v["evidence_check"]
    assert ec["cited"] >= 1 and ec["resolve"] == ec["cited"] and ec["unresolved"] == [], ec
    assert v["incident_set"]["key"] == "dev"
    if NODE:
        r = run_logic({"v": v}, tmp_path)["v"]
        assert r["state"] == "cached" and r["badge"] != "Unknown execution mode" and r["outcome"] in ("diagnosis", "abstained")
        assert r["layers"]["dependencies"] and r["layers"]["symptoms"] and r["timelineEids"]
        assert dict(r["details"])["Evidence resolves"] == f"{ec['cited']} of {ec['cited']}"


@pytest.mark.parametrize("run", DEV_RUNS)
def test_every_saved_dev_replay_renders(env, run, tmp_path):
    c = make_app()
    key = next(s["key"] for s in c.get("/demo/incidents").json()["saved"] if s["run"] == run)
    v = c.get(f"/demo/incidents/{key}").json()
    ec = v["evidence_check"]
    assert ec["resolve"] == ec["cited"] and ec["unresolved"] == []
    if NODE:
        r = run_logic({"v": v}, tmp_path)["v"]
        assert r["state"] == "replay" and r["badge"] == "Saved investigation replay" and r["outcome"] in ("diagnosis", "abstained")


# ---------------------------------------------------------------- mock presentation and abstention summary (view logic)

@needs_node
def test_mock_labels_are_simulated_and_real_labels_are_unchanged(env, tmp_path):
    samples = {"mock": start(make_app("mock"), "S06-7").json(), "saved": make_app().get(f"/demo/incidents/{SAVED_S06}").json()}
    r = run_logic(samples, tmp_path)
    m, s = r["mock"], r["saved"]
    assert m["banner"] == "Mock client: this verifies the plumbing only. It is not AI inference."
    assert m["labels"]["eyebrow"] == "Simulated result. No model was called."
    assert m["labels"]["likelihood"] == "Simulated likelihood (canned, not a model output)"
    assert m["labels"]["layer"] == "Simulated origin (plumbing test)"
    assert dict(m["details"])["Model"] == "Mock client"
    assert "Input / output tokens (simulated, not real)" in dict(m["details"]) and "Latency (simulated, not real)" in dict(m["details"])
    assert s["labels"]["eyebrow"] == "Likely originating component" and s["labels"]["likelihood"] == "Model-reported likelihood"
    assert s["labels"]["layer"] == "Inferred root cause" and dict(s["details"])["Model"] == "gemini-3.5-flash-lite"
    assert "Input / output tokens" in dict(s["details"]) and "Original call latency (not this replay)" in dict(s["details"])
    assert "Model latency" not in dict(s["details"])


@needs_node
def test_abstention_has_a_plain_summary_built_from_the_record(env, tmp_path):
    a = run_logic({"s10": make_app().get(f"/demo/incidents/{SAVED_S10}").json()}, tmp_path)["s10"]
    assert a["abstainSummary"] == [
        "No telemetry was received from inventory, so what happened there cannot be observed or ruled out.",
        "The two leading explanations (inventory / process_crash and inventory / latency_injection) are about equally likely.",
        "So no root cause is named: the verifier's abstention gates fired."]
    assert json.loads(a["heroText"])["summary"] == a["abstainSummary"]
