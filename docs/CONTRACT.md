### 2.1 Run folder layout
```
runs/<run_id>/telemetry/logs.jsonl      # models see this
runs/<run_id>/telemetry/metrics.jsonl   # models see this
runs/<run_id>/telemetry/spans.jsonl     # models see this
scenarios/<scenario_id>.json            # ground truth, models NEVER see this
benchmark/<run_id>/telemetry/*.jsonl    # frozen benchmark runs: tracked in git, hashed in the manifest
```
Telemetry must never contain: scenario ids, the word "inject", mechanism enum names, or any injector label.
Run naming: run_id = `<scenario_id>-<seed>` (for example S01-7). The run id is for bookkeeping only. It must never appear inside telemetry content, and it must never be put into any model prompt: each incident given to a method gets an opaque id instead. The leakage test checks each run's telemetry for that run's own scenario id (taken from the folder name) as well as all mechanism names, the word "inject", ground-truth keys and pattern ids. The service check reads docs/topology.json instead of a hard-coded list. runs/ is git-ignored scratch space. A benchmark run is generated once, copied into the tracked benchmark/ folder, hashed and never regenerated; the final evaluation reads benchmark/ only, and the contract and leakage tests validate benchmark/ exactly like runs/. The benchmark holds exactly one seed per scenario (one benchmark/<scenario_id>-<seed> folder per scenario), so the eids cited in a scenario's distinguishing_evidence are stable; other seeds may exist only in runs/ scratch space.
 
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
 "pattern": "P2",
 "initiating_component": "payments",
 "mechanism": "latency_injection",
 "affected_services": ["orders","gateway"],
 "diagnosability": "diagnosable",
 "reviewed_by": null,
 "consistent_set": [{"component":"payments","mechanism":"latency_injection"}],
 "distinguishing_evidence": ["M:payments:p95_latency_ms:26 rises at 10:00:30 while M:payments:pool_in_use:28 is still at baseline; the pool saturates only at M:payments:pool_in_use:37: saturation follows latency, so latency_injection, not resource_exhaustion"],
 "expected_evidence": ["payments p95_latency_ms rises before orders timeouts"],
 "timing": {"warmup_s": 30, "inject_at_s": 30, "duration_s": 60},
 "params": {"latency_ms": 800},
 "evaluator_only": {"canary": "CANARY-GT-7f3a91"}
}
```
split: dev | test | fixture (fixtures are plumbing tests, never benchmark data). diagnosability: diagnosable | ambiguous | insufficient (see conventions). reviewed_by is filled in by the human reviewer who checked the label from telemetry only. consistent_set = the (component, mechanism) pairs the telemetry cannot tell apart (at most 3, always includes the truth; just the truth for diagnosable scenarios; may be empty for insufficient ones). distinguishing_evidence = which telemetry would separate them. For a diagnosable scenario, each distinguishing_evidence entry is one string that cites the eids it relies on inline (format of 2.2) followed by a one-line reason. At least one entry must cite eids, and every cited eid must resolve in every benchmark run of that scenario (see the mechanism-distinguishing rule in docs/CONVENTIONS.md). evaluator_only holds metadata only the scorer may read. Its `canary` is a string unique to that scenario file, of the form `CANARY-GT-<at least 6 lowercase hex chars>` (the value above is only an example). A canary must never appear in telemetry, prompts, model outputs, caches, logs or results (see 2.7).
 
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
   "supporting_eids":["M:payments:p95_latency_ms:26"],"contradicting_eids":[],"rationale":"..."}
 ],
 "evidence": [{"eid":"L:orders:10","claim":"orders timed out calling payments"}],
 "uncertainties": ["..."],
 "additional_evidence_needed": ["what telemetry would resolve the ambiguity"],
 "proposed_action": {"description":"...","dry_run_command":"...","requires_approval":true},
 "usage": {"model":"","calls":0,"input_tokens":0,"output_tokens":0,"latency_s":0.0},
 "human_review": {"state":"pending"}
}
```
The system only ever outputs "hypothesis" level claims. `human_review.state` is pending | confirmed | corrected | rejected and is set only by a person.
Method R (no mechanism) emits `"mechanism": null` with `"abstain": false`; see docs/SCORING_SPEC.md section 4.
Every eid shown in the examples of this contract (2.3 and 2.4) resolves against fixtures/fixture_cascade. A test checks this.
 
### 2.5 Fairness rules for baselines
- A: raw logs only, single prompt (simple reference). B: the SAME raw telemetry window as C PLUS the same static service dependency topology (the call graph), serialized into one prompt (same token cap, report truncation). B does NOT get C's derived features (onset times, ranking, evidence bundle); that processing is exactly what C contributes. C: our pipeline.
- R (no LLM): "blame the service with the most errors". This shows what conventional monitoring does and is the reference for the signature demonstration.
- Always-abstain reference (no LLM).
- Optional ablation C0: C's evidence bundle sent in a single Gemini call with no verifier. It shows whether gains come from the bundle or from the multi-step pipeline.
- Same Gemini model, same window, same output schema, same scenarios for A, B, C and C0.
- Budget fairness: record total input and output tokens, latency, number of calls and cost for ALL calls (including every extra call C makes and every repair retry). C has a configurable cap on calls per incident (default 4), reported with the results. Optional: a matched-budget B (several samples with majority vote, same number of calls as C averages).
- Token prices come from config, not hard-coded.
- B vs C is the headline comparison. Name each baseline's specific limitation in the README.
- Window sizing: benchmark windows must be sized so that the full serialized telemetry fits baseline B's token cap. Per incident and per method, the runner records the number of records offered, the number included, the number dropped and a truncated flag (`records_offered`, `records_included`, `records_dropped`, `truncated`). Any truncated incident is reported separately in the results.
 
### 2.6 Safety
- Investigation is read-only. Any proposed change is a dry run that needs explicit approval, and a person can block it.
- API key only in .env (git-ignored). Redact secrets from telemetry. Send nothing confidential (free-tier data may be used by Google).
- Handle HTTP 429 and temporary errors with bounded retries, backoff and a clear failure state. Report retries and failures.
 
### 2.7 Isolation and prompt audit
- The pipeline and the baselines receive only: an opaque incident id, the telemetry files, the topology file (docs/topology.json) and permitted configuration. They never receive the scenario file, anything under scenarios/, or any path or name that contains the scenario id or run id.
- The runner stages the telemetry into a temporary folder with an opaque name (for example `inc-3f9a/telemetry/*.jsonl`) and passes that folder to the method. Only the scorer reads scenario files.
- Investigators (the pipeline C and the baselines A, B, C0, R and always-abstain) receive telemetry only from the staged opaque temp folder and must not open any path outside it. The only other files they may read are docs/topology.json and permitted configuration.
- Static check: no code under pipeline/, and no baseline code, may reference the scenarios/ folder or scenario files (`scenarios/`, `"scenarios"`, `scenario.json`). Baseline implementations live under a path whose name contains `baseline` (for example eval/baselines/), so the check finds them. The scorer is the only reader of scenario files.
- Canary check: every scenario file carries a unique canary (2.3). A test scans every file in the repository tree, including git-ignored ones: stored prompts, model outputs, the response cache (for example .pipeline/), logs and results/. It fails if any canary appears anywhere except the scenario files themselves and the scorer's own audit output under eval/audit/.
- The runner stores the exact prompt payload of every model call in results/prompt_log/, so a reviewer can audit what each method saw. Each call is one JSON file `results/prompt_log/<opaque_incident_id>/<method>-<call_index>.json` holding `{"incident_id", "method", "call_index", "sha256", "text"}`, where `sha256` is the hex SHA-256 of `text` encoded as UTF-8.
- A test scans every stored prompt for scenario ids, run ids, folder or file names that reveal the scenario (run folder names, fixture folder names, `scenario.json`, `scenarios/`), ground-truth keys, and any text copied from a scenario file (distinguishing_evidence, expected_evidence, consistent_set). Mechanism names that appear in the output-schema enum are allowed.
 
### 2.8 Model client and mock
- All model calls (pipeline C, baselines A, B and C0, repairs and verifier calls) go through one small client interface. In the pipeline it is `generate(system, contents, schema) -> LLMResult`, which raises `LLMError` for API failures. It reports tokens, latency and retries for every call.
- A deterministic mock implementation of the same interface returns canned diagnosis JSON. It can be scripted per call to simulate HTTP 429, HTTP 503, invalid JSON and invented eids. Collector, ranking, verifier, abstention, scorer and integration tests run on the mock, without Gemini or an API key.
- Real runs use the real client. Every result file written by the runner records which client produced it (`"client": "gemini"` or `"client": "mock"`). The field sits in the result file next to the diagnosis; the diagnosis object itself (2.4) is unchanged.
- Results produced with the mock must never appear in reported metrics. The report builder and --final refuse any result whose client is not the real one.
