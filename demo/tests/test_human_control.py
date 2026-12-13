"""Human control on the demo page: Confirm / Correct / Reject the diagnosis and Approve / Block the suggested dry-run
step. Decisions are only RECORDED (DEMO_STATE_DIR/reviews + decisions.jsonl); nothing is ever executed. Same rules as
pipeline/api.py, which the demo still never imports. No model calls: saved replays and the mock client only."""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from test_demo_server import REPO, SAVED_S06, make_app, start, env  # noqa: F401  (fixture reuse)

SAVED_S10 = "saved-inc-eac16ce2cf"          # results/dev/C/inc-eac16ce2cf.json (run S10-7, dev, abstained)
PAGE = REPO / "demo" / "static" / "index.html"
NODE = shutil.which("node")


def review(c, key, decision, reviewer="Mrinal", **kw):
    return c.post(f"/demo/incidents/{key}/review", json={"decision": decision, "reviewer": reviewer, **kw})


def act(c, key, decision, aid="a1", reviewer="Mrinal", **kw):
    return c.post(f"/demo/incidents/{key}/actions/{aid}/decision", json={"decision": decision, "reviewer": reviewer, **kw})


# ---------------------------------------------------------------- server

def test_saved_view_starts_unreviewed_with_one_proposed_dry_run_step(env):
    v = make_app().get(f"/demo/incidents/{SAVED_S06}").json()
    assert v["reviewable"] is True and v["human_review"] is None and v["decisions"] == []
    assert [a["aid"] for a in v["actions"]] == ["a1"]
    a = v["actions"][0]
    assert a["status"] == "proposed" and a["executed"] is False and a["requires_approval"] is True
    assert a["dry_run_command"] == v["diagnosis"]["proposed_action"]["dry_run_command"]
    assert v["review_options"]["components"] == ["gateway", "orders", "payments", "inventory", "db"]
    assert "resource_exhaustion" in v["review_options"]["mechanisms"]


def test_review_confirm_correct_reject_is_recorded_and_the_latest_counts(env):
    c = make_app()
    r = review(c, SAVED_S06, "confirm", note="matches L:payments:43")
    assert r.status_code == 200 and r.json()["executed"] is False
    hr = r.json()["human_review"]
    assert hr["state"] == "confirmed" and hr["reviewer"] == "Mrinal" and hr["note"] == "matches L:payments:43"
    assert hr["of"] == {"abstain": False, "component": "payments", "mechanism": "process_crash"}
    r = review(c, SAVED_S06, "correct", correction={"component": "gateway", "mechanism": "error_injection"})
    assert r.json()["human_review"]["correction"] == {"component": "gateway", "mechanism": "error_injection"}
    assert review(c, SAVED_S06, "reject", reviewer="Aryan").status_code == 200
    v = c.get(f"/demo/incidents/{SAVED_S06}").json()
    assert v["human_review"]["state"] == "rejected" and v["human_review"]["reviewer"] == "Aryan"
    assert [d["decision"] for d in v["decisions"]] == ["confirm", "correct", "reject"]
    # the diagnosis itself is never changed by a review
    assert v["diagnosis"]["root_cause_component"] == "payments" and v["diagnosis"]["mechanism"] == "process_crash"


def test_review_and_decisions_are_saved_in_the_demo_state_folder_only(env):
    saved = REPO / "results" / "dev" / "C" / "inc-12fe5d25ab.json"
    before = saved.read_bytes()
    c = make_app()
    review(c, SAVED_S06, "confirm")
    act(c, SAVED_S06, "approve")
    state = env / "state"
    data = json.loads((state / "reviews" / f"{SAVED_S06}.json").read_text(encoding="utf-8"))
    assert data["human_review"]["state"] == "confirmed" and data["actions"]["a1"]["status"] == "approved"
    log = [json.loads(x) for x in (state / "decisions.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(e["type"], e["decision"]) for e in log] == [("review", "confirm"), ("action", "approve")]
    assert log[1]["executed"] is False and log[1]["dry_run_command"]
    assert saved.read_bytes() == before                         # the frozen saved result is untouched
    # a new server process (same state folder) shows the same decisions
    assert make_app().get(f"/demo/incidents/{SAVED_S06}").json()["human_review"]["state"] == "confirmed"


@pytest.mark.parametrize("body,code", [
    ({"decision": "confirm", "reviewer": ""}, 422),
    ({"decision": "confirm", "reviewer": "   "}, 422),
    ({"decision": "confirm"}, 422),
    ({"decision": "approve", "reviewer": "M"}, 422),
    ({"decision": "correct", "reviewer": "M"}, 422),
    ({"decision": "correct", "reviewer": "M", "correction": {"component": "gateway"}}, 422),
    ({"decision": "correct", "reviewer": "M", "correction": {"component": "cache", "mechanism": "process_crash"}}, 422),
    ({"decision": "correct", "reviewer": "M", "correction": {"component": "gateway", "mechanism": "oom"}}, 422),
    ({"decision": "confirm", "reviewer": "x" * 81}, 422),
])
def test_review_validation(env, body, code):
    c = make_app()
    assert c.post(f"/demo/incidents/{SAVED_S06}/review", json=body).status_code == code
    assert c.get(f"/demo/incidents/{SAVED_S06}").json()["human_review"] is None


def test_approve_records_only_and_a_step_is_decided_once(env):
    c = make_app()
    r = act(c, SAVED_S06, "approve", note="ok to inspect")
    assert r.status_code == 200
    a = r.json()
    assert a["status"] == "approved" and a["executed"] is False and a["decided_by"] == "Mrinal"
    assert a["execution"].startswith("not executed")
    assert act(c, SAVED_S06, "block").status_code == 409            # same rule as pipeline/api.py
    assert act(c, SAVED_S06, "approve").status_code == 409
    v = c.get(f"/demo/incidents/{SAVED_S06}").json()
    assert v["actions"][0]["status"] == "approved" and v["actions"][0]["executed"] is False


def test_block_is_recorded(env):
    c = make_app()
    a = act(c, SAVED_S10, "block", reviewer="Nirbhay").json()
    assert a["status"] == "blocked" and a["executed"] is False and "execution" not in a


@pytest.mark.parametrize("aid", ["a2", "A1", "a1x", "..", "a", "a1234"])
def test_unknown_action_ids_are_404(env, aid):
    assert act(make_app(), SAVED_S06, "approve", aid=aid).status_code == 404


@pytest.mark.parametrize("key", ["saved-inc-0000000000", "S06-7", "000000000000", "zzzzzzzzzzzz", "saved-../x"])
def test_unknown_keys_are_404_for_review_and_decision(env, key):
    c = make_app()
    assert review(c, key, "confirm").status_code == 404
    assert act(c, key, "approve").status_code == 404


def test_failed_investigation_has_nothing_to_review_or_approve(env):
    c = make_app("gemini", env / "empty_cache")
    v = start(c, "S06-7").json()
    assert v["status"] == "failed"
    assert v["reviewable"] is False and v["actions"] == [] and v["human_review"] is None
    assert review(c, v["key"], "confirm").status_code == 409
    assert act(c, v["key"], "approve").status_code == 404


def test_running_investigation_cannot_be_reviewed(env):
    from demo import server
    server.LiveStore().save({"id": "0123456789ab", "status": "running", "demo_run": "S06-7", "alert": None,
                             "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    c = make_app()
    assert review(c, "0123456789ab", "confirm").status_code == 409
    assert act(c, "0123456789ab", "approve").status_code == 404


def test_abstained_diagnosis_can_be_reviewed_and_its_inspection_step_decided(env):
    c = make_app()
    v = c.get(f"/demo/incidents/{SAVED_S10}").json()
    assert v["diagnosis"]["abstain"] is True and v["reviewable"] is True and len(v["actions"]) == 1
    hr = review(c, SAVED_S10, "confirm", note="inventory has no telemetry").json()["human_review"]
    assert hr["of"] == {"abstain": True, "component": None, "mechanism": None}


def test_mock_live_record_is_reviewable(env):
    c = make_app("mock")
    v = start(c, "S06-7").json()
    assert v["reviewable"] is True and v["actions"] and v["actions"][0]["status"] == "proposed"
    assert review(c, v["key"], "reject").status_code == 200
    assert act(c, v["key"], "block").status_code == 200


def test_no_step_without_a_command():
    from demo.server import proposed_actions
    assert proposed_actions({"proposed_action": {"description": "No action proposed", "dry_run_command": "  "}}) == []
    assert proposed_actions({}) == [] and proposed_actions(None) == []


def test_decisions_never_execute_anything(env, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("something tried to execute a command")
    import os
    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)
    monkeypatch.setattr(os, "system", boom)
    c = make_app()
    assert review(c, SAVED_S06, "confirm").status_code == 200
    assert act(c, SAVED_S06, "approve").status_code == 200


# ---------------------------------------------------------------- page

def page_logic(samples: dict, tmp_path: Path) -> dict:
    f = tmp_path / "hc_samples.json"
    f.write_text(json.dumps(samples), encoding="utf-8")
    js = r"""
const fs = require("fs"), vm = require("vm");
const html = fs.readFileSync(process.argv[1], "utf8");
const ctx = { module: { exports: {} } }; vm.createContext(ctx);
vm.runInContext(html.match(/<script id="view-logic">([\s\S]*?)<\/script>/)[1], ctx);
const VL = ctx.module.exports, out = {};
for (const [k, v] of Object.entries(JSON.parse(fs.readFileSync(process.argv[2], "utf8"))))
  out[k] = { panel: VL.reviewPanel(v), actions: VL.actionDecisions(v), lines: VL.decisionLines(v) };
process.stdout.write(JSON.stringify(out));
"""
    out = subprocess.run([NODE, "-e", js, str(PAGE), str(f)], capture_output=True, text=True, encoding="utf-8", check=True)
    return json.loads(out.stdout)


@pytest.mark.skipif(NODE is None, reason="node not installed")
def test_page_logic_for_every_state(env, tmp_path):
    from demo import server
    c = make_app()
    s = {"empty": None, "fresh": c.get(f"/demo/incidents/{SAVED_S06}").json()}
    review(c, SAVED_S06, "correct", note="n", correction={"component": "gateway", "mechanism": "error_injection"})
    act(c, SAVED_S06, "approve")
    s["decided"] = c.get(f"/demo/incidents/{SAVED_S06}").json()
    s["abstained"] = c.get(f"/demo/incidents/{SAVED_S10}").json()
    s["failed"] = start(make_app("gemini", env / "empty_cache"), "S06-7").json()
    s["mock"] = start(make_app("mock"), "S06-7").json()
    server.LiveStore().save({"id": "0123456789ab", "status": "running", "demo_run": "S06-7", "alert": None,
                             "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    s["running"] = c.get("/demo/incidents/0123456789ab").json()
    o = page_logic(s, tmp_path)

    for k in ("empty", "failed", "running"):
        assert o[k]["panel"] is None and o[k]["actions"] == [], k
    f = o["fresh"]
    assert [b["label"] for b in f["panel"]["buttons"]] == ["Confirm", "Correct", "Reject"]
    assert f["panel"]["subject"] == "payments / process_crash" and f["panel"]["current"] is None
    assert f["actions"][0]["canDecide"] is True and f["actions"][0]["decided"] is None and f["actions"][0]["context"] is None
    d = o["decided"]
    assert d["panel"]["current"].startswith("Corrected to gateway / error_injection by Mrinal at ")
    assert d["actions"][0]["canDecide"] is False and "not executed" in d["actions"][0]["decided"]
    assert len(d["lines"]) == 2 and "(not executed)" in d["lines"][1]
    a = o["abstained"]
    assert [b["label"] for b in a["panel"]["buttons"]] == ["Confirm abstention", "Correct: name the cause", "Reject"]
    assert a["panel"]["subject"] == "the abstention (no root cause named)"
    assert "not a fix" in a["actions"][0]["context"]
    assert o["mock"]["panel"]["subject"].startswith("simulated answer: ")


def test_page_wording_says_decisions_are_recorded_and_nothing_is_executed():
    html = PAGE.read_text(encoding="utf-8")
    for must in ("Human review of the diagnosis", "recorded only", "Approve (record only)", "Block",
                 "This demo never runs the command, even when it is approved.", "Nothing was executed.",
                 "/review", "/decision"):
        assert must in html, must
    for never in ("Execute", "Run command", "Apply fix", "Record approval", "Record block", "Review log"):
        assert never not in html, never
