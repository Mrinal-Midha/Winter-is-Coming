### 2.1 Run folder layout
```
runs/<run_id>/telemetry/logs.jsonl      # models see this
runs/<run_id>/telemetry/metrics.jsonl   # models see this
runs/<run_id>/telemetry/spans.jsonl     # models see this
scenarios/<scenario_id>.json            # ground truth, models NEVER see this
```
Telemetry must never contain: scenario ids, the word "inject", mechanism enum names, or any injector label.
 
### 2.2 Telemetry records (JSON lines)
- logs: `{"ts":"2026-01-01T10:00:00.123Z","service":"payments","level":"ERROR","msg":"timeout calling db","trace_id":"t1","request_id":"r1","extra":{}}`
- metrics: `{"ts":"...","service":"payments","name":"p95_latency_ms","value":812.0}`
  names: request_rate, error_rate, p95_latency_ms, cpu_pct, mem_mb, pool_in_use, pool_size
- spans: `{"trace_id":"t1","span_id":"s2","parent_span_id":"s1","service":"payments","operation":"charge","start_ts":"...","duration_ms":950,"status":"error"}` (status: ok|error|timeout)
Evidence ids (eids) are the file line number (1-based):
`L:<service>:<n>` logs, `M:<service>:<name>:<n>` metrics, `S:<span_id>` spans.
Include benign noise in healthy runs (cache misses, occasional retries, slow requests).
 
### 2.3 Scenario file (ground truth)
```json
{
 "scenario_id": "S01",
 "split": "dev",
 "pattern": "P1",
 "initiating_component": "payments",
 "mechanism": "latency_injection",
 "affected_services": ["orders","gateway"],
 "evidence_sufficiency": "sufficient",
 "expected_evidence": ["payments p95_latency_ms rises before orders timeouts"],
 "timing": {"warmup_s": 30, "inject_at_s": 30, "duration_s": 60},
 "params": {"latency_ms": 800}
}
```
evidence_sufficiency: sufficient | insufficient | conflicting.
 
### 2.4 Diagnosis output (every method A, B, C must emit exactly this)
```json
{
 "run_id": "...",
 "abstain": false,
 "abstain_reason": null,
 "root_cause_component": "payments",
 "mechanism": "latency_injection",
 "affected_components": ["orders","gateway"],
 "confidence": 0.0,
 "hypotheses": [
  {"component":"payments","mechanism":"latency_injection","likelihood":0.0,
   "supporting_eids":["M:payments:p95_latency_ms:41"],"contradicting_eids":[],"rationale":"..."}
 ],
 "evidence": [{"eid":"L:orders:12","claim":"orders timed out calling payments"}],
 "uncertainties": ["..."],
 "proposed_action": {"description":"...","dry_run_command":"...","requires_approval":true},
 "usage": {"model":"","calls":0,"input_tokens":0,"output_tokens":0,"latency_s":0.0},
 "human_review": {"state":"pending"}
}
```
The system only ever outputs "hypothesis" level claims. `human_review.state` is pending | confirmed | corrected | rejected and is set only by a person.
 
### 2.5 Fairness rules for baselines
- A: raw logs only, single prompt. B: same telemetry window as C, serialized into one prompt (truncated to the same token cap, report truncation). C: our pipeline.
- Same Gemini model, same window, same output schema, same scenarios. Record tokens, latency, calls (including C's extra calls) and cost (token prices come from config, not hard-coded).
- B vs C is the headline comparison. A is a simple reference. Name each baseline's specific limitation in the README.
 
### 2.6 Safety
- Investigation is read-only. Any proposed change is a dry run that needs explicit approval, and a person can block it.
- API key only in .env (git-ignored). Redact secrets from telemetry. Send nothing confidential (free-tier data may be used by Google).
- Handle HTTP 429 and temporary errors with bounded retries, backoff and a clear failure state. Report retries and failures.
