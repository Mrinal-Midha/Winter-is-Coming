"""Shared plumbing for the LLM investigators (A, B): the client, the prompt log, usage accounting and
turning the model's JSON into a CONTRACT 2.4 diagnosis.

A, B and C call the SAME client interface (pipeline.gemini.GeminiClient.generate, or the pipeline's
deterministic MockClient in tests). There is no model fallback: only GEMINI_MODEL is ever called.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from pipeline.gemini import GeminiClient, LLMError, LLMResult
from pipeline.investigate import client_label
from pipeline.mock_client import MockClient

from ..common import EvalConfig, sha256_text

DIAGNOSIS_KEYS = ["run_id", "abstain", "abstain_reason", "root_cause_component", "mechanism",
                  "affected_components", "confidence", "hypotheses", "evidence", "uncertainties",
                  "additional_evidence_needed", "proposed_action", "usage", "human_review"]


@dataclass
class MethodContext:
    cfg: EvalConfig
    client: object                          # anything with generate(system, contents, schema) -> LLMResult
    prompt_log_dir: Path | None
    topology_path: Path

    @property
    def client_name(self) -> str:
        return client_label(self.client)     # "gemini" only for the real GeminiClient


@dataclass
class MethodOutcome:
    diagnosis: dict | None
    status: str                              # ok | api_failure | invalid_output
    failure: dict | None = None
    usage: dict = field(default_factory=dict)
    truncation: dict = field(default_factory=dict)
    raw_texts: list[str] = field(default_factory=list)
    extra: dict = field(default_factory=dict)


def make_client(cfg: EvalConfig):
    """The real client for A, B and C alike (C0 is derived from C's first call). GeminiClient builds the pipeline's CallSpacer
    (pipeline/ratelimit.py): one per-model state file in PIPELINE_RATE_STATE_DIR, shared by every process and
    worktree on this machine, so the whole machine stays under the free-tier request rate. Every HTTP attempt,
    retries included, waits its turn."""
    if cfg.client == "gemini":
        from ..token_spacing import TokenSpacedGeminiClient   # request spacing + input-token budget (E18)
        return TokenSpacedGeminiClient(cfg.settings)
    return MockClient(max_http_retries=cfg.settings.max_http_retries)


def prompt_text(system: str, contents: list, schema: dict | None) -> str:
    """The exact payload of one model call, as stored in the prompt log (same format as the pipeline)."""
    return json.dumps({"system": system, "contents": contents, "response_schema": schema}, ensure_ascii=False)


def log_prompt(prompt_log_dir: Path | None, incident_id: str, method: str, call_index: int, text: str):
    """CONTRACT 2.7: results/prompt_log/<opaque_incident_id>/<method>-<call_index>.json"""
    if not prompt_log_dir:
        return
    d = Path(prompt_log_dir) / incident_id
    d.mkdir(parents=True, exist_ok=True)
    rec = {"incident_id": incident_id, "method": method, "call_index": call_index,
           "sha256": sha256_text(text), "text": text}
    (d / f"{method}-{call_index}.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")


def count_429(retry_log: list | None, final_status=None) -> int:
    n = sum(1 for r in (retry_log or []) if r.get("status") == 429)
    return n + (1 if final_status == 429 else 0)


def usage_from(cfg: EvalConfig, model: str, results: list[LLMResult], errors: list[LLMError]) -> dict:
    in_tok = sum(r.input_tokens for r in results)
    out_tok = sum(r.output_tokens for r in results)
    return {
        "model": model,
        "calls": len(results) + len(errors),
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "latency_s": round(sum(r.latency_s for r in results), 3),
        "http_retries": sum(max(r.http_attempts - 1, 0) for r in results) + sum(max(e.attempts - 1, 0) for e in errors),
        "http_429": sum(count_429(r.retry_log) for r in results) + sum(count_429(e.retry_log, e.status) for e in errors),
        "cache_hits": sum(1 for r in results if r.cached),
        "spacing_wait_s": round(sum(getattr(r, "spacing_wait_s", 0.0) for r in results), 3),
        "cost_usd": cfg.cost(in_tok, out_tok),
    }


def single_call(ctx: MethodContext, method: str, incident_id: str, system: str, contents: list,
                schema: dict) -> MethodOutcome:
    """One model call, no repair and no verifier (A, B). The output is used exactly as returned, plus
    the runner-owned fields (run_id = opaque id, usage, human_review, requires_approval=true)."""
    log_prompt(ctx.prompt_log_dir, incident_id, method, 1, prompt_text(system, contents, schema))
    model = ctx.cfg.settings.model if ctx.client_name == "gemini" else "mock"
    try:
        res = ctx.client.generate(system, contents, schema)
    except LLMError as e:
        return MethodOutcome(None, "api_failure", failure=e.to_dict(), usage=usage_from(ctx.cfg, model, [], [e]))
    usage = usage_from(ctx.cfg, model, [res], [])
    diag, problem = to_diagnosis(res.text, incident_id, usage)
    if diag is None:
        return MethodOutcome(None, "invalid_output", failure={"kind": "invalid_json", "message": problem},
                             usage=usage, raw_texts=[res.text])
    return MethodOutcome(diag, "ok", usage=usage, raw_texts=[res.text])


def to_diagnosis(text: str, incident_id: str, usage: dict) -> tuple[dict | None, str | None]:
    """Model JSON -> CONTRACT 2.4 diagnosis. Model fields are copied unchanged (missing ones stay missing,
    so the contract validator in the runner rejects them). Only runner-owned fields are added."""
    try:
        out = json.loads(text)
    except (json.JSONDecodeError, TypeError) as e:
        return None, f"unparsable JSON: {e}"
    if not isinstance(out, dict):
        return None, "output is not a JSON object"
    d = {}
    for k in DIAGNOSIS_KEYS:
        if k == "run_id":
            d[k] = incident_id
        elif k == "usage":
            d[k] = {kk: usage[kk] for kk in ("model", "calls", "input_tokens", "output_tokens", "latency_s")}
        elif k == "human_review":
            d[k] = {"state": "pending"}
        elif k == "proposed_action":
            pa = out.get(k)
            d[k] = {**pa, "requires_approval": True} if isinstance(pa, dict) else pa
        elif k in out:
            d[k] = out[k]
    extra = sorted(set(out) - set(DIAGNOSIS_KEYS))
    for k in extra:                          # unexpected keys stay visible so the validator flags them
        d[k] = out[k]
    return d, None
