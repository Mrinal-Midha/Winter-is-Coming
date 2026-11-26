"""The investigators. Each takes the staged opaque folder and returns a MethodOutcome.

  A        raw logs only, one prompt (simple reference)
  B        the same raw telemetry window as C + docs/topology.json, one prompt, same token cap (truncation reported)
  C        the pipeline, through pipeline.investigate.investigate (its public interface)
  C0       C's evidence bundle in ONE call with no verifier and no abstention gates (ablation)
  R        no LLM: blame the service with the most ERROR/CRITICAL log lines (mechanism=null)
  ABSTAIN  always-abstain reference (no LLM)
"""
from __future__ import annotations

import json
from pathlib import Path

from pipeline.bundle import build_bundle
from pipeline.collector import load_run
from pipeline.config import load_topology
from pipeline.graph import build_graph
from pipeline.investigate import investigate
from pipeline.onset import analyze
from pipeline.prompt import SYSTEM as C_SYSTEM, initial_contents, response_schema
from pipeline.ranking import missing_data_gate, rank_candidates

from .llm import DIAGNOSIS_KEYS, MethodContext, MethodOutcome, count_429, single_call
from .prompts import BASELINE_SYSTEM, build_prompt

ALL_FILES = ("logs.jsonl", "metrics.jsonl", "spans.jsonl")
NO_LLM_USAGE = {"model": "none", "calls": 0, "input_tokens": 0, "output_tokens": 0, "latency_s": 0.0,
                "http_retries": 0, "http_429": 0, "cache_hits": 0, "spacing_wait_s": 0.0, "cost_usd": 0.0}


def _services(ctx: MethodContext) -> list[str]:
    return list(load_topology(ctx.topology_path)["services"])


def _count_records(inc_dir: Path) -> int:
    n = 0
    for f in ALL_FILES:
        p = Path(inc_dir) / "telemetry" / f
        if p.is_file():
            n += sum(1 for line in p.read_text(encoding="utf-8").splitlines() if line.strip())
    return n


def _full_read(inc_dir: Path) -> dict:
    n = _count_records(inc_dir)
    return {"records_offered": n, "records_included": n, "records_dropped": 0, "truncated": False}


# ---------------------------------------------------------------- A and B

def method_a(inc_dir: Path, incident_id: str, ctx: MethodContext) -> MethodOutcome:
    contents, trunc = build_prompt(Path(inc_dir) / "telemetry", incident_id, ctx.cfg.token_cap, None, ("logs.jsonl",))
    trunc["records_offered_all_files"] = _count_records(inc_dir)
    out = single_call(ctx, "A", incident_id, BASELINE_SYSTEM, contents, response_schema(_services(ctx)))
    out.truncation = trunc
    return out


def method_b(inc_dir: Path, incident_id: str, ctx: MethodContext) -> MethodOutcome:
    topo_text = Path(ctx.topology_path).read_text(encoding="utf-8")
    contents, trunc = build_prompt(Path(inc_dir) / "telemetry", incident_id, ctx.cfg.token_cap, topo_text, ALL_FILES)
    out = single_call(ctx, "B", incident_id, BASELINE_SYSTEM, contents, response_schema(_services(ctx)))
    out.truncation = trunc
    return out


# ---------------------------------------------------------------- C (the pipeline) and C0

def method_c(inc_dir: Path, incident_id: str, ctx: MethodContext) -> MethodOutcome:
    s = ctx.cfg.settings
    s.topology_path = Path(ctx.topology_path)
    rec = investigate(inc_dir, settings=s, client=ctx.client, run_id=incident_id,
                      prompt_log_dir=ctx.prompt_log_dir)
    diag = rec["diagnosis"]
    u = diag["usage"]
    calls = rec.get("llm_calls") or []
    n429 = sum(count_429(c.get("retry_log")) for c in calls if c.get("ok"))
    n429 += sum(count_429(c["error"].get("retry_log"), c["error"].get("status")) for c in calls if not c.get("ok"))
    usage = {"model": u["model"], "calls": u["calls"], "input_tokens": u["input_tokens"],
             "output_tokens": u["output_tokens"], "latency_s": u["latency_s"],
             "http_retries": u.get("http_retries", 0), "http_429": n429, "cache_hits": rec.get("cache_hits", 0),
             "spacing_wait_s": round(sum(c.get("spacing_wait_s", 0.0) for c in calls if c.get("ok")), 3),
             "cost_usd": ctx.cfg.cost(u["input_tokens"], u["output_tokens"]),
             "call_cap": u.get("call_cap"), "budget_cap_hit": rec.get("budget_cap_hit", False)}
    gates = (rec.get("verifier") or {}).get("gates_fired") or []
    if rec.get("failure"):
        status, failure = "api_failure", rec["failure"]
    elif "no_llm_output" in gates:
        status, failure = "invalid_output", {"kind": "no_valid_output_after_repair",
                                             "message": diag.get("abstain_reason")}
    else:
        status, failure = "ok", None
    extra = {k: rec.get(k) for k in ("bundle", "bundle_stats", "verifier", "analysis", "llm_calls", "prompt",
                                      "schema_errors", "budget_cap_hit")}
    trunc = {**_full_read(inc_dir), "bundle_items_dropped": (rec.get("bundle_stats") or {}).get("truncated_items")}
    return MethodOutcome(diag, status, failure=failure, usage=usage, truncation=trunc, extra=extra)


def c_bundle(inc_dir: Path, incident_id: str, ctx: MethodContext) -> tuple[dict, list[str]]:
    """C's evidence bundle, built exactly as the pipeline's offline CLI path builds it."""
    s = ctx.cfg.settings
    tel = load_run(inc_dir)
    g = build_graph(tel, load_topology(ctx.topology_path))
    an = analyze(tel, s.params)
    cands = rank_candidates(an, g)
    gate = missing_data_gate(cands, an, g)
    return build_bundle(tel, an, g, cands, gate, s.params, incident_id), list(g.services)


def method_c0(inc_dir: Path, incident_id: str, ctx: MethodContext) -> MethodOutcome:
    bundle, services = c_bundle(inc_dir, incident_id, ctx)
    out = single_call(ctx, "C0", incident_id, C_SYSTEM, initial_contents(bundle), response_schema(services))
    out.truncation = {**_full_read(inc_dir), "bundle_items_dropped": bundle.get("truncation", {}).get("items_dropped")}
    out.extra = {"bundle": bundle}
    return out


# ---------------------------------------------------------------- no-LLM references

def method_r(inc_dir: Path, incident_id: str, ctx: MethodContext) -> MethodOutcome:
    """Conventional monitoring: the service with the most ERROR/CRITICAL log lines (ties: alphabetical)."""
    counts: dict[str, list[int]] = {}
    p = Path(inc_dir) / "telemetry" / "logs.jsonl"
    lines = p.read_text(encoding="utf-8").splitlines() if p.is_file() else []
    for n, line in enumerate(lines, start=1):
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if str(r.get("level", "")).upper() in ("ERROR", "CRITICAL"):
            counts.setdefault(r.get("service", "?"), []).append(n)
    ranking = sorted(counts.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    base = {k: None for k in DIAGNOSIS_KEYS}
    base.update(run_id=incident_id, affected_components=[], hypotheses=[], uncertainties=[],
                additional_evidence_needed=[], usage={k: NO_LLM_USAGE[k] for k in
                                                      ("model", "calls", "input_tokens", "output_tokens", "latency_s")},
                human_review={"state": "pending"},
                proposed_action={"description": "none (rule-based reference)", "dry_run_command": "",
                                 "requires_approval": True})
    if not ranking:
        base.update(abstain=True, abstain_reason="no ERROR log lines in the window", confidence=0.0, evidence=[])
    else:
        svc, ns = ranking[0]
        total = sum(len(v) for _, v in ranking)
        base.update(abstain=False, root_cause_component=svc, mechanism=None,
                    confidence=round(len(ns) / total, 3),
                    evidence=[{"eid": f"L:{svc}:{n}", "claim": f"{svc} ERROR log line"} for n in ns[:3]],
                    uncertainties=[f"error log counts: {', '.join(f'{s}={len(v)}' for s, v in ranking)}"])
    return MethodOutcome(base, "ok", usage=dict(NO_LLM_USAGE), truncation=_full_read(inc_dir))


def method_abstain(inc_dir: Path, incident_id: str, ctx: MethodContext) -> MethodOutcome:
    d = {"run_id": incident_id, "abstain": True, "abstain_reason": "always-abstain reference",
         "root_cause_component": None, "mechanism": None, "affected_components": [], "confidence": 0.0,
         "hypotheses": [], "evidence": [], "uncertainties": [], "additional_evidence_needed": [],
         "proposed_action": {"description": "none (reference)", "dry_run_command": "", "requires_approval": True},
         "usage": {k: NO_LLM_USAGE[k] for k in ("model", "calls", "input_tokens", "output_tokens", "latency_s")},
         "human_review": {"state": "pending"}}
    n = _count_records(inc_dir)
    return MethodOutcome(d, "ok", usage=dict(NO_LLM_USAGE),
                         truncation={"records_offered": n, "records_included": 0, "records_dropped": 0,
                                     "truncated": False})


METHODS = {"A": method_a, "B": method_b, "C": method_c, "C0": method_c0, "R": method_r, "ABSTAIN": method_abstain}


def run_method(name: str, inc_dir: Path, incident_id: str, ctx: MethodContext) -> MethodOutcome:
    return METHODS[name](inc_dir, incident_id, ctx)
