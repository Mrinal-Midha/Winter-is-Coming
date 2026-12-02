# Erratum: S04 ordering claim (dev)

Status: erratum adopted by the project lead (Option D) on 2026-11-27.
- `scenarios/S04.json` is **not** edited.
- Its SHA-256 in `docs/dataset_hashes.txt` and the benchmark telemetry `benchmark/S04-7/` are unchanged.
- This note supersedes the wording of the first entry of S04's `distinguishing_evidence` for any reader or reviewer. The label (inventory, resource_exhaustion, diagnosable) is unchanged.

## Original sentence (overstated)

> "… the pool is full at M:inventory:pool_in_use:235 (+37.5s) and only then does the first symptom appear (M:inventory:p95_latency_ms:232 = 1012): the resource saturates BEFORE the latency/error onset …"

5 s metric ticks cannot show that the pool was full *before* the first symptom. Both are first recorded in the same tick.

## Corrected wording (coarse-interval precision)

> `inventory` `pool_in_use` climbs across three consecutive 5 s intervals: 4 (`M:inventory:pool_in_use:142`, tick 19:44:20), 6 (`M:inventory:pool_in_use:173`, 19:44:25) and 8 (`M:inventory:pool_in_use:204`, 19:44:30) of an unchanged `pool_size` of 10 (`M:inventory:pool_size:236`). Over those intervals `error_rate` stays 0 (`M:inventory:error_rate:200`) and `p95_latency_ms` stays near baseline: 65 ms at `M:inventory:p95_latency_ms:201`, from a single request, against about 26 ms before. In the next interval (19:44:30-19:44:35) the pool reaches 10 of 10 (`M:inventory:pool_in_use:235`), and the first symptom (`M:inventory:p95_latency_ms:232` = 1012 ms, `M:inventory:error_rate:231` = 0.125) appears in that **same** interval. At 5 s resolution, full saturation and symptom onset are co-observed. What the metrics establish is that the resource **ramp** precedes the symptom by at least three intervals. The finer ordering inside the last interval comes from the first failure log, `L:inventory:69` (19:44:34.302, "timed out waiting for a db connection after 1000ms"), which records `in_use: 10` of `pool_size: 10`. A request waits for a connection only when none is free.

The reading of "saturating BEFORE the latency or error onset" (CONVENTIONS) remains with the project lead. Under "climbing toward the limit before the onset", the ramp meets it. Under "already at the limit in an earlier tick", it does not.
