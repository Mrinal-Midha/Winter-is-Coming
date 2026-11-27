"""derive_c0 drops the top-level key `alternatives_audit` from C's raw first output (DECISIONS E23); a no-op when
the key is absent, so every existing C0 result is unchanged."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from eval_helpers import CASCADE, cfg, confident, run
from pipeline.mock_client import MockClient

from eval.baselines.llm import MethodContext, MethodOutcome, to_diagnosis
from eval.baselines.registry import C0_IGNORED_KEYS, derive_c0, strip_c0_ignored_keys
from eval.common import REPO, TOPOLOGY_FILE
from eval.scoring.scorer import schema_errors

AUDIT = [{"component": "orders", "mechanism": "error_injection", "why_not": "orders errors start after payments"}]


def test_key_present_c0_drops_it_and_stays_valid(tmp_path):
    out = {**confident(), "alternatives_audit": AUDIT}
    recs = run(CASCADE, ["C", "C0"], tmp_path, client=MockClient([{"output": out}]))
    c0 = recs["C0"]
    assert c0["status"] == "ok" and "alternatives_audit" not in c0["diagnosis"]
    assert c0["c0_dropped_keys"] == ["alternatives_audit"]
    assert json.loads(c0["raw_responses"][0])["alternatives_audit"] == AUDIT      # raw output kept as returned
    # without the drop, the same output would have failed the schema check (exact key set):
    unstripped, _ = to_diagnosis(c0["raw_responses"][0], c0["incident_id"], c0["usage"])
    assert any("unexpected keys ['alternatives_audit']" in e for e in schema_errors(unstripped))


def test_only_the_listed_key_is_dropped_other_unexpected_keys_still_fail(tmp_path):
    assert C0_IGNORED_KEYS == ("alternatives_audit",)
    out = {**confident(), "alternatives_audit": AUDIT, "something_else": 1}
    c0 = run(CASCADE, ["C", "C0"], tmp_path, client=MockClient([{"output": out}]))["C0"]
    assert c0["status"] == "invalid_output" and "something_else" in c0["failure"]["message"]
    assert "alternatives_audit" not in c0["failure"]["message"]


@pytest.mark.parametrize("text", [json.dumps(confident()), '{"abstain": false, "root_cause_component": "pay',
                                  "[1, 2]", None, json.dumps({"x": {"alternatives_audit": 1}})])
def test_no_op_when_the_key_is_absent(text):
    extra = {}
    assert strip_c0_ignored_keys(text, extra) is text and extra == {}          # same object, nothing recorded


def test_record_has_no_dropped_keys_field_when_nothing_was_dropped(tmp_path):
    c0 = run(CASCADE, ["C", "C0"], tmp_path, client=MockClient([{"output": confident()}]))["C0"]
    assert c0["status"] == "ok" and "c0_dropped_keys" not in c0


def test_every_stored_real_c0_result_is_reproduced_unchanged():
    """Re-derive C0 from every stored real C record and compare with the stored C0 result (no model call)."""
    c_files = sorted((REPO / "results" / "dev" / "C").glob("*.json"))
    if not c_files:
        pytest.skip("no stored C results")
    ctx = MethodContext(cfg("gemini"), None, None, TOPOLOGY_FILE)
    for f in c_files:
        c = json.loads(f.read_text(encoding="utf-8"))
        stored = json.loads((REPO / "results" / "dev" / "C0" / f.name).read_text(encoding="utf-8"))
        assert "c0_dropped_keys" not in stored
        src = MethodOutcome(c["diagnosis"], c["status"], usage=c["usage"], truncation=c["truncation"],
                            extra={"llm_calls": c["pipeline"]["llm_calls"]})
        new = derive_c0(src, c["incident_id"], ctx)
        assert "dropped_keys" not in new.extra, c["run_id"]
        assert new.diagnosis == stored["diagnosis"], c["run_id"]
        assert new.status == stored["status"] and new.raw_texts == stored["raw_responses"], c["run_id"]
        for k in ("calls", "input_tokens", "output_tokens", "latency_s", "http_retries", "http_429"):
            assert new.usage[k] == stored["usage"][k], (c["run_id"], k)
