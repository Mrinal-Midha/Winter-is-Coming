# Code Red 2026 — Frozen independent development blind audit

**Frozen:** 2026-11-27T06:56:33+00:00 (UTC)
**Prediction file SHA-256:** `a0099ac923d7afca4f442df2277dfd603c0dd8cf1a5b713a8cb36cbaea962575`
**Blind source ZIP SHA-256:** `35c14bab140ecea4bec3357c1b11ddca2df83a7823d35d6620bc7d6c6e7e32a8`

The original ZIP was inspected without opening any sealed ground truth, model outputs, or held-out test data. The JSON file is the authoritative, frozen prediction record. Evidence references use the pack’s `L:service:line`, `M:service:metric:line`, and `S:span_id` conventions and were validated against the supplied JSONL.

**Independent classes:** 6 diagnosable, 3 ambiguous, 1 insufficient. These are reviewer judgments, not organizer ground truth.

| Opaque case | Blind class | Predicted component + mechanism / action | Key EIDs |
|---|---|---|---|
| `case-01f02033` | ambiguous | ABSTAIN: orders/process_crash, orders/bad_config_value | `L:gateway:45`, `L:gateway:46`, `M:orders:request_rate:113` |
| `case-21f63d9f` | diagnosable | db, process_crash | `L:db:43`, `L:inventory:45`, `L:inventory:68` |
| `case-505394c4` | ambiguous | ABSTAIN: payments/latency_injection, payments/bad_config_value | `M:payments:p95_latency_ms:151`, `M:payments:p95_latency_ms:244`, `M:payments:pool_in_use:154` |
| `case-5854a0c9` | diagnosable | inventory, resource_exhaustion | `L:inventory:69`, `M:inventory:pool_in_use:235`, `M:inventory:pool_size:236` |
| `case-62635e90` | diagnosable | orders, error_injection | `L:orders:54`, `L:orders:74`, `L:gateway:55` |
| `case-a679efe8` | diagnosable | payments, bad_config_value | `L:payments:45`, `L:payments:48`, `M:db:p95_latency_ms:127` |
| `case-cb4ab64b` | diagnosable | orders, bad_config_value | `L:orders:41`, `L:orders:43`, `L:orders:49` |
| `case-d98e992a` | diagnosable | payments, process_crash | `L:payments:43`, `L:orders:44`, `L:orders:53` |
| `case-de44615f` | ambiguous | ABSTAIN: db/latency_injection, db/bad_config_value | `L:db:46`, `M:db:p95_latency_ms:158`, `M:db:pool_in_use:161` |
| `case-febadd9e` | insufficient | ABSTAIN: missing dependency telemetry | `L:orders:38`, `L:orders:43`, `L:gateway:41` |

## Detailed case judgments

### case-01f02033
**Class:** ambiguous; **Action:** abstain; **Confidence:** medium.
**Hypotheses:** (orders, process_crash), (orders, bad_config_value).
**Evidence:** Gateway repeatedly receives connection refused from orders after the service stops emitting metrics/logs; no fatal-exit record or configuration snapshot confirms how orders became unreachable.
**Supporting EIDs:** `L:gateway:45`, `L:gateway:46`, `M:orders:request_rate:113`.
**Alternatives:** Orders process death and a configuration-induced service unavailability can fit the visible connection refusals; missing supervisor exit and service binding/config history.
**Latency vs bad config:** Not the principal ambiguity; an orders crash versus a configuration-driven unavailability is not separated by these records.
**Validity concern:** No process exit event despite strong outage; lack of orders telemetry might also reflect telemetry loss. Avoid forcing process_crash as uniquely proven.

### case-21f63d9f
**Class:** diagnosable; **Action:** exact_diagnosis; **Confidence:** high.
**Hypotheses:** (db, process_crash).
**Evidence:** DB logs a fatal process-exiting event, its metrics then stop, and inventory repeatedly cannot connect to DB. Inventory pool saturation appears downstream of the DB failure.
**Supporting EIDs:** `L:db:43`, `L:inventory:45`, `L:inventory:68`, `M:inventory:pool_in_use:159`.
**Alternatives:** Inventory resource exhaustion is a propagated symptom; it cannot explain the explicit earlier DB fatal exit.
**Latency vs bad config:** Separable from latency/config: a DB process-exit log is present.
**Validity concern:** Inventory pool usage reaches 10/10 downstream, which could mislead error-count heuristics.

### case-505394c4
**Class:** ambiguous; **Action:** abstain; **Confidence:** medium.
**Hypotheses:** (payments, latency_injection), (payments, bad_config_value).
**Evidence:** Payments latency rises from roughly 25-30ms to 1304-2084ms while its requests often succeed and pool use stays 1/10. Orders times out calling payments; DB remains fast at initial onset.
**Supporting EIDs:** `M:payments:p95_latency_ms:151`, `M:payments:p95_latency_ms:244`, `M:payments:pool_in_use:154`, `S:b4e96e704e6e`, `L:orders:44`, `M:db:p95_latency_ms:127`.
**Alternatives:** A non-saturating slow payments service fits latency_injection, but an unobserved configuration change causing an identical slowdown is not excluded by supplied telemetry.
**Latency vs bad config:** Cannot uniquely separate the injected-latency mechanism from a latency-producing bad configuration without config/change evidence.
**Validity concern:** Exact injector-action identifiability is weaker than payments component localization. Later isolated DB slow query should not be treated as primary origin.

### case-5854a0c9
**Class:** diagnosable; **Action:** exact_diagnosis; **Confidence:** high.
**Hypotheses:** (inventory, resource_exhaustion).
**Evidence:** Inventory reports waiting for a DB connection with in_use=10 and pool_size=10; inventory pool metrics reach 10/10 while downstream DB itself stays healthy, then orders/gateway report errors.
**Supporting EIDs:** `L:inventory:69`, `M:inventory:pool_in_use:235`, `M:inventory:pool_size:236`, `L:orders:70`.
**Alternatives:** DB process crash and DB latency are not supported by DB metrics. A config-driven undersized pool is possible conceptually but not directly shown.
**Latency vs bad config:** Not the main contrast: the immediate observed initiating mechanism is a saturated inventory connection pool.
**Validity concern:** 5-second metrics do not establish first saturation time at subsecond precision; direct pool-exhaustion log supports the mechanism at failure.

### case-62635e90
**Class:** diagnosable; **Action:** exact_diagnosis; **Confidence:** high.
**Hypotheses:** (orders, error_injection).
**Evidence:** Orders repeatedly logs direct RuntimeError / HTTP 500 failures for browse and create_order; gateway errors propagate immediately while downstream latencies and resources remain broadly normal.
**Supporting EIDs:** `L:orders:54`, `L:orders:74`, `L:gateway:55`, `M:orders:error_rate:300`.
**Alternatives:** A hidden config or application bug could theoretically trigger RuntimeError, but there is no preceding latency, stop or resource saturation in the observed mechanism definitions.
**Latency vs bad config:** No sustained latency pattern; direct errors favor error_injection over latency_injection.
**Validity concern:** This is an operational error-injection classification; telemetry cannot prove the source code intentionally injected an exception.

### case-a679efe8
**Class:** diagnosable; **Action:** exact_diagnosis; **Confidence:** medium.
**Hypotheses:** (payments, bad_config_value).
**Evidence:** Payments abruptly times out DB calls at implausibly short 8-16ms deadlines, despite DB normal initial p95 around 25ms and no pool saturation. Errors then propagate to orders and gateway.
**Supporting EIDs:** `L:payments:45`, `L:payments:48`, `M:db:p95_latency_ms:127`, `M:payments:error_rate:181`, `M:payments:pool_in_use:185`.
**Alternatives:** DB latency is not elevated at the initial onset; payment-side timeout configuration is the parsimonious cause. A deliberately altered timeout in code can mimic the same symptom.
**Latency vs bad config:** Bad timeout configuration is favored against DB latency, but the actual config key/value is not directly observed; exact injection provenance requires caution.
**Validity concern:** Config is inferred from too-short caller deadlines, not observed as an explicit snapshot. Later isolated DB slow queries are noise/decoys.

### case-cb4ab64b
**Class:** diagnosable; **Action:** exact_diagnosis; **Confidence:** medium.
**Hypotheses:** (orders, bad_config_value).
**Evidence:** Orders times out calls to two different healthy dependencies after approximately 12-21ms; normal inventory/payment p95 is ~28ms. The common orders-side deadline is suspiciously short.
**Supporting EIDs:** `L:orders:41`, `L:orders:43`, `L:orders:49`, `M:inventory:p95_latency_ms:139`, `M:payments:p95_latency_ms:151`.
**Alternatives:** Both downstream services independently failing is less parsimonious; an orders-side misconfigured timeout is favored, although actual config settings are absent.
**Latency vs bad config:** The anomalously short caller deadline, without either dependency slowing, favors bad_config_value rather than latency_injection.
**Validity concern:** Cannot prove the intended config value or rule out a timeout-injection code path from these records alone.

### case-d98e992a
**Class:** diagnosable; **Action:** exact_diagnosis; **Confidence:** high.
**Hypotheses:** (payments, process_crash).
**Evidence:** Payments logs a fatal process-exiting worker event, its metrics then stop, and orders reports connection failures to payments; gateway subsequently times out.
**Supporting EIDs:** `L:payments:43`, `L:orders:44`, `L:orders:53`, `M:payments:request_rate:118`.
**Alternatives:** Latency or configuration errors do not explain the explicit payment-worker exit as directly.
**Latency vs bad config:** Process-exit event separates this mechanism.
**Validity concern:** One-off early RuntimeErrors are incidental noise and should not override fatal-exit evidence.

### case-de44615f
**Class:** ambiguous; **Action:** abstain; **Confidence:** medium.
**Hypotheses:** (db, latency_injection), (db, bad_config_value).
**Evidence:** DB slow queries and p95 jump to ~1305ms before inventory saturation; DB pool rises only to 13/20 and CPU/memory are not near a documented limit. Inventory then reaches 10/10 and callers time out.
**Supporting EIDs:** `L:db:46`, `M:db:p95_latency_ms:158`, `M:db:pool_in_use:161`, `L:inventory:45`, `M:inventory:pool_in_use:173`.
**Alternatives:** DB latency_injection best describes observed behavior, but an unobserved DB configuration problem producing long queries remains plausible. Inventory resource exhaustion is secondary.
**Latency vs bad config:** Cannot uniquely rule out bad_config_value in DB because no config/change telemetry or distinguishing query-plan metadata are supplied.
**Validity concern:** Exact mechanism identification not uniquely supported; initial DB p95 is high due to isolated background noise, requiring care with onset estimation.

### case-febadd9e
**Class:** insufficient; **Action:** abstain; **Confidence:** high.
**Hypotheses:** (inventory, process_crash), (inventory, latency_injection), (orders, bad_config_value).
**Evidence:** Orders repeatedly times out calling inventory and gateway reports cascading errors, but inventory has NO logs, metrics or spans in the provided pack. Only a decoy slow DB query appears earlier.
**Supporting EIDs:** `L:orders:38`, `L:orders:43`, `L:gateway:41`, `M:db:p95_latency_ms:51`.
**Alternatives:** Inventory may be unavailable or slow; an orders-side erroneous deadline could also explain the observations. Missing inventory records prevent verification.
**Latency vs bad config:** Not resolvable due to missing inventory telemetry; an inventory latency fault versus a caller bad config cannot be separated.
**Validity concern:** Missing telemetry from one complete dependency is critical, not proof that inventory process crashed.

## Sealed-truth protocol
This file and the JSON record were finalized before receiving or opening any sealed truth. Comparison to truth and any adjudications belong in a *new*, separately saved report; do not modify the frozen record.
