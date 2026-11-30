"""Method B+, "bounded evidence repair" (introduced 2026-11-27 AFTER inspecting dev failures, DECISIONS E21;
contract tightened in E27). A separate method; B is never replaced or changed.

B+ is derived from B:
- It reuses B's ORIGINAL first response (the stored B result, identical to the cached response). It makes no
  new first call.
- If that response passed validation, B+ is exactly B's output (no extra call).
- If B failed schema or evidence-id format validation (status invalid_output), B+ makes AT MOST ONE bounded
  repair call. The repair prompt repeats B's original input unchanged (so the valid eids are visible), then
  B's original answer, then the validation errors, and asks ONLY to correct the evidence ids.
- The repair is ACCEPTED only under the bounded-evidence-repair contract (judge_repair, bplus-contract-v2):
  every field outside the evidence list is byte-identical to the first response, except id-only fixes of
  malformed ids inside the hypotheses (same kind, same line number, and the identical old->new substitution
  applied to an evidence item in the same response; E28); the evidence list keeps its item
  count and order and only each item's eid and claim text may change; the top answer is unchanged
  (abstain flag, root_cause_component, mechanism, first hypothesis' (component, mechanism)). Otherwise it is
  REJECTED and the invalid original stands (counted wrong). Every changed eid and claim text is recorded.
- No repair is attempted when B's original cannot be parsed (there is no answer to keep), when B failed with
  an API error, or when B crashed. Those B+ results equal B's failure.
- Usage = B's first call + the repair call, so B+'s cost is end to end. "B+ over B" in the report is the
  repair cost alone.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from pipeline.gemini import LLMError
from pipeline.prompt import response_schema

from .llm import MethodContext, MethodOutcome, count_429, log_prompt, prompt_text, to_diagnosis
from .prompts import BASELINE_SYSTEM, build_prompt

REPAIR_VERSION = "bplus-repair-v2"      # v1 repair text; its system text (B's) now embeds the shared definitions (E31)
CONTRACT_VERSION = "bplus-contract-v3"   # bounded evidence repair (E27) + id-only fixes in hypotheses (E28)

# CONTRACT 2.2 eid grammar (same as the contract validator), and the parts an id-only fix must keep.
_EID_OK = re.compile(r"^(?:L:[a-z][a-z0-9_-]*:[1-9]\d*|M:[a-z][a-z0-9_-]*:[a-z0-9_]+:[1-9]\d*|S:[A-Za-z0-9_.-]+)$")
_TAIL_NUM = re.compile(r":([1-9]\d*)$")
ALL_FILES = ("logs.jsonl", "metrics.jsonl", "spans.jsonl")
REPAIR_TEXT = (
    "Your answer above failed automatic validation:\n- {errors}\n\n"
    "Correct ONLY the evidence ids. Every eid must be copied exactly from the start of an input line: "
    "L:<service>:<line> for logs, M:<service>:<metric>:<line> for metrics, S:<span_id> for spans. "
    "Do not change anything else: keep abstain, abstain_reason, root_cause_component, mechanism, "
    "affected_components, confidence, the hypotheses (their order, components, mechanisms and likelihoods) and "
    "all other fields exactly as they are. Return the complete corrected JSON."
)


def top_answer(d: dict | None):
    """The answer a repair may not change."""
    if not isinstance(d, dict):
        return None
    hyps = d.get("hypotheses") or []
    h0 = hyps[0] if hyps and isinstance(hyps[0], dict) else {}
    return (d.get("abstain") is True, d.get("root_cause_component"), d.get("mechanism"),
            (h0.get("component"), h0.get("mechanism")) if h0 else None)


def repair_template_hash() -> str:
    from ..common import sha256_text
    return sha256_text(REPAIR_VERSION + CONTRACT_VERSION + BASELINE_SYSTEM + REPAIR_TEXT)


def _add_usage(base: dict, res, ctx: MethodContext, failed: LLMError | None = None) -> dict:
    u = dict(base)
    u["calls"] = u.get("calls", 0) + 1
    if failed is not None:
        u["http_retries"] = u.get("http_retries", 0) + max((failed.attempts or 1) - 1, 0)
        u["http_429"] = u.get("http_429", 0) + count_429(failed.retry_log, failed.status)
    else:
        u["input_tokens"] = u.get("input_tokens", 0) + res.input_tokens
        u["output_tokens"] = u.get("output_tokens", 0) + res.output_tokens
        u["latency_s"] = round(u.get("latency_s", 0.0) + res.latency_s, 3)
        u["http_retries"] = u.get("http_retries", 0) + max(res.http_attempts - 1, 0)
        u["http_429"] = u.get("http_429", 0) + count_429(res.retry_log)
        u["cache_hits"] = u.get("cache_hits", 0) + int(res.cached)
        u["spacing_wait_s"] = round(u.get("spacing_wait_s", 0.0) + getattr(res, "spacing_wait_s", 0.0), 3)
    u["cost_usd"] = ctx.cfg.cost(u.get("input_tokens", 0), u.get("output_tokens", 0))
    return u


def derive_bplus(b_out: MethodOutcome, incident_id: str, ctx: MethodContext, inc_dir: Path) -> MethodOutcome:
    base_usage = dict(b_out.usage or {})
    trunc = dict(b_out.truncation or {})
    raw = list(b_out.raw_texts or [])
    extra = {"derived_from": "B", "repair": {"attempted": False}}

    if b_out.status == "ok":
        extra["repair"]["reason"] = "B passed validation: B+ is B's output, no repair call"
        return MethodOutcome(json.loads(json.dumps(b_out.diagnosis)), "ok", usage=base_usage, truncation=trunc,
                             raw_texts=raw, extra=extra)
    if b_out.status != "invalid_output":
        extra["repair"]["reason"] = f"B ended in {b_out.status}: no repair (only validation failures are repaired)"
        return MethodOutcome(None, b_out.status, failure=b_out.failure, usage=base_usage, truncation=trunc,
                             raw_texts=raw, extra=extra)

    orig_text = raw[0] if raw else None
    orig, _ = to_diagnosis(orig_text, incident_id, base_usage) if orig_text else (None, None)
    if orig is None:
        extra["repair"]["reason"] = "B's original is not parseable JSON: there is no answer to keep, no repair"
        return MethodOutcome(None, "invalid_output", failure=b_out.failure, usage=base_usage, truncation=trunc,
                             raw_texts=raw, extra=extra)

    f = b_out.failure or {}
    errors = f.get("errors") or [str(f.get("message", "validation failed"))]
    b_contents, _ = build_prompt(Path(inc_dir) / "telemetry", incident_id, ctx.cfg.token_cap,
                                 Path(ctx.topology_path).read_text(encoding="utf-8"), ALL_FILES)
    from pipeline.config import load_topology
    schema = response_schema(list(load_topology(ctx.topology_path)["services"]))
    contents = b_contents + [{"role": "model", "parts": [{"text": orig_text}]},
                             {"role": "user", "parts": [{"text": REPAIR_TEXT.format(errors="\n- ".join(errors))}]}]
    log_prompt(ctx.prompt_log_dir, incident_id, "B+", 2, prompt_text(BASELINE_SYSTEM, contents, schema))
    rep = {"attempted": True, "call_index": 2, "validation_errors": errors, "original_top": top_answer(orig)}
    extra["repair"] = rep
    invalid_original = lambda kind, msg, usage: MethodOutcome(
        orig, "invalid_output", failure={"kind": kind, "message": msg, "original_failure": f}, usage=usage,
        truncation=trunc, raw_texts=raw, extra=extra)
    try:
        res = ctx.client.generate(BASELINE_SYSTEM, contents, schema)
    except LLMError as e:
        rep.update(outcome="repair_api_failure", error=e.to_dict())
        return invalid_original("repair_api_failure", f"repair call failed ({e.kind}); the invalid original stands",
                                _add_usage(base_usage, None, ctx, failed=e))
    usage = _add_usage(base_usage, res, ctx)
    raw.append(res.text)
    repaired, problem = to_diagnosis(res.text, incident_id, usage)
    if repaired is None:
        rep.update(outcome="repair_unparsable", message=problem)
        return invalid_original("repair_unparsable", f"repaired answer is not valid JSON ({problem}); "
                                "the invalid original stands", usage)
    rep["repaired_top"] = top_answer(repaired)
    verdict = judge_repair(json.loads(orig_text), json.loads(res.text))
    rep.update(contract=CONTRACT_VERSION, **{k: v for k, v in verdict.items() if k != "message"})
    if not verdict["accepted"]:
        return invalid_original(f"repair_{verdict['outcome']}", verdict["message"], usage)
    return MethodOutcome(repaired, "ok", usage=usage, truncation=trunc, raw_texts=raw, extra=extra)


def _b(v) -> bytes:
    return json.dumps(v, ensure_ascii=False).encode("utf-8")


def is_id_only_fix(old, new) -> bool:
    """An id-only fix (E28): the OLD id was malformed, the NEW id is well formed, and both keep the same kind
    (L, M or S) and, for L and M, the same line number. It restores missing segments; it cannot point elsewhere."""
    if not isinstance(old, str) or not isinstance(new, str) or old == new:
        return False
    if _EID_OK.match(old) or not _EID_OK.match(new):
        return False
    if old[:2] != new[:2]:
        return False
    if new.startswith(("L:", "M:")):
        mo, mn = _TAIL_NUM.search(old), _TAIL_NUM.search(new)
        return bool(mo and mn and mo.group(1) == mn.group(1))
    return True                                         # S: a malformed span id replaced by a well-formed one


def _hypotheses_differ_only_by_id_fixes(oh, nh, fixes: list, mirrored: set) -> bool:
    """Same hypotheses, same order, same keys and key order; every field byte-identical except elements of
    supporting_eids / contradicting_eids (same list length). Each changed element must (a) be an id-only fix and
    (b) be exactly an old->new substitution that was also applied to an evidence item in the same response.
    No other character of any hypothesis may change."""
    if not isinstance(oh, list) or not isinstance(nh, list) or len(oh) != len(nh):
        return False
    for i, (a, b) in enumerate(zip(oh, nh)):
        if not isinstance(a, dict) or not isinstance(b, dict) or list(a) != list(b):
            return False
        for k in a:
            if k in ("supporting_eids", "contradicting_eids"):
                la, lb = a[k], b[k]
                if not isinstance(la, list) or not isinstance(lb, list) or len(la) != len(lb):
                    return False
                for j, (x, y) in enumerate(zip(la, lb)):
                    if x == y:
                        continue
                    if not is_id_only_fix(x, y) or (x, y) not in mirrored:
                        return False
                    fixes.append({"hypothesis": i, "field": k, "index": j, "old": x, "new": y})
            elif _b(a[k]) != _b(b[k]):
                return False
    return True


def judge_repair(orig: dict, rep: dict) -> dict:
    """The bounded-evidence-repair contract (bplus-contract-v3, DECISIONS E27 + E28), on the raw model JSON objects:
      1. the top answer is unchanged;
      2. every field outside the evidence list is byte-identical to the first response (same keys, same order of
         keys, same serialized value), EXCEPT id-only fixes inside the hypotheses' supporting/contradicting eid
         lists (E28): a malformed id restored to a well-formed one of the same kind and line number, AND the
         identical old->new substitution was applied to an evidence item in the same response;
      3. the evidence list keeps its item count and order, and in each item only "eid" and "claim" may change
         (same keys, every other key byte-identical).
    Every changed eid and every changed claim text is recorded, accepted or not."""
    eid_changes, claim_changes = [], []
    oe, ne = orig.get("evidence"), rep.get("evidence")
    if isinstance(oe, list) and isinstance(ne, list):
        for i, (a, b) in enumerate(zip(oe, ne)):
            if isinstance(a, dict) and isinstance(b, dict):
                if a.get("eid") != b.get("eid"):
                    eid_changes.append({"index": i, "old": a.get("eid"), "new": b.get("eid")})
                if a.get("claim") != b.get("claim"):
                    claim_changes.append({"index": i, "old": a.get("claim"), "new": b.get("claim")})
    out = {"eid_changes": eid_changes, "claim_changes": claim_changes, "outside_evidence_changed": [],
           "evidence_problems": []}
    to, tr = top_answer(orig), top_answer(rep)
    if to != tr:
        return {**out, "accepted": False, "outcome": "rejected_answer_changed",
                "message": f"repair changed the top answer from {to} to {tr}; rejected, the invalid original stands"}
    outside_o = [k for k in orig if k != "evidence"]
    outside_n = [k for k in rep if k != "evidence"]
    hyp_fixes: list[dict] = []
    out["hypothesis_eid_fixes"] = hyp_fixes
    changed = sorted({k for k in set(outside_o) | set(outside_n)
                      if k not in orig or k not in rep or _b(orig[k]) != _b(rep[k])})
    mirrored = {(c["old"], c["new"]) for c in eid_changes}          # substitutions applied in the evidence list
    if "hypotheses" in changed and _hypotheses_differ_only_by_id_fixes(orig.get("hypotheses"), rep.get("hypotheses"),
                                                                       hyp_fixes, mirrored):
        changed.remove("hypotheses")                    # id-only fixes inside the hypotheses are allowed (E28)
    else:
        hyp_fixes.clear()
    if not changed and outside_o != outside_n:
        changed = ["(key order outside the evidence list)"]
    out["outside_evidence_changed"] = changed
    if changed:
        return {**out, "accepted": False, "outcome": "rejected_outside_evidence_changed",
                "message": f"repair changed fields outside the evidence list: {changed}; rejected, the invalid "
                           f"original stands"}
    problems = []
    if not isinstance(oe, list) or not isinstance(ne, list):
        problems.append("evidence is not a list")
    elif len(oe) != len(ne):
        problems.append(f"evidence item count changed ({len(oe)} -> {len(ne)})")
    else:
        for i, (a, b) in enumerate(zip(oe, ne)):
            if not isinstance(a, dict) or not isinstance(b, dict) or list(a) != list(b):
                problems.append(f"evidence[{i}]: keys changed")
                continue
            for k in a:
                if k not in ("eid", "claim") and _b(a[k]) != _b(b[k]):
                    problems.append(f"evidence[{i}].{k} changed")
    out["evidence_problems"] = problems
    if problems:
        return {**out, "accepted": False, "outcome": "rejected_evidence_structure_changed",
                "message": f"repair changed the evidence list beyond ids and claim text: {problems}; rejected, the "
                           f"invalid original stands"}
    return {**out, "accepted": True, "outcome": "accepted",
            "message": f"accepted: {len(eid_changes)} evidence id(s) and {len(claim_changes)} claim text(s) changed"}
