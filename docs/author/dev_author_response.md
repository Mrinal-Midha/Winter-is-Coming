# Author response to the independent dev comparison (S01-S10)

- Responds to: `codered_dev_truth_comparison_REPORT.md` (written 2026-11-27T07:12:45Z; frozen prediction SHA-256 `a0099ac9…2575`).
- Scope: the dev split only (S01-S10). Sources: the frozen dev telemetry in `benchmark/S01-7 … S10-7`, the env code and docs (`env/`, `docs/env_explainer.md`, `docs/CONVENTIONS.md`, `docs/RESULTS_READING_RULE.md`).
- `MECHANISMS.md` is not in this repository or worktree. The published definitions below are therefore taken as the reviewer quotes them:
  - latency_injection = observed slowness while requests mostly succeed;
  - bad_config_value = any wrong configuration value that makes the service misbehave.
- This is analysis only. No label, scenario file, benchmark file or anything listed in `docs/dataset_hashes.txt` was changed. No model was called.
- Times are UTC as in the telemetry. "+N s" means seconds since the window start.

## Summary

| Point | Response |
|---|---|
| S01, S02 latency vs bad_config | **Conceded.** No telemetry a reader can see separates latency_injection from every bad_config_value under the published broad definition. Excluding bad_config rests on knowing which config variants the injector implements. |
| Implemented bad_config variants | Five live settings. Only a too-small pool (or a long pool wait with a full pool) produces slow-but-successful requests, and that is always visible in the pool metrics. Dev uses only the two short-timeout variants (S07, S08). |
| S09 consistent_set | **Conceded.** Nothing in the telemetry or the published definitions excludes (orders, bad_config_value). I would defend the three-pair set {process_crash, resource_exhaustion, bad_config_value} at orders. |
| S04 ordering | **Partly conceded.** At 5 s resolution the pool is seen *climbing* before any symptom, but *full* saturation and the first symptom fall in the same interval. |
| Recommendation | Publish an operational definition of bad_config_value before the test pack is opened (option A). Record the reviewer's dissent either way. |

---

## 1. S01 and S02: what a reader can see that separates latency_injection from bad_config_value

### What the telemetry does show

**S01 (payments)**, `benchmark/S01-7`. The fault is active from +20 s.

- **payments' own latency jumps; nothing it uses moves.**
  - `M:payments:p95_latency_ms:151` is 1304 ms (tick 19:39:45, +22.5 s), up from about 26 ms (`M:payments:p95_latency_ms:120` = 24 ms). It then stays at 1.8-2.1 s (`M:payments:p95_latency_ms:182` = 1808, `…:368` = 2056).
  - In the same ticks, `M:payments:cpu_pct:152` = 0.6 %, `M:payments:pool_in_use:154` = 1 of `M:payments:pool_size:155` = 10, and the pool stays at 1 for the whole window (`M:payments:pool_in_use:371` = 1).
- **The time is spent inside payments.** `S:b4e96e704e6e` (payments charge, ok, 1779 ms) has the child `S:6e5ef6012b76` (db INSERT charge, ok, 12 ms). After the onset, 55 of 57 payments spans end ok, with a median of 1808 ms.
- **db is healthy.** `M:db:p95_latency_ms:127` = 24 ms.

**S02 (db)**, `benchmark/S02-7`.

- **Every db statement type slows by the same ~1.2 s.** `M:db:p95_latency_ms:158` = 1305 ms, up from about 23-26 ms (`…:127` = 22.7 ms; the only higher pre-onset tick, 821 ms at the window start, is one natural slow statement), and stays at about 1.36-1.39 s. db's own slow-statement logs confirm it for every statement type: `L:db:46` "UPDATE stock took 1217ms" and `L:db:63` "SELECT stock took 1128ms".
- **Nothing fails at db.** db error_rate is 0 throughout (`M:db:error_rate:157` = 0, `…:343` = 0), and all 194 db spans after the onset end ok (median 1206 ms).
- **No resource saturates.** db CPU stays low (`M:db:cpu_pct:159` = 1.6 %). The connection slots rise to `M:db:pool_in_use:161` = 13 of `M:db:pool_size:162` = 20 in the same tick as the slowdown. That is a consequence of statements holding connections longer, and it never reaches the limit.

These observations **do** separate the label from:
- resource_exhaustion: no resource saturates before or with the slowdown;
- error_injection: requests succeed;
- process_crash: the service keeps reporting to the end of the window (`M:payments:pool_size:372`, `M:db:pool_size:348`);
- a short-timeout bad_config: the slow service's spans end ok instead of failing at a short fixed limit;
- a pool-size bad_config: `pool_size` is unchanged and the pool is idle (S01) or not full (S02);
- a fault elsewhere: the dependency stays fast (S01), and the slow service is the end of the chain (S02).

### What the telemetry does not show

Under the published definition, bad_config_value includes *any* wrong value that makes the service misbehave. Examples are a setting that turns on a slow code path, a long internal retry delay, or a db execution or planner setting. Such a value could produce exactly what S01 and S02 show: a service that answers successfully but slowly, with idle resources and unchanged limits. Nothing in the telemetry separates the two:
- no config version, reload or change event;
- no deployment marker;
- no query plan;
- no per-setting metric other than `pool_size`.

**Plainly: the distinction between latency_injection and bad_config_value in S01 and S02 rests on knowing how the injector is implemented, not on anything a reader can see.** None of the injector's bad_config variants slows a service while its pool stays idle and its limits stay unchanged (section 2). A reader is not given that fact.

The phrase in the S01/S02 evidence "spans end ok … and pool_size keeps its normal value: … not bad_config_value" overstates what is shown. It excludes the pool-size and short-timeout variants, not bad_config_value as published.

## 2. Which bad_config_value variants the injector implements

Source: `env/injector.py` (action `config`) and `env/service.py` (`CONFIG` and the `/__ctl/apply` handler). A bad_config_value fault changes exactly one live setting of a running service. It never restarts or stops the process.

| Setting | Services | Normal value | What a too-small value looks like | Slow but successful? |
|---|---|---|---|---|
| `call_timeout_ms` | gateway, orders | 3000 / 1500 ms | The caller logs "timeout calling X after N ms" at a short fixed N, and its spans end `timeout` at about N (plus retry backoff). The callee's spans for the same requests end ok in normal time. | No: fast failures |
| `db_timeout_ms` | payments, inventory | 1000 ms | Same pattern against db. | No: fast failures |
| `statement_timeout_ms` | db | 2000 ms | db logs "canceling statement due to statement timeout". Failing db spans end `timeout` at about the limit, in the same range as successful statements. | No: fast failures |
| `pool_size` | payments, inventory, db | 10 / 10 / 20 | The `pool_size` metric drops to the new value and `pool_in_use` is pinned at it. Requests queue for a connection, up to `pool_wait_ms`. | **Partly**: queued requests are slower but can still succeed. Requests that wait past `pool_wait_ms` fail with "timed out waiting for a db connection". Always visible in `pool_size` and `pool_in_use`. |
| `pool_wait_ms` | payments, inventory, db | 1000 ms | Only matters while the pool is full. A small value means fast pool-wait failures; a large value means longer waits. | Only with a full pool, which is visible in `pool_in_use` == `pool_size`. |

Notes:
- A too-large timeout is also possible in the injector, but it has no symptom unless a dependency is already slow.
- Dev scenarios use only two variants:
  - S07: payments `db_timeout_ms` = 8;
  - S08: orders `call_timeout_ms` = 12.
- Both produce fast timeouts, not slow successes. On Windows, short timeouts fire at about 10-30 ms because of timer resolution (DECISIONS #72), for example `L:payments:45` "after 16ms" and `L:orders:41` "after 21ms".
- So slow-but-successful bad_config **is** implemented (pool_size, and pool_wait_ms with a full pool). In every implemented case it appears in the pool metrics. **No implemented variant produces slow-but-successful requests with an idle pool and unchanged limits.** As section 1 says, a reader cannot know this from the published definition.

I agree with the reviewer on S07 and S08. They show the operational signature of a timeout set too short: the caller gives up first while the dependency's span in the same request is healthy (`S:26e32ad3c357` ok 17 ms under `S:d32ac39c2202` timeout; `S:4541ae23997d` ok 22 ms under `S:4aad63f8313f` timeout). The configured value itself is not in the telemetry, so the label is a strong inference, not observed provenance.

## 3. S09: can (orders, bad_config_value) be excluded?

What `benchmark/S09-7` shows:
- **orders goes silent.** Its last log line is routine (`L:orders:42`, INFO "order outbox flushed"). There is no WARN, ERROR or CRITICAL line before it.
- **Memory is normal to the end.** The last memory sample `M:orders:mem_mb:117` is about 60 MB, the baseline.
- **Then nothing.** No further orders metrics or spans, and the gateway reports `L:gateway:45` "connection refused by orders".

My exclusion of bad_config_value assumed that a bad config value changes a *running* process, which then keeps reporting. That is true of every implemented variant (section 2), but it is not part of the published definition. Telemetry cannot rule out a configuration value that makes a process exit without logging, for example:
- an invalid value applied on a hot reload that kills the worker;
- a bind or port setting;
- a memory or worker limit set too low, which the platform enforces by killing the process.

So the exclusion is not justified from the telemetry and the published definitions. **Conceded.**

The consistent set I would now defend for S09 (three pairs, within the cap of 3):
- (orders, process_crash)
- (orders, resource_exhaustion)
- (orders, bad_config_value)

The other two mechanisms are excluded by what a reader can see. latency_injection and error_injection both need a process that keeps answering and reporting. orders emits no metric after `M:orders:mem_mb:117` and nothing after `L:orders:42`.

The same reasoning applies to the two *logged* crashes in dev, S03 and S06, which the reviewer accepted as strong:
- `L:db:43` and `L:payments:43`: "fatal error in request worker, process exiting", with extra fields `exc: SystemError` and `detail: event loop state corrupted`.

Under the broad published definition, a reader also cannot exclude a configuration value that triggers such a fatal error. The fatal log separates them from a silent out-of-memory kill. It does not separate them from a config-triggered fatal exit. I raise this so the decision in section 5 is applied consistently rather than case by case.

## 4. S04: the ordering claim at the precision 5 s sampling supports

What `benchmark/S04-7` shows (the connection leak starts at +15 s; each metric tick covers the 5 s before its timestamp):

| Tick (UTC) | `pool_in_use` (of 10) | `p95_latency_ms` | `error_rate` |
|---|---|---|---|
| 19:44:15 | 1 (`…:111`) | 29 | 0 |
| 19:44:20 | 4 (`M:inventory:pool_in_use:142`) | 27 | 0 |
| 19:44:25 | 6 (`M:inventory:pool_in_use:173`) | 15 | 0 |
| 19:44:30 | 8 (`M:inventory:pool_in_use:204`) | 65 (`M:inventory:p95_latency_ms:201`) | 0 (`M:inventory:error_rate:200`) |
| 19:44:35 | 10 (`M:inventory:pool_in_use:235`) | 1012 (`M:inventory:p95_latency_ms:232`) | 0.125 (`M:inventory:error_rate:231`) |

Spans and logs inside the last interval:
- The first request that waits for a connection starts at 19:44:33.290 and ends `timeout` after about 1012 ms.
- The first failure log `L:inventory:69` (19:44:34.302, "timed out waiting for a db connection after 1000ms") carries `in_use: 10, pool_size: 10`.
- The 65 ms p95 at 19:44:30 comes from one ok request at 19:44:27.183. It is a single request, not a sustained rise.

The restated claim, at the precision the data supports:

- **The resource ramp precedes the symptom by at least three intervals.** `pool_in_use` climbs 1 → 4 → 6 → 8 of 10 across the intervals ending 19:44:20, :25 and :30. Over those intervals error_rate stays 0, p95 stays near baseline (one 65 ms request), the request rate is unchanged and `pool_size` stays 10. Connections are being held without requests getting slower.
- **Full saturation and the first symptom fall in the same 5 s interval** (19:44:30-35). The metrics alone cannot order "pool full" against "first slow or failed request" within that interval. The evidence sentence "the pool is full at `M:inventory:pool_in_use:235` and only then does the first symptom appear" overstates this, as the reviewer says.
- **The finer ordering comes from the log and span, not the metric.** The first failure `L:inventory:69` reports `in_use: 10` of `pool_size: 10`, and a request waits for a connection only when none is free. So the pool was full by 19:44:33.29 at the latest. That is the first symptom's start, and the failure follows 1 s later.

Whether this meets CONVENTIONS ("resource saturating BEFORE the latency or error onset") depends on how "saturating" is read:
- If it means "climbing toward the limit", the three-interval ramp meets it.
- If it means "already at the limit in an earlier tick", it does not, and CONVENTIONS would then require the label ambiguous.

## 5. Recommendations (not applied)

All of the following would change a scenario file or a definition covered by `docs/dataset_hashes.txt` or `docs/SCORING_SPEC.md`. They need the project lead's decision. They must be made before the test audit pack is opened, logged in `docs/DECISIONS.md`, and the dissent disclosed. No benchmark telemetry needs to be regenerated for any of them.

**A. Publish an operational definition of bad_config_value (recommended).** Replace the broad definition with the observable patterns of the implemented variants:

> bad_config_value: a live setting of a running service is wrong, and the telemetry shows the limit being hit. Either the service gives up at a short fixed duration while its dependency answers normally, or a capacity limit visibly changes (`pool_size`) or stays pinned (`pool_in_use` == `pool_size`). A service that stays up and succeeds slowly, with idle resources and unchanged limits, is latency_injection.

Also state that a process that stops reporting is never bad_config_value. With A:
- S01 and S02 become uniquely diagnosable *by the published definition*, from what a reader can see;
- S09's two-pair set holds;
- S03 and S06 stay clean.

The cost is honesty about scope: the report must say that mechanisms are operationally defined fault patterns, not identification of the hidden injector. That is how the reviewer already frames them.

**B. If A is rejected, relabel instead.**
- S01 and S02 become ambiguous with consistent_set {(X, latency_injection), (X, bad_config_value)}.
- S09's set widens to the three pairs in section 3.
- S03 and S06 would need the same review.
- Relabelling S01 breaks ACCEPTANCE checks 1 and 3, which require a diagnosable S01 on which C does not abstain. The signature demonstration would need a different scenario.
- B also lowers the dev diagnosable count.

**C. Not available for the frozen benchmark.** Adding config-state telemetry (for example a config-version gauge or a config-change log line in every run) would make the distinction observable. But it requires regenerating benchmark runs, which is forbidden after hashing. It is worth doing for any future data, such as an activated reserve.

**D. S04 wording.** Reword the first S04 evidence entry to the interval-precise claim in section 4: ramp over three intervals, full saturation co-observed with the onset, finer ordering from `L:inventory:69` (`in_use: 10`). The project lead should also say which reading of "saturating BEFORE" CONVENTIONS intends. Rewording changes the S04 scenario file's hash. The telemetry is untouched.

### Defect categories (RESULTS_READING_RULE 9.3)

Section 9.3 is written for held-out scenarios. Applied by analogy to these dev labels:

| Scenario | Category | Why |
|---|---|---|
| S01 | 4: "a diagnosable label for which no available evidence uniquely distinguishes the declared mechanism" | Applies under the broad published definition, which permits a latency-producing config. Not 1, 2, 3 or 5: telemetry complete, timestamps consistent, all cited eids resolve, metadata matches what happened. Resolved by A. |
| S02 | 4 | Same reasoning as S01. Resolved by A. |
| S09 | 5 (closest): "ground-truth metadata inconsistent with the observations" | Not a diagnosable label, so 4 does not apply. A consistent_set that omits a pair the telemetry cannot exclude is metadata that does not match the observations. Resolved by A, or by widening the set (B). |
| S04 | None | Valid scenario with an overstated sentence. If the lead reads "saturating BEFORE" strictly (already full in an earlier tick), it would fall under 4 and CONVENTIONS would make it ambiguous. Recommendation D. |

The reviewer found no category 3 problems (invalid or nonexistent eids) in dev, and I found none either. Every cited eid resolves (`test_diagnosable_distinguishing_evidence_resolves` passes).
