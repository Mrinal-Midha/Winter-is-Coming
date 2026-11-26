# Acceptance checks (automated, under tests/acceptance/)
 
Passing these gives a foundation. It does not prove accuracy; that comes only from the frozen final evaluation.
 
## Check 1: Root-cause localization (scenario S01)
- Precondition (asserted by the test): in S01's telemetry the gateway has more error log lines than the true originating service.
- Run method C three times. Check passes only if all three outputs name BOTH the true component and the true mechanism. Report all three outputs.
- Every eid cited by C for S01 exists in the telemetry that baseline B received (same input hash), so C used no information the baseline lacked.
- A single pass is a smoke test, not evidence of higher accuracy.
 
## Check 2: Evidence integrity
- Every eid cited in C's accepted outputs across all dev scenarios resolves to an actual record: zero violations.
- A unit test feeds an invented eid and the verifier must reject or flag it. Unsupported claims appear in the output as flagged, never silently kept.
 
## Check 3: Uncertainty
- On every insufficient scenario, C returns abstain=true and no confident component.
- On S01, C does NOT abstain.
- On at least one ambiguous scenario, C abstains with 2 to 3 distinct hypotheses, all inside the scenario's consistent_set, ranked, each with supporting eids, and a non-empty additional_evidence_needed.
 
## Check 4: Fair, reproducible evaluation
- B and C read identical incident data (same run folder hash, same telemetry window) and the same topology file; both use the same model and output schema.
- The scorer, run again on the stored outputs, produces byte-identical scores.
- Re-running B and C from the response cache reproduces identical outputs.
- eval/manifest.json documents the configuration and holds the SHA-256 of every scenario file and every benchmark telemetry file (stored in the tracked benchmark/ folder); --final refuses to run if any of them differs.
- A fresh live Gemini re-run is expected to vary; report the variance instead of claiming exact reproducibility.
