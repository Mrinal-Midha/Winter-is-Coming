# Labeling conventions (scenario authors and label reviewers only)

Status: adopted by the project lead on 2026-11-27 as **Option A, a labeling document only**.
- It guides people who assign or review a scenario's diagnosability class and consistent_set from telemetry.
- It is **not** given to any investigation method: never in a prompt, never staged with an incident.
- It is not part of any hashed dataset file, and it does not change any existing label or scenario file.

Source: everything below is derived from the injector and service implementation (`env/injector.py`, `env/service.py`, `env/run_scenario.py`), not from any scenario. Mechanism names are the injector actions of docs/CONVENTIONS.md. "X" is the service the action is applied to.

## 0. What a reader can observe

Per service the reader can see:
- **Metrics on 5 s ticks:** `request_rate`, `error_rate`, `p95_latency_ms`, `cpu_pct`, `mem_mb`, and for payments, inventory and db also `pool_in_use` (the most connections in use during the tick) and `pool_size` (the configured limit).
- **Spans:** one per service per request, with duration and status `ok` / `error` / `timeout`, linked to the caller's span.
- **Logs:** retries, final call failures with their reason, the generic unhandled-error line, pool-wait and db statement errors, slow-statement warnings and housekeeping.

There is **no** configuration-state, deployment or process-exit-reason telemetry. A configured value is never observed directly, only its effects.

Resolution limits that apply to every mechanism:
- Metric ordering is known only to the 5 s tick. Spans and logs give millisecond times.
- On the Windows host, timer resolution makes very short timeouts fire at about 10-30 ms.
- A dead local port answers slowly on Windows, so callers often log "could not connect to X within N ms" instead of "connection refused by X".

**Pool pressure** below means any of:
- `pool_in_use` reaching `pool_size`;
- `pool_size` changing;
- `pool_in_use` rising above its baseline *before* the latency or error onset.

A rise in `pool_in_use` that starts together with or after a slowdown and stays below `pool_size` is a consequence of slower requests holding connections longer. It is not pool pressure.

## 1. Observable signature of each mechanism

Each entry says what the action does in the code, what the telemetry of X shows, and what it never shows.

### latency_injection
- **Action:** every request of X waits an extra delay (about ±15% jitter), optionally ramped from 0 to the full delay over `ramp_s`.
  - At gateway, orders, payments and inventory the wait happens at the start of the request, before any connection is borrowed.
  - At db it is added to the statement's work while the statement holds a connection slot.
- **X shows:**
  - its own span durations and `p95_latency_ms` rise by about the delay;
  - its spans keep status `ok`;
  - its downstream spans in the same traces keep their normal duration;
  - `cpu_pct`, `mem_mb` and `pool_size` stay at baseline.
  - At db, `pool_in_use` rises together with the slowdown (statements hold slots longer); db also logs "slow query … took N ms" for statements over 300 ms.
- **Never shows:** a resource rising before the slowdown, a changed `pool_size`, a fatal log, loss of telemetry.
- **Edge case:** at db, a delay longer than the statement timeout (normally 2000 ms) turns into "canceling statement due to statement timeout" failures instead of slow successes.

### error_injection
- **Action:** a share `rate` of X's requests raise inside the handler and go through the generic 5xx path (status 500 unless configured otherwise). The failure happens before X calls any dependency.
- **X shows:**
  - `error_rate` rises;
  - failing spans have status `error` and last about 0-5 ms (plus any latency fault, which never coexists with this one);
  - the log line "unhandled error while processing <operation>" appears;
  - successful requests keep normal latency, and resources and `pool_size` stay at baseline.
- **Never shows:** timeouts clustered at a fixed duration, slow failures, resource saturation, loss of telemetry.
- **Disclosure:** the same log line and span shape are produced by natural background failures, at about 0.4% of requests at orders, payments and inventory. **At gateway and db the natural rate is 0.** So there this line appears only under this action, which a reviewer should know.

### bad_config_value
- **Action:** exactly one live setting of the running X is changed. The process keeps running and reporting. No restart, no exit, no log line about the change.
- **X shows:** depends on the setting; see the table in section 2.
- **Never shows:**
  - a config change event or the configured value;
  - loss of telemetry;
  - a slowdown with no pool pressure (section 2 shows why).

### resource_exhaustion
- **Action**, three kinds:
  - *connection leak:* every `interval_s` one pooled connection is borrowed and never returned (payments, inventory, db);
  - *CPU:* busy worker threads ramp up to a share of a core over `ramp_s`;
  - *memory:* X allocates `mb_per_s` until the runner's memory watchdog (default limit 250 MB) kills the process without any log line.
- **X shows, by kind:**
  - *leak:* `pool_in_use` climbs step by step with `pool_size` unchanged and latency normal. Once full, requests wait up to `pool_wait_ms` and fail with "timed out waiting for a db connection" (payments, inventory) or "too many clients: no free connection slot" (db).
  - *CPU:* `cpu_pct` climbs, and latency rises as handling competes for CPU, usually without errors.
  - *memory:* `mem_mb` climbs, then all telemetry of X stops with no fatal line.
- **The resource metric moves first, then latency, errors or silence follow.**
- **Never shows:** a changed `pool_size`, or a slowdown while every resource metric is still at baseline.
- **Edge case:** if memory grows to the limit faster than one 5 s tick, no rising `mem_mb` sample is recorded. The telemetry then shows only a silent stop.

### process_crash
- **Action:** X exits.
  - *logged* mode: X first writes one CRITICAL line, "fatal error in request worker, process exiting".
  - *silent* mode: no line.
- **X shows:** all of its telemetry stops (no metric tick, span or log afterwards). `mem_mb` is at baseline in its last tick. Callers log "connection refused by X" or "could not connect to X within N ms".
- **Never shows:** a rising resource before the stop.
- **Edge case:** with no fatal line, the stop looks the same as a memory kill that happened within one tick (see resource_exhaustion).

## 2. bad_config_value: the five settings the injector can change

| Setting | Read by | Normal | Effect of a wrong value | Slow but successful? | Pool metrics show it? |
|---|---|---|---|---|---|
| `call_timeout_ms` | gateway, orders (calls to their dependencies) | 3000 / 1500 ms | **Too small:** X logs "timeout calling Y after N ms" at a short fixed N, retries, then fails. X's spans end `timeout` at about N per attempt plus retry backoff, while Y's spans for the same requests end `ok` in normal time. **Too large:** no symptom unless Y is slow. | No: fast failures | Not applicable (gateway and orders have no pool) |
| `db_timeout_ms` | payments, inventory (calls to db) | 1000 ms | Same as above, against db. | No: fast failures | No: pool stays idle |
| `statement_timeout_ms` | db | 2000 ms | **Too small:** db logs "canceling statement due to statement timeout". Cancelled db spans end `timeout` at about the limit, in the same range as statements that still succeed; callers see db 500s and retry. **Too large:** no symptom. | No: fast failures | No: slots stay low |
| `pool_size` | payments, inventory, db | 10 / 10 / 20 | **Too small:** `pool_size` reports the new value from the next tick on, and `pool_in_use` can no longer exceed it, so under enough load it sits at the new limit. Requests queue for a connection up to `pool_wait_ms` and then fail with the pool-wait errors listed under resource_exhaustion. | **Yes**, while the queueing stays under `pool_wait_ms` | **Yes**: `pool_size` changes and `pool_in_use` sits at the limit |
| `pool_wait_ms` | payments, inventory, db | 1000 ms | Only matters while the pool is full. **Too small:** fast pool-wait failures. **Too large:** requests wait longer for a connection and can succeed slowly. No effect while the pool has free connections. | **Yes**, but only with a full pool | **Yes**: `pool_in_use` == `pool_size` (pool_size unchanged) |

Consequence, read straight from the table:
- Every implemented bad_config_value that makes requests **fail** does so as timeouts at a short fixed limit while the dependency is healthy.
- Every implemented bad_config_value that makes requests **slow but successful** does so through the connection pool and shows pool pressure.
- No implemented setting makes a service slow while its pool is idle and its limits are unchanged.

## 3. The labeling convention this implies

Apply in order to the service where the anomaly starts (the earliest anomalous span or tick, following the call graph downstream):

1. **X stops reporting** (no further ticks, spans or logs):
   - a CRITICAL fatal line with flat `mem_mb` → process_crash;
   - `mem_mb` rising over at least one tick before the stop → resource_exhaustion;
   - neither → **ambiguous**, consistent_set {(X, process_crash), (X, resource_exhaustion)}.

   bad_config_value is not in that set by convention: no implemented setting stops a process.
2. **A resource metric of X saturates or climbs before the latency or error onset** (`pool_in_use` toward an unchanged `pool_size`, `cpu_pct`, `mem_mb`) → resource_exhaustion.

   If the resource and the onset first appear in the same tick and no log or span orders them → ambiguous {(X, resource_exhaustion), (X, latency_injection)} (CONVENTIONS).
3. **X hits a limit** → bad_config_value. Either:
   - X's failures are timeouts at a short fixed duration while the downstream spans of the same requests are healthy; or
   - `pool_size` changes, or the pool is pinned at its limit without a preceding climb.
4. **X fails fast** with generic 5xx, no slowdown, no fixed-duration timeouts, no pool pressure, still reporting → error_injection.
5. **X is slow but succeeds, with no pool pressure, unchanged limits and flat resources**, while its downstream calls stay fast (or X is the end of the chain) → **latency_injection**.

### Why rule 5 labels slow-but-successful as latency_injection

Under the implemented action set, that observation has exactly one action that produces it:
- **Not resource_exhaustion:** it always moves a resource metric first.
- **Not error_injection or process_crash:** the requests succeed and the service keeps reporting.
- **Not bad_config_value:** section 2 shows its slow-but-successful variants (`pool_size`, `pool_wait_ms`) always come with pool pressure. Its other variants produce fast timeouts, not slow successes.

So "slow, successful, no pool pressure" is labeled latency_injection.

This is a convention about **operationally defined fault patterns**. It is not a claim that the hidden action is observed:
- A real-world configuration error could also make a service slow without pool pressure. This environment's injector does not implement one.
- Reports must therefore describe mechanism labels as "the fault pattern the telemetry shows, under these conventions", not as proof of what the injector did.
- If a future injector adds a setting that slows a service without pool pressure, this convention and every label that relies on rule 5 must be reviewed.

## 4. Limits of the convention

- Rules 1 and 2 depend on the 5 s tick. Events inside one tick can only be ordered with logs and spans.
- The natural background error rate is 0 at gateway and db (section 1, error_injection).
- The convention covers single faults only, as in the primary benchmark (one injector action per scenario).
