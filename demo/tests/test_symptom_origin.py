"""Symptom vs origin panel: VL.symptomOrigin run under Node against real demo-server records (saved dev replays, cache
replays, the mock client) and synthetic edge cases, plus the panel wording and how it is rendered.
No model calls: saved records, mock client, or cache replay with no key."""
from __future__ import annotations

import copy
import json
import re

import pytest

from test_demo_server import DEMO_CACHE, make_app, start, env  # noqa: F401  (fixture reuse)
from test_frontend import NODE, PAGE, run_logic

pytestmark = pytest.mark.skipif(NODE is None, reason="node not installed")
TEMPLATE = ("Most ERROR/CRITICAL log lines in captured incident telemetry: {noisiest} ({count_lines}). Model-inferred origin: "
            "{origin} ({origin_lines}). First recorded {origin} anomaly: {onset} UTC ({eid}). Timing is evidence, not proof "
            "of causation.")
ZERO_NOTE = (" 0 means no matching ERROR/CRITICAL log lines in the captured telemetry under this counting definition; "
             "it does not mean the component was healthy.")


def lines(n: int) -> str:
    return f"{n} line" if n == 1 else f"{n} lines"


def fill(val: dict) -> str:
    return TEMPLATE.format(**val, count_lines=lines(val["count"]), origin_lines=lines(val["originCount"]))


def expected(val: dict) -> str:
    return fill(val) + (ZERO_NOTE if val["originCount"] == 0 else "")


def saved(run: str) -> dict:
    c = make_app()
    key = next(s["key"] for s in c.get("/demo/incidents").json()["saved"] if s["run"] == run)
    return c.get(f"/demo/incidents/{key}").json()


def so(views: dict, tmp_path) -> dict:
    return {k: (r["symptomOrigin"], r["symptomOriginText"]) for k, r in run_logic(views, tmp_path).items()}


# ---------------------------------------------------------------- shown, with the exact record values

def test_shown_for_s06_and_s05_with_exact_values(env, tmp_path):
    r = so({"S06": saved("S06-7"), "S05": saved("S05-7")}, tmp_path)
    assert r["S06"][0] == {"noisiest": "gateway", "count": 54, "origin": "payments", "originCount": 2,
                           "onset": "19:47:38.044", "eid": "L:payments:43"}
    assert r["S05"][0] == {"noisiest": "gateway", "count": 44, "origin": "orders", "originCount": 22,
                           "onset": "19:46:12.273", "eid": "S:17873b4b600a"}
    for name, (val, text) in r.items():
        assert text == fill(val) and ZERO_NOTE.strip() not in text, name


def test_origin_with_no_error_lines_shows_zero(env, tmp_path):
    val, text = so({"S02": saved("S02-7")}, tmp_path)["S02"]
    assert val["origin"] == "db" and val["originCount"] == 0 and val["noisiest"] == "inventory"
    assert text == expected(val)
    assert "inventory (57 lines). Model-inferred origin: db (0 lines). First recorded db anomaly:" in text


def test_a_count_of_one_is_singular(env, tmp_path):
    val, text = so({"S03": saved("S03-7")}, tmp_path)["S03"]
    assert (val["noisiest"], val["count"], val["origin"], val["originCount"]) == ("inventory", 63, "db", 1)
    assert text == expected(val)
    assert "inventory (63 lines). Model-inferred origin: db (1 line). First recorded db anomaly:" in text
    assert "1 lines" not in text


def test_zero_count_wording_does_not_imply_the_component_was_healthy(env, tmp_path):
    text = so({"S02": saved("S02-7")}, tmp_path)["S02"][1]
    assert text.endswith("Timing is evidence, not proof of causation." + ZERO_NOTE)
    assert "it does not mean the component was healthy" in text
    low = text.lower()
    for implied in ("no errors", "was healthy.", "is healthy", "no problems", "error-free", "clean"):
        assert implied not in low.replace("it does not mean the component was healthy.", ""), implied


def test_onset_printed_as_utc_is_the_raw_records_utc_timestamp(env, tmp_path):
    """The panel prints "UTC": the onset must equal the cited raw record's own timestamp, which carries a Z suffix."""
    c = make_app()
    for run in ("S06-7", "S05-7", "S02-7"):
        v = saved(run)
        val, text = so({"v": v}, tmp_path)["v"]
        rec = c.get(f"/demo/incidents/{v['key']}/records/{val['eid']}").json()
        assert rec["timestamp"].endswith("Z"), (run, rec["timestamp"])
        assert rec["timestamp"][11:23] == val["onset"], (run, rec["timestamp"], val["onset"])
        assert f"{val['onset']} UTC ({val['eid']})" in text


@pytest.mark.skipif(not any(DEMO_CACHE.glob("d06f0fd0f001*.json")) or not any(DEMO_CACHE.glob("2042bafe*.json")),
                    reason="no local S06/S05 cache entries (git-ignored)")
def test_shown_for_cache_replays_with_the_same_values(env, tmp_path):
    c = make_app("gemini", DEMO_CACHE)
    views = {run: start(c, run).json() for run in ("S06-7", "S05-7")}
    assert all(v["mode"]["label"] == "Cached model response" for v in views.values())
    r = so(views, tmp_path)
    assert (r["S06-7"][0]["noisiest"], r["S06-7"][0]["count"], r["S06-7"][0]["origin"], r["S06-7"][0]["originCount"],
            r["S06-7"][0]["onset"], r["S06-7"][0]["eid"]) == ("gateway", 54, "payments", 2, "19:47:38.044", "L:payments:43")
    assert (r["S05-7"][0]["noisiest"], r["S05-7"][0]["count"], r["S05-7"][0]["origin"], r["S05-7"][0]["originCount"]) == \
        ("gateway", 44, "orders", 22)


# ---------------------------------------------------------------- hidden for real records

def test_hidden_when_the_diagnosis_names_the_noisiest_component(env, tmp_path):
    views = {"S04": saved("S04-7"), "S07": saved("S07-7")}
    for name, v in views.items():          # the premise: the named origin is the top ERROR/CRITICAL count
        top = max(v["causal"]["symptoms"]["error_count_ranking"], key=lambda r: r[1])[0]
        assert v["diagnosis"]["root_cause_component"] == top, name
    assert so(views, tmp_path) == {"S04": (None, None), "S07": (None, None)}


def test_hidden_when_abstained(env, tmp_path):
    v = saved("S10-7")
    assert v["diagnosis"]["abstain"] is True
    assert so({"S10": v}, tmp_path)["S10"] == (None, None)


def test_hidden_when_the_origin_onset_has_no_evidence_id(env, tmp_path):
    v = saved("S09-7")
    origin = v["diagnosis"]["root_cause_component"]
    assert [o["eid"] for o in v["causal"]["symptoms"]["onsets"] if o["service"] == origin] == [None]
    assert so({"S09": v}, tmp_path)["S09"] == (None, None)


def test_hidden_for_a_mock_run_and_mock_labels_are_unchanged(env, tmp_path):
    v = start(make_app("mock"), "S06-7").json()
    r = run_logic({"m": v}, tmp_path)["m"]
    assert r["symptomOrigin"] is None and r["symptomOriginText"] is None
    assert r["badge"] == "Mock client (no model)"
    assert r["labels"]["eyebrow"] == "Simulated result. No model was called."
    # the same record with only the mock marker removed would show the panel: the mock check is what hides it
    real = copy.deepcopy(v)
    real["mode"] = {"key": "cached", "label": "Cached model response"}
    assert run_logic({"r": real}, tmp_path)["r"]["symptomOrigin"] is not None


# ---------------------------------------------------------------- hidden for synthetic edge cases

def edge_cases(base: dict) -> dict:
    out = {}
    v = copy.deepcopy(base); v["diagnosis"] = None; out["no diagnosis"] = v
    v = copy.deepcopy(base); v["status"] = "failed"; v["mode"] = {"key": "failed", "label": "Failed"}; out["failed run"] = v
    v = copy.deepcopy(base); v["status"] = "running"; out["not completed"] = v
    v = copy.deepcopy(base); v.pop("causal"); out["no causal"] = v
    v = copy.deepcopy(base); v["causal"]["symptoms"] = None; out["no symptoms"] = v
    v = copy.deepcopy(base); v["causal"]["symptoms"]["error_count_ranking"] = []; out["empty ranking"] = v
    v = copy.deepcopy(base); v["causal"]["symptoms"]["error_count_ranking"] = [["gateway", 54], ["orders", 54], ["payments", 2]]
    out["tie at the top"] = v
    v = copy.deepcopy(base)
    v["causal"]["symptoms"]["onsets"] = [o for o in v["causal"]["symptoms"]["onsets"] if o["service"] != "payments"]
    out["origin without onset"] = v
    return out


def test_hidden_for_synthetic_edge_cases(env, tmp_path):
    base = saved("S06-7")
    assert so({"base": base}, tmp_path)["base"][0] is not None       # the unmodified record shows the panel
    r = so(edge_cases(base), tmp_path)
    assert r == {k: (None, None) for k in r}, {k: x for k, x in r.items() if x != (None, None)}


def test_origin_is_the_diagnosis_component_not_the_ranking_order(env, tmp_path):
    v = copy.deepcopy(saved("S06-7"))
    v["causal"]["symptoms"]["error_count_ranking"] = [["payments", 2], ["orders", 27], ["gateway", 54]]   # unsorted
    v["diagnosis"]["root_cause_component"] = "orders"                # the hero now names orders
    val, _ = so({"v": v}, tmp_path)["v"]
    assert val == {"noisiest": "gateway", "count": 54, "origin": "orders", "originCount": 27,
                   "onset": "19:47:39.919", "eid": "L:orders:44"}
    hero = run_logic({"v": v}, tmp_path)["v"]["heroText"]
    assert json.loads(hero)["component"] == val["origin"]


# ---------------------------------------------------------------- wording and rendering

def test_panel_wording_states_facts_only(env, tmp_path):
    text = so({"S06": saved("S06-7")}, tmp_path)["S06"][1]
    assert text == ("Most ERROR/CRITICAL log lines in captured incident telemetry: gateway (54 lines). Model-inferred origin: "
                    "payments (2 lines). First recorded payments anomaly: 19:47:38.044 UTC (L:payments:43). Timing is evidence, "
                    "not proof of causation.")
    assert "ERROR/CRITICAL" in text and "ERROR log counts" not in text and "Model-inferred" in text
    low = text.lower()
    for banned in ("parity", "proves", "proven", "proved", "confirmed", "root cause is", "the cause is", "true origin",
                   "actual origin", "always", "never", "fails", "wrong", "misleading", "better", "accuracy", "accurate",
                   "faster", "outperform", "baseline", "first anomaly is the origin", "therefore"):
        assert banned not in low, banned


def test_panel_is_rendered_with_textcontent_below_the_hero():
    html = PAGE.read_text(encoding="utf-8")
    fn = re.search(r"function renderSymptomOrigin\(v\) \{(.*?)\n\}\n", html, re.S).group(1)
    assert "textContent" in fn and "innerHTML" not in fn and "insertAdjacentHTML" not in fn
    # a hidden full-width card, the next sibling of the hero section (outside it)
    assert re.search(r'<section class="card c-hero" id="hero"></section>\s*'
                     r'<section class="card c-so" id="symOrigin"[^>]*\shidden>', html)
    assert ".c-so{grid-column:1/-1;grid-row:2;" in html
    assert re.search(r"renderHero\(v\); renderSymptomOrigin\(v\);", html)
