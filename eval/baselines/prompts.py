"""Prompts for baselines A (raw logs) and B (raw telemetry + topology). Versioned and hashed into the manifest.

Fairness (CONTRACT 2.5): B receives the SAME raw telemetry window C reads (all three files, every record) and
the SAME topology file, under the same output schema and model, but NOT C's derived features (onsets,
ranking, evidence bundle). Each raw record is prefixed by its eid so the model can cite it; the eid is only
the file line number (CONTRACT 2.2), not a derived feature. The mechanism descriptions are the same general
knowledge C's prompt states, so B is not handicapped by vocabulary.

Truncation: if the serialized prompt would exceed the token cap (counted at 4 characters per token, which is
about half the real token count for this telemetry; DECISIONS E20), the
OLDEST records (by timestamp, across all files) are dropped until it fits, and the counts are reported per
incident (records_offered, records_included, records_dropped, truncated). Benchmark windows are meant to fit.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from ..common import sha256_text

PROMPT_VERSION = "ab-v1"

BASELINE_SYSTEM = """You are an incident investigation assistant for a small microservice system.
You receive RAW TELEMETRY for one incident. Every record is on its own line, prefixed by its evidence id (eid).
Produce a root-cause HYPOTHESIS as JSON that matches the response schema.

Rules
1. Cite only eids that appear verbatim in the input. Never invent, alter or guess an eid.
2. The label is where the fault ORIGINATED (root_cause_component) and the fault mechanism (one enum value).
   Propagated effects (timeouts and errors at callers, a pool filling up because calls got slow) are evidence,
   not the label.
3. Give 1 to 3 competing hypotheses, most likely first, each with at least one supporting eid.
4. affected_components = services other than the root cause that show symptoms caused by it.
5. ABSTAIN (abstain=true, root_cause_component=null, mechanism=null, abstain_reason filled in) when telemetry
   of a plausible origin is missing, or when two or more hypotheses fit equally well and nothing in the input
   separates them. When abstaining because of ambiguity, still list the competing hypotheses (at most 3).
6. additional_evidence_needed: the specific telemetry that would separate the hypotheses or fill the gap.
7. confidence = your probability that the top hypothesis is right on BOTH component and mechanism.
8. proposed_action is a dry-run suggestion that a human must approve; dry_run_command must be read-only.

Mechanisms (exactly one is the origin's):
- process_crash: the process stops; its telemetry stops or callers see connection refused / unavailable.
- latency_injection: the service gets slow while its own requests mostly still succeed.
- error_injection: the service itself returns errors without a latency rise first.
- bad_config_value: a wrong configuration value at the service makes it misbehave.
- resource_exhaustion: a resource of the service (cpu, memory, connection pool) runs out FIRST, and latency
  or errors follow the saturation.
"""

TOKENS_PER_CHAR = 0.25


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) * TOKENS_PER_CHAR)


def _records(tel_dir: Path, files: tuple[str, ...]) -> list[dict]:
    """Every raw line with its eid, file, line number and a sort key (timestamp)."""
    out = []
    for fname in files:
        p = tel_dir / fname
        if not p.is_file():
            continue
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                r = {}
            svc = r.get("service", "?")
            if fname == "logs.jsonl":
                eid, ts = f"L:{svc}:{n}", r.get("ts", "")
            elif fname == "metrics.jsonl":
                eid, ts = f"M:{svc}:{r.get('name', '?')}:{n}", r.get("ts", "")
            else:
                eid, ts = f"S:{r.get('span_id', '?')}", r.get("start_ts", "")
            out.append({"file": fname, "n": n, "eid": eid, "ts": str(ts), "line": f"{eid} {line}"})
    return out


def _fit(records: list[dict], header: str, footer: str, cap: int) -> tuple[list[dict], dict]:
    base = estimate_tokens(header + footer) + 50
    cost = [estimate_tokens(r["line"] + "\n") for r in records]
    total = base + sum(cost)
    keep = set(range(len(records)))
    if total > cap:
        for i in sorted(range(len(records)), key=lambda i: (records[i]["ts"], i)):   # oldest first
            if total <= cap:
                break
            keep.discard(i)
            total -= cost[i]
    kept = [r for i, r in enumerate(records) if i in keep]
    trunc = {"records_offered": len(records), "records_included": len(kept),
             "records_dropped": len(records) - len(kept), "truncated": len(kept) < len(records),
             "token_cap": cap, "prompt_tokens_est": total}
    return kept, trunc


def _render(incident_id: str, kept: list[dict], files: tuple[str, ...], topology_text: str | None) -> str:
    parts = [f"INCIDENT {incident_id}"]
    if topology_text is not None:
        parts.append('SERVICE DEPENDENCY TOPOLOGY (JSON; each edge is [caller, dependency], the dependency is '
                     'DOWNSTREAM of its caller):\n' + topology_text.strip())
    for fname in files:
        lines = [r["line"] for r in kept if r["file"] == fname]
        parts.append(f"### {fname} ({len(lines)} records)\n" + "\n".join(lines))
    parts.append("Return only the JSON diagnosis.")
    return "\n\n".join(parts)


def build_prompt(tel_dir: Path, incident_id: str, cap: int, topology_text: str | None,
                 files: tuple[str, ...]) -> tuple[list[dict], dict]:
    recs = _records(Path(tel_dir), files)
    header = _render(incident_id, [], files, topology_text)
    kept, trunc = _fit(recs, header, "", cap)
    text = _render(incident_id, kept, files, topology_text)
    trunc["prompt_tokens_est"] = estimate_tokens(BASELINE_SYSTEM + text)
    return [{"role": "user", "parts": [{"text": text}]}], trunc


def prompt_hash() -> str:
    from pipeline.prompt import response_schema
    return sha256_text(PROMPT_VERSION + BASELINE_SYSTEM + json.dumps(response_schema(["x"])) +
                       _render("x", [], ("logs.jsonl", "metrics.jsonl", "spans.jsonl"), "{}"))
