"""Stage 6: verifier (mandatory). Nothing the LLM says is trusted until it passes these checks.

Citation checks (per cited eid, in evidence items and in hypotheses):
  malformed_eid            not in the contract's eid format
  unresolved_eid           does not exist in the run's telemetry (invented)
  not_in_bundle            exists, but the model was never shown it (a guessed line number)
  component_mismatch       the record belongs to a service the claim does not name
  claim_without_component  the claim names no service at all, so it cannot be checked
Output checks: unknown component/mechanism, too many hypotheses, hypothesis without valid support.
Consistency checks (on the root cause):
  onset_after_affected     the root's first anomaly is later than an affected service's (beyond tolerance)
  affected_not_upstream    an affected service is not a caller (transitively) of the root
  root_in_affected         the root is listed among its own affected components
  root_without_anomaly     no anomaly was observed at the root at all
Invalid references are dropped from the output and flagged in `uncertainties`; they are never kept silently.
"""
from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, asdict

from .collector import Telemetry
from .config import MECHANISMS
from .graph import DepGraph
from .onset import Analysis

EID_RE = re.compile(r"^(?:L:[a-z][a-z0-9_-]*:[1-9]\d*|M:[a-z][a-z0-9_-]*:[a-z0-9_]+:[1-9]\d*|S:[A-Za-z0-9_.-]+)$")
LLM_KEYS = ["abstain", "abstain_reason", "root_cause_component", "mechanism", "affected_components", "confidence",
            "hypotheses", "evidence", "uncertainties", "additional_evidence_needed", "proposed_action"]
CITATION_KINDS = {"malformed_eid", "unresolved_eid", "not_in_bundle", "component_mismatch", "claim_without_component"}


@dataclass
class Violation:
    kind: str
    where: str
    detail: str
    eid: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    def text(self) -> str:
        return f"{self.where}: {self.kind}{' ' + self.eid if self.eid else ''} ({self.detail})"


def parse_output(text: str) -> tuple[dict | None, str | None]:
    t = (text or "").strip()
    if t.startswith("```"):
        t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        d = json.loads(t)
    except json.JSONDecodeError as e:
        return None, f"output is not valid JSON ({e.msg} at char {e.pos})"
    if not isinstance(d, dict):
        return None, "output is not a JSON object"
    missing = [k for k in LLM_KEYS if k not in d]
    if missing:
        return None, f"output is missing keys {missing}"
    return d, None


def services_named(text: str, services: list[str]) -> set[str]:
    low = (text or "").lower()
    return {s for s in services if re.search(rf"(?<![a-z0-9_]){re.escape(s.lower())}(?![a-z0-9_])", low)}


def _belongs(rec: dict, named: set[str], services: list[str]) -> bool:
    if rec["service"] in named:
        return True
    # A log line may be ABOUT another component ("timeout calling payments"): accept that link too.
    if rec["eid"].startswith("L:") and services_named(rec.get("msg", ""), services) & named:
        return True
    return False


def check_citations(out: dict, tel: Telemetry, bundle_eids: set[str], services: list[str]) -> list[Violation]:
    v: list[Violation] = []

    def check(eid, where, named):
        if not isinstance(eid, str) or not EID_RE.match(eid):
            v.append(Violation("malformed_eid", where, "not in the contract eid format", str(eid)))
            return
        rec = tel.index.get(eid)
        if rec is None:
            v.append(Violation("unresolved_eid", where, "no such record in the telemetry", eid))
            return
        if eid not in bundle_eids:
            v.append(Violation("not_in_bundle", where, "record exists but was not in the evidence bundle", eid))
            return
        if not named:
            v.append(Violation("claim_without_component", where, "the claim names no service", eid))
        elif not _belongs(rec, named, services):
            v.append(Violation("component_mismatch", where,
                               f"record belongs to {rec['service']}, claim names {sorted(named)}", eid))

    for i, item in enumerate(out.get("evidence") or []):
        if not isinstance(item, dict):
            v.append(Violation("malformed_eid", f"evidence[{i}]", "evidence item is not an object"))
            continue
        check(item.get("eid"), f"evidence[{i}]", services_named(str(item.get("claim", "")), services))
    for i, h in enumerate(out.get("hypotheses") or []):
        if not isinstance(h, dict):
            continue
        named = services_named(str(h.get("rationale", "")), services)
        if h.get("component") in services:
            named.add(h["component"])
        for k in ("supporting_eids", "contradicting_eids"):
            for eid in h.get(k) or []:
                check(eid, f"hypotheses[{i}].{k}", named)
    return v


def check_output(out: dict, services: list[str]) -> list[Violation]:
    v = []
    hyps = out.get("hypotheses") or []
    if len(hyps) > 3:
        v.append(Violation("too_many_hypotheses", "hypotheses", f"{len(hyps)} given, at most 3 allowed"))
    for i, h in enumerate(hyps):
        if not isinstance(h, dict):
            v.append(Violation("bad_hypothesis", f"hypotheses[{i}]", "not an object"))
            continue
        if h.get("component") not in services:
            v.append(Violation("unknown_component", f"hypotheses[{i}]", f"{h.get('component')!r}"))
        if h.get("mechanism") not in MECHANISMS:
            v.append(Violation("unknown_mechanism", f"hypotheses[{i}]", f"{h.get('mechanism')!r}"))
        if not h.get("supporting_eids"):
            v.append(Violation("hypothesis_without_support", f"hypotheses[{i}]", "no supporting eids"))
    if not out.get("abstain"):
        if out.get("root_cause_component") not in services:
            v.append(Violation("unknown_component", "root_cause_component", f"{out.get('root_cause_component')!r}"))
        if out.get("mechanism") not in MECHANISMS:
            v.append(Violation("unknown_mechanism", "mechanism", f"{out.get('mechanism')!r}"))
    return v


def check_consistency(root: str | None, affected: list[str], an: Analysis, g: DepGraph) -> list[Violation]:
    v = []
    if not root:
        return v
    tol = an.tolerance_s
    r_on = an.onset_of(root)
    if r_on is None and root not in g.unobserved_services:
        v.append(Violation("root_without_anomaly", "root_cause_component", f"no anomaly detected at {root}"))
    anc = g.ancestors(root)
    for a in affected or []:
        if a == root:
            v.append(Violation("root_in_affected", "affected_components", f"{root} listed as affected by itself"))
            continue
        if a not in anc:
            v.append(Violation("affected_not_upstream", "affected_components", f"{a} is not a caller of {root}"))
        a_on = an.onset_of(a)
        if r_on is not None and a_on is not None and r_on > a_on + tol:
            v.append(Violation("onset_after_affected", "root_cause_component",
                               f"{root} onset is {r_on - a_on:.1f}s after {a}'s (tolerance {tol:g}s)"))
    return v


def strip_invalid(out: dict, violations: list[Violation]) -> tuple[dict, list[dict]]:
    """Drop invalid references (never keep them silently) and flag each drop in `uncertainties`."""
    bad = {(x.where, x.eid) for x in violations if x.kind in CITATION_KINDS}
    o = copy.deepcopy(out)
    dropped: list[dict] = []
    ev = []
    for i, item in enumerate(o.get("evidence") or []):
        if isinstance(item, dict) and (f"evidence[{i}]", item.get("eid")) not in bad and item.get("eid") is not None:
            ev.append({"eid": item["eid"], "claim": str(item.get("claim", ""))})
        else:
            dropped.append({"where": f"evidence[{i}]", "eid": item.get("eid") if isinstance(item, dict) else None})
    o["evidence"] = ev
    hyps = []
    for i, h in enumerate(o.get("hypotheses") or []):
        if not isinstance(h, dict) or h.get("component") is None or h.get("mechanism") not in MECHANISMS:
            dropped.append({"where": f"hypotheses[{i}]", "eid": None})
            continue
        for k in ("supporting_eids", "contradicting_eids"):
            keep = []
            for eid in h.get(k) or []:
                if (f"hypotheses[{i}].{k}", eid) in bad:
                    dropped.append({"where": f"hypotheses[{i}].{k}", "eid": eid})
                else:
                    keep.append(eid)
            h[k] = keep
        if not h["supporting_eids"]:
            dropped.append({"where": f"hypotheses[{i}]", "eid": None, "why": "no valid supporting eid left"})
            continue
        hyps.append(h)
    o["hypotheses"] = hyps
    if dropped:
        o.setdefault("uncertainties", [])
        for d in dropped:
            o["uncertainties"].append(
                f"verifier flagged and removed {d['where']}{' ' + d['eid'] if d.get('eid') else ''}"
                f"{' (' + d['why'] + ')' if d.get('why') else ' (invalid or unsupported reference)'}")
    return o, dropped
