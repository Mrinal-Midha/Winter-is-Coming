"""Method B+ (DECISIONS E21): derived from B's original first response, at most one bounded evidence-id repair,
rejected if the answer changes. B is never replaced. Offline: mock client."""
from __future__ import annotations

import json

from eval_helpers import CASCADE, MISSING, confident, run
from pipeline.mock_client import MockClient

from eval.common import DEFAULT_METHODS, REPO
from eval.report import aggregate, render_end_to_end, render_paired
from eval.run import result_path
from eval.scoring.evidence import eid_index
from eval.scoring.scorer import score_all, score_result
from eval.scoring.truth import load_scenarios

SCEN = load_scenarios()
BAD = confident(eids=("L:117",))                      # malformed eid: fails the schema / eid-format check
GOOD = confident()                                     # same answer, valid eids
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


def test_repair_that_only_fixes_eids_is_accepted(tmp_path):
    recs = run(CASCADE, ["B", "B+"], tmp_path, client=MockClient([{"output": BAD}, {"output": GOOD}]))
    b, bp = recs["B"], recs["B+"]
    assert b["status"] == "invalid_output" and _score(b)["correct"] is False          # B is kept as it is
    assert bp["status"] == "ok" and bp["bplus"]["outcome"] == "accepted" and _score(bp)["correct"] is True
    assert bp["usage"]["calls"] == 2 and bp["usage"]["input_tokens"] > b["usage"]["input_tokens"]
    prompt = json.loads((tmp_path / "prompt_log" / b["incident_id"] / "B+-2.json").read_text(encoding="utf-8"))
    payload = json.loads(prompt["text"])
    b_prompt = json.loads(json.loads((tmp_path / "prompt_log" / b["incident_id"] / "B-1.json")
                                     .read_text(encoding="utf-8"))["text"])
    assert payload["contents"][0] == b_prompt["contents"][0]                       # B's input, unchanged
    assert payload["contents"][1] == {"role": "model", "parts": [{"text": json.dumps(BAD)}]}   # the original answer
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
    b = run(CASCADE, ["B"], tmp_path, client=MockClient([{"output": BAD}]))["B"]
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
