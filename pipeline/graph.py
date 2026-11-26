"""Stage 3: dependency graph (caller -> callee) from spans, checked against the shared topology.

Missing data never crashes this stage. It is recorded as evidence instead:
  unobserved_services  topology services with no telemetry at all
  orphan_spans         spans whose parent span is absent (the parent's service did not report)
The abstention logic uses both.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from functools import lru_cache

from .collector import Telemetry


@dataclass
class DepGraph:
    services: list[str]
    edges: list[tuple[str, str]]                       # topology: (caller, dependency); dependency is DOWNSTREAM
    observed_edges: Counter = field(default_factory=Counter)   # from spans
    orphan_spans: list[dict] = field(default_factory=list)
    unobserved_services: list[str] = field(default_factory=list)
    unknown_services: list[str] = field(default_factory=list)  # in telemetry but not in topology
    services_without_spans: list[str] = field(default_factory=list)

    def __post_init__(self):
        self._deps = defaultdict(set)
        self._callers = defaultdict(set)
        for a, b in self.edges:
            self._deps[a].add(b)
            self._callers[b].add(a)

    def add_edge(self, a: str, b: str):
        if (a, b) not in self.edges:
            self.edges.append((a, b))
            self._deps[a].add(b)
            self._callers[b].add(a)

    def dependencies(self, s: str) -> set[str]:
        return set(self._deps[s])

    def callers(self, s: str) -> set[str]:
        return set(self._callers[s])

    def descendants(self, s: str) -> set[str]:
        """Everything downstream of s (transitively)."""
        out, stack = set(), [s]
        while stack:
            for d in self._deps[stack.pop()]:
                if d not in out:
                    out.add(d)
                    stack.append(d)
        return out

    def ancestors(self, s: str) -> set[str]:
        """Everything upstream of s (its callers, transitively)."""
        out, stack = set(), [s]
        while stack:
            for c in self._callers[stack.pop()]:
                if c not in out:
                    out.add(c)
                    stack.append(c)
        return out

    def depth(self, s: str) -> int:
        """Longest call path from an entry service down to s (entry = 0). Larger = further downstream."""
        @lru_cache(maxsize=None)
        def d(x, seen=frozenset()):
            cs = [c for c in self._callers[x] if c not in seen]
            return 0 if not cs else 1 + max(d(c, seen | {x}) for c in cs)
        return d(s)

    def summary(self) -> dict:
        return {
            "edges": [f"{a} -> {b}" for a, b in self.edges],
            "observed_edges": {f"{a} -> {b}": n for (a, b), n in sorted(self.observed_edges.items())},
            "unobserved_services": self.unobserved_services,
            "unknown_services": self.unknown_services,
            "services_without_spans": self.services_without_spans,
            "orphan_spans": self.orphan_spans,
        }


def build_graph(tel: Telemetry, topology: dict) -> DepGraph:
    g = DepGraph(services=list(topology["services"]), edges=list(topology["edges"]))
    by_id = {s["span_id"]: s for s in tel.spans}
    span_services = set()
    seen = tel.services_seen()
    for s in tel.spans:
        span_services.add(s["service"])
        parent_id = s.get("parent_span_id")
        if not parent_id:
            continue
        parent = by_id.get(parent_id)
        if parent is None:
            # Parent span missing: its service did not report (or the span fell outside the window).
            likely = sorted(g.callers(s["service"]))
            unobserved_first = sorted(likely, key=lambda c: (c in seen, c))
            g.orphan_spans.append({"eid": s["eid"], "service": s["service"], "missing_parent_span": parent_id,
                                   "likely_parent_services": unobserved_first,
                                   "likely_unobserved_parents": [c for c in likely if c not in seen]})
            continue
        if parent["service"] != s["service"]:
            g.observed_edges[(parent["service"], s["service"])] += 1
    g.unobserved_services = sorted(set(g.services) - seen)
    g.unknown_services = sorted(seen - set(g.services))
    g.services_without_spans = sorted(set(g.services) - span_services)
    for svc in g.unknown_services:           # tolerate services missing from the topology file
        g.services.append(svc)
    for (a, b) in g.observed_edges:
        if a in g.unknown_services or b in g.unknown_services:
            g.add_edge(a, b)
    return g
