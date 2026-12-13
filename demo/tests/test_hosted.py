"""DEMO_HOSTED=1 (public hosted copy): saved replays only, no key ever used, investigate and generate refused,
review / approve / block validated but never stored and never carrying a visitor-typed name or note."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from test_demo_server import REPO, SAVED_S06, make_app, env  # noqa: F401  (fixture reuse)

NOTE = "Hosted copy: saved results only. Run locally for live investigation."
PAGE = REPO / "demo" / "static" / "index.html"


@pytest.fixture
def hosted(env, monkeypatch):
    monkeypatch.setenv("DEMO_HOSTED", "1")
    return env


def test_listing_says_hosted_and_offers_nothing_to_start(hosted):
    d = make_app("gemini").get("/demo/incidents").json()
    assert d["server"]["hosted"] is True and d["server"]["hosted_note"] == NOTE
    assert d["server"]["live_calls_possible"] is False and d["startable"] == [] and d["saved"]


def test_no_key_is_ever_usable_even_if_set(hosted, monkeypatch):
    monkeypatch.setenv("DEMO_ALLOW_LIVE", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "not-a-real-key")
    from demo import server
    assert server.demo_settings().api_key is None
    assert make_app("gemini").get("/demo/incidents").json()["server"]["live_calls_possible"] is False


@pytest.mark.parametrize("body", [{"run": "S06-7", "sync": True}, {"run": "S06-7", "use_cache": False, "confirm_live": True}])
def test_investigate_is_refused(hosted, body):
    r = make_app("gemini").post("/demo/investigate", json=body)
    assert r.status_code == 403 and r.json()["detail"] == NOTE


def test_generate_is_refused(hosted):
    r = make_app("gemini").post("/demo/generate", json={"component": "payments", "mechanism": "latency_injection"})
    assert r.status_code == 403 and r.json()["detail"] == NOTE


def test_saved_replay_record_and_benchmark_work(hosted):
    c = make_app("gemini")
    v = c.get(f"/demo/incidents/{SAVED_S06}").json()
    assert v["mode"]["key"] == "saved" and v["diagnosis"]["root_cause_component"] == "payments"
    r = c.get(f"/demo/incidents/{SAVED_S06}/records/L:payments:43")
    assert r.status_code == 200 and r.json()["line"] == 43
    assert c.get("/demo/benchmark").status_code == 200 and c.get("/demo/app").status_code == 200


def test_review_and_decision_are_validated_but_never_stored_and_carry_no_typed_text(hosted):
    c = make_app("gemini")
    r = c.post(f"/demo/incidents/{SAVED_S06}/review", json={"decision": "confirm", "reviewer": "Visitor Name",
                                                            "note": "secret visitor note"})
    assert r.status_code == 200
    j = r.json()
    assert j["stored"] is False and j["human_review"]["reviewer"] == "this browser" and j["human_review"]["note"] == ""
    assert "Visitor Name" not in r.text and "secret visitor note" not in r.text
    a = c.post(f"/demo/incidents/{SAVED_S06}/actions/a1/decision", json={"decision": "approve", "note": "x y z"})
    assert a.status_code == 200 and a.json()["status"] == "approved" and a.json()["executed"] is False
    assert a.json()["stored"] is False and "x y z" not in a.text
    assert c.post(f"/demo/incidents/{SAVED_S06}/review", json={"decision": "correct"}).status_code == 422
    assert c.post(f"/demo/incidents/{SAVED_S06}/actions/a9/decision", json={"decision": "approve"}).status_code == 404
    v = c.get(f"/demo/incidents/{SAVED_S06}").json()          # the shared server state stays empty
    assert v["human_review"] is None and v["decisions"] == [] and v["actions"][0]["status"] == "proposed"
    state = hosted / "state"
    assert not (state / "reviews").exists() and not (state / "decisions.jsonl").exists()


def test_local_mode_still_requires_a_reviewer_name(env):
    c = make_app()
    assert c.post(f"/demo/incidents/{SAVED_S06}/review", json={"decision": "confirm"}).status_code == 422
    assert c.post(f"/demo/incidents/{SAVED_S06}/actions/a1/decision", json={"decision": "approve"}).status_code == 422
    assert make_app().get("/demo/incidents").json()["server"] == {"client": "mock", "live_calls_possible": False}


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_page_overlays_this_tabs_decisions(hosted, tmp_path):
    c = make_app("gemini")
    v = c.get(f"/demo/incidents/{SAVED_S06}").json()
    rv = c.post(f"/demo/incidents/{SAVED_S06}/review", json={"decision": "confirm"}).json()
    act = c.post(f"/demo/incidents/{SAVED_S06}/actions/a1/decision", json={"decision": "block"}).json()
    local = {"human_review": rv["human_review"], "actions": {"a1": {k: act[k] for k in ("status", "executed", "decided_by", "decided_at", "note")}},
             "decisions": [rv["entry"], act["entry"]]}
    f = tmp_path / "s.json"
    f.write_text(json.dumps({"v": v, "local": local}), encoding="utf-8")
    js = r"""
const fs = require("fs"), vm = require("vm");
const html = fs.readFileSync(process.argv[1], "utf8");
const ctx = { module: { exports: {} } }; vm.createContext(ctx);
vm.runInContext(html.match(/<script id="view-logic">([\s\S]*?)<\/script>/)[1], ctx);
const VL = ctx.module.exports, s = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const w = VL.withLocalDecisions(s.v, s.local);
process.stdout.write(JSON.stringify({ panel: VL.reviewPanel(w), acts: VL.actionDecisions(w), lines: VL.decisionLines(w),
  untouched: VL.reviewPanel(VL.withLocalDecisions(s.v, null)) }));
"""
    o = json.loads(subprocess.run(["node", "-e", js, str(PAGE), str(f)], capture_output=True, text=True,
                                  encoding="utf-8", check=True).stdout)
    assert o["panel"]["current"].startswith("Confirmed by this browser at ")
    assert o["acts"][0]["decided"].startswith("Blocked by this browser") and o["acts"][0]["canDecide"] is False
    assert len(o["lines"]) == 2 and o["untouched"]["current"] is None


def test_page_has_the_hosted_note_wiring():
    html = PAGE.read_text(encoding="utf-8")
    for must in ("hostedBanner", "hosted_note", "withLocalDecisions", "sessionStorage", "body.hosted"):
        assert must in html, must


def test_hosted_page_does_not_claim_reviews_are_kept():
    html = PAGE.read_text(encoding="utf-8")
    assert 'isHosted() ? "" : `<br><span class="hint">You can review again; the latest review counts and every review is kept.</span>`' in html
