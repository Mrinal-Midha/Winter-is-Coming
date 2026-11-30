"""Method B+ (DECISIONS E21): derived from B's original first response, at most one bounded evidence-id repair,
rejected if the answer changes. B is never replaced. Offline: mock client."""
from __future__ import annotations

import json

import pytest

from eval_helpers import CASCADE, MISSING, confident, run
from pipeline.mock_client import MockClient

from eval.common import DEFAULT_METHODS, REPO
from eval.report import aggregate, render_end_to_end, render_paired
from eval.run import result_path
from eval.scoring.evidence import eid_index
from eval.scoring.scorer import score_all, score_result
from eval.scoring.truth import load_scenarios

SCEN = load_scenarios()
BAD = confident(eids=("L:117",))                      # malformed eid in hypotheses AND evidence: fails validation
GOOD = confident()                                     # same answer, valid eids
# Malformed eid ONLY in the evidence list: the one case the bounded evidence repair (E27) can fix.
BAD_EV = json.loads(json.dumps(GOOD))
BAD_EV["evidence"][0]["eid"] = "L:117"
CHANGED = confident("orders", "latency_injection")     # valid eids would not save a changed answer


def _score(rec, sid="FX01", ref=CASCADE):
    return score_result(rec, SCEN[sid], eid_index(ref.run_dir))


def test_b_plus_is_a_separate_default_method():
    assert "B" in DEFAULT_METHODS and "B+" in DEFAULT_METHODS
    assert DEFAULT_METHODS.index("B+") == DEFAULT_METHODS.index("B") + 1


def test_valid_b_means_b_plus_equals_b_with_no_extra_call(tmp_path):
    recs = run(CASCADE, ["B", "B+"], tmp_path, client=MockClient([{"output": GOOD}]))
    b, bp = recs["B"], recs["B+"]
    assert b["status"] == bp["status"] == "ok" and bp["diagnosis"] == b["diagnosis"]
    assert bp["usage"]["calls"] == b["usage"]["calls"] == 1 and bp["bplus"]["attempted"] is False
    assert not (tmp_path / "prompt_log" / b["incident_id"] / "B+-2.json").exists()


def test_repair_that_only_fixes_evidence_ids_is_accepted(tmp_path):
    recs = run(CASCADE, ["B", "B+"], tmp_path, client=MockClient([{"output": BAD_EV}, {"output": GOOD}]))
    b, bp = recs["B"], recs["B+"]
    assert b["status"] == "invalid_output" and _score(b)["correct"] is False          # B is kept as it is
    assert bp["status"] == "ok" and bp["bplus"]["outcome"] == "accepted" and _score(bp)["correct"] is True
    assert bp["usage"]["calls"] == 2 and bp["usage"]["input_tokens"] > b["usage"]["input_tokens"]
    prompt = json.loads((tmp_path / "prompt_log" / b["incident_id"] / "B+-2.json").read_text(encoding="utf-8"))
    payload = json.loads(prompt["text"])
    b_prompt = json.loads(json.loads((tmp_path / "prompt_log" / b["incident_id"] / "B-1.json")
                                     .read_text(encoding="utf-8"))["text"])
    assert payload["contents"][0] == b_prompt["contents"][0]                       # B's input, unchanged
    assert payload["contents"][1] == {"role": "model", "parts": [{"text": json.dumps(BAD_EV)}]}   # the original answer
    ask = payload["contents"][2]["parts"][0]["text"]
    assert "L:117" in ask and "Correct ONLY the evidence ids" in ask              # the validation errors + the ask
    assert payload["system"] == b_prompt["system"]
    assert not (tmp_path / "prompt_log" / b["incident_id"] / "B+-1.json").exists()   # no new first call


def test_repair_that_changes_the_answer_is_rejected_and_the_invalid_original_stands(tmp_path):
    recs = run(CASCADE, ["B", "B+"], tmp_path, client=MockClient([{"output": BAD}, {"output": CHANGED}]))
    bp = recs["B+"]
    assert bp["status"] == "invalid_output" and bp["failure"]["kind"] == "repair_rejected_answer_changed"
    assert bp["bplus"]["outcome"] == "rejected_answer_changed" and bp["usage"]["calls"] == 2
    row = _score(bp)
    assert row["correct"] is False and row["failure_kind"] == "investigation"


def test_repair_still_invalid_or_unparsable_counts_wrong(tmp_path):
    still_bad = run(CASCADE, ["B", "B+"], tmp_path / "1", client=MockClient([{"output": BAD}, {"output": BAD}]))["B+"]
    assert still_bad["status"] == "invalid_output" and still_bad["bplus"]["outcome"] == "accepted_but_still_invalid"
    garbage = run(CASCADE, ["B", "B+"], tmp_path / "2", client=MockClient([{"output": BAD}, "invalid_json"]))["B+"]
    assert garbage["status"] == "invalid_output" and garbage["failure"]["kind"] == "repair_unparsable"
    assert _score(still_bad)["correct"] is False and _score(garbage)["correct"] is False


def test_repair_api_failure_keeps_the_invalid_original(tmp_path):
    bp = run(CASCADE, ["B", "B+"], tmp_path, client=MockClient([{"output": BAD}, "429"]))["B+"]
    assert bp["status"] == "invalid_output" and bp["failure"]["kind"] == "repair_api_failure"
    assert bp["usage"]["calls"] == 2 and bp["usage"]["http_429"] >= 1


def test_no_repair_after_an_api_failure_or_an_unparsable_original(tmp_path):
    api = run(CASCADE, ["B", "B+"], tmp_path / "1", client=MockClient(["429"]))["B+"]
    assert api["status"] == "api_failure" and api["bplus"]["attempted"] is False and api["usage"]["calls"] == 1
    unp = run(CASCADE, ["B", "B+"], tmp_path / "2", client=MockClient(["invalid_json"]))["B+"]
    assert unp["status"] == "invalid_output" and unp["bplus"]["attempted"] is False and unp["usage"]["calls"] == 1


def test_b_plus_alone_reuses_the_stored_b_result_and_never_touches_it(tmp_path):
    b = run(CASCADE, ["B"], tmp_path, client=MockClient([{"output": BAD_EV}]))["B"]
    b_file = result_path(tmp_path / "results", "B", b["incident_id"])
    before = b_file.read_bytes()
    client = MockClient([{"output": GOOD}])                            # ONE response: the repair, nothing else
    recs = run(CASCADE, ["B+"], tmp_path, client=client)
    assert set(recs) == {"B+"} and len(client.calls) == 1             # no new first call for B
    assert recs["B+"]["status"] == "ok" and recs["B+"]["bplus"]["b_source"].endswith(b_file.name)
    assert b_file.read_bytes() == before                               # original B result unchanged


def test_b_plus_is_paired_against_c_with_the_same_prominence_as_a(tmp_path):
    recs = list(run(CASCADE, ["A", "B", "B+", "C"], tmp_path,
                    client=MockClient([{"output": BAD}, {"output": BAD}, {"output": GOOD}, "ok"])).values())
    rows = score_all(recs, SCEN, lambda r: eid_index(REPO / r["run_path"]))
    text = "\n".join(render_paired(rows, "fixture"))
    order = [text.index(h) for h in ("#### B vs C", "#### A vs C", "#### B+ vs C")]
    assert order == sorted(order)                                       # B vs C first (headline), then A, B+
    assert text.count("| | C right | C wrong |") == 3                   # same full 2x2 table for each
    e2e = "\n".join(render_end_to_end(aggregate(rows)["fixture"]))
    assert "| B+ | 1 |" in e2e and "**B+ over B (B+'s repair calls only)** | 1 | 1 |" in e2e



# ---------------------------------------------------------------- bounded evidence repair contract (E27)

from eval.baselines.bplus import judge_repair  # noqa: E402


def test_repair_touching_hypothesis_eids_is_rejected_outside_evidence_changed(tmp_path):
    """The dev case (S04, S07, S09): the malformed ids are also in the hypotheses, so a repair must change a field
    outside the evidence list, which the contract forbids."""
    bp = run(CASCADE, ["B", "B+"], tmp_path, client=MockClient([{"output": BAD}, {"output": GOOD}]))["B+"]
    assert bp["status"] == "invalid_output" and bp["failure"]["kind"] == "repair_rejected_outside_evidence_changed"
    assert bp["bplus"]["outside_evidence_changed"] == ["hypotheses"]
    assert bp["bplus"]["eid_changes"] == [{"index": 0, "old": "L:117", "new": "M:payments:p95_latency_ms:26"}]
    assert _score(bp)["correct"] is False


def test_changed_claim_texts_are_recorded_and_allowed():
    rep = json.loads(json.dumps(GOOD))
    rep["evidence"][0]["claim"] = "payments p95 latency jumps at 10:00:30"
    v = judge_repair(BAD_EV, rep)
    assert v["accepted"] is True and v["outcome"] == "accepted"
    assert v["claim_changes"] == [{"index": 0, "old": BAD_EV["evidence"][0]["claim"],
                                   "new": "payments p95 latency jumps at 10:00:30"}]
    assert v["eid_changes"] == [{"index": 0, "old": "L:117", "new": "M:payments:p95_latency_ms:26"}]


def test_s09_like_repair_switching_a_valid_id_to_another_service_is_recorded():
    """What the dev S09 repair did inside its evidence list: a well-formed id moved to another service and its
    claim text was rewritten. Allowed by the evidence-list rule, but recorded for review."""
    orig = json.loads(json.dumps(GOOD)); orig["evidence"] = [{"eid": "M:orders:request_rate:163", "claim": "Orders rate drops"}]
    rep = json.loads(json.dumps(orig)); rep["evidence"] = [{"eid": "M:inventory:request_rate:163", "claim": "Inventory rate drops"}]
    v = judge_repair(orig, rep)
    assert v["accepted"] and v["eid_changes"][0]["new"] == "M:inventory:request_rate:163"
    assert v["claim_changes"] == [{"index": 0, "old": "Orders rate drops", "new": "Inventory rate drops"}]


def _ev(*items):
    d = json.loads(json.dumps(GOOD)); d["evidence"] = [dict(x) for x in items]; return d


@pytest.mark.parametrize("orig,rep,outcome", [
    (_ev({"eid": "L:1", "claim": "a"}), _ev({"eid": "L:x:1", "claim": "a"}, {"eid": "L:x:2", "claim": "b"}),
     "rejected_evidence_structure_changed"),                                       # item added
    (_ev({"eid": "L:1", "claim": "a"}, {"eid": "L:2", "claim": "b"}), _ev({"eid": "L:x:1", "claim": "a"}),
     "rejected_evidence_structure_changed"),                                       # item removed
    (_ev({"eid": "L:1", "claim": "a", "weight": 1}), _ev({"eid": "L:x:1", "claim": "a", "weight": 2}),
     "rejected_evidence_structure_changed"),                                       # another key changed
    (_ev({"eid": "L:1", "claim": "a"}), _ev({"claim": "a", "eid": "L:x:1"}),
     "rejected_evidence_structure_changed"),                                       # key order changed
    (GOOD, {**GOOD, "confidence": 0.5}, "rejected_outside_evidence_changed"),     # one field outside
    (GOOD, {**GOOD, "uncertainties": ["x"]}, "rejected_outside_evidence_changed"),
    (GOOD, dict(reversed(list(GOOD.items()))), "rejected_outside_evidence_changed"),   # key order outside
    (GOOD, {**GOOD, "root_cause_component": "orders"}, "rejected_answer_changed"),  # the top answer
])
def test_every_other_change_is_rejected(orig, rep, outcome):
    v = judge_repair(orig, rep)
    assert v["accepted"] is False and v["outcome"] == outcome, v


def test_unchanged_repair_is_accepted_and_changes_nothing():
    v = judge_repair(GOOD, json.loads(json.dumps(GOOD)))
    assert v["accepted"] and v["eid_changes"] == [] and v["claim_changes"] == []


def test_rederivation_uses_only_stored_responses_and_keeps_the_previous_record(tmp_path):
    from eval.rederive_bplus import rederive_bucket
    res = tmp_path / "results"
    run_dir = tmp_path
    rec = run(CASCADE, ["B", "B+"], run_dir, client=MockClient([{"output": BAD}, {"output": GOOD}]))["B+"]
    # pretend the record was produced under the old rule (accepted), then re-derive from its stored responses
    f = res / "B+" / f"{rec['incident_id']}.json"
    old = json.loads(f.read_text(encoding="utf-8"))
    old.update(status="ok", failure=None, bplus={**old["bplus"], "outcome": "accepted", "contract": None})
    (tmp_path / "bucket" / "dev" / "B+").mkdir(parents=True)
    g = tmp_path / "bucket" / "dev" / "B+" / f.name
    g.write_text(json.dumps(old), encoding="utf-8")
    changes = rederive_bucket("dev", results_dir=tmp_path / "bucket", attempts_log=tmp_path / "attempts.log")
    assert changes[0]["previous"] == ("ok", "accepted")
    assert changes[0]["now"] == ("invalid_output", "rejected_outside_evidence_changed")
    new = json.loads(g.read_text(encoding="utf-8"))
    assert new["rederived"]["model_calls"] == 0 and new["raw_responses"] == old["raw_responses"]
    assert new["usage"] == old["usage"] and new["client"] == old["client"]
    assert json.loads((tmp_path / "bucket" / "superseded" / "dev" / "B+" / f.name).read_text(encoding="utf-8")) == old
    log = (tmp_path / "attempts.log").read_text(encoding="utf-8")
    assert '"outcome": "rederived:rejected_outside_evidence_changed"' in log



# ---------------------------------------------------------------- id-only fixes inside hypotheses (E28)

def _with_ids(hyp_ids, ev_ids, rationale=None):
    d = json.loads(json.dumps(GOOD))
    d["hypotheses"][0]["supporting_eids"] = list(hyp_ids)
    d["evidence"] = [{"eid": e, "claim": f"payments record {i}"} for i, e in enumerate(ev_ids)]
    if rationale is not None:
        d["hypotheses"][0]["rationale"] = rationale
    return d


def test_mirrored_id_only_fix_in_a_hypothesis_is_accepted_and_recorded():
    orig = _with_ids(["M:26"], ["M:26"])
    rep = _with_ids(["M:payments:p95_latency_ms:26"], ["M:payments:p95_latency_ms:26"])
    v = judge_repair(orig, rep)
    assert v["accepted"] and v["outside_evidence_changed"] == []
    assert v["hypothesis_eid_fixes"] == [{"hypothesis": 0, "field": "supporting_eids", "index": 0,
                                          "old": "M:26", "new": "M:payments:p95_latency_ms:26"}]


@pytest.mark.parametrize("orig,rep,why", [
    (_with_ids(["M:26", "L:8"], ["M:26"]), _with_ids(["M:payments:p95_latency_ms:26", "L:payments:8"],
                                                    ["M:payments:p95_latency_ms:26"]),
     "hypothesis fix not applied to any evidence item (the S07 case)"),
    (_with_ids(["M:orders:request_rate:163"], ["M:orders:request_rate:163"]),
     _with_ids(["M:inventory:request_rate:163"], ["M:inventory:request_rate:163"]),
     "a WELL-FORMED id moved to another service, even if mirrored (the S09 case)"),
    (_with_ids(["L:26"], ["L:26"]), _with_ids(["M:payments:p95_latency_ms:26"], ["M:payments:p95_latency_ms:26"]),
     "kind changed (L -> M)"),
    (_with_ids(["M:26"], ["M:26"]), _with_ids(["M:payments:p95_latency_ms:27"], ["M:payments:p95_latency_ms:27"]),
     "line number changed"),
    (_with_ids(["M:26"], ["M:26"]), _with_ids(["M:payments:p95_latency_ms:26"], ["M:payments:p95_latency_ms:26"],
                                              rationale="payments got slow first"),
     "another character of the hypothesis changed"),
    (_with_ids(["M:26"], ["M:26"]), _with_ids(["M:payments:p95_latency_ms:26", "L:payments:8"],
                                              ["M:payments:p95_latency_ms:26"]),
     "an id was added to the hypothesis"),
])
def test_hypothesis_changes_beyond_mirrored_id_only_fixes_are_rejected(orig, rep, why):
    v = judge_repair(orig, rep)
    assert v["accepted"] is False and v["outcome"] == "rejected_outside_evidence_changed", why
    assert v["outside_evidence_changed"] == ["hypotheses"] and v["hypothesis_eid_fixes"] == [], why


def test_mirrored_fix_end_to_end_makes_b_plus_valid(tmp_path):
    bad = _with_ids(["M:26"], ["M:26"])
    good = _with_ids(["M:payments:p95_latency_ms:26"], ["M:payments:p95_latency_ms:26"])
    recs = run(CASCADE, ["B", "B+"], tmp_path, client=MockClient([{"output": bad}, {"output": good}]))
    assert recs["B"]["status"] == "invalid_output"
    bp = recs["B+"]
    assert bp["status"] == "ok" and bp["bplus"]["outcome"] == "accepted" and _score(bp)["correct"] is True
    assert bp["bplus"]["contract"] == "bplus-contract-v3" and len(bp["bplus"]["hypothesis_eid_fixes"]) == 1


def test_rederivation_keeps_each_previous_contract_variant(tmp_path):
    from eval.rederive_bplus import rederive_bucket
    bad = _with_ids(["M:26"], ["M:26"]); good = _with_ids(["M:payments:p95_latency_ms:26"], ["M:payments:p95_latency_ms:26"])
    rec = run(CASCADE, ["B", "B+"], tmp_path, client=MockClient([{"output": bad}, {"output": good}]))["B+"]
    strict = {**rec, "status": "invalid_output", "bplus": {**rec["bplus"], "contract": "bplus-contract-v2",
                                                           "outcome": "rejected_outside_evidence_changed"}}
    d = tmp_path / "bucket" / "dev" / "B+"; d.mkdir(parents=True)
    (d / "x.json").write_text(json.dumps(strict), encoding="utf-8")
    changes = rederive_bucket("dev", results_dir=tmp_path / "bucket", attempts_log=tmp_path / "a.log")
    assert changes[0]["now"] == ("ok", "accepted")
    kept = tmp_path / "bucket" / "superseded" / "dev" / "B+" / "bplus-contract-v2" / "x.json"
    assert json.loads(kept.read_text(encoding="utf-8")) == json.loads(json.dumps(strict))   # strict variant kept
