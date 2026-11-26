"""Scorer: docs/SCORING_SPEC.md v1.1, implemented as written.

score_result(result, scenario, eid_index) -> one row (dict) per (scenario, method). Deterministic: the same
stored outputs always give byte-identical scores (ACCEPTANCE check 4).

Rules (SCORING_SPEC section in brackets):
  - status api_failure  -> incorrect, failure_kind "api"            [3: stays in every denominator]
  - status invalid_output, or the diagnosis fails the CONTRACT 2.4 validator (this includes more than 3
    hypotheses) -> incorrect, treated as abstain=false with no credit, failure_kind "investigation"   [3]
  - diagnosable: correct iff abstain=false AND component AND mechanism both equal the truth.
    abstain=true is wrong and counted as unnecessary_abstain. mechanism=null (method R) is never exact. [2, 4]
  - ambiguous: the six checks of 2.1, in order; the first failing check is recorded.                  [2.1]
  - insufficient: correct iff abstain=true (hypotheses may be empty).                                [2]
  - any incorrect result that is not an API failure is an investigation failure.                    [3]
Secondary figures (component-only, mechanism-only, top-3 component (weak), affected F1, true cause among the
hypotheses, evidence resolves) never change `correct`.
"""
from __future__ import annotations

import importlib.util
import sys
from functools import lru_cache
from pathlib import Path

from ..common import REPO
from .evidence import cited_eids

MIN_AMBIGUOUS_HYPOTHESES = 2
MAX_HYPOTHESES = 3
SCORER_VERSION = "scorer-1.1"           # follows SCORING_SPEC v1.1


@lru_cache(maxsize=1)
def _contract():
    """The shared CONTRACT 2.4 validator (tests/test_contract.py). Only the scorer and runner import it."""
    path = REPO / "tests" / "test_contract.py"
    spec = importlib.util.spec_from_file_location("_eval_contract", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_eval_contract"] = mod
    spec.loader.exec_module(mod)
    return mod


def schema_errors(diag) -> list[str]:
    if diag is None:
        return ["no diagnosis"]
    return _contract().validate_diagnosis(diag)


def consistent_pairs(sc: dict) -> set[tuple[str, str]]:
    return {(p["component"], p["mechanism"]) for p in sc.get("consistent_set", []) if isinstance(p, dict)}


# ---------------------------------------------------------------- class rules

def ambiguous_check(diag: dict, scenario: dict, eid_index: set[str]) -> tuple[bool, str]:
    """SCORING_SPEC 2.1: checks in order; the first failing check makes the result wrong."""
    if diag.get("abstain") is not True:
        return False, "abstain must be true"
    hyps = diag.get("hypotheses") or []
    if not MIN_AMBIGUOUS_HYPOTHESES <= len(hyps) <= MAX_HYPOTHESES:
        return False, f"need {MIN_AMBIGUOUS_HYPOTHESES}-{MAX_HYPOTHESES} hypotheses, got {len(hyps)}"
    pairs = [(h.get("component"), h.get("mechanism")) for h in hyps]
    if len(set(pairs)) != len(pairs):
        return False, "hypotheses must be distinct (component, mechanism) pairs"
    allowed = consistent_pairs(scenario)
    outside = [p for p in pairs if p not in allowed]
    if outside:
        return False, f"hypotheses outside consistent_set: {outside}"
    for h, p in zip(hyps, pairs):
        if not any(e in eid_index for e in h.get("supporting_eids", [])):
            return False, f"hypothesis {p} has no resolving supporting eid"
    if not diag.get("additional_evidence_needed"):
        return False, "additional_evidence_needed must be non-empty"
    return True, "ok"


def insufficient_check(diag: dict) -> tuple[bool, str]:
    return (True, "ok") if diag.get("abstain") is True else (False, "abstain must be true")


def diagnosable_check(diag: dict, scenario: dict) -> tuple[bool, str]:
    if diag.get("abstain") is True:
        return False, "abstained on a diagnosable scenario (unnecessary abstain)"
    comp, mech = diag.get("root_cause_component"), diag.get("mechanism")
    tc, tm = scenario["initiating_component"], scenario["mechanism"]
    if mech is None:
        return False, f"mechanism is null (never an exact match); component {comp!r} vs truth {tc!r}"
    if comp == tc and mech == tm:
        return True, "ok: component and mechanism both match"
    wrong = []
    if comp != tc:
        wrong.append(f"component {comp!r} != {tc!r}")
    if mech != tm:
        wrong.append(f"mechanism {mech!r} != {tm!r}")
    return False, "confident error: " + "; ".join(wrong)


# ---------------------------------------------------------------- secondary figures

def affected_f1(pred: list, truth: list) -> float:
    p, t = set(pred or []), set(truth or [])
    if not p and not t:
        return 1.0
    tp = len(p & t)
    if tp == 0:
        return 0.0
    prec, rec = tp / len(p), tp / len(t)
    return round(2 * prec * rec / (prec + rec), 6)


def top3_components(diag: dict) -> list[str]:
    """Stated root first, then hypothesis components, deduplicated, at most 3 (weak: 3 of 5 services)."""
    out = []
    for c in [diag.get("root_cause_component")] + [h.get("component") for h in diag.get("hypotheses") or []
                                                   if isinstance(h, dict)]:
        if c and c not in out:
            out.append(c)
    return out[:3]


def true_cause_in_hypotheses(diag: dict, scenario: dict) -> bool:
    truth = (scenario["initiating_component"], scenario["mechanism"])
    return any((h.get("component"), h.get("mechanism")) == truth for h in diag.get("hypotheses") or []
               if isinstance(h, dict))


# ---------------------------------------------------------------- one result

def score_result(result: dict, scenario: dict, eid_index: set[str]) -> dict:
    method = result["method"]
    cls = scenario["diagnosability"]
    diag = result.get("diagnosis")
    status = result.get("status", "ok")
    errs = schema_errors(diag) if status == "ok" else []
    if status == "ok" and errs:
        status = "invalid_output"
    valid = status == "ok"

    if status == "api_failure":
        f = result.get("failure") or {}
        correct, reason = False, f"API failure ({f.get('kind')}, status {f.get('status')}): counted as incorrect"
    elif not valid:
        f = result.get("failure") or {}
        why = "; ".join(errs[:3]) if errs else f"{f.get('kind')}: {str(f.get('message'))[:200]}"
        correct, reason = False, f"invalid output, no credit: {why}"
    elif cls == "diagnosable":
        correct, reason = diagnosable_check(diag, scenario)
    elif cls == "ambiguous":
        correct, reason = ambiguous_check(diag, scenario, eid_index)
    elif cls == "insufficient":
        correct, reason = insufficient_check(diag)
    else:
        raise ValueError(f"unknown diagnosability {cls!r}")

    abstain = valid and diag.get("abstain") is True
    answered = valid and not abstain
    d = diag if valid else {}
    cited = cited_eids(diag)
    unresolved = sorted({e for e in cited if e not in eid_index})
    comp, mech = d.get("root_cause_component"), d.get("mechanism")
    tc, tm = scenario["initiating_component"], scenario["mechanism"]

    row = {
        "scenario_id": scenario["scenario_id"], "split": scenario["split"], "pattern": scenario.get("pattern"),
        "class": cls, "method": method, "client": result.get("client"),
        "incident_id": result.get("incident_id"), "run_id": result.get("run_id"),
        "status": status,
        "failure_kind": "api" if status == "api_failure" else (None if correct else "investigation"),
        "correct": correct, "reason": reason,
        "abstain": abstain, "answered": answered,
        "pred_component": comp, "pred_mechanism": mech, "truth_component": tc, "truth_mechanism": tm,
        "n_hypotheses": len(d.get("hypotheses") or []),
        # secondary (diagnosable only; never part of `correct`)
        "component_correct": (answered and comp == tc) if cls == "diagnosable" else None,
        "mechanism_correct": (answered and mech is not None and mech == tm) if cls == "diagnosable" else None,
        "top3_component_weak": (answered and tc in top3_components(d)) if cls == "diagnosable" else None,
        "affected_f1": affected_f1(d.get("affected_components"), scenario.get("affected_services"))
                       if (cls == "diagnosable" and answered) else None,
        "unnecessary_abstain": (cls == "diagnosable" and abstain),
        "appropriate_abstain": (abstain if cls in ("ambiguous", "insufficient") else None),
        "true_cause_in_hypotheses": true_cause_in_hypotheses(d, scenario) if valid else False,
        # evidence integrity (resolves only; "supports" is a manual review)
        "n_cited": len(cited), "n_resolved": len(cited) - sum(1 for e in cited if e not in eid_index),
        "unresolved_eids": unresolved,
        "truncated": bool((result.get("truncation") or {}).get("truncated")),
        "records_dropped": (result.get("truncation") or {}).get("records_dropped", 0),
    }
    u = result.get("usage") or {}
    for k in ("calls", "input_tokens", "output_tokens", "latency_s", "spacing_wait_s", "http_retries", "http_429",
              "cost_usd"):
        row[k] = u.get(k, 0)
    return row


def score_all(results: list[dict], scenarios: dict[str, dict], index_for) -> list[dict]:
    """index_for(result) -> eid index of the run the result came from."""
    rows = [score_result(r, scenarios[r["scenario_id"]], index_for(r)) for r in results]
    return sorted(rows, key=lambda x: (x["split"], x["scenario_id"], x["method"]))
