# Scoring Specification v1.1
 
Status: FROZEN before the first --final run. Any later change needs a version bump, is logged in docs/DECISIONS.md, and invalidates earlier test results.
Changelog: v1.1 (2026-11-26, before the first --final run): ambiguous class needs 2 to 3 distinct hypotheses inside the consistent_set (2.1); failures stay in the denominator, split into API and investigation failures (3); R scored on component localization only and resolves/supports reported separately (4).
 
## 1. Methods scored
A (raw logs), B (raw telemetry + topology), C (our pipeline), optional C0 (bundle, one call, no verifier), R (no-LLM "most errors"), and the always-abstain reference. All emit the diagnosis schema in docs/CONTRACT.md section 2.4.
 
## 2. Scenario classes and what counts as correct
| Class | Correct only if | Wrong if |
|---|---|---|
| diagnosable | abstain=false AND root_cause_component and mechanism BOTH equal the ground truth | wrong component or mechanism (confident error), or abstain=true (counted as unnecessary abstain, not as correct) |
| ambiguous | ALL of: abstain=true; at least 2 and at most 3 hypotheses, ranked; the hypotheses are distinct (different (component, mechanism) pairs); every hypothesis pair is in the scenario's consistent_set; every hypothesis cites at least one supporting eid that resolves; additional_evidence_needed is non-empty (reviewed manually against the scenario's distinguishing_evidence) | any confident single diagnosis (abstain=false); zero or one hypothesis; more than 3 hypotheses; two hypotheses with the same (component, mechanism) pair; a hypothesis outside the consistent_set; a hypothesis without a resolving supporting eid; empty additional_evidence_needed |
| insufficient | abstain=true (hypotheses may be empty) | any confident diagnosis |
 
Listing many faults and abstaining does NOT pass the ambiguous class: the cap is 3, each hypothesis must be inside the consistent_set, and each needs resolving evidence. Abstaining with zero or one hypothesis does NOT pass it either: an ambiguous scenario is passed only by naming at least two distinct candidates the telemetry cannot separate.
 
### 2.1 Scorer rule for the ambiguous class
The scorer applies these checks in order to one output and one scenario. The first check that fails makes the result wrong, and the scorer records which check failed:
1. abstain is true.
2. 2 <= len(hypotheses) <= 3.
3. The (component, mechanism) pairs of the hypotheses are pairwise distinct.
4. Every hypothesis pair is in the scenario's consistent_set.
5. Every hypothesis has at least one supporting_eid that resolves in the incident's telemetry.
6. additional_evidence_needed is non-empty. Whether it matches the scenario's distinguishing_evidence is judged manually and reported separately; it does not change the automated pass.
The reference implementation is `ambiguous_pass()` in tests/test_scoring_rules.py. The eval scorer must give the same verdict on every case in that file.
The consistent_set is declared by the scenario author before any method runs. It has at most 3 (component, mechanism) pairs that the telemetry genuinely cannot tell apart, it always contains the true cause, and the independent verifier reviews it. This keeps correct uncertainty from being punished: if the true cause is not among the system's hypotheses, that is NOT a failure of the primary ambiguous score. It is reported as a secondary diagnostic (section 4). Scenarios whose honest consistent set would exceed 3 pairs are not allowed in the primary benchmark.
 
## 3. Rules that apply to every method
- At most 3 hypotheses in any output.
- Invalid or unparsable JSON counts as wrong (abstain=false, no credit).
- An API or transport failure, or invalid output after the retry budget, counts as an incorrect result and stays in the denominator of every headline end-to-end metric. It is also reported as a separate failure count per method. Failures must never silently drop out of a denominator.
- The report separates two failure kinds, each with its own count per method. Both stay in the headline denominator as incorrect results:
  - API failures: HTTP errors, timeouts and quota exhaustion (after the retry budget).
  - Investigation failures: invalid JSON, verifier rejection and wrong answers.
- A cited eid that does not resolve to a telemetry record is an integrity violation. Report the violation rate per method. For method C a violation is a bug.
- Abstention is never counted as an exact-match success.
 
## 4. Metrics (always per class and per pattern, with n shown)
- Primary (diagnosable): exact match on (component, mechanism).
- Method R (most-errors rule) has no mechanism. It emits mechanism=null, which never counts as an exact match. R is scored on component localization only. It is shown in its own row labelled "component localization only" and is excluded from the exact-match (component + mechanism) headline.
- Secondary (diagnosable): component-only, mechanism-only, affected-components F1, top-3 (labelled weak, because there are only five services).
- Ambiguous and insufficient: pass rate under section 2, reported alongside three separate figures: (1) appropriate-abstention rate, (2) evidence validity (resolves rate and the manual "supports" sample), (3) whether the true cause appears in the hypotheses (secondary diagnostic only, never required for a pass).
- Coverage (share answered), accuracy on answered, correct_abstain, unnecessary_abstain.
- Integrity violation rate and evidence "resolves" rate. Manual "supports" review on a documented sample.
- The evidence "resolves" rate (the cited eid exists in the telemetry, checked automatically) and "supports" (a human judges that the cited record backs the claim) are reported separately and never merged into a single evidence score.
- Cost: input and output tokens, number of calls, latency, cost from price config, for ALL calls including repairs.
- Never report a percentage without the count n. Give 95% Wilson intervals for proportions.
- Never report only blended numbers.
 
## 5. Freeze procedure
- Before the first --final run, write eval/manifest.json containing: this file's SHA-256, the scorer code hash, model name, temperature, prompt file hashes, topology file hash, ranking weights, thresholds, token cap, call cap, the SHA-256 of EVERY scenario file (ground truth included) and of EVERY telemetry file of every benchmark run (plus a tree hash), and the git commit. Tag the commit `eval-freeze`.
- Benchmark telemetry is generated once, copied into the tracked benchmark/ folder and hashed. The final run reads benchmark/ only and never regenerates it. runs/ is git-ignored scratch space and is never used for final results.
- --final refuses to run if any hash or any current file does not match the manifest, so test inputs cannot change without invalidating it.
- After the first --final run nothing may change. If any prompt, weight or threshold is changed after test results were seen, the old test scenarios become development data and a new final run needs NEW scenarios from scenarios/reserve/.
- Held-out claims must say "held-out scenarios". The propagation patterns are known to the designers, so do not claim the patterns were unknown.
