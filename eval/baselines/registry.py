"""The investigators. Each takes the staged opaque folder and returns a MethodOutcome.

  A        raw logs only, one prompt (simple reference)
  B        the same raw telemetry window as C + docs/topology.json, one prompt, same token cap (truncation reported)
  C        the pipeline, through pipeline.investigate.investigate (its public interface)
  C0       NOT a separate call: C's first raw model output (bundle prompt), before verifier, repair and gates.
           Derived from C's own investigation record by the runner (derive_c0), so C vs C0 is paired.
  R        no LLM: blame the service with the most ERROR/CRITICAL log lines (mechanism=null)
  ABSTAIN  always-abstain reference (no LLM)
"""
from __future__ import annotations

import json
from pathlib import Path

from pipeline.config import load_topology
from pipeline.investigate import investigate
from pipeline.prompt import response_schema

from .llm import DIAGNOSIS_KEYS, MethodContext, MethodOutcome, count_429, single_call, to_diagnosis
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


# ---------------------------------------------------------------- C (the pipeline) and C0 (derived from C)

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


C0_IGNORED_KEYS = ("alternatives_audit",)   # top-level keys a C output may carry that are not part of CONTRACT 2.4


def strip_c0_ignored_keys(text, extra: dict):
    """Drop C0_IGNORED_KEYS from the top level of C's raw first output before it is parsed into C0's diagnosis
    (DECISIONS E23). A no-op when none is present: the original text is returned unchanged, so every existing
    C0 result is unaffected. Only those keys are dropped; any other unexpected key still fails the schema check.
    raw_texts keep the original, unmodified response; extra["dropped_keys"] records what was removed."""
    if not isinstance(text, str):
        return text
    try:
        out = json.loads(text)
    except json.JSONDecodeError:
        return text                                  # unparsable: to_diagnosis reports it as before
    if not isinstance(out, dict):
        return text
    dropped = [k for k in C0_IGNORED_KEYS if k in out]
    if not dropped:
        return text                                  # no-op
    extra["dropped_keys"] = dropped
    return json.dumps({k: v for k, v in out.items() if k not in dropped}, ensure_ascii=False)


def derive_c0(c_out: MethodOutcome, incident_id: str, ctx: MethodContext) -> MethodOutcome:
    """C0 = C's FIRST raw model output (llm_calls[0].response_text) parsed into the diagnosis schema, with no
    verifier, no repair and no abstention gates. It is NOT a separate model call: C and C0 come from the same
    single investigation, so the comparison is paired. An unparsable first output is an invalid-output failure;
    a failed first call is an API failure (the schema check happens in the runner, as for every method)."""
    calls = (c_out.extra or {}).get("llm_calls") or []
    trunc = dict(c_out.truncation or {})
    extra = {"derived_from": "C", "c_call_index": 1}
    if not calls:
        return MethodOutcome(None, "error", failure={"kind": "no_model_call",
                                                     "message": "C made no model call to derive C0 from"},
                             usage=dict(NO_LLM_USAGE), truncation=trunc, extra=extra)
    first = calls[0]
    model = first.get("model") or ctx.cfg.settings.model
    if not first.get("ok"):
        err = first.get("error") or {}
        usage = {**NO_LLM_USAGE, "model": model, "calls": 1, "http_retries": max((err.get("attempts") or 1) - 1, 0),
                 "http_429": count_429(err.get("retry_log"), err.get("status"))}
        return MethodOutcome(None, "api_failure", failure=err, usage=usage, truncation=trunc, extra=extra)
    i, o = first.get("input_tokens", 0) or 0, first.get("output_tokens", 0) or 0
    usage = {"model": model, "calls": 1, "input_tokens": i, "output_tokens": o,
             "latency_s": first.get("latency_s", 0.0) or 0.0,
             "http_retries": max((first.get("http_attempts") or 1) - 1, 0), "http_429": count_429(first.get("retry_log")),
             "cache_hits": int(bool(first.get("cached"))), "spacing_wait_s": first.get("spacing_wait_s", 0.0) or 0.0,
             "cost_usd": ctx.cfg.cost(i, o)}
    text = first.get("response_text")
    diag, problem = to_diagnosis(strip_c0_ignored_keys(text, extra), incident_id, usage)
    if diag is None:
        return MethodOutcome(None, "invalid_output", failure={"kind": "invalid_json", "message": problem},
                             usage=usage, truncation=trunc, raw_texts=[text or ""], extra=extra)
    return MethodOutcome(diag, "ok", usage=usage, truncation=trunc, raw_texts=[text], extra=extra)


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


METHODS = {"A": method_a, "B": method_b, "C": method_c, "R": method_r, "ABSTAIN": method_abstain}
DERIVED = {"C0": "C", "B+": "B"}   # derived method -> the method whose record it is computed from


def run_method(name: str, inc_dir: Path, incident_id: str, ctx: MethodContext) -> MethodOutcome:
    if name in DERIVED:
        raise ValueError(f"{name} is derived from {DERIVED[name]}'s record (derive_c0), not run on its own")
    return METHODS[name](inc_dir, incident_id, ctx)
