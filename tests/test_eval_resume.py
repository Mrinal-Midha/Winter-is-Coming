"""Resume mode for an interrupted --final run (eval/resume.py, DECISIONS E30). Offline: mock client only.

The interruption is simulated with a client that raises KeyboardInterrupt in the middle of a call, which is what
Ctrl+C does; a killed process leaves the same trace (a begin line with no outcome line)."""
from __future__ import annotations

import json

import pytest

from eval_helpers import CASCADE, MISSING, cfg  # noqa: F401  (sets sys.path)
from eval.report import run_history
from eval.resume import BEGIN, cut_off_pairs, interrupted_run, recorded_attempts, resume_problems
from eval.run import final_loop, result_path
from pipeline.investigate import opaque_incident_id
from pipeline.mock_client import MockClient

METHODS = ["A", "B", "B+", "C", "C0", "R", "ABSTAIN"]
RID = "run0001"


class Interrupting:
    """Delegates to a MockClient and raises KeyboardInterrupt on call number `at` (1-based)."""
    def __init__(self, inner: MockClient, at: int):
        self.inner, self.at, self.calls = inner, at, 0

    def generate(self, *a, **k):
        self.calls += 1
        if self.calls == self.at:
            raise KeyboardInterrupt
        return self.inner.generate(*a, **k)


class Counting:
    def __init__(self, inner: MockClient):
        self.inner, self.calls = inner, 0

    def generate(self, *a, **k):
        self.calls += 1
        return self.inner.generate(*a, **k)


def _loop(tmp, client, resume=False):
    return final_loop([CASCADE, MISSING], METHODS, cfg(tmp=tmp), tmp / "final", client, RID, resume=resume,
                      attempts_log=tmp / "attempts.log", prompt_log_dir=tmp / "prompt_log", echo=lambda *a: None)


def _lines(tmp):
    return [json.loads(x) for x in (tmp / "attempts.log").read_text(encoding="utf-8").splitlines()]


def _outcomes(lines):
    """(incident, method) -> outcome lines (begin markers excluded)."""
    out = {}
    for e in lines:
        if e.get("outcome") != BEGIN:
            out.setdefault((e["incident_id"], e["method"]), []).append(e["outcome"])
    return out


FX1, FX2 = opaque_incident_id(CASCADE.run_dir), opaque_incident_id(MISSING.run_dir)


# ---------------------------------------------------------------- simulated interruption, then resume

def test_simulated_interruption_then_resume_attempts_only_pairs_without_a_recorded_attempt(tmp_path):
    with pytest.raises(KeyboardInterrupt):
        _loop(tmp_path, Interrupting(MockClient(), at=2))       # call 2 = FX01's B, cut off mid-call
    before = _lines(tmp_path)
    assert all(e["final_run_id"] == RID for e in before)
    rec = recorded_attempts(RID, tmp_path / "attempts.log")
    assert set(rec) == {(FX1, "A"), (FX1, "B")}
    assert cut_off_pairs(rec) == [(FX1, "B")]
    a_result = result_path(tmp_path / "final", "A", FX1).read_bytes()

    client = Counting(MockClient())
    stats = _loop(tmp_path, client, resume=True)
    after = _lines(tmp_path)[len(before):]

    # nothing with a recorded attempt was attempted again: no begin line, no call
    assert not [e for e in after if e["outcome"] == BEGIN and (e["incident_id"], e["method"]) in rec]
    assert result_path(tmp_path / "final", "A", FX1).read_bytes() == a_result
    # the cut-off pair is closed as an interrupted failure without a call; B+ (derived from it) fails with it
    b = json.loads(result_path(tmp_path / "final", "B", FX1).read_text(encoding="utf-8"))
    assert b["status"] == "error" and b["failure"]["kind"] == "interrupted" and b["usage"]["calls"] == 0
    bp = json.loads(result_path(tmp_path / "final", "B+", FX1).read_text(encoding="utf-8"))
    assert bp["status"] == "error" and bp["failure"]["kind"] == "source_interrupted"
    # every pair now has exactly one outcome, and every pair has a result file
    outs = _outcomes(_lines(tmp_path))
    assert set(outs) == {(i, m) for i in (FX1, FX2) for m in METHODS}
    assert all(len(v) == 1 for v in outs.values()), outs
    assert outs[(FX1, "B")] == ["error:interrupted"]
    assert all(result_path(tmp_path / "final", m, i).is_file() for i in (FX1, FX2) for m in METHODS)
    # calls were made only for the never-attempted LLM pairs (FX01: C; FX02: A, B, C)
    assert client.calls >= 4
    assert stats["pairs_skipped"] == 1 and stats["pairs_closed_interrupted"] == 1   # A skipped; B closed
    assert stats["pairs_cut_off"] == [[FX1, "B"]]
    assert stats["pairs_attempted"] == 2 * len(METHODS) - 2


def test_interruption_on_the_last_call_closes_only_that_pair(tmp_path):
    """Interrupt during FX02's C call; FX01 stays intact, FX02's C is closed as interrupted, C0 then fails with its source."""
    first = Counting(MockClient())
    _loop(tmp_path / "probe", first)                       # how many calls a full run makes (offline)
    n_fx1 = sum(1 for e in _lines(tmp_path / "probe") if e["incident_id"] == FX1 and e["outcome"] != BEGIN
                and e["method"] in ("A", "B", "C"))
    assert n_fx1 == 3
    with pytest.raises(KeyboardInterrupt):
        _loop(tmp_path, Interrupting(MockClient(), at=first.calls))   # the very last call of the run
    rec = recorded_attempts(RID, tmp_path / "attempts.log")
    cut = cut_off_pairs(rec)
    assert len(cut) == 1 and cut[0][0] == FX2
    _loop(tmp_path, Counting(MockClient()), resume=True)
    outs = _outcomes(_lines(tmp_path))
    assert all(len(v) == 1 for v in outs.values())
    assert outs[cut[0]] == ["error:interrupted"]


def test_resume_when_every_pair_is_recorded_makes_no_call(tmp_path):
    _loop(tmp_path, MockClient())
    n = len(_lines(tmp_path))
    client = Counting(MockClient())
    stats = _loop(tmp_path, client, resume=True)
    assert client.calls == 0 and stats["pairs_attempted"] == 0 and len(_lines(tmp_path)) == n


# ---------------------------------------------------------------- negative: a recorded failure is never re-attempted

def test_resume_cannot_reattempt_a_recorded_failure(tmp_path):
    # FX01: A ok, B fails with a 429 after retries (recorded), then the run is interrupted during C.
    with pytest.raises(KeyboardInterrupt):
        _loop(tmp_path, Interrupting(MockClient(["ok", "429"]), at=3))
    b_path = result_path(tmp_path / "final", "B", FX1)
    b = json.loads(b_path.read_text(encoding="utf-8"))
    assert b["status"] == "api_failure"
    assert _outcomes(_lines(tmp_path))[(FX1, "B")] == ["api_failure:retries_exhausted"]
    # Even with B's result file gone, the attempts-log line alone stops a re-attempt.
    b_path.unlink()
    client = Counting(MockClient())             # would now succeed if B were called again
    _loop(tmp_path, client, resume=True)
    lines = _lines(tmp_path)
    assert [e["outcome"] for e in lines if e["incident_id"] == FX1 and e["method"] == "B"] == \
        [BEGIN, "api_failure:retries_exhausted"]
    assert not b_path.exists()                  # not re-created by a second attempt
    # FX01's calls on resume: none for A or B; only C's cut-off pair is closed without a call
    assert _outcomes(lines)[(FX1, "C")] == ["error:interrupted"]


# ---------------------------------------------------------------- consistency checks against the started event

STARTED = {"event": "started", "final_set": "test", "timestamp": "2026-12-01T08:00:00Z", "final_run_id": RID,
           "commit": "c0ffee", "dirty": False, "manifest_sha256": "m1", "freeze_tag": "eval-freeze",
           "freeze_tag_commit": "t1", "methods": METHODS}
SAME = dict(commit="c0ffee", dirty=False, manifest_sha256="m1", freeze_tag="eval-freeze", freeze_tag_commit="t1",
            methods=METHODS)


def test_resume_allowed_only_with_the_same_tag_manifest_commit_and_methods():
    assert resume_problems(STARTED, **SAME) == []
    for change, needle in [({"commit": "beef"}, "commit differs"), ({"dirty": True}, "uncommitted"),
                           ({"manifest_sha256": "m2"}, "manifest"), ({"manifest_sha256": None}, "manifest"),
                           ({"freeze_tag": "eval-freeze-reserve"}, "freeze tag differs"),
                           ({"freeze_tag_commit": "t2"}, "points to"), ({"freeze_tag_commit": None}, "points to"),
                           ({"methods": METHODS[:-1]}, "methods differ")]:
        p = resume_problems(STARTED, **{**SAME, **change})
        assert p and any(needle in x for x in p), (change, p)
    assert resume_problems(None, **SAME)
    assert any("final_run_id" in x for x in resume_problems({**STARTED, "final_run_id": None}, **SAME))


def test_interrupted_run_is_the_last_started_without_completed():
    done = {"event": "completed", "final_set": "test", "final_run_id": RID}
    resumed = {"event": "resumed", "final_set": "test", "final_run_id": RID}
    assert interrupted_run([STARTED]) == STARTED
    assert interrupted_run([STARTED, resumed]) == STARTED
    assert interrupted_run([STARTED, resumed, done]) is None
    assert interrupted_run([STARTED]) is not None and interrupted_run([STARTED], reserve=True) is None


def test_main_refuses_a_restart_and_a_mismatched_resume_and_logs_both(tmp_path, monkeypatch):
    import eval.freeze as fr
    import eval.run as run_mod
    log = tmp_path / "final_runs.log"
    log.write_text(json.dumps(STARTED) + "\n", encoding="utf-8")
    monkeypatch.setattr(fr, "FINAL_LOG", log)
    monkeypatch.setattr(fr, "final_guard", lambda *a, **k: ([], {}))
    monkeypatch.setattr(run_mod.EvalConfig, "load", staticmethod(lambda client=None: cfg("gemini", tmp=tmp_path)))
    monkeypatch.setattr(run_mod, "make_client", lambda c: pytest.fail("no client may be created"))
    assert run_mod.main(["--final"]) == 2
    assert run_mod.main(["--final", "--resume"]) == 2        # this checkout's commit is not 'c0ffee'
    ev = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
    assert [e["event"] for e in ev] == ["started", "refused", "refused"]
    assert any("only be continued with --resume" in p for p in ev[1]["problems"])
    assert ev[2]["resume"] is True and any("commit differs" in p for p in ev[2]["problems"])
    assert all(e.get("timestamp") for e in ev)


# ---------------------------------------------------------------- the report states the interruption

def test_report_states_that_the_run_was_interrupted_and_resumed():
    resumed = {"event": "resumed", "final_set": "test", "final_run_id": RID, "timestamp": "2026-12-01T09:00:00Z",
               "freeze_tag": "eval-freeze"}
    pairs = {"event": "resume_pairs", "final_set": "test", "final_run_id": RID, "pairs_skipped": 2,
             "pairs_attempted": 12, "pairs_cut_off": [["inc-x", "B"]]}
    text = "\n".join(run_history([STARTED, resumed, pairs]))
    assert "interrupted and resumed" in text and "2026-12-01T09:00:00Z" in text and "B on inc-x" in text
    plain = "\n".join(run_history([STARTED]))
    assert "without interruption" in plain and "resumed" not in plain


def test_report_sensitivity_row_excludes_interrupted_pairs():
    from eval.report import render_interruption_sensitivity
    def row(i, m, ok):
        return {"incident_id": i, "scenario_id": i, "method": m, "split": "test", "class": "diagnosable",
                "correct": ok, "status": "ok" if ok else "error"}
    rows = [row("i1", "B", False), row("i1", "C", True), row("i2", "B", True), row("i2", "C", True),
            row("i3", "B", True), row("i3", "C", False)]
    results = [{"incident_id": "i1", "method": "B", "failure": {"kind": "interrupted"}},
               {"incident_id": "i2", "method": "B", "failure": None}]
    text = "\n".join(render_interruption_sensitivity(results, rows))
    assert "| test | B vs C, interrupted pairs excluded (1 incident(s) dropped) | 2 | 2/2 | 1/2 | 1 | 0 |" in text
    assert "not the headline" in text
    assert "equals the paired comparisons" in "\n".join(render_interruption_sensitivity([], rows))
