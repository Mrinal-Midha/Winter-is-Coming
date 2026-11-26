"""C0 derived from C's own investigation record, saved repair records, and the paired "Verifier effect"
figures (offline, mock client)."""
from __future__ import annotations

import json

import pytest

from eval_helpers import CASCADE, MISSING, confident, run
from pipeline.mock_client import MockClient

from eval.baselines import run_method
from eval.common import DEFAULT_METHODS, REPO
from eval.report import (CHANGE_CLASSES, aggregate, classify_change, mcnemar_exact, paired_diff, render_summary,
                         render_verifier_effect, verifier_effect)
from eval.run import repairs_dir
from eval.scoring.evidence import eid_index
from eval.scoring.scorer import score_all
from eval.scoring.truth import load_scenarios

SCEN = load_scenarios()
IDX = lambda r: eid_index(REPO / r["run_path"])


def _ve(recs):
    rows = score_all(list(recs), SCEN, IDX)
    return verifier_effect(list(recs), rows, IDX)["fixture"], rows


# ---------------------------------------------------------------- C0 = C's first output, no extra call

def test_c0_is_in_every_standard_and_final_run():
    assert "C0" in DEFAULT_METHODS


def test_c0_is_cs_first_raw_output_from_the_same_investigation(tmp_path):
    recs = run(CASCADE, ["C", "C0"], tmp_path, client=MockClient(["invented_eids", "ok"]))
    c, c0 = recs["C"], recs["C0"]
    first = c["pipeline"]["llm_calls"][0]
    assert c0["derived_from"] == "C" and c0["incident_id"] == c["incident_id"] and c0["status"] == "ok"
    parsed = json.loads(first["response_text"])
    for k in ("abstain", "root_cause_component", "mechanism", "hypotheses", "evidence"):
        assert c0["diagnosis"][k] == parsed[k], k                         # unchanged model output
    assert c0["usage"]["calls"] == 1 and c0["usage"]["input_tokens"] == first["input_tokens"]
    assert c["usage"]["calls"] == 2                                         # C's calls include the first one
    prompts = sorted(p.name for p in (tmp_path / "prompt_log").rglob("*.json"))
    assert prompts == ["C-1.json", "C-2.json"]                              # no separate C0 call or prompt


def test_c0_invalid_first_output_is_an_invalid_output_failure(tmp_path):
    recs = run(CASCADE, ["C", "C0"], tmp_path, client=MockClient(["invalid_json", "ok"]))
    assert recs["C"]["status"] == "ok"                                       # C repaired it
    assert recs["C0"]["status"] == "invalid_output" and recs["C0"]["failure"]["kind"] == "invalid_json"


def test_c0_schema_invalid_first_output_is_an_invalid_output_failure(tmp_path):
    recs = run(CASCADE, ["C", "C0"], tmp_path, client=MockClient([{"output": {"abstain": False}}, "ok"]))
    assert recs["C0"]["status"] == "invalid_output" and recs["C0"]["failure"]["kind"] == "schema"


def test_c0_api_failure_follows_cs_first_call(tmp_path):
    recs = run(CASCADE, ["C", "C0"], tmp_path, client=MockClient(["429"]))
    assert recs["C"]["status"] == recs["C0"]["status"] == "api_failure"
    assert recs["C0"]["usage"]["http_429"] >= 1


def test_asking_for_c0_alone_still_runs_and_records_c(tmp_path):
    recs = run(CASCADE, ["C0"], tmp_path, client=MockClient(["ok"]))
    assert set(recs) == {"C", "C0"}


def test_c0_has_no_call_path_of_its_own(tmp_path):
    with pytest.raises(ValueError, match="derived"):
        run_method("C0", tmp_path, "inc-x", None)


# ---------------------------------------------------------------- repair records

def test_repaired_incident_is_saved_in_full(tmp_path):
    rec = run(CASCADE, ["C"], tmp_path, client=MockClient(["invented_eids", "ok"]))["C"]
    d = repairs_dir(tmp_path / "results") / rec["incident_id"]
    assert sorted(p.name for p in d.iterdir()) == ["1_original_output.json", "2_verifier_rejection.json",
                                                    "3_repair_call_2.json", "4_final_output.json"]
    assert "99999" in json.loads((d / "1_original_output.json").read_text(encoding="utf-8"))["response_text"]
    rej = json.loads((d / "2_verifier_rejection.json").read_text(encoding="utf-8"))
    assert rej["first_pass_violations"] and rej["repaired"] is True
    rep = json.loads((d / "3_repair_call_2.json").read_text(encoding="utf-8"))
    assert rep["prompt_log_record"]["call_index"] == 2
    fin = json.loads((d / "4_final_output.json").read_text(encoding="utf-8"))
    assert fin["diagnosis"] == rec["diagnosis"] and fin["client"] == "mock"
    assert d.relative_to(tmp_path).parts[0] == "repairs"                     # not under .pipeline/


def test_no_repair_folder_without_a_repair_call(tmp_path):
    rec = run(CASCADE, ["C"], tmp_path, client=MockClient(["ok"]))["C"]
    assert not (repairs_dir(tmp_path / "results") / rec["incident_id"]).exists()


# ---------------------------------------------------------------- change classes

ANS = confident()
ABST = {**confident(), "abstain": True, "abstain_reason": "x", "root_cause_component": None, "mechanism": None}


@pytest.mark.parametrize("c0,c,repaired,gates,expected", [
    (ANS, ANS, False, [], (None, "")),
    (ANS, confident(eids=("M:payments:p95_latency_ms:26", "L:payments:8")), True, [], ("a", "verifier repair")),
    (ANS, {**ANS, "confidence": 0.1}, True, [], (None, "")),            # same answer, same citations
    (ANS, {**ANS, "root_cause_component": "orders"}, True, [], ("b", "verifier repair")),
    (ANS, {**ANS, "mechanism": "error_injection"}, False, [], ("b", "verifier post-processing (no repair call, no gate)")),
    (ABST, ANS, True, [], ("b", "verifier repair")),
    (ANS, ABST, False, ["ambiguity_margin"], ("c", "abstention gate")),
    (ANS, ABST, True, ["insufficient_evidence"], ("c", "verifier repair + abstention gate")),
    (ANS, ABST, True, [], ("d", "verifier repair")),
])
def test_classify_change(c0, c, repaired, gates, expected):
    assert classify_change(c0, c, repaired, gates) == expected


def test_class_a_evidence_only_change_after_repair(tmp_path):
    recs = run(CASCADE, ["C", "C0"], tmp_path, client=MockClient(["invented_eids", "ok"]))
    ve, _ = _ve(recs.values())
    c = ve["c"]
    assert c["comparable"] == 1 and c["classes"] == {"a": 1, "b": 0, "c": 0, "d": 0}
    assert c["causes"]["a"] == {"verifier repair": 1}
    assert ve["citations"]["C"]["before"] == (1, 1) and ve["citations"]["C"]["after"] == (0, 1)
    assert ve["citations"]["C0"]["before"] == ve["citations"]["C0"]["after"] == (1, 1)


def test_class_b_component_change_after_repair_and_paired_accuracy(tmp_path):
    wrong = confident("orders", "latency_injection", ("L:orders:99999",))
    recs = run(CASCADE, ["C", "C0"], tmp_path, client=MockClient([{"output": wrong}, "ok"]))
    ve, _ = _ve(recs.values())
    assert ve["c"]["classes"]["b"] == 1 and ve["c"]["causes"]["b"] == {"verifier repair": 1}
    acc = ve["accuracy"]["diagnosable"]
    assert (acc["n"], acc["C"], acc["C0"], acc["c_only"], acc["c0_only"]) == (1, 1, 0, 1, 0)
    assert acc["mcnemar_p"] == 1.0 and acc["diff"][0] == 1.0


def test_class_c_flip_to_abstention_by_gate_names_the_gate(tmp_path):
    recs = run(MISSING, ["C", "C0"], tmp_path, client=MockClient([{"output": confident()}] * 2))
    ve, _ = _ve(recs.values())
    c = ve["c"]
    assert c["classes"]["c"] == 1 and c["changed"] == 1
    assert c["causes"]["c"] == {"verifier repair + abstention gate": 1}
    assert "insufficient_evidence" in c["gates_in_c"]
    acc = ve["accuracy"]["all classes"]
    assert acc["c_only"] == 1 and acc["c0_only"] == 0                      # C abstains (right), C0 answers (wrong)


def test_failed_or_invalid_pairs_are_not_comparable_but_stay_in_accuracy(tmp_path):
    recs = run(CASCADE, ["C", "C0"], tmp_path, client=MockClient(["invalid_json", "ok"]))
    ve, _ = _ve(recs.values())
    assert ve["c"]["comparable"] == 0 and ve["c"]["c0_invalid_c_ok"] == 1
    acc = ve["accuracy"]["diagnosable"]
    assert acc["n"] == 1 and acc["c_only"] == 1                            # the failure is wrong, in the denominator


def test_extra_cost_of_verification_is_c_minus_its_first_call(tmp_path):
    recs = run(CASCADE, ["C", "C0"], tmp_path, client=MockClient(["invented_eids", "ok"]))
    ve, _ = _ve(recs.values())
    cost = ve["cost"]
    assert cost["C"]["calls"] - cost["C0"]["calls"] == 1 == cost["repair_calls_only"]["calls"]
    assert cost["C"]["input_tokens"] - cost["C0"]["input_tokens"] == cost["repair_calls_only"]["input_tokens"]


# ---------------------------------------------------------------- paired statistics

def test_exact_mcnemar_known_values():
    assert mcnemar_exact(0, 0) == 1.0
    assert mcnemar_exact(5, 0) == pytest.approx(0.0625)
    assert mcnemar_exact(10, 2) == pytest.approx(0.0385742, abs=1e-6)
    assert mcnemar_exact(3, 3) == 1.0


def test_paired_difference_interval():
    d, lo, hi = paired_diff(3, 1, 10)
    assert d == pytest.approx(0.2) and lo < d < hi and -1 <= lo and hi <= 1
    assert paired_diff(0, 0, 10) == (0.0, 0.0, 0.0)
    assert all(x != x for x in paired_diff(0, 0, 0))


def test_summary_section_is_paired_with_classes_and_causes(tmp_path):
    recs = run(MISSING, ["C", "C0"], tmp_path, client=MockClient([{"output": confident()}] * 2))
    ve, rows = _ve(recs.values())
    text = render_summary(aggregate(rows), rows, {"label": "t", "bucket": "b", "model": "m", "commits": [],
                                                  "call_cap": "4", "token_cap": "1", "supports_n": 0},
                          {"fixture": ve})
    assert "## Verifier effect (C vs C0)" in text and "Exact McNemar" in text and "Only C right" in text
    for label in CHANGE_CLASSES.values():
        assert label in text
    assert "| (c) flipped to abstention by an abstention gate | 1/1 = 100.0%" in text
    assert "verifier repair + abstention gate: 1" in text and "Newcombe" not in text
    assert "No C results yet" in "\n".join(render_verifier_effect({}))


# ---------------------------------------------------------------- end-to-end cost per method

def test_end_to_end_table_latency_includes_repairs_and_excludes_rate_limiter_wait(tmp_path):
    """Real client over a fake endpoint, with a spacer that really waits 0.3 s per request."""
    import time
    import httpx
    from eval_helpers import cfg, real_client
    from eval.report import render_end_to_end

    class SlowSpacer:
        def wait_turn(self):
            time.sleep(0.3)
            return 0.3

    answers = [json.dumps(confident(eids=("L:payments:99999",))), json.dumps(confident())]   # bad, then repaired
    n = {"i": 0}

    def handler(request):
        time.sleep(0.05)                                     # model time
        contents = json.loads(request.content)["contents"]
        is_c = contents[0]["parts"][0]["text"].startswith("EVIDENCE")
        text = (answers[1] if len(contents) > 1 else answers[0]) if is_c else json.dumps(confident())
        n["i"] += 1                                          # C: bad first answer, good answer to the repair turn
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}],
                                         "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 20}})
    c = cfg("gemini", tmp=tmp_path)
    client = real_client(c, httpx.MockTransport(handler))
    client.spacer = SlowSpacer()
    recs = run(CASCADE, ["A", "B", "C", "C0"], tmp_path, client=client, c=c)
    uc, u0 = recs["C"]["usage"], recs["C0"]["usage"]
    assert uc["calls"] == 2 and u0["calls"] == 1                                  # C includes its repair call
    assert uc["spacing_wait_s"] >= 0.55 and u0["spacing_wait_s"] >= 0.28         # waits recorded ...
    for r in recs.values():
        assert r["usage"]["latency_s"] < 0.25 * r["usage"]["calls"]               # ... but not inside latency
        assert r["usage"]["latency_s"] >= 0.04 * r["usage"]["calls"]
    rows = score_all(list(recs.values()), SCEN, IDX)
    per = aggregate(rows)["fixture"]
    text = "\n".join(render_end_to_end(per))
    assert "### End-to-end cost per method" in text and "Rate-limiter wait" in text
    for m in ("A", "B", "C0", "C"):
        assert f"| {m} | 1 | {per[m]['cost']['calls']} |" in text
    over = [l for l in text.splitlines() if l.startswith("| **C over C0")][0].split("|")
    assert over[3].strip() == "1"                                                 # one extra call: the repair
    assert float(over[6]) == pytest.approx(per["C"]["cost"]["latency_s"] - per["C0"]["cost"]["latency_s"], abs=0.051)
    assert float(over[9]) == pytest.approx(uc["spacing_wait_s"] - u0["spacing_wait_s"], abs=0.051)
