# Scoring Specification v1.0
 
Status: FROZEN before the first --final run. Any later change needs a version bump, is logged in docs/DECISIONS.md, and invalidates earlier test results.
 
## 1. Methods scored
A (raw logs), B (raw telemetry + topology), C (our pipeline), optional C0 (bundle, one call, no verifier), R (no-LLM "most errors"), and the always-abstain reference. All emit the diagnosis schema in docs/CONTRACT.md section 2.4.
 
## 2. Scenario classes and what counts as correct
| Class | Correct only if | Wrong if |
|---|---|---|
| diagnosable | abstain=false AND root_cause_component and mechanism BOTH equal the ground truth | wrong component or mechanism (confident error), or abstain=true (counted as unnecessary abstain, not as correct) |
| ambiguous | ALL of: abstain=true; at most 3 hypotheses, ranked; the true (component, mechanism) is among them; every hypothesis cites at least one supporting eid that resolves; additional_evidence_needed is non-empty and names telemetry that would resolve the ambiguity | any confident single diagnosis (abstain=false); more than 3 hypotheses; true cause missing from the list; hypotheses without resolving evidence; empty additional_evidence_needed |
| insufficient | abstain=true | any confident diagnosis |
 
Listing many faults and abstaining does NOT pass the ambiguous class (cap of 3, evidence required for each).
 
## 3. Rules that apply to every method
- At most 3 hypotheses in any output.
- Invalid or unparsable JSON counts as wrong (abstain=false, no credit). API failures after the allowed retries are reported as "failed", excluded from accuracy, and also reported as if wrong.
- A cited eid that does not resolve to a telemetry record is an integrity violation. Report the violation rate per method. For method C a violation is a bug.
- Abstention is never counted as an exact-match success.
 
## 4. Metrics (always per class and per pattern, with n shown)
- Primary (diagnosable): exact match on (component, mechanism).
- Secondary (diagnosable): component-only, mechanism-only, affected-components F1, top-3 (labelled weak, because there are only five services).
- Ambiguous and insufficient: pass rate under section 2.
- Coverage (share answered), accuracy on answered, correct_abstain, unnecessary_abstain.
- Integrity violation rate and evidence "resolves" rate. Manual "supports" review on a documented sample.
- Cost: input and output tokens, number of calls, latency, cost from price config, for ALL calls including repairs.
- Never report a percentage without the count n. Give 95% Wilson intervals for proportions.
- Never report only blended numbers.
 
## 5. Freeze procedure
- Before the first --final run, write eval/manifest.json containing: this file's SHA-256, model name, temperature, prompt file hashes, topology file hash, ranking weights, thresholds, token cap, call cap, scenario list hash, and the git commit. Tag the commit `eval-freeze`.
- --final refuses to run if the current files do not match the manifest.
- After the first --final run nothing may change. If any prompt, weight or threshold is changed after test results were seen, the old test scenarios become development data and a new final run needs NEW scenarios from scenarios/reserve/.
- Held-out claims must say "held-out scenarios". The propagation patterns are known to the designers, so do not claim the patterns were unknown.
