- The label is **what the injector actually did**: (root_cause_component, mechanism). Nothing else.
- Propagated effects are NOT labels. Example: bad config on payments -> connection pool exhausted -> latency -> orders timeouts -> gateway 500s. Label = (payments, bad_config_value). affected_components = [orders, gateway]. "Pool exhausted" appears only as evidence.
- Mechanism enum = injector actions, so they are mutually exclusive:
  `process_crash`, `latency_injection`, `error_injection`, `bad_config_value`, `resource_exhaustion`
- Terminology: a service's dependency is DOWNSTREAM of it (callers are upstream). Use this everywhere, including the deck.
- Primary metric: exact match on BOTH component and mechanism.
  Secondary: component-only, mechanism-only, top-3 (weak with few services, never headline), affected-components F1.
- Evidence: `resolves` (cited id exists in telemetry) is checked automatically. `supports` (the cited record really backs the claim) is checked by manual review of a sample, documented honestly.
- Abstention: never counted as correct. Report coverage, accuracy on answered, correct_abstain (on insufficient-evidence scenarios), unnecessary_abstain (on sufficient ones).
- Held-out data is split by propagation PATTERN, not just parameters. Dev patterns may be used for tuning. Test patterns must never be used for tuning.
- Ground truth files live outside the telemetry that models see.
 
Topology (5 small Python services, so branching patterns exist):
gateway -> orders -> payments -> db ; orders -> inventory -> db
 
Dev patterns (tuning allowed):
- P1 linear cascade (leaf fails, orders times out, gateway 500s; gateway shows the most errors)
- P2 mid-chain latency
- P3 leaf crash
- P4 bad config at a mid service
 
Held-out test patterns (never tune on these):
- P5 shared-dependency fan-in (db slow, both payments and inventory degrade; root = db)
- P6 retry-storm amplification (low error injection at a leaf, retries multiply load upstream)
- P7 slow degradation without errors (latency creep or gradual resource exhaustion)
- P8 insufficient evidence (root-cause service telemetry missing; correct behaviour = abstain)
- P9 conflicting evidence (a noisy but harmless service is a decoy)
 
Target about 20 scenarios: ~10 dev (P1-P4), ~10 test (P5-P9, two each).
