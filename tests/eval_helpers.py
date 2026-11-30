"""Helpers shared by the eval tests and tests/acceptance/. Offline: mock client or a mocked HTTP transport."""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
for p in (REPO, REPO / "tests"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import httpx  # noqa: E402

from eval.common import EvalConfig  # noqa: E402
from eval.run import run_incident  # noqa: E402
from eval.scoring.truth import fixture_runs  # noqa: E402
from pipeline.config import Settings  # noqa: E402
from pipeline.gemini import GeminiClient  # noqa: E402
from pipeline.mock_client import MockClient  # noqa: E402
from pipeline.ratelimit import CallSpacer  # noqa: E402

FX = {r.scenario_id: r for r in fixture_runs()}
CASCADE, MISSING = FX["FX01"], FX["FX02"]


def cfg(client: str = "mock", tmp: Path | None = None, **over) -> EvalConfig:
    s = Settings.load(use_cache=False, **over)
    s.model = s.model or "test-model"
    if tmp is not None:
        s.cache_dir = Path(tmp) / "cache"
    s.client = client
    return EvalConfig(settings=s, client=client, token_cap=120_000)


def run(ref, methods, tmp: Path, client=None, c=None, keep=None) -> dict:
    """Run methods on one fixture into tmp; returns {method: result record}."""
    tmp = Path(tmp)
    recs = run_incident(ref, list(methods), c or cfg(tmp=tmp), tmp / "results",
                        prompt_log_dir=tmp / "prompt_log", attempts_log=tmp / "attempts.log",
                        client=client if client is not None else MockClient(), keep=keep)
    return {r["method"]: r for r in recs}


def confident(component="payments", mechanism="latency_injection", eids=("M:payments:p95_latency_ms:26",)) -> dict:
    """A schema-valid confident diagnosis as a model would return it (no run_id/usage/human_review)."""
    return {"abstain": False, "abstain_reason": None, "root_cause_component": component, "mechanism": mechanism,
            "affected_components": ["orders", "gateway"], "confidence": 0.9,
            "hypotheses": [{"component": component, "mechanism": mechanism, "likelihood": 0.9,
                            "supporting_eids": list(eids), "contradicting_eids": [], "rationale": f"{component} slow"}],
            "evidence": [{"eid": e, "claim": f"{component} record"} for e in eids],
            "uncertainties": [], "additional_evidence_needed": [],
            "proposed_action": {"description": "inspect", "dry_run_command": "kubectl describe deploy payments"}}


MECHANISMS = ("process_crash", "latency_injection", "error_injection", "bad_config_value", "resource_exhaustion")


def c_answer(component="payments", mechanism="latency_injection", eids=("M:payments:p95_latency_ms:26",),
             audit: str = "ruled_out") -> dict:
    """A scripted answer for METHOD C: confident() plus an alternatives_audit (prompt c-v3), so it passes c-v3's
    verifier without an extra repair call. The pipeline at c-v1 simply ignores the key, and C's final
    diagnosis never carries it (CONTRACT 2.4). Never give this to A, B or B+: the audit is C's own component.

    audit="ruled_out": each other mechanism is ruled out by the cited record of `component`.
    audit="unknown":   for fixtures where `component`'s telemetry is ABSENT (no record of it can be cited):
                       each other mechanism is unknown, with `needed` naming the missing signals."""
    d = confident(component, mechanism, eids)
    if audit == "unknown":
        d["alternatives_audit"] = [
            {"mechanism": m, "status": "unknown", "eids": [],
             "reason": f"{component} has no telemetry in the window, so {m} at {component} cannot be settled",
             "likelihood": None, "needed": f"{component} p95_latency_ms, error_rate, cpu_pct and pool_in_use "
                                          f"for the incident window"}
            for m in MECHANISMS if m != mechanism]
        return d
    d["alternatives_audit"] = [
        {"mechanism": m, "status": "ruled_out", "eids": list(eids),
         "reason": f"the cited {component} record contradicts {m} at {component}", "likelihood": None, "needed": None}
        for m in MECHANISMS if m != mechanism]
    return d


def is_c_request(body: dict) -> bool:
    """C's prompt is the evidence bundle; A and B get raw telemetry."""
    return body["contents"][0]["parts"][0]["text"].startswith("EVIDENCE BUNDLE")


def c_aware_transport(b_text: str, c_text: str, counter: list | None = None) -> httpx.MockTransport:
    """Like gemini_transport, but C's requests get c_text and every other request gets b_text."""
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if counter is not None:
            counter.append(body)
        text = c_text if is_c_request(body) else b_text
        return httpx.Response(200, json={
            "candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 20}, "modelVersion": "test-model"})
    return httpx.MockTransport(handler)


def gemini_transport(text: str, counter: list | None = None) -> httpx.MockTransport:
    """A fake Gemini HTTP endpoint that always answers `text` (used to exercise the REAL client + cache)."""
    def handler(request: httpx.Request) -> httpx.Response:
        if counter is not None:
            counter.append(json.loads(request.content))
        return httpx.Response(200, json={
            "candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 20}, "modelVersion": "test-model"})
    return httpx.MockTransport(handler)


def failing_transport() -> httpx.MockTransport:
    def handler(request):
        raise AssertionError("network must not be used: the response cache should answer")
    return httpx.MockTransport(handler)


def real_client(c: EvalConfig, transport, tmp: Path | None = None) -> GeminiClient:
    """The real client over a fake transport. Offline tests use a private, zero-interval spacer so they never
    touch (or wait on) the machine-wide rate-limit state that live runs share."""
    c.settings.api_key = "test-key-not-real"
    spacer = CallSpacer(c.settings.model, 0.0, state_dir=Path(tmp or c.settings.cache_dir) / "spacing")
    return GeminiClient(c.settings, transport=transport, sleep=lambda s: None, spacer=spacer)
