"""Guard (DECISIONS E20): no benchmark incident is truncated for A or B at the configured token cap.

The cap is counted at 4 characters per token (about half the real count); this test makes sure that label
correction can never hide a truncation: every benchmark run must fit A's and B's prompt in full.
"""
from __future__ import annotations

import pytest

from eval_helpers import REPO  # noqa: F401  (puts the repo on sys.path)
from eval.baselines.prompts import build_prompt
from eval.common import TOPOLOGY_FILE, EvalConfig
from eval.scoring.truth import benchmark_runs

RUNS = benchmark_runs("benchmark")
CAP = EvalConfig.load(client="mock").token_cap
ALL = ("logs.jsonl", "metrics.jsonl", "spans.jsonl")


def test_there_are_benchmark_runs_to_guard():
    assert RUNS, "benchmark/ is empty"


@pytest.mark.parametrize("ref", RUNS, ids=lambda r: r.run_id)
def test_no_benchmark_incident_is_truncated_for_a_or_b(ref):
    tdir = ref.run_dir / "telemetry"
    _, a = build_prompt(tdir, "inc-guard", CAP, None, ("logs.jsonl",))
    _, b = build_prompt(tdir, "inc-guard", CAP, TOPOLOGY_FILE.read_text(encoding="utf-8"), ALL)
    for name, t in (("A", a), ("B", b)):
        assert t["truncated"] is False and t["records_dropped"] == 0, (name, t)
        assert t["records_included"] == t["records_offered"]
