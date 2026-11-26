"""Stage 5 prompt + structured-output schema. The prompt only ever contains the evidence bundle:
never ground truth, scenario files, run ids or file paths (the incident gets an opaque id).
"""
from __future__ import annotations

import hashlib
import json

from .config import MECHANISMS

PROMPT_VERSION = "c-v1"

SYSTEM = """You are an incident investigation assistant for a small microservice system.
You receive an EVIDENCE BUNDLE produced by a deterministic pre-analysis of the telemetry. It is the only
data you have. Produce a root-cause HYPOTHESIS as JSON that matches the response schema.

Rules
1. Cite only eids that appear verbatim in the bundle. Never invent, alter or guess an eid.
   Each evidence claim and each hypothesis rationale must NAME the service that the cited record belongs to.
2. The label is where the fault ORIGINATED (root_cause_component) and the fault mechanism (one enum value).
   Propagated effects (timeouts and 500s at callers, a pool filling up because calls got slow) are evidence,
   not the label.
3. Direction: "A -> B" means A calls B, so B is DOWNSTREAM of A. Faults spread UPSTREAM to callers, so the
   origin's first anomaly is normally no later than its callers' first anomalies (within onset_tolerance_s).
   The time_aware_ranking applies this rule; follow it unless the evidence clearly contradicts it.
   Never choose a service just because it logs the most errors.
4. Give 1 to 3 competing hypotheses, most likely first. Likelihoods are probabilities that sum to at most 1.
   Each hypothesis needs at least one supporting eid; list contradicting eids where they exist.
5. affected_components = services UPSTREAM of the root cause (its callers, transitively) that show symptoms.
   Never list the root cause itself.
6. ABSTAIN (abstain=true, root_cause_component=null, mechanism=null, abstain_reason filled in) when
   a) telemetry of a plausible origin is missing (see data_coverage), or
   b) two or more hypotheses fit the evidence about equally well and nothing in the bundle separates them.
   When abstaining because of ambiguity, still list the competing hypotheses (at most 3). Never force a
   confident single answer that the evidence cannot support.
7. additional_evidence_needed: the specific telemetry (service, signal, time range) that would separate the
   hypotheses or fill the gap. Leave it empty only when the evidence is decisive.
8. Everything you output is a hypothesis for a human reviewer. confidence = your probability that the top
   hypothesis is right on BOTH component and mechanism.
9. proposed_action is a dry-run suggestion that a human must approve; it is never executed automatically.
   dry_run_command must be read-only or a dry run (for example a describe/get/diff command).

Mechanisms (exactly one is the origin's):
- process_crash: the process stops; its telemetry stops or callers see connection refused / unavailable;
  its request_rate drops.
- latency_injection: the service gets slow (p95 latency and span durations rise) while its own requests
  mostly still succeed; errors show up at callers as timeouts.
- error_injection: the service itself returns errors (error spans, error_rate up) without a latency rise first.
- bad_config_value: a wrong configuration value at the service (a limit, pool size, timeout, endpoint)
  makes it misbehave; look for configuration-related log lines or changed configuration-like metrics.
- resource_exhaustion: a resource of the service (cpu, memory, connection pool) runs out FIRST, and latency
  or errors follow the saturation.
"""


def response_schema(services: list[str]) -> dict:
    """Gemini structured-output schema (OpenAPI subset). The pipeline adds run_id, usage, human_review."""
    eids = {"type": "array", "items": {"type": "string"}}
    return {
        "type": "object",
        "properties": {
            "abstain": {"type": "boolean"},
            "abstain_reason": {"type": "string", "nullable": True},
            "root_cause_component": {"type": "string", "enum": services, "nullable": True},
            "mechanism": {"type": "string", "enum": MECHANISMS, "nullable": True},
            "affected_components": {"type": "array", "items": {"type": "string", "enum": services}},
            "confidence": {"type": "number"},
            "hypotheses": {"type": "array", "maxItems": 3, "items": {
                "type": "object",
                "properties": {
                    "component": {"type": "string", "enum": services},
                    "mechanism": {"type": "string", "enum": MECHANISMS},
                    "likelihood": {"type": "number"},
                    "supporting_eids": eids,
                    "contradicting_eids": eids,
                    "rationale": {"type": "string"},
                },
                "required": ["component", "mechanism", "likelihood", "supporting_eids", "contradicting_eids", "rationale"],
            }},
            "evidence": {"type": "array", "items": {
                "type": "object",
                "properties": {"eid": {"type": "string"}, "claim": {"type": "string"}},
                "required": ["eid", "claim"],
            }},
            "uncertainties": {"type": "array", "items": {"type": "string"}},
            "additional_evidence_needed": {"type": "array", "items": {"type": "string"}},
            "proposed_action": {"type": "object", "properties": {
                "description": {"type": "string"}, "dry_run_command": {"type": "string"}},
                "required": ["description", "dry_run_command"]},
        },
        "required": ["abstain", "abstain_reason", "root_cause_component", "mechanism", "affected_components",
                     "confidence", "hypotheses", "evidence", "uncertainties", "additional_evidence_needed",
                     "proposed_action"],
    }


def initial_contents(bundle: dict) -> list[dict]:
    text = ("EVIDENCE BUNDLE (JSON):\n" + json.dumps(bundle, indent=1, ensure_ascii=False) +
            "\n\nReturn only the JSON diagnosis.")
    return [{"role": "user", "parts": [{"text": text}]}]


def repair_contents(bundle: dict, previous_text: str, problems: list[str], valid_eids: list[str]) -> list[dict]:
    fix = ("Your answer failed automatic verification:\n- " + "\n- ".join(problems) +
           "\n\nReturn the complete corrected JSON. Cite ONLY these eids (they are the ones in the bundle): "
           + ", ".join(valid_eids) +
           ". Each claim/rationale must name the service the cited record belongs to. If the evidence no "
           "longer supports a confident answer, abstain and say why.")
    return initial_contents(bundle) + [
        {"role": "model", "parts": [{"text": previous_text}]},
        {"role": "user", "parts": [{"text": fix}]},
    ]


def prompt_hash() -> str:
    return hashlib.sha256((PROMPT_VERSION + SYSTEM + json.dumps(response_schema(["x"]))).encode()).hexdigest()
