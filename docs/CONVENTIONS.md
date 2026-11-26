- The label is **what the injector actually did**: (root_cause_component, mechanism). Nothing else.
- Propagated effects are NOT labels. Example: bad config on payments -> connection pool exhausted -> latency -> orders timeouts -> gateway 500s. Label = (payments, bad_config_value). affected_components = [orders, gateway]. "Pool exhausted" appears only as evidence.
- Mechanism enum = injector actions, so they are mutually exclusive:
  `process_crash`, `latency_injection`, `error_injection`, `bad_config_value`, `resource_exhaustion`
- Terminology: a service's dependency is DOWNSTREAM of it (callers are upstream). Use this everywhere, including the deck.
- Primary metric: exact match on BOTH component and mechanism.
  Secondary: component-only, mechanism-only, top-3 (weak with few services, never headline), affected-components F1.
- Evidence: `resolves` (cited id exists in telemetry) is checked automatically. `supports` (the cited record really backs the claim) is checked by manual review of a sample, documented honestly.
- Diagnosability class (every scenario gets exactly one, assigned by the scenario author BEFORE any method runs, then reviewed by a human who has not seen any model output):
  - diagnosable: the telemetry contains evidence that distinguishes the true cause. Scored by exact match on (component, mechanism).
  - ambiguous: several causes fit the observations equally well (example: bad_config_value and error_injection at the same component with near-identical symptoms). The author declares a consistent_set (at most 3 (component, mechanism) pairs the telemetry cannot tell apart, including the truth) and distinguishing_evidence. Correct = ALL of: abstain=true; 2 to 3 distinct hypotheses, all inside the scenario's consistent_set, ranked; every hypothesis is in the consistent_set; every hypothesis cites at least one supporting eid that resolves; additional_evidence_needed is non-empty and is checked manually against distinguishing_evidence. Hypotheses outside the consistent_set, listing many faults, or a confident single answer are errors. Whether the true cause appears in the hypotheses is a SECONDARY diagnostic, reported separately and not required for a pass. Full rules: docs/SCORING_SPEC.md.
  - insufficient: critical telemetry is missing. Correct = abstain=true.
- Diagnosable needs mechanism-distinguishing evidence: a scenario may be labelled diagnosable only if its telemetry contains at least one pattern that separates its mechanism from the other four mechanisms, recorded in distinguishing_evidence with the eids and a one-line reason (example of the kind of reasoning: a saturation metric that begins rising only AFTER latency onset supports latency_injection over resource_exhaustion; a saturation metric that rises BEFORE the latency supports resource_exhaustion). If no such pattern exists, the scenario must be labelled ambiguous and its consistent_set must list every mechanism the telemetry cannot rule out. The independent reviewer re-labels from telemetry alone (docs/VERIFICATION.md) and any disagreement means the scenario is relabelled or removed. distinguishing_evidence must be ordinary operational behaviour that a real on-call engineer could see (for example which metric moves first, or whether a resource metric saturates before or after latency rises). No metric name, log text, field or label may exist only to reveal which fault injector was used, and the same pattern must not be reserved for one mechanism by construction. The injector must act on the running service and the telemetry must come from the services themselves. The independent reviewer checks this and may reject a label that depends on a simulator fingerprint.
- Anti-gaming: at least 70% of scenarios must be diagnosable, and the report always includes an "always abstain" reference so abstention alone cannot win. Report results per class, never only blended.
- Split composition: the dev split contains at least 1 insufficient and at least 1 ambiguous scenario in addition to diagnosable ones, so abstention can be developed and checked on dev data. The test split contains its own separate insufficient and ambiguous scenarios (at least 2 of each). No scenario is in both splits. Total about 22 scenarios with at least 70% diagnosable. Dev insufficient and ambiguous scenarios are built on dev patterns (P1-P4, for example a P2 cascade with the root service's telemetry removed); P8 and P10 stay held-out test patterns.
- Abstention is never counted as an exact-match success. Report coverage, accuracy on answered, correct_abstain (ambiguous + insufficient), unnecessary_abstain (on diagnosable).
- One primary fault per scenario in the primary benchmark (exactly one injector action). Multi-fault cases go in a separate, clearly labelled extended set.
- One benchmark seed per scenario: each scenario has exactly one frozen benchmark run (benchmark/<scenario_id>-<seed>), so the eids cited in its distinguishing_evidence are stable line numbers. Other seeds may be generated in runs/ for development but never enter the benchmark.
- Resource telemetry (requirement for the environment): every service emits process CPU and memory metrics (cpu_pct and mem_mb) throughout the window. Any scenario whose mechanism is resource_exhaustion must show the resource saturating BEFORE the latency or error onset, so that resource_exhaustion and latency_injection are separable by ordering. A scenario whose telemetry lacks this ordering (or lacks the CPU and memory metrics needed to see it) must be labelled ambiguous.
- Held-out data is split by propagation PATTERN, not just parameters. Dev patterns may be used for tuning. Test patterns must never be used for tuning.
- Ground truth files live outside the telemetry that models see.
- Freeze before the final test run: scoring rules (docs/SCORING_SPEC.md, hashed), the scorer code, model, prompts, ranking weights, thresholds, token caps, git commit, every scenario file (ground truth) and every telemetry file of every benchmark run (SHA-256 each, plus a tree hash) are recorded in eval/manifest.json and tagged. Benchmark telemetry is generated once, copied into the tracked benchmark/ folder and hashed; it is never regenerated after hashing, and --final reads benchmark/ only. After the first --final run nothing may change. Any later tuning needs NEW sealed scenarios (scenarios/reserve/), and the earlier test scenarios become development data. Say "held-out scenarios", not "unknown patterns", because the designers know the patterns.
- Reserve scenarios (scenarios/reserve/, marked "reserve": true and "eids_pending": true) are spec-only: they have a unique canary and prose distinguishing_evidence, no telemetry, run folder or benchmark entry, and they never count in the dev/test composition checks or the 70% rule. A reserve scenario must be run once, re-labelled by the reviewer from its telemetry, and have its eids filled in before its first --final use; relabelling before any method has run on it is allowed, after is not.
- Reading the results: docs/RESULTS_READING_RULE.md (headline metric, paired McNemar test, required wording) was fixed before any final result existed and governs how results are reported.
- Acceptance checks: four automated checks in docs/ACCEPTANCE.md (localization on S01, evidence integrity, uncertainty, fair reproducible evaluation). Passing them is a foundation, not proof of accuracy.
- Independent verification: one teammate who did not write the code re-checks the scenario labels (from the telemetry alone), the ground truth, and a hand re-calculation of the scores (see docs/VERIFICATION.md).
 
Topology (5 small Python services, so branching patterns exist):
gateway -> orders -> payments -> db ; orders -> inventory -> db
 
Dev patterns (tuning allowed):
- P1 cascade from the LEAF: the fault is at db (the end of the chain) and propagates up; gateway shows the most errors
- P2 cascade from a MID-CHAIN service (payments, inventory or orders), usually latency_injection; the symptoms propagate up to the gateway
- P3 process_crash of any non-gateway service
- P4 bad_config_value at a mid-chain service
(The signature scenario S01 is a P2 case: payments latency, gateway has the most errors.)
Fixtures are for plumbing tests only. They use split "fixture", are never part of the 22-scenario benchmark, and never count in reported metrics.
 
Held-out test patterns (never tune on these):
- P5 shared-dependency fan-in (db slow, both payments and inventory degrade; root = db)
- P6 retry-storm amplification (low error injection at a leaf, retries multiply load upstream)
- P7 slow degradation without errors (latency creep or gradual resource exhaustion)
- P8 insufficient evidence (root-cause service telemetry missing; class = insufficient)
- P9 decoy (a noisy but harmless service looks guilty; class = diagnosable)
- P10 ambiguous pair (same component, two mechanisms, near-identical symptoms; class = ambiguous)
 
Target about 22 scenarios: ~10 dev (P1-P4), ~12 test (P5-P10, two each). At least 70% diagnosable overall.
Signature demonstration (scenario S01): a cascade where the most visible failing service (the gateway, with the most error logs) is NOT the true originating fault.
