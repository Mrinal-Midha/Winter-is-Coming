"""Stage 4a: time-aware candidate ranking. Error counts are NOT used.

Idea: a fault starts at one service and spreads UPSTREAM to its callers. So the originating service is
the downstream-most anomalous service whose anomaly started no later than its callers' anomalies.

For every anomalous service s (onsets from stage 2, tolerance = one sampling interval):
  explained_by     anomalous dependencies (anywhere downstream) whose onset <= onset(s) + tol.
                   If this is non-empty, s is probably a victim of something further down.
  callers_before   anomalous callers whose onset < onset(s) - tol. That contradicts s being the origin.
Sort key (all deterministic):
  1. not explained by a downstream anomaly
  2. fewest callers that went bad before it
  3. earliest onset
  4. deepest in the call graph (downstream-most)
  5. strongest metric deviation (tie-break only)
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict

from .collector import fmt_ts
from .graph import DepGraph
from .onset import Analysis


@dataclass
class Candidate:
    service: str
    rank: int
    onset_t: float
    onset_signal: str
    onset_eid: str | None
    depth: int
    severity: float
    explained_by: list[str] = field(default_factory=list)
    callers_after: list[str] = field(default_factory=list)
    callers_before: list[str] = field(default_factory=list)
    blind_dependencies: list[str] = field(default_factory=list)   # downstream services with no telemetry
    reason: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        d["onset"] = fmt_ts(self.onset_t)
        return d


def rank_candidates(an: Analysis, g: DepGraph) -> list[Candidate]:
    tol = an.tolerance_s
    cands = []
    for svc, so in an.services.items():
        down = g.descendants(svc)
        explained = sorted(d for d in down if d in an.services and an.services[d].onset_t <= so.onset_t + tol)
        anc = g.ancestors(svc)
        before = sorted(c for c in anc if c in an.services and an.services[c].onset_t < so.onset_t - tol)
        after = sorted(c for c in anc if c in an.services and c not in before)
        blind = sorted(d for d in down if d in g.unobserved_services)
        cands.append(Candidate(service=svc, rank=0, onset_t=so.onset_t, onset_signal=so.signal, onset_eid=so.eid,
                               depth=g.depth(svc), severity=so.severity, explained_by=explained,
                               callers_after=after, callers_before=before, blind_dependencies=blind))
    cands.sort(key=lambda c: (bool(c.explained_by), len(c.callers_before), c.onset_t, -c.depth, -c.severity, c.service))
    for i, c in enumerate(cands, start=1):
        c.rank = i
        parts = [f"first anomaly {fmt_ts(c.onset_t)} ({c.onset_signal})", f"call depth {c.depth}"]
        if c.explained_by:
            parts.append(f"likely a victim: downstream {', '.join(c.explained_by)} went anomalous at or before it")
        else:
            parts.append("no anomalous downstream dependency started before it")
        if c.callers_after:
            parts.append(f"callers that degraded at/after it: {', '.join(c.callers_after)}")
        if c.callers_before:
            parts.append(f"callers that degraded BEFORE it: {', '.join(c.callers_before)}")
        if c.blind_dependencies:
            parts.append(f"downstream services with NO telemetry: {', '.join(c.blind_dependencies)}")
        c.reason = "; ".join(parts)
    return cands


def error_count_ranking(tel) -> list[tuple[str, int]]:
    """What conventional monitoring does (baseline R): most ERROR logs first. For comparison only."""
    counts: dict[str, int] = {}
    for r in tel.logs:
        if str(r.get("level", "")).upper() in ("ERROR", "CRITICAL"):
            counts[r["service"]] = counts.get(r["service"], 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


@dataclass
class Gate:
    insufficient: bool
    reason: str | None
    blind_spots: list[str]
    needed: list[str]

    def to_dict(self) -> dict:
        return asdict(self)


def missing_data_gate(cands: list[Candidate], an: Analysis, g: DepGraph) -> Gate:
    """Deterministic check: is critical telemetry missing for the most likely origin?

    Insufficient when there is no anomaly at all, or when the top candidate (or any candidate that is not
    explained by a downstream anomaly) depends on a service that sent no telemetry: the true origin could
    be hiding there and cannot be observed or ruled out.
    """
    if not cands:
        return Gate(True, "no anomaly was detected in the telemetry window", list(g.unobserved_services),
                    ["telemetry covering the incident period for all services"])
    frontier = [c for c in cands if not c.explained_by]
    blind = sorted({b for c in frontier for b in c.blind_dependencies})
    orphan_hint = sorted({p for o in g.orphan_spans for p in o["likely_unobserved_parents"]})
    if blind:
        top = frontier[0].service if frontier else cands[0].service
        needed = []
        for b in blind:
            needed.append(f"{b} metrics (p95_latency_ms, error_rate, request_rate, pool_in_use) for the incident window")
            needed.append(f"{b} spans (durations and status) and {b} logs")
        reason = (f"insufficient evidence: {top} is anomalous but its downstream dependency "
                  f"{', '.join(blind)} sent no telemetry, so the origin cannot be observed or ruled out")
        if orphan_hint:
            reason += f"; spans with missing parents point at {', '.join(orphan_hint)}"
        return Gate(True, reason, blind, needed)
    return Gate(False, None, list(g.unobserved_services), [])
