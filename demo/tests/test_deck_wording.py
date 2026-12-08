"""Wording on the page that the deck and demo/REHEARSAL.md quote: hypothesis plural, mock call numbers, the latency
label on cached replays, and the S10 rehearsal line checked against the cache entry the demo actually replays.
No model calls: mock client, or cache replay with no key."""
from __future__ import annotations

import json
import re

import pytest

from test_demo_server import DEMO_CACHE, REPO, make_app, start, loaded_cache_entry, env  # noqa: F401  (fixture reuse)
from test_frontend import NODE, PAGE, run_logic

needs_node = pytest.mark.skipif(NODE is None, reason="node not installed")
REHEARSAL = REPO / "demo" / "REHEARSAL.md"
S05_CACHE, S10_CACHE = "2042bafe", "7f2990a2f74e"            # the S05 and S10 C prompts' cache keys


def rehearsal_row(minute: str) -> str:
    rows = [ln for ln in REHEARSAL.read_text(encoding="utf-8").splitlines() if ln.startswith(f"| {minute} |")]
    assert len(rows) == 1, minute
    return rows[0]


# ---------------------------------------------------------------- hypothesis plural

def test_page_never_builds_hypothesises():
    html = PAGE.read_text(encoding="utf-8")
    assert "hypothesises" not in html
    assert not re.search(r"hypothes(?:is)?\$\{", html), "pluralisation must go through VL.hypCount"
    assert html.count("VL.hypCount(h.nHyp)") == 2                # diagnosis chip and abstention chip


@needs_node
def test_hypothesis_chip_is_singular_for_one_and_plural_otherwise(env, tmp_path):
    v = start(make_app("mock"), "S06-7").json()
    two = json.loads(json.dumps(v))
    two["diagnosis"]["hypotheses"] = two["diagnosis"]["hypotheses"] * 2
    r = run_logic({"one": v, "two": two}, tmp_path)
    assert r["one"]["hypChip"] == "1 hypothesis" and r["two"]["hypChip"] == "2 hypotheses"


# ---------------------------------------------------------------- mock: simulated, no HTTP

def test_mock_record_reports_zero_http_requests(env):
    ex = start(make_app("mock"), "S06-7").json()["execution"]
    assert ex["http_requests_sent"] == 0 and ex["simulated"] is True and ex["calls_attempted"] == 1


@needs_node
def test_mock_run_details_say_simulated_and_zero_http(env, tmp_path):
    m = run_logic({"m": start(make_app("mock"), "S06-7").json()}, tmp_path)["m"]
    details = dict(m["details"])
    assert details["Calls (simulated)"] == "1 simulated · 0 HTTP requests sent (mock client, no network call)"
    assert "Calls" not in details and not any("HTTP sent" in str(x) for x in details.values())
    assert "Latency (simulated, not real)" in details and "Original call latency (not this replay)" not in details
    assert m["labels"]["eyebrow"] == "Simulated result. No model was called."      # SIMULATED label still shown
    assert m["badge"] == "Mock client (no model)"


# ---------------------------------------------------------------- cached replays: latency is the original call's

@needs_node
@pytest.mark.skipif(not any(DEMO_CACHE.glob(f"{S05_CACHE}*.json")), reason="no local S05 cache entry (git-ignored)")
def test_cached_replay_labels_latency_as_the_original_call(env, tmp_path):
    v = start(make_app("gemini", DEMO_CACHE), "S05-7").json()
    assert v["mode"]["label"] == "Cached model response"
    r = run_logic({"c": v}, tmp_path)["c"]
    details = dict(r["details"])
    assert "Original call latency (not this replay)" in details and "Model latency" not in details
    assert details["Calls"] == "1 attempted · 1 from cache · 0 HTTP sent"
    n = len(v["diagnosis"]["hypotheses"])
    assert r["hypChip"] == ("1 hypothesis" if n == 1 else f"{n} hypotheses")


# ---------------------------------------------------------------- REHEARSAL.md S05 / S10 lines vs the replayed cache

@needs_node
@pytest.mark.skipif(not any(DEMO_CACHE.glob(f"{S10_CACHE}*.json")), reason="no local S10 cache entry (git-ignored)")
def test_s10_rehearsal_line_matches_the_replayed_cache_entry(env, tmp_path):
    v = start(make_app("gemini", DEMO_CACHE), "S10-7").json()
    path, raw = loaded_cache_entry(env, v["key"])
    assert path.name.startswith(S10_CACHE)
    hyps = [(h["component"], h["mechanism"], h["likelihood"]) for h in raw["hypotheses"]]
    gates = v["verifier"]["gates_fired"]
    if not (raw["abstain"] is False and hyps == [("inventory", "process_crash", 0.9)]):
        pytest.skip(f"this checkout's S10 cache entry is not the 7 Dec one REHEARSAL.md describes: {hyps}")
    # what the page shows for this entry
    assert v["diagnosis"]["abstain"] is True and gates == ["insufficient_evidence"]
    r = run_logic({"s10": v}, tmp_path)["s10"]
    assert r["outcome"] == "abstained" and r["hypChip"] == "1 hypothesis"
    assert ("note: the model's top cause (inventory) differs from the time-aware ranking's top suspect (orders)"
            in v["diagnosis"]["uncertainties"])
    # what the rehearsal says about it
    row = rehearsal_row("1:35")
    assert "two equally likely" not in row and "gates that fired" not in row
    for want in ("did not abstain", "one hypothesis", "inventory / `process_crash` at likelihood 0.9",
                 "`insufficient_evidence` gate fired, the only gate that fired",
                 "the model's top cause, inventory, differs from the time-aware ranking's top suspect, orders"):
        assert want in row, want


@pytest.mark.skipif(not any(DEMO_CACHE.glob(f"{S05_CACHE}*.json")), reason="no local S05 cache entry (git-ignored)")
def test_s05_rehearsal_line_matches_the_replayed_cache_entry(env):
    v = start(make_app("gemini", DEMO_CACHE), "S05-7").json()
    d = v["diagnosis"]
    hyps = [(h["component"], h["mechanism"], h["likelihood"]) for h in d["hypotheses"]]
    if len(hyps) != 2:
        pytest.skip(f"this checkout's S05 cache entry is not the 7 Dec one REHEARSAL.md describes: {hyps}")
    row = rehearsal_row("1:15")
    assert (d["root_cause_component"], d["mechanism"]) == ("orders", "error_injection") and d["confidence"] == 0.9
    assert hyps[1][:2] == ("orders", "bad_config_value") and hyps[1][2] == 0.1
    for want in ("**orders**, `error_injection`, likelihood 0.90", "2 hypotheses", "orders / `bad_config_value` at 0.1",
                 "5 of 5 IDs resolve"):
        assert want in row, want
    assert v["evidence_check"]["resolve"] == v["evidence_check"]["cited"] == 5


def test_rehearsal_says_to_read_it_against_the_screen():
    text = REHEARSAL.read_text(encoding="utf-8")
    assert "rewritten on 7 Dec (the final-run window)" in text and "read this script against what is on screen" in text
    assert "two equally likely hypotheses" not in text
