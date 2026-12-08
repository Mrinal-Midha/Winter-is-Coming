"""Tests for the Round 2 demo backend (demo/server.py). No model calls: mock client, or cache replay with no key."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[2]
SAVED_S06 = "saved-inc-12fe5d25ab"                     # results/dev/C/inc-12fe5d25ab.json (run S06-7, dev)
DEV_NAMES = {f"S{i:02d}-7" for i in range(1, 11)}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.delenv("DEMO_ALLOW_LIVE", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    return tmp_path


def make_app(client="mock", cache_dir=None):
    from demo import server
    from pipeline.config import Settings

    def settings():
        s = server.demo_settings()
        s.client = client
        s.min_call_interval_s = 0.0
        if cache_dir is not None:
            s.cache_dir = Path(cache_dir)
        return s
    return TestClient(server.create_demo_app(settings_factory=settings))


def start(c, run, **kw):
    return c.post("/demo/investigate", json={"run": run, "sync": True, **kw})


# ---------------------------------------------------------------- (1) server-side isolation: every rejection is 404

@pytest.mark.parametrize("run", [
    "S11-7", "S16-7", "S22-7",                         # test split (folders exist in benchmark/)
    "S23-7", "S24-1", "S28-7",                         # reserve ids
    "fixture_cascade", "fixture_missing",              # fixtures/
    "S06", "S6-7", "S06-7x", "s06-7", "S00-7", "S99-7",
    "../fixtures/fixture_cascade", "..", "../benchmark/S11-7", "S06-7/../S11-7", "S06-7/../../fixtures/fixture_cascade",
    "benchmark/S06-7", "/benchmark/S06-7", "C:\\codered\\wt-demo\\benchmark\\S06-7", "results/dev/C",
    "created-000000000000", "created-../../etc", "created-", "",
])
def test_investigate_rejects_everything_outside_the_allowlist(env, run):
    c = make_app()
    r = c.post("/demo/investigate", json={"run": run, "sync": True})
    assert r.status_code == 404, (run, r.status_code)


@pytest.mark.parametrize("method,path", [
    ("GET", "/"), ("GET", "/runs"), ("POST", "/investigate"), ("GET", "/investigations"),
    ("GET", "/investigations/abc"), ("POST", "/investigations/abc/review"),
    ("POST", "/investigations/abc/actions/a1/decision"), ("GET", "/docs"), ("GET", "/redoc"), ("GET", "/openapi.json"),
    ("GET", "/demo/runs"),
])
def test_wrapped_pipeline_api_and_docs_routes_are_not_exposed(env, method, path):
    assert make_app().request(method, path, json={"run": "S06-7"}).status_code == 404


@pytest.mark.parametrize("key", [
    "saved-inc-0000000000", "saved-inc-12fe5d25ab.json", "saved-../results", "S06-7", "S11-7", "fixture_cascade",
    "000000000000", "zzzzzzzzzzzz", "..%2F..%2Fbenchmark", "saved-inc-12FE5D25AB",
])
def test_unknown_or_foreign_incident_keys_are_404(env, key):
    c = make_app()
    assert c.get(f"/demo/incidents/{key}").status_code == 404
    assert c.get(f"/demo/incidents/{key}/records/L:gateway:1").status_code == 404


@pytest.mark.parametrize("eid", ["L:gateway:999999", "M:db:cpu_pct:999999", "S:doesnotexist", "L:..:1",
                                 "..%2F..%2Fdocs%2Ftopology.json", "X:gateway:1", "L:gateway:0"])
def test_records_reject_unknown_or_malformed_eids(env, eid):
    c = make_app()
    assert c.get(f"/demo/incidents/{SAVED_S06}/records/{eid}").status_code == 404


def test_traversal_in_the_url_path_does_not_reach_other_routes_or_files(env):
    c = make_app()
    for p in ["/demo/incidents/..%2F..%2Fbenchmark%2FS11-7", "/demo/../runs", "/demo/incidents/%2e%2e/records/L:a:1"]:
        assert c.get(p).status_code == 404, p


def test_listing_contains_only_dev_s01_s10_and_saved_dev_results(env):
    c = make_app()
    data = c.get("/demo/incidents").json()
    started = {x["run"] for x in data["startable"]}
    assert started == DEV_NAMES
    assert {x["run"] for x in data["saved"]} <= DEV_NAMES and len(data["saved"]) == 10
    assert all(x["mode"] == "Saved investigation replay" for x in data["saved"])
    blob = json.dumps(data)
    for bad in [f"S{i}" for i in range(11, 29)] + ["fixture_", "reserve"]:
        assert bad not in blob, bad


def test_created_incidents_must_be_registered_by_the_server(env):
    from demo import server
    folder = env / "fresh1"
    shutil.copytree(REPO / "fixtures" / "fixture_cascade" / "telemetry", folder / "telemetry")
    c = make_app()
    assert start(c, "created-" + "a" * 12).status_code == 404          # not registered
    name = server.register_created_incident(folder)
    assert name in {x["run"] for x in c.get("/demo/incidents").json()["startable"]}
    r = start(c, name)
    assert r.status_code == 202 and r.json()["status"] == "completed" and r.json()["run"] == name
    shutil.rmtree(folder)                                              # folder gone -> 404 again
    assert start(c, name).status_code == 404


# ---------------------------------------------------------------- (2) routes

def _file_line(run_dir: Path, eid: str, n: int) -> str:
    f = {"L": "logs", "M": "metrics", "S": "spans"}[eid[0]]
    return (run_dir / "telemetry" / f"{f}.jsonl").read_text(encoding="utf-8").split("\n")[n - 1]


def test_raw_record_is_the_verbatim_line_n_for_log_metric_and_span_eids(env):
    c = make_app()
    v = c.get(f"/demo/incidents/{SAVED_S06}").json()
    cited = [e["eid"] for e in v["diagnosis"]["evidence"]]
    sym = v["causal"]["symptoms"]
    signal_eids = [x["eid"] for o in sym["onsets"] for x in o["signals"].values() if x.get("eid")]
    span_eids = [sp["eid"] for tr in sym["error_span_chains"] for sp in tr]
    picks = {p[0]: p for p in cited + signal_eids + span_eids}             # one of each kind L, M, S
    assert set(picks) == {"L", "M", "S"}, picks
    for eid in picks.values():
        r = c.get(f"/demo/incidents/{SAVED_S06}/records/{eid}").json()
        assert r["raw_line"] == _file_line(REPO / "benchmark" / "S06-7", eid, r["line"])
        assert r["file"] == "telemetry/" + {"L": "logs", "M": "metrics", "S": "spans"}[eid[0]] + ".jsonl"
        assert r["description"] and r["service"]


def test_saved_view_recomputes_exactly_the_bundle_c_sent(env):
    """The recompute must reproduce the bundle inside C's logged prompt for this saved run (byte-equal JSON)."""
    from demo import server
    saved = json.loads((REPO / "results/dev/C/inc-12fe5d25ab.json").read_text(encoding="utf-8"))
    _, bundle = server.recompute(REPO / saved["run_path"], saved["config"]["params"])
    logged = json.loads((REPO / "results/prompt_log/inc-12fe5d25ab/C-1.json").read_text(encoding="utf-8"))
    user = json.loads(logged["text"])["contents"][0]["parts"][0]["text"]
    a, b = "EVIDENCE BUNDLE (JSON):\n", "\n\nReturn only the JSON diagnosis."
    assert json.dumps(bundle, indent=1, ensure_ascii=False) == user[user.index(a) + len(a): user.rindex(b)]
    v = make_app().get(f"/demo/incidents/{SAVED_S06}").json()
    assert v["mode"]["label"] == "Saved investigation replay" and v["source"] == "saved"
    assert v["causal"]["inferred"]["root_cause_component"] == saved["diagnosis"]["root_cause_component"]
    assert v["causal"]["topology"]["edges"] and v["causal"]["symptoms"]["onsets"]


def test_mock_run_execution_fields(env):
    v = start(make_app("mock"), "S06-7").json()
    assert v["status"] == "completed" and v["mode"]["label"] == "Mock client (no model)"
    assert v["execution"]["calls_attempted"] == 1 and v["execution"]["http_requests_sent"] == 0   # mock: no network call
    assert v["execution"]["simulated"] is True
    assert v["extra_context_used"] is False and v["alert"] is None and v["causal"]["topology"]["edges"]


# The git-ignored local response cache. DEMO_TEST_CACHE points the tests at another checkout's cache (read-only).
DEMO_CACHE = Path(os.environ.get("DEMO_TEST_CACHE") or REPO / ".pipeline" / "cache")


def loaded_cache_entry(env: Path, key: str) -> tuple[Path, dict]:
    """The cache entry this investigation actually replayed: the cache file whose stored text is exactly the response
    text recorded in the investigation. The local cache is git-ignored and differs between checkouts (an entry can be
    rewritten by a later live call with the same prompt), so tests compare against this entry, never a pinned one."""
    rec = json.loads((env / "state" / "investigations" / f"{key}.json").read_text(encoding="utf-8"))
    text = rec["llm_calls"][0]["response_text"]
    hits = [p for p in DEMO_CACHE.glob("*.json") if json.loads(p.read_text(encoding="utf-8")).get("text") == text]
    assert len(hits) == 1, f"{len(hits)} cache files hold the replayed response"
    return hits[0], json.loads(text)


@pytest.mark.skipif(not any(DEMO_CACHE.glob("d06f0fd0f001*.json")), reason="no local S06 cache entry (git-ignored)")
def test_s06_cache_replay_through_the_real_engine_path_without_a_key(env):
    v = start(make_app("gemini", DEMO_CACHE), "S06-7").json()
    assert v["status"] == "completed" and v["mode"]["label"] == "Cached model response"
    assert v["execution"]["cache_hits"] == 1 and v["execution"]["http_requests_sent"] == 0
    path, answer = loaded_cache_entry(env, v["key"])
    assert path.name.startswith("d06f0fd0f001")                       # the S06 C prompt's cache key
    for k in ("abstain", "root_cause_component", "mechanism", "confidence", "hypotheses", "evidence"):
        assert v["diagnosis"][k] == answer[k], k                       # what the page shows == the entry replayed


def test_cache_miss_without_a_key_fails_and_sends_nothing(env):
    v = start(make_app("gemini", env / "empty_cache"), "S06-7").json()
    assert v["status"] == "failed" and v["mode"]["label"] == "Failed" and v["diagnosis"]["abstain"] is True
    ex = v["execution"]
    assert ex["calls_attempted"] == 1 and ex["responses_received"] == 0 and ex["http_requests_sent"] == 0
    assert ex["failure_kinds"] == ["config"]


def test_alert_fields_mark_extra_context(env):
    c = make_app("mock")
    assert start(c, "S06-7", alert_service="", alert_summary="  ").json()["extra_context_used"] is False
    v = start(c, "S06-7", alert_service="gateway", alert_summary="").json()
    assert v["extra_context_used"] is True and v["alert"] == {"service": "gateway", "summary": ""}
    lst = c.get("/demo/incidents").json()["live"]
    assert sorted(x["extra_context_used"] for x in lst) == [False, True]


def test_mode_labels_require_proof():
    from demo.server import mode_of
    cached = {"responses_received": 1, "cached_responses": 1, "http_requests_sent": 0}
    fresh = {"responses_received": 1, "cached_responses": 0, "http_requests_sent": 1}
    assert mode_of("saved", "ok", "gemini", 0, fresh)["label"] == "Saved investigation replay"
    assert mode_of("live", "completed", "gemini", 0, fresh)["label"] == "Fresh model execution"
    assert mode_of("live", "completed", "gemini", 1, cached)["label"] == "Cached model response"
    assert mode_of("live", "failed", "gemini", 0, {})["label"] == "Failed"
    assert mode_of("live", "completed", "mock", 0, fresh)["label"] == "Mock client (no model)"
    assert mode_of("live", "running", None, None, {})["key"] == "running"
    # not proven -> Unknown execution mode
    unknown = "Unknown execution mode"
    assert mode_of("live", "completed", "gemini", None, fresh)["label"] == unknown            # no cache_hits field
    assert mode_of("live", "completed", "gemini", 1, fresh)["label"] == unknown               # hit claimed, request sent
    assert mode_of("live", "completed", "gemini", 0, {"responses_received": 0})["label"] == unknown
    assert mode_of("live", "completed", "gemini", 1,
                   {"responses_received": 2, "cached_responses": 1, "http_requests_sent": 1})["label"] == unknown


def test_no_live_calls_even_if_a_key_is_in_the_environment(env, monkeypatch):
    from demo.server import demo_settings
    monkeypatch.setenv("GEMINI_API_KEY", "not-a-real-key")
    assert demo_settings().api_key is None
    monkeypatch.setenv("DEMO_ALLOW_LIVE", "1")
    assert demo_settings().api_key == "not-a-real-key"


# ---------------------------------------------------------------- addendum: original routes, direct URLs, launch path

def _original_pipeline_api_routes():
    """Every route of the original pipeline.api app, read from its route table (not a hand-written list)."""
    from pipeline.api import create_app
    out = []
    for r in create_app().router.routes:
        path = getattr(r, "path", None)
        for m in sorted(getattr(r, "methods", None) or []):
            if path and m in ("GET", "POST", "PUT", "DELETE", "PATCH"):
                out.append((m, path.replace("{iid}", "abc123def456").replace("{aid}", "a1")))
    return out


def test_every_original_pipeline_api_route_is_404_on_the_demo_app(env):
    routes = _original_pipeline_api_routes()
    paths = {p for _, p in routes}
    assert {"/", "/runs", "/investigate", "/investigations", "/investigations/abc123def456",
            "/investigations/abc123def456/review", "/investigations/abc123def456/actions/a1/decision"} <= paths
    c = make_app()
    for method, path in routes:
        for body in ({"run": "S06-7"}, {"run": "S11-7", "sync": True}):
            r = c.request(method, path, json=body)
            assert r.status_code == 404, (method, path, r.status_code)


TEST_SPLIT = [f"S{i}-7" for i in range(11, 23)]
RESERVE = [f"S{i}-7" for i in range(23, 29)] + ["S23-1", "S28-3"]
FIXTURES = ["fixture_cascade", "fixture_missing"]


@pytest.mark.parametrize("run", TEST_SPLIT + RESERVE + FIXTURES)
def test_direct_urls_for_test_split_reserve_and_fixtures_are_404(env, run):
    c = make_app()
    assert c.post("/demo/investigate", json={"run": run, "sync": True}).status_code == 404
    for path in (f"/demo/incidents/{run}", f"/demo/incidents/{run}/records/L:gateway:1",
                 f"/demo/incidents/saved-{run}", f"/runs/{run}", f"/investigations/{run}",
                 f"/demo/incidents/..%2F..%2Fbenchmark%2F{run}", f"/demo/incidents/..%2F..%2Ffixtures%2F{run}/records/L:gateway:1",
                 f"/demo/incidents/{SAVED_S06}/records/..%2F..%2F{run}%2Ftelemetry%2Flogs.jsonl",
                 f"/benchmark/{run}/telemetry/logs.jsonl", f"/fixtures/{run}/telemetry/logs.jsonl"):
        assert c.get(path).status_code == 404, path
    for traversal in (f"../benchmark/{run}", f"S06-7/../{run}", f"./{run}", f"{run}/", f"%2e%2e/{run}",
                      "benchmark\\" + run, "..\\..\\fixtures\\" + run):
        assert c.post("/demo/investigate", json={"run": traversal, "sync": True}).status_code == 404, traversal
    # and nothing about these runs leaks into the listing
    assert run not in json.dumps(c.get("/demo/incidents").json())


def test_demo_launches_only_through_demo_server_and_never_imports_pipeline_api():
    import subprocess
    import sys
    code = ("import sys; import demo.server as s; "
            "print('pipeline.api' in sys.modules, s.app.title, "
            "sorted(r.path for r in s.app.router.routes if hasattr(r, 'path')))")
    out = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True, check=True,
                         env={**__import__("os").environ, "PIPELINE_CLIENT": "mock", "PYTHONDONTWRITEBYTECODE": "1"}).stdout
    assert out.startswith("False "), out                        # pipeline.api never imported by the demo
    assert "Incident investigator demo backend" in out
    for p in ("'/runs'", "'/investigate'", "'/investigations'", "'/'"):
        assert p not in out, p
    readme = (REPO / "demo" / "README.md").read_text(encoding="utf-8")
    assert "demo.server:app" in readme and "pipeline.api:app" not in readme


# ---------------------------------------------------------------- fields the mockup needs (from existing routes)

def test_saved_view_carries_bundle_stats_prompt_and_evidence_check(env):
    from demo import server
    from pipeline.bundle import bundle_eids
    from pipeline.collector import load_run
    v = make_app().get(f"/demo/incidents/{SAVED_S06}").json()
    saved = json.loads((REPO / "results/dev/C/inc-12fe5d25ab.json").read_text(encoding="utf-8"))
    _, bundle = server.recompute(REPO / "benchmark/S06-7", saved["config"]["params"])
    assert v["bundle_stats"]["eids"] == len(bundle_eids(bundle, load_run(REPO / "benchmark/S06-7")))
    assert v["prompt"]["version"] == saved["pipeline"]["prompt"]["version"]
    assert v["evidence_check"] == {"cited": 3, "resolve": 3, "unresolved": []}


@pytest.mark.skipif(not any(DEMO_CACHE.glob("d06f0fd0f001*.json")), reason="no local S06 cache entry (git-ignored)")
def test_live_cached_view_carries_the_same_fields(env):
    v = start(make_app("gemini", DEMO_CACHE), "S06-7").json()
    _, answer = loaded_cache_entry(env, v["key"])
    cited = {e["eid"] for e in answer["evidence"]} | {x for h in answer["hypotheses"]
                                                       for r in ("supporting_eids", "contradicting_eids") for x in h.get(r) or []}
    assert v["bundle_stats"]["eids"] > 0 and v["prompt"]["version"]
    assert v["evidence_check"] == {"cited": len(cited), "resolve": len(cited), "unresolved": []}


def test_record_reports_level_and_where_it_is_cited(env):
    c = make_app()
    v = c.get(f"/demo/incidents/{SAVED_S06}").json()
    root_eid = v["diagnosis"]["hypotheses"][0]["supporting_eids"][0]
    r = c.get(f"/demo/incidents/{SAVED_S06}/records/{root_eid}").json()
    assert r["kind"] == "log" and r["level"] == json.loads(r["raw_line"])["level"]
    roles = {(x["where"], x["role"]) for x in r["cited_by"]}
    assert ("hypotheses[0]", "supporting") in roles
    span = v["causal"]["symptoms"]["error_span_chains"][0][0]["eid"]
    rs = c.get(f"/demo/incidents/{SAVED_S06}/records/{span}").json()
    assert rs["kind"] == "span" and rs["span_status"] == json.loads(rs["raw_line"])["status"] and rs["level"] is None


def test_error_count_contrast_equals_an_independent_count_of_the_log_file(env):
    import collections
    counts = collections.Counter()
    for line in (REPO / "benchmark/S06-7/telemetry/logs.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r["level"] in ("ERROR", "CRITICAL"):
            counts[r["service"]] += 1
    v = make_app().get(f"/demo/incidents/{SAVED_S06}").json()
    assert dict(v["causal"]["symptoms"]["error_count_ranking"]) == dict(counts)



# ---------------------------------------------------------------- frontend support

def test_record_timestamp_is_the_raw_lines_own_timestamp(env):
    c = make_app()
    v = c.get(f"/demo/incidents/{SAVED_S06}").json()
    for eid in ["L:payments:43", "L:orders:44", "L:gateway:51"]:
        r = c.get(f"/demo/incidents/{SAVED_S06}/records/{eid}").json()
        assert r["timestamp"] == json.loads(r["raw_line"])["ts"] and r["timestamp"].endswith("Z")
    span = v["causal"]["symptoms"]["error_span_chains"][0][0]["eid"]
    rs = c.get(f"/demo/incidents/{SAVED_S06}/records/{span}").json()
    raw = json.loads(rs["raw_line"])
    assert rs["timestamp"] == raw["start_ts"] and rs["duration_ms"] == raw["duration_ms"]
    metric = next(x["eid"] for o in v["causal"]["symptoms"]["onsets"] for x in o["signals"].values()
                  if (x.get("eid") or "").startswith("M:")) if any(
        (x.get("eid") or "").startswith("M:") for o in v["causal"]["symptoms"]["onsets"] for x in o["signals"].values()) else None
    if metric:
        rm = c.get(f"/demo/incidents/{SAVED_S06}/records/{metric}").json()
        assert rm["timestamp"] == json.loads(rm["raw_line"])["ts"] and rm["level"] is None


def test_evidence_items_are_sourced_from_telemetry_in_time_order(env):
    v = make_app().get(f"/demo/incidents/{SAVED_S06}").json()
    items = v["evidence_items"]
    assert [i["eid"] for i in items] == ["L:payments:43", "L:orders:44", "L:gateway:51"]
    assert [i["timestamp"] for i in items] == sorted(i["timestamp"] for i in items)
    claims = {e["eid"]: e["claim"] for e in v["diagnosis"]["evidence"]}
    for i in items:
        assert i["resolves"] and i["claim"] == claims[i["eid"]] and i["level"] and i["service"]


def test_page_is_served_at_demo_app_and_root_stays_404(env):
    c = make_app()
    r = c.get("/demo/app")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert c.get("/").status_code == 404
