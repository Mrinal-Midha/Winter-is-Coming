"""Deterministic mock model client (CONTRACT 2.8). Same interface as GeminiClient:

    generate(system, contents, schema) -> LLMResult      raises LLMError for (simulated) API failures

It never touches the network or the response cache and needs no API key. Each call consumes the next step
of a script; when the script runs out, every further call is "ok". Steps:

    "ok"             canned diagnosis JSON derived deterministically from the evidence bundle in the prompt
    "invented_eids"  the canned diagnosis plus eids that do not exist in the telemetry
    "invalid_json"   text that is not valid JSON
    "429" / "503"    an LLMError after the simulated retries are used up (clear failure state)
    "429_then_ok" / "503_then_ok"   two simulated retries, then the canned diagnosis
    {"output": <dict or str>}       exactly this output

The canned diagnosis is plumbing, not a method: results produced with the mock are labelled
"client": "mock" and must never appear in reported metrics.
"""
from __future__ import annotations

import json
import math
import re

from .gemini import LLMError, LLMResult

CLIENT_NAME = "mock"
_EID = re.compile(r"\b(?:L:[a-z][a-z0-9_-]*:\d+|M:[a-z][a-z0-9_-]*:[a-z0-9_]+:\d+|S:[A-Za-z0-9_.-]+)")
_BUNDLE_START = "EVIDENCE BUNDLE (JSON):\n"
_BUNDLE_END = "\n\nReturn only the JSON diagnosis."


def _tokens(text: str) -> int:
    return math.ceil(len(text) / 4)


def bundle_from_contents(contents: list[dict]) -> dict | None:
    """Recover the evidence bundle from the first user message (the prompt built by prompt.initial_contents)."""
    try:
        text = contents[0]["parts"][0]["text"]
        return json.loads(text[text.index(_BUNDLE_START) + len(_BUNDLE_START): text.rindex(_BUNDLE_END)])
    except (KeyError, IndexError, ValueError):
        return None


def _mechanism_guess(signals: dict) -> str:
    text = " ".join(signals.values())
    if "silence" in signals:
        return "process_crash"
    if "p95_latency_ms" in text or " slow " in f" {text} ":
        return "latency_injection"
    if "status=error" in text or "error_rate" in text:
        return "error_injection"
    if any(k in text for k in ("pool_in_use", "cpu_pct", "mem_mb")):
        return "resource_exhaustion"
    return "latency_injection"


def canned_diagnosis(bundle: dict | None) -> dict:
    """A deterministic answer built only from the bundle: top ranked suspect, crude mechanism guess."""
    empty_action = {"description": "Inspect the suspect service (mock).", "dry_run_command": "echo dry-run"}
    ranking = (bundle or {}).get("time_aware_ranking") or []
    if not ranking:
        return {"abstain": True, "abstain_reason": "mock: no suspect in the bundle", "root_cause_component": None,
                "mechanism": None, "affected_components": [], "confidence": 0.0, "hypotheses": [], "evidence": [],
                "uncertainties": ["mock client"], "additional_evidence_needed": ["telemetry for every service"],
                "proposed_action": empty_action}
    onsets = {o["service"]: o for o in bundle.get("first_anomaly_per_service", [])}
    top = ranking[0]["service"]
    sig = onsets.get(top, {}).get("by_signal", {})
    eids = sorted({e for v in sig.values() for e in _EID.findall(v)})
    mech = _mechanism_guess(sig)
    victims = [r["service"] for r in ranking[1:] if "likely a victim" in r["reason"] and top in r["reason"]]
    evidence = [{"eid": e, "claim": f"{top} first anomalous record"} for e in eids]
    for v in victims:
        for e in sorted({e for s in onsets.get(v, {}).get("by_signal", {}).values() for e in _EID.findall(s)})[:1]:
            evidence.append({"eid": e, "claim": f"{v} degraded after {top}"})
    blind = (bundle.get("data_coverage") or {}).get("services_with_no_telemetry") or []
    return {
        "abstain": bool(blind), "abstain_reason": f"mock: no telemetry for {', '.join(blind)}" if blind else None,
        "root_cause_component": None if blind else top, "mechanism": None if blind else mech,
        "affected_components": victims, "confidence": 0.3 if blind else 0.8,
        "hypotheses": [{"component": top, "mechanism": mech, "likelihood": 0.8, "supporting_eids": eids or [],
                        "contradicting_eids": [], "rationale": f"{top} is the top time-aware suspect (mock)"}],
        "evidence": evidence, "uncertainties": ["mock client: canned answer, not a model judgement"],
        "additional_evidence_needed": [f"{b} telemetry" for b in blind],
        "proposed_action": {"description": f"Inspect {top} (mock).", "dry_run_command": f"kubectl describe deployment {top}"},
    }


class MockClient:
    client_name = CLIENT_NAME

    def __init__(self, script: list | None = None, max_http_retries: int = 4, model: str = "mock"):
        self.script = list(script or [])
        self.max_http_retries = max_http_retries
        self.model = model
        self.calls: list[dict] = []          # every prompt received, for tests and audits

    def _result(self, system: str, contents: list[dict], text: str, attempts: int = 1, retry_log=None) -> LLMResult:
        prompt_text = system + json.dumps(contents, ensure_ascii=False)
        return LLMResult(text=text, model=self.model, input_tokens=_tokens(prompt_text), output_tokens=_tokens(text),
                         thoughts_tokens=0, latency_s=0.0, http_attempts=attempts, finish_reason="STOP",
                         retry_log=retry_log or [])

    def generate(self, system: str, contents: list[dict], schema: dict | None = None) -> LLMResult:
        self.calls.append({"system": system, "contents": contents})
        step = self.script.pop(0) if self.script else "ok"
        answer = canned_diagnosis(bundle_from_contents(contents))

        if isinstance(step, dict):
            out = step["output"]
            return self._result(system, contents, out if isinstance(out, str) else json.dumps(out))
        if step in ("429", "503"):
            status = int(step)
            log = [{"attempt": i, "status": status, "message": "mock: simulated failure", "wait_s": 0.0}
                   for i in range(1, self.max_http_retries + 1)]
            raise LLMError("retries_exhausted", f"mock: simulated HTTP {status}", status,
                           self.max_http_retries + 1, log)
        if step in ("429_then_ok", "503_then_ok"):
            status = int(step[:3])
            log = [{"attempt": i, "status": status, "message": "mock: simulated failure", "wait_s": 0.0} for i in (1, 2)]
            return self._result(system, contents, json.dumps(answer), attempts=3, retry_log=log)
        if step == "invalid_json":
            return self._result(system, contents, '{"abstain": false, "root_cause_component": "pay')
        if step == "invented_eids":
            comp = answer["root_cause_component"] or (answer["hypotheses"] or [{"component": "gateway"}])[0]["component"]
            fake = f"L:{comp}:99999"
            answer["evidence"].append({"eid": fake, "claim": f"{comp} logged a fatal error"})
            for h in answer["hypotheses"]:
                h["supporting_eids"] = h["supporting_eids"] + [fake, "M:nosuch:p95_latency_ms:1"]
            return self._result(system, contents, json.dumps(answer))
        if step == "ok":
            return self._result(system, contents, json.dumps(answer))
        raise ValueError(f"unknown mock step {step!r}")
