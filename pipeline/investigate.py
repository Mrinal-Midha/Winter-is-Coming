"""Orchestrator for method C: collector -> onsets -> graph -> ranking -> bundle -> Gemini -> verifier
-> abstention. Returns an investigation record whose `diagnosis` follows CONTRACT 2.4 exactly.

Abstention (stage 7) is enforced here, after the LLM, by deterministic gates. A confident LLM answer
cannot override them:
  - insufficient: critical telemetry is missing for a plausible origin (missing_data_gate) or no anomaly
  - ambiguous:    the top two verified hypotheses are within `ambiguity_margin` of each other
  - low confidence after verifier / consistency penalties
  - nothing verifiable left, or the LLM failed after its retries
"""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from pathlib import Path

from .bundle import build_bundle, bundle_eids, estimate_tokens
from .collector import load_run, telemetry_dir, TELEMETRY_FILES
from .config import MECHANISMS, Settings, load_topology
from .gemini import GeminiClient, LLMError, LLMResult
from .mock_client import MockClient
from .graph import build_graph
from .onset import analyze
from .prompt import PROMPT_VERSION, SYSTEM, initial_contents, prompt_hash, repair_contents, response_schema
from .ranking import error_count_ranking, missing_data_gate, rank_candidates
from .verifier import (Violation, check_citations, check_consistency, check_output, parse_output,
                       strip_invalid)

DIAGNOSIS_KEYS = ["run_id", "abstain", "abstain_reason", "root_cause_component", "mechanism",
                  "affected_components", "confidence", "hypotheses", "evidence", "uncertainties",
                  "additional_evidence_needed", "proposed_action", "usage", "human_review"]


def opaque_incident_id(run_dir: Path) -> str:
    """Deterministic but opaque: a hash of the telemetry bytes. Never the run id or scenario id."""
    h = hashlib.sha256()
    for f in TELEMETRY_FILES:
        p = telemetry_dir(run_dir) / f
        if p.is_file():
            h.update(p.read_bytes())
    return "inc-" + h.hexdigest()[:10]


def _clamp(x, lo=0.0, hi=1.0) -> float:
    try:
        return max(lo, min(hi, float(x)))
    except (TypeError, ValueError):
        return 0.0


def _dedupe(xs):
    out = []
    for x in xs:
        if x and x not in out:
            out.append(x)
    return out


def schema_errors(diag: dict, services: list[str]) -> list[str]:
    """Light self-check of the CONTRACT 2.4 shape. Deliberately self-contained: the investigator must not
    import the test module, because that module reads scenario (ground-truth) files on import (CONTRACT 2.7).
    The full validator in tests/test_contract.py checks every output in the test suite and in eval."""
    e = []
    if list(diag) != DIAGNOSIS_KEYS:
        e.append(f"keys differ from the contract: {list(diag)}")
    if not isinstance(diag.get("abstain"), bool):
        e.append("abstain must be a boolean")
    if diag.get("abstain") is False and (diag.get("root_cause_component") not in services
                                         or diag.get("mechanism") not in MECHANISMS):
        e.append("abstain=false needs a known component and mechanism")
    if diag.get("abstain") is True and not diag.get("abstain_reason"):
        e.append("abstain=true needs an abstain_reason")
    if len(diag.get("hypotheses") or []) > 3:
        e.append("more than 3 hypotheses")
    if (diag.get("proposed_action") or {}).get("requires_approval") is not True:
        e.append("proposed_action.requires_approval must be true")
    if (diag.get("human_review") or {}).get("state") not in ("pending", "confirmed", "corrected", "rejected"):
        e.append("bad human_review.state")
    return e


def finalize(out: dict | None, violations: list[Violation], gate, an, g, cands, params: dict,
             failure: LLMError | None, services: list[str]) -> tuple[dict, dict]:
    """Apply the verifier results and the abstention gates. Returns (diagnosis core, report)."""
    report = {"dropped": [], "consistency": [], "gates_fired": [], "penalties": []}
    flags: list[str] = []

    if out is None:
        reason = (f"pipeline failure: Gemini call failed ({failure.kind}: {failure.message})" if failure
                  else "no valid model output after the repair retry")
        report["gates_fired"].append("no_llm_output")
        needed = list(gate.needed) or ["re-run the investigation once the model is available"]
        core = {"abstain": True, "abstain_reason": reason, "root_cause_component": None, "mechanism": None,
                "affected_components": [], "confidence": 0.0, "hypotheses": [], "evidence": [],
                "uncertainties": [reason] + ([gate.reason] if gate.reason else []),
                "additional_evidence_needed": needed,
                "proposed_action": {"description": "No action proposed: no verified diagnosis.",
                                    "dry_run_command": "", "requires_approval": True}}
        return core, report

    o, dropped = strip_invalid(out, violations)
    report["dropped"] = dropped
    conf = _clamp(o.get("confidence"))
    if violations:
        conf *= params["verifier_penalty"]
        report["penalties"].append(f"verifier: {len(violations)} problem(s) survived the repair retry")
        flags.append(f"verifier: {len(violations)} problem(s) remained after the repair retry; "
                     f"invalid references were removed and confidence was downgraded")

    hyps = []
    for h in o.get("hypotheses") or []:
        hyps.append({"component": h["component"], "mechanism": h["mechanism"],
                     "likelihood": round(_clamp(h.get("likelihood")), 3),
                     "supporting_eids": list(h.get("supporting_eids") or []),
                     "contradicting_eids": list(h.get("contradicting_eids") or []),
                     "rationale": str(h.get("rationale", ""))})
    hyps.sort(key=lambda h: -h["likelihood"])
    if len(hyps) > 3:
        flags.append(f"verifier: {len(hyps) - 3} hypotheses beyond the cap of 3 were removed")
        hyps = hyps[:3]

    abstain = bool(o.get("abstain"))
    reasons = [str(o.get("abstain_reason"))] if abstain and o.get("abstain_reason") else []
    root = o.get("root_cause_component") if o.get("root_cause_component") in services else None
    mech = o.get("mechanism") if o.get("mechanism") in MECHANISMS else None

    if not abstain:
        if not hyps:
            abstain = True
            reasons.append("no hypothesis survived verification")
            report["gates_fired"].append("nothing_verifiable")
        elif (hyps[0]["component"], hyps[0]["mechanism"]) != (root, mech):
            match = [h for h in hyps if (h["component"], h["mechanism"]) == (root, mech)]
            if match:     # keep the model's stated answer first
                hyps = match + [h for h in hyps if h is not match[0]]
            else:
                flags.append(f"verifier: stated root cause ({root}, {mech}) had no verified hypothesis; "
                             f"using the top verified hypothesis instead")
                root, mech = hyps[0]["component"], hyps[0]["mechanism"]
                conf *= params["verifier_penalty"]

    affected = _dedupe([a for a in (o.get("affected_components") or []) if a in services])
    subject = root or (hyps[0]["component"] if hyps else None)
    cons = check_consistency(subject, affected, an, g)
    report["consistency"] = [c.to_dict() for c in cons]
    for kind in sorted({c.kind for c in cons}):
        conf *= params["consistency_penalty"]
        report["penalties"].append(f"consistency: {kind}")
    for c in cons:
        flags.append(f"consistency check: {c.kind} ({c.detail})")
    affected = [a for a in affected if a != subject]

    if gate.insufficient:
        abstain = True
        reasons.insert(0, gate.reason)
        report["gates_fired"].append("insufficient_evidence")
    if len(hyps) >= 2 and hyps[0]["likelihood"] - hyps[1]["likelihood"] < params["ambiguity_margin"]:
        abstain = True
        reasons.append(f"ambiguous: ({hyps[0]['component']}, {hyps[0]['mechanism']}) and "
                       f"({hyps[1]['component']}, {hyps[1]['mechanism']}) are about equally likely "
                       f"({hyps[0]['likelihood']:.2f} vs {hyps[1]['likelihood']:.2f})")
        report["gates_fired"].append("ambiguity_margin")
    if not abstain and conf < params["min_confidence"]:
        abstain = True
        reasons.append(f"low confidence ({conf:.2f} < {params['min_confidence']})")
        report["gates_fired"].append("low_confidence")

    if cands and subject and subject != cands[0].service:
        flags.append(f"note: the model's top cause ({subject}) differs from the time-aware ranking's "
                     f"top suspect ({cands[0].service})")

    needed = list(o.get("additional_evidence_needed") or [])
    if abstain:
        root, mech = None, None
        conf = min(conf, params["abstain_confidence_cap"])
        needed += gate.needed
        if not needed and len(hyps) >= 2:
            needed.append(f"telemetry that separates {hyps[0]['component']} {hyps[0]['mechanism']} from "
                          f"{hyps[1]['component']} {hyps[1]['mechanism']}")
        if not needed:
            needed.append("more telemetry around the first anomaly of each suspect")

    pa = o.get("proposed_action") or {}
    core = {
        "abstain": abstain,
        "abstain_reason": "; ".join(_dedupe(reasons)) if abstain else None,
        "root_cause_component": root,
        "mechanism": mech,
        "affected_components": affected,
        "confidence": round(conf, 3),
        "hypotheses": hyps,
        "evidence": o.get("evidence") or [],
        "uncertainties": _dedupe([str(u) for u in (o.get("uncertainties") or [])] + flags),
        "additional_evidence_needed": _dedupe([str(x) for x in needed]),
        "proposed_action": {"description": str(pa.get("description", "")),
                            "dry_run_command": str(pa.get("dry_run_command", "")),
                            "requires_approval": True},
    }
    return core, report


def client_label(client) -> str:
    """"gemini" only for the real client; anything else (mock, test fakes) is "mock" (CONTRACT 2.8)."""
    return "gemini" if isinstance(client, GeminiClient) else "mock"


def make_client(s: Settings):
    if s.client == "gemini":
        return GeminiClient(s)
    if s.client == "mock":
        return MockClient(max_http_retries=s.max_http_retries)
    raise ValueError(f"PIPELINE_CLIENT must be 'gemini' or 'mock', got {s.client!r}")


def _log_prompt(prompt_log_dir, incident_id: str, call_index: int, system: str, contents: list, schema: dict):
    """CONTRACT 2.7 prompt log: results/prompt_log/<incident_id>/C-<call_index>.json"""
    if not prompt_log_dir:
        return
    text = json.dumps({"system": system, "contents": contents, "response_schema": schema}, ensure_ascii=False)
    d = Path(prompt_log_dir) / incident_id
    d.mkdir(parents=True, exist_ok=True)
    rec = {"incident_id": incident_id, "method": "C", "call_index": call_index,
           "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(), "text": text}
    (d / f"C-{call_index}.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")


def investigate(run_dir, settings: Settings | None = None, client=None, alert: dict | None = None,
                window: tuple[float, float] | None = None, run_id: str | None = None,
                investigation_id: str | None = None, prompt_log_dir=None) -> dict:
    s = settings or Settings.load()
    t_wall = time.monotonic()
    run_dir = Path(run_dir)
    run_id = run_id or run_dir.name
    incident_id = opaque_incident_id(run_dir)

    tel = load_run(run_dir, window)
    topo = load_topology(s.topology_path)
    g = build_graph(tel, topo)
    an = analyze(tel, s.params)
    cands = rank_candidates(an, g)
    gate = missing_data_gate(cands, an, g)
    bundle = build_bundle(tel, an, g, cands, gate, s.params, incident_id, alert)
    b_eids = bundle_eids(bundle, tel)
    services = list(g.services)
    schema = response_schema(services)

    client = client or make_client(s)
    label = client_label(client)
    calls: list[dict] = []
    results: list[LLMResult] = []
    out, final_v, first_v, failure = None, [], [], None
    contents = initial_contents(bundle)
    budget_hit = False
    for attempt in range(2):                      # the first call + ONE repair retry
        if len(calls) >= s.max_calls:
            budget_hit = True
            break
        kind = "diagnose" if attempt == 0 else "repair"
        _log_prompt(prompt_log_dir, incident_id, len(calls) + 1, SYSTEM, contents, schema)
        try:
            res = client.generate(SYSTEM, contents, schema)
        except LLMError as e:
            failure = e
            calls.append({"kind": kind, "ok": False, "thinking_level": s.thinking_level or "(model default)",
                          "error": e.to_dict()})
            break
        results.append(res)
        calls.append({"kind": kind, "ok": True, **res.usage(), "retry_log": res.retry_log,
                      "thinking_level": s.thinking_level or "(model default)", "spacing_wait_s": res.spacing_wait_s,
                      "response_text": res.text,
                      "raw_response": res.raw})
        parsed, perr = parse_output(res.text)
        problems = ([Violation("unparsable_output", "output", perr)] if perr else
                    check_output(parsed, services) + check_citations(parsed, tel, b_eids, services))
        if attempt == 0:
            first_v = problems
        if parsed is not None:
            out, final_v = parsed, problems
        if not problems:
            break
        contents = repair_contents(bundle, res.text, [p.text() for p in problems], sorted(b_eids))

    # The final verdict keeps only violations of the output actually used.
    final_v = [v for v in final_v if v.kind != "unparsable_output"]
    core, report = finalize(out, final_v, gate, an, g, cands, s.params, failure, services)

    in_tok = sum(r.input_tokens for r in results)
    out_tok = sum(r.output_tokens for r in results)
    usage = {
        "model": s.model if label == "gemini" else "mock",
        "calls": len(calls),
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "latency_s": round(sum(r.latency_s for r in results), 3),
        "thoughts_tokens": sum(r.thoughts_tokens for r in results),
        "http_retries": sum(max(r.http_attempts - 1, 0) for r in results)
                        + sum(c["error"]["attempts"] - 1 for c in calls if not c["ok"] and c["error"]["attempts"]),
        "cost_usd": round(in_tok / 1e6 * s.price_input_per_1m + out_tok / 1e6 * s.price_output_per_1m, 6),
        "bundle_tokens_est": estimate_tokens(bundle),
        "call_cap": s.max_calls,
        "failed": failure is not None and out is None,
    }
    diagnosis = {"run_id": run_id, **core, "usage": usage, "human_review": {"state": "pending"}}
    diagnosis = {k: diagnosis[k] for k in DIAGNOSIS_KEYS}

    status = "failed" if usage["failed"] else "completed"
    rec = {
        "id": investigation_id or uuid.uuid4().hex[:12],
        "run_id": run_id,
        "incident_id": incident_id,
        "client": label,                 # "gemini" or "mock"; mock results never go into reported metrics
        "status": status,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "alert": alert,
        "diagnosis": diagnosis,
        "analysis": {
            "baseline_until": bundle["incident"]["baseline_until"],
            "onset_tolerance_s": an.tolerance_s,
            "onsets": [so.to_dict() for so in sorted(an.services.values(), key=lambda x: x.onset_t)],
            "ranking": [c.to_dict() for c in cands],
            "error_count_ranking": error_count_ranking(tel),
            "graph": g.summary(),
            "gate": gate.to_dict(),
            "redactions": tel.redactions,
            "parse_errors": tel.parse_errors,
            "missing_files": tel.missing_files,
        },
        "bundle": bundle,
        "bundle_stats": {"tokens_est": estimate_tokens(bundle), "eids": len(b_eids),
                         "evidence_items": len(bundle["evidence"]), "traces": len(bundle["error_span_chains"]),
                         "truncated_items": bundle["truncation"]["items_dropped"]},
        "verifier": {"first_pass": [v.to_dict() for v in first_v], "final": [v.to_dict() for v in final_v],
                     "repaired": bool(first_v) and len(calls) > 1, **report},
        "llm_calls": calls,
        "budget_cap_hit": budget_hit,
        "failure": failure.to_dict() if failure else None,
        "cache_hits": sum(1 for r in results if r.cached),
        "prompt": {"version": PROMPT_VERSION, "sha256": prompt_hash()},
        "settings": s.public(),
        "actions": ([{"aid": "a1", **diagnosis["proposed_action"], "status": "proposed", "executed": False}]
                    if diagnosis["proposed_action"]["dry_run_command"].strip() else []),
        "decisions": [],
        "wall_s": round(time.monotonic() - t_wall, 3),
    }
    rec["schema_errors"] = schema_errors(diagnosis, services)
    return rec
