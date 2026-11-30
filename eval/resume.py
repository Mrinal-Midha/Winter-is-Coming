"""Resume mode for an interrupted --final run (DECISIONS E30).

  python -m eval.run --final --resume            # continue the interrupted final run on the test set
  python -m eval.run --final --reserve --resume  # ... on the reserve set

Policy (each point is tested in tests/test_eval_resume.py):
- A resume attempts ONLY the (scenario, method) pairs that have NO recorded attempt of this final run in
  results/attempts.log. A recorded attempt is any line of this run for that pair: success, failure, API error,
  or the "begin" marker written just before the method starts. A pair is never attempted twice.
- A pair whose "begin" marker has no outcome line was cut off mid-attempt (a request may have been sent). It is
  NOT re-attempted: the resume writes its result as an "interrupted" failure (counted wrong, stays in n) unless
  a result file was already written, which is then kept as it is.
- The resume requires the same freeze tag (tag name and the commit it points to), the same manifest
  (`eval/manifest.json` SHA-256, plus the full --final guard on every recorded hash), the same code commit
  (HEAD, clean tree) and the same method list as the interrupted run's "started" event.
- Every resume is logged to eval/final_runs.log with a timestamp ("resumed", or "refused" with the reason),
  and so is every interrupted pair that is closed ("interrupted_pairs").
- The final report states that the run was interrupted and resumed, with the timestamps (report.run_history).
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path

from .common import ATTEMPTS_LOG

BEGIN = "begin"                 # attempts.log outcome written just before a final-run method starts
INTERRUPTED = "error:interrupted"


def new_final_run_id() -> str:
    return uuid.uuid4().hex


def _read_lines(path: Path) -> list[dict]:
    path = Path(path)
    if not path.is_file():
        return []
    out = []
    for x in path.read_text(encoding="utf-8").splitlines():
        if x.strip():
            try:
                out.append(json.loads(x))
            except json.JSONDecodeError:
                continue
    return out


def interrupted_run(final_log_entries: list[dict], reserve: bool = False) -> dict | None:
    """The latest "started" event of this final set, if no "completed" event for it follows. None otherwise."""
    want = "reserve" if reserve else "test"
    mine = [e for e in final_log_entries if e.get("final_set") == want]
    started = [i for i, e in enumerate(mine) if e.get("event") == "started"]
    if not started:
        return None
    s = mine[started[-1]]
    rid = s.get("final_run_id")
    for e in mine[started[-1] + 1:]:
        if e.get("event") == "completed" and (rid is None or e.get("final_run_id") in (None, rid)):
            return None
    return s


def resume_problems(started: dict | None, *, commit: str, dirty: bool, manifest_sha256: str | None,
                    freeze_tag: str, freeze_tag_commit: str | None, methods: list[str]) -> list[str]:
    """Why this resume is not allowed (empty = allowed). Compares the current state with the started event."""
    if started is None:
        return ["there is no interrupted final run to resume (no 'started' event without a 'completed' one)"]
    p = []
    if not started.get("final_run_id"):
        p.append("the interrupted run's 'started' event has no final_run_id (it predates resume mode), so its "
                 "attempts cannot be identified")
    if dirty:
        p.append("tracked files have uncommitted changes")
    if started.get("commit") != commit:
        p.append(f"code commit differs: started at {started.get('commit')}, now {commit}")
    if started.get("dirty"):
        p.append("the interrupted run itself started from a dirty tree")
    if not manifest_sha256 or started.get("manifest_sha256") != manifest_sha256:
        p.append(f"eval/manifest.json differs: started with {started.get('manifest_sha256')}, now {manifest_sha256}")
    if started.get("freeze_tag") != freeze_tag:
        p.append(f"freeze tag differs: started with {started.get('freeze_tag')!r}, now {freeze_tag!r}")
    if not freeze_tag_commit or started.get("freeze_tag_commit") != freeze_tag_commit:
        p.append(f"freeze tag {freeze_tag!r} points to {freeze_tag_commit}, the run started with "
                 f"{started.get('freeze_tag_commit')}")
    if list(started.get("methods") or []) != list(methods):
        p.append(f"methods differ: started with {started.get('methods')}, now {methods}")
    return p


def recorded_attempts(final_run_id: str, attempts_log: Path | None = None) -> dict[tuple[str, str], list[dict]]:
    """Every attempts.log line of this final run, grouped by (incident_id, method)."""
    out: dict[tuple[str, str], list[dict]] = {}
    for e in _read_lines(Path(attempts_log or ATTEMPTS_LOG)):
        if e.get("final_run_id") == final_run_id and e.get("incident_id") and e.get("method"):
            out.setdefault((e["incident_id"], e["method"]), []).append(e)
    return out


def cut_off_pairs(recorded: dict[tuple[str, str], list[dict]]) -> list[tuple[str, str]]:
    """Pairs whose begin marker has no outcome line: the attempt was cut off by the interruption."""
    return sorted(k for k, lines in recorded.items()
                  if any(x.get("outcome") == BEGIN for x in lines)
                  and not any(x.get("outcome") != BEGIN for x in lines))
