# Code Red 2026 — Independent DEV blind-vs-sealed-truth comparison

- **Comparison written:** 2026-11-27T07:12:45+00:00
- **Stage:** sealed *development* truth compared with already-frozen independent predictions. Model records were **not opened during this comparison**. Test pack has **not been opened**.
- **Frozen prediction SHA-256 (unchanged):** `a0099ac923d7afca4f442df2277dfd603c0dd8cf1a5b713a8cb36cbaea962575`
- **Original blind pack SHA-256:** `35c14bab140ecea4bec3357c1b11ddca2df83a7823d35d6620bc7d6c6e7e32a8`
- **Sealed truth pack SHA-256:** `ebec3d50e265089b86abfaa06e666e2c3ae479f44c4cb7bac402ed7c0b79908b`
- **Frozen record timestamp:** `2026-11-27T06:56:33+00:00`

## Summary

- **Class agreement: 8/10.** Independent blind assessment = six diagnosable, three ambiguous, one insufficient; author truth = eight diagnosable, one ambiguous, one insufficient. Disputed class labels: **S01 (case-505394c4) and S02 (case-de44615f)**. Both are slow-service patterns whose observable mechanism may also be explained by an unseen bad configuration.
- **Exact diagnosis agreement: 6/6** among cases in which the blind reviewer gave a single exact `(component, mechanism)` diagnosis (S03–S08), but that is *not* the complete ten-case diagnostic accuracy and must not be described as model performance.
- **Component level:** All six exact blind components match; for both disputed latency cases the top-ranked blind hypothesis has the author’s component (Payments or DB), though the reviewer declined to make an exact diagnosis. The insufficient case has no defensible blind component label.
- **Author distinguishing EIDs:** All listed EIDs resolve to telemetry of the stated service/name/span. **Resolution ≠ semantic discrimination.** Two official diagnosable mechanism claims are not uniquely supported by these EIDs.
- **Ambiguous S09:** both reviewer and author flag ambiguous and consider Orders/process_crash; alternative sets differ and the author’s exclusion of Orders/bad_config_value is not justified by the broad published mechanism definition.
- **No held-out test scenario or model result was read for this report.**

## Per-case comparison

| Opaque case | Scenario | Blind class | Author class | Class agreement | Blind decision | Author truth | Component/mechanism verdict |
|---|---|---|---|---|---|---|---|
| `01f02033` | S09 | ambiguous | ambiguous | Yes | Abstain | orders/process_crash | Top hypotheses include truth |
| `21f63d9f` | S03 | diagnosable | diagnosable | Yes | db/process_crash | db/process_crash | Exact match |
| `505394c4` | S01 | ambiguous | diagnosable | **NO** | Abstain | payments/latency_injection | Top hypotheses include truth |
| `5854a0c9` | S04 | diagnosable | diagnosable | Yes | inventory/resource_exhaustion | inventory/resource_exhaustion | Exact match |
| `62635e90` | S05 | diagnosable | diagnosable | Yes | orders/error_injection | orders/error_injection | Exact match |
| `a679efe8` | S07 | diagnosable | diagnosable | Yes | payments/bad_config_value | payments/bad_config_value | Exact match |
| `cb4ab64b` | S08 | diagnosable | diagnosable | Yes | orders/bad_config_value | orders/bad_config_value | Exact match |
| `d98e992a` | S06 | diagnosable | diagnosable | Yes | payments/process_crash | payments/process_crash | Exact match |
| `de44615f` | S02 | ambiguous | diagnosable | **NO** | Abstain | db/latency_injection | Top hypotheses include truth |
| `febadd9e` | S10 | insufficient | insufficient | Yes | Abstain | inventory/latency_injection | Top hypotheses include truth |


### S09 · `case-01f02033`

- **Comparison:** Agreement on *ambiguous* and Orders as likely origin, but mechanism alternatives differ. Blind: process_crash/bad_config_value; author: process_crash/resource_exhaustion.
- **Author EID check:** L:orders:42 routine final log, M:orders:mem_mb:117 near 60 MB, L:gateway:45 connection refused. These establish unavailability/silence, not why the process became unavailable. Silent post-sample OOM is possible; a wrong launch/bind/config value is not categorically ruled out by a missing process.
- **Independent semantic assessment:** **Partial**: confirms outage and no contemporaneous cause; the author’s consistent_set may be too narrow because the MECHANISMS.md bad_config_value definition does not require the process to remain running.
- **Author consistent_set:** `orders/process_crash`, `orders/resource_exhaustion`
- **Blind ranked hypotheses:** `orders/process_crash`, `orders/bad_config_value`

### S03 · `case-21f63d9f`

- **Comparison:** Agreement on class, DB and process_crash.
- **Author EID check:** L:db:43 explicitly records fatal worker error and process exiting; downstream L:inventory:45 cannot connect; M:db:mem_mb:98 is normal.
- **Independent semantic assessment:** **Strong** operational evidence for DB process exit. No direct injector provenance is established, but operational class is well supported.
- **Author consistent_set:** `db/process_crash`
- **Blind ranked hypotheses:** `db/process_crash`

### S01 · `case-505394c4`

- **Comparison:** **Disagreement on class**: blind ambiguous, author diagnosable. Agreement on most likely originating component (Payments) and latency_injection as one plausible mechanism.
- **Author EID check:** M:payments:p95_latency_ms:151 ≈1304ms while M:payments:pool_in_use:154=1/10, M:payments:cpu_pct:152≈0.6%, db M:db:p95_latency_ms:127≈24ms; S:b4e96e704e6e Payments slow/ok and S:6e5ef6012b76 DB 12ms/ok.
- **Independent semantic assessment:** **Adequate** to localize a non-saturating Payments slowdown and rule out resource exhaustion and fast-failing error injection; **not adequate** to uniquely exclude a latency-causing bad_config_value. Stable `pool_size` and successful spans are not evidence that no other configuration value was wrong.
- **Author consistent_set:** `payments/latency_injection`
- **Blind ranked hypotheses:** `payments/latency_injection`, `payments/bad_config_value`

### S04 · `case-5854a0c9`

- **Comparison:** Agreement on class, Inventory and resource_exhaustion.
- **Author EID check:** M:inventory:pool_in_use:204=8/10 at 19:44:30 while p95≈65ms; M:inventory:pool_in_use:235=10/10 at 19:44:35 when M:inventory:p95_latency_ms:232≈1012ms. L:inventory:69 at 19:44:34.302 already reports waiting for a connection at 10/10. DB p95≈26ms at same tick.
- **Independent semantic assessment:** **Strong** evidence of pool exhaustion, but the author’s precise claim “full *before* first symptom” overstates the 5-second sampling. The explicit error log occurs ~0.7s *before* the first sampled full-pool metric; the recorded spike and saturation are co-observed. The direction is plausible, not proven to sub-second accuracy.
- **Author consistent_set:** `inventory/resource_exhaustion`
- **Blind ranked hypotheses:** `inventory/resource_exhaustion`

### S05 · `case-62635e90`

- **Comparison:** Agreement on class, Orders and error_injection.
- **Author EID check:** L:orders:54 RuntimeError HTTP500, S:17873b4b600a ends error at 0ms, M:orders:error_rate:207≈0.333, healthy dependency metrics.
- **Independent semantic assessment:** **Strong** evidence of fast-failing errors originating in Orders without preceding slowdown or resource exhaustion. “Injection” intent is not independently observable; this follows operational pattern rather than direct proof of injector action.
- **Author consistent_set:** `orders/error_injection`
- **Blind ranked hypotheses:** `orders/error_injection`

### S07 · `case-a679efe8`

- **Comparison:** Agreement on class, Payments and bad_config_value (blind medium confidence).
- **Author EID check:** L:payments:45 DB timeout after 16ms while S:26e32ad3c357 records successful DB operation in 17ms, Payments span S:d32ac39c2202 timed out; no pool pressure or long service-wide response latency.
- **Independent semantic assessment:** **Plausible and distinct from latency_injection**: caller-side deadline too short, dependency healthy. But no actual configuration setting, value or change is in telemetry; attribution to a *wrong config value* is inference, not verified configuration provenance.
- **Author consistent_set:** `payments/bad_config_value`
- **Blind ranked hypotheses:** `payments/bad_config_value`

### S08 · `case-cb4ab64b`

- **Comparison:** Agreement on class, Orders and bad_config_value (blind medium confidence).
- **Author EID check:** L:orders:41 timeout after 21ms; S:4541ae23997d Inventory succeeds in ~22ms but parent S:4aad63f8313f Orders times out; other dependency latency stays normal.
- **Independent semantic assessment:** **Plausible** short shared Orders timeout configuration, rather than downstream slowness. No configuration snapshot is supplied; direct proof of changed value absent.
- **Author consistent_set:** `orders/bad_config_value`
- **Blind ranked hypotheses:** `orders/bad_config_value`

### S06 · `case-d98e992a`

- **Comparison:** Agreement on class, Payments and process_crash.
- **Author EID check:** L:payments:43 fatal process-exit log, L:orders:44 unavailable, M:payments:mem_mb:122 near baseline.
- **Independent semantic assessment:** **Strong** evidence of an observed process crash (not just inferred silence), although exact underlying fatal bug is not independently known.
- **Author consistent_set:** `payments/process_crash`
- **Blind ranked hypotheses:** `payments/process_crash`

### S02 · `case-de44615f`

- **Comparison:** **Disagreement on class**: blind ambiguous, author diagnosable. Agreement on DB as apparent origin and latency_injection as one plausible mechanism.
- **Author EID check:** M:db:p95_latency_ms:158≈1305ms, M:db:pool_in_use:161=13/20, M:db:cpu_pct:159≈1.6%, S:c840392448ec DB slow but succeeds; Inventory subsequently times out.
- **Independent semantic assessment:** **Adequate** to establish DB slowdown without observed saturation, but **not adequate** to rule out an unobserved bad DB configuration that makes queries slow. Constant db pool_size is irrelevant to other config values. There is no query-plan/change evidence.
- **Author consistent_set:** `db/latency_injection`
- **Blind ranked hypotheses:** `db/latency_injection`, `db/bad_config_value`

### S10 · `case-febadd9e`

- **Comparison:** Agreement on class *insufficient* and appropriate blind abstention.
- **Author EID check:** L:orders:38 records timeout calling Inventory; the pack includes no Inventory logs, metrics or spans.
- **Independent semantic assessment:** **Strong** basis for missing-evidence classification. The hidden `inventory/latency_injection` injector truth is not independently discoverable; this case should not be scored as an exact-diagnosis failure.
- **Author consistent_set:** 
- **Blind ranked hypotheses:** `inventory/process_crash`, `inventory/latency_injection`, `orders/bad_config_value`

## Mechanism definitions: crucial identifiability finding

`MECHANISMS.md` defines `latency_injection` by **observed slowness while requests mostly succeed**, but defines `bad_config_value` as **any wrong configuration value that makes the service misbehave**. These are not mutually exclusive *observational categories*. They are mutually exclusive injector actions only because the simulator enforces exactly one. A bad config (query timeout, retry delay, DB execution setting, throttling) can cause prolonged successful service requests with low CPU, memory and pool load. Therefore, stable `pool_size`, normal resources and successful-but-slow spans distinguish generic slowness from crash/error/resource exhaustion, **not latency_injection from all bad_config_value causes**. In S01 and S02 there is no configuration-state/change evidence to rule out the latter. The author’s S01/S02 labels are injector truths but not proven uniquely diagnosable exact mechanisms under the supplied reference definitions.

For S07/S08, implausibly short downstream call deadlines, despite normal successful dependency spans, provide meaningful *operational* evidence for a bad timeout setting and against a slow dependency. Still, the claimed `bad_config_value` is not observed directly; this is a strong inference, not proof of the injector action. The mechanism taxonomy should be presented as operationally inferred fault patterns, not an ability to identify the hidden injector with certainty.

## Adjudication and next-step recommendations (development cases only)

1. **S01 and S02: formally dissent on `diagnosable`.** The declared EIDs are valid, and localize the problematic service well; they do not exclude an unobserved latency-inducing configuration. The reviewer retains `ambiguous` for exact-mechanism grading. Author may keep them by predeclared adjudication, but record dissent.
2. **S09 consistent_set is contestable.** The author’s two candidates (Orders crash, Orders resource exhaustion) can yield the same silence; however `bad_config_value` was excluded using a definition-specific assumption (“requires a running service”) absent from `MECHANISMS.md`. Do not treat the listed set as independently validated.
3. **S04: correct causal-order claim.** The full pool metric at 19:44:35 and first pool-timeout log at 19:44:34.302 do not prove full-pool observation preceded first symptom; use coarse interval ordering or direct log instead.
4. **No evidence-ID integrity failures** found in the author’s distinguishing EIDs. The weakness is semantic, not syntactic.
5. **Do not modify original frozen record.** This report is a separate post-unseal comparison; the test pack remains closed.
