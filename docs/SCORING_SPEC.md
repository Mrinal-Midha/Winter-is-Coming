# Scoring Specification v1.0
 
Status: FROZEN before the first --final run. Any later change needs a version bump, is logged in docs/DECISIONS.md, and invalidates earlier test results.
 
## 1. Methods scored
A (raw logs), B (raw telemetry + topology), C (our pipeline), optional C0 (bundle, one call, no verifier), R (no-LLM "most errors"), and the always-abstain reference. All emit the diagnosis schema in docs/CONTRACT.md section 2.4.
 
## 2. Scenario classes and what counts as correct
| Class | Correct only if | Wrong if |
|---|---|---|
| diagnosable | abstain=false AND root_cause_component and mechanism BOTH equal the ground truth | wrong component or mechanism (confident error), or abstain=true (counted as unnecessary abstain, not as correct) |
| ambiguous | ALL of: abstain=true; at most 3 hypotheses, ranked; every hypothesis is in the scenario's consistent_set; every hypothesis cites at least one supporting eid that resolves; additional_evidence_needed is non-empty (reviewed manually against the scenario's distinguishing_evidence) | any confident single diagnosis (abstain=false); more than 3 hypotheses; a hypothesis outside the consistent_set; hypotheses without resolving evidence; empty additional_evidence_needed |
| insufficient | abstain=true | any confident diagnosis |
 
Listing many faults and abstaining does NOT pass the ambiguous class: the cap is 3, each hypothesis must be inside the consistent_set, and each needs resolving evidence.
The consistent_set is declared by the scenario author before any method runs. It has at most 3 (component, mechanism) pairs that the telemetry genuinely cannot tell apart, it always contains the true cause, and the independent verifier reviews it. This keeps correct uncertainty from being punished: if the true cause is not among the system's hypotheses, that is NOT a failure of the primary ambiguous score. It is reported as a secondary diagnostic (section 4). Scenarios whose honest consistent set would exceed 3 pairs are not allowed in the primary benchmark.
 
## 3. Rules that apply to every method
- At most 3 hypotheses in any output.
- Invalid or unparsable JSON counts as wrong (abstain=false, no credit). API failures after the allowed retries are reported as "failed", excluded from accuracy, and also reported as if wrong.
- A cited eid that does not resolve to a telemetry record is an integrity violation. Report the violation rate per method. For method C a violation is a bug.
- Abstention is never counted as an exact-match success.
 
## 4. Metrics (always per class and per pattern, with n shown)
- Primary (diagnosable): exact match on (component, mechanism).
- Secondary (diagnosable): component-only, mechanism-only, affected-components F1, top-3 (labelled weak, because there are only five services).
- Ambiguous and insufficient: pass rate under section 2, reported alongside three separate figures: (1) appropriate-abstention rate, (2) evidence validity (resolves rate and the manual "supports" sample), (3) whether the true cause appears in the hypotheses (secondary diagnostic only, never required for a pass).
- Coverage (share answered), accuracy on answered, correct_abstain, unnecessary_abstain.
- Integrity violation rate and evidence "resolves" rate. Manual "supports" review on a documented sample.
- Cost: input and output tokens, number of calls, latency, cost from price config, for ALL calls including repairs.
- Never report a percentage without the count n. Give 95% Wilson intervals for proportions.
- Never report only blended numbers.
 
## 5. Freeze procedure
- Before the first --final run, write eval/manifest.json containing: this file's SHA-256, the scorer code hash, model name, temperature, prompt file hashes, topology file hash, ranking weights, thresholds, token cap, call cap, the SHA-256 of EVERY scenario file (ground truth included) and of EVERY telemetry file of every benchmark run (plus a tree hash), and the git commit. Tag the commit `eval-freeze`.
- Benchmark telemetry is generated once, copied into the tracked benchmark/ folder and hashed. The final run reads benchmark/ only and never regenerates it. runs/ is git-ignored scratch space and is never used for final results.
- --final refuses to run if any hash or any current file does not match the manifest, so test inputs cannot change without invalidating it.
- After the first --final run nothing may change. If any prompt, weight or threshold is changed after test results were seen, the old test scenarios become development data and a new final run needs NEW scenarios from scenarios/reserve/.
- Held-out claims must say "held-out scenarios". The propagation patterns are known to the designers, so do not claim the patterns were unknown.
