"""Frontend tests: the page's view logic run under Node against REAL demo-server responses for each state, plus
static checks on demo/static/index.html (readability, offline, wording)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from test_demo_server import DEMO_CACHE, REPO, SAVED_S06, make_app, start, env  # noqa: F401  (fixture reuse)

PAGE = REPO / "demo" / "static" / "index.html"
HARNESS = Path(__file__).with_name("view_logic_harness.js")
NODE = shutil.which("node")


def run_logic(samples: dict, tmp_path: Path) -> dict:
    f = tmp_path / "samples.json"
    f.write_text(json.dumps(samples), encoding="utf-8")
    out = subprocess.run([NODE, str(HARNESS), str(PAGE), str(f)], capture_output=True, text=True, encoding="utf-8", check=True)
    return json.loads(out.stdout)


@pytest.fixture
def samples(env, tmp_path):
    """Real API responses for every page state (no key, no live call)."""
    from demo import server
    s = {"empty": None}
    s["replay"] = make_app().get(f"/demo/incidents/{SAVED_S06}").json()
    s["failed"] = start(make_app("gemini", tmp_path / "no_cache"), "S06-7", use_cache=False).json()
    s["mock"] = start(make_app("mock"), "S06-7").json()
    if any(DEMO_CACHE.glob("d06f0fd0f001*.json")):
        s["cached"] = start(make_app("gemini", DEMO_CACHE), "S06-7").json()
    store = server.LiveStore()                  # the exact stub the server writes before a job finishes
    store.save({"id": "0123456789ab", "status": "running", "demo_run": "S06-7", "alert": None,
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    s["loading"] = make_app().get("/demo/incidents/0123456789ab").json()
    return s


@pytest.mark.skipif(NODE is None, reason="node not installed")
def test_every_page_state_is_derived_from_the_backend_record(samples, tmp_path):
    r = run_logic(samples, tmp_path)
    # Empty: nothing selected
    assert r["empty"]["state"] == "empty" and r["empty"]["badge"] is None and r["empty"]["banner"] is None
    # Loading: the server's running stub
    assert r["loading"]["state"] == "loading" and r["loading"]["badge"] == "Investigating…" and r["loading"]["hero"] is None
    # Replay: stored record, no model call this session
    rp = r["replay"]
    assert rp["state"] == "replay" and rp["badge"] == "Saved investigation replay"
    assert "stored record" in rp["banner"] and "No model was called this session" in rp["banner"]
    assert rp["hero"] == "diagnosis" and rp["layers"] == {"dependencies": True, "symptoms": True, "inferred": True}
    assert rp["timelineEids"] == ["L:payments:43", "L:orders:44", "L:gateway:51"] and rp["rootEids"] == ["L:payments:43"]
    assert rp["contrast"] == "ERROR/CRITICAL log counts (shown for contrast, not used for ranking): gateway 54, orders 27, payments 2"
    assert rp["action"] and dict(rp["details"])["Evidence resolves"] == "3 of 3"
    assert '"likelihood":0.98' in rp["heroText"] and '"affected":["gateway","orders"]' in rp["heroText"]
    # Failed: no diagnosis hero, no inferred layer, no action; telemetry layers kept; real call numbers
    f = r["failed"]
    assert f["state"] == "failed" and f["badge"] == "Failed" and f["hero"] == "failed"
    assert f["layers"] == {"dependencies": True, "symptoms": True, "inferred": False}
    assert f["action"] is None and f["timelineTitle"] == "First anomalies (from telemetry)" and f["timelineEids"]
    assert f["calls"] == "Calls attempted 1 · responses received 0 · from cache 0 · HTTP requests sent 0"
    assert "0 model calls completed" not in f["banner"] and "Calls attempted 1" in f["banner"]
    assert f["banner"].startswith("Configuration failure: no API key is set. No model call was made.")   # from failure.kind
    assert f["contrast"].startswith("ERROR/CRITICAL") and f["ranking"].startswith("Time-aware ranking")
    # Mock: its own label, never Fresh
    assert r["mock"]["badge"] == "Mock client (no model)"
    if "cached" in r:                           # Cached: proven by the record (cache hit, 0 HTTP requests)
        c = r["cached"]
        assert c["state"] == "cached" and c["badge"] == "Cached model response"
        assert "no new model call was made" in c["banner"] and c["layers"]["inferred"]
        assert dict(c["details"])["Calls"] == "1 attempted · 1 from cache · 0 HTTP sent"
        assert "Original call latency (not this replay)" in dict(c["details"]) and "Model latency" not in dict(c["details"])


@pytest.mark.skipif(NODE is None, reason="node not installed")
def test_unproven_records_show_unknown_not_cached_or_fresh(samples, tmp_path):
    base = samples["replay"]
    forged = {**base, "source": "live", "mode": {"key": "unknown", "label": "Unknown execution mode"}}
    r = run_logic({"u": forged}, tmp_path)["u"]
    assert r["state"] == "unknown" and r["badge"] == "Unknown execution mode"
    assert "does not prove" in r["banner"]


def test_no_text_smaller_than_13px():
    html = PAGE.read_text(encoding="utf-8")
    sizes = [float(x) for x in re.findall(r"font-size\s*[:=]\s*\"?(\d+(?:\.\d+)?)(?:px)?", html)]
    sizes += [float(x) for x in re.findall(r"font:\s*(?:\d{3}\s+)?(\d+(?:\.\d+)?)px", html)]
    assert sizes and min(sizes) >= 13, sorted(set(sizes))
    assert not re.search(r"font-size\s*:\s*[\d.]+(?:em|rem|%)", html)


def test_page_is_offline_and_uses_the_required_wording():
    html = PAGE.read_text(encoding="utf-8")
    assert not re.search(r"""(?:src|href)\s*=\s*["']https?://""", html) and "@import" not in html
    # never labelled "confidence": the only occurrences are the API field access d.confidence
    assert "Confidence" not in html and html.count("confidence") == html.count("d.confidence") >= 1
    assert "Model-reported likelihood" in html and "not calibrated" in html
    assert "ERROR/CRITICAL log counts" in html and "ERROR log counts" not in html
    assert "Affected upstream callers" in html and "downstream" not in html.lower().replace("downstream of", "")
    assert "Read-only. Suggested actions are shown as dry runs and are never executed." in html
    for gone in ("Record approval", "Record block", "Review log", "Mockup state", "LAYOUT MOCKUP", "placeholder values"):
        assert gone not in html, gone
