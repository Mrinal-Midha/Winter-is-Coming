# The test environment, explained

This is the small "production system" we break on purpose to produce incidents. Every incident in the benchmark
comes from real processes that really got slow, failed or died. Nothing in the telemetry is hand-written.

## 1. What runs

Five small Python web services (FastAPI on uvicorn, HTTP calls with httpx). Each is its own operating-system
process on its own port:

| Service | Port | What it does | Calls |
|---|---|---|---|
| gateway | 8101 | Front door. Receives `POST /api/checkout` and `GET /api/catalog` from users. | orders |
| orders | 8102 | Creates an order: reserves stock, then charges the card. Also serves catalog browsing. | inventory, payments |
| payments | 8103 | Charges a card: writes one row to the database. | db |
| inventory | 8104 | Stock levels. Answers most catalog reads from an in-memory cache (about 70% hits); reservations always hit the database. | db |
| db | 8105 | A tiny "database". Every statement borrows one of 20 connection slots, works for 3-15 ms (about 1% of statements are slow, 0.3-0.9 s), then returns the slot. | nothing |

Call graph (also in `docs/topology.json`): `gateway -> orders -> payments -> db` and `orders -> inventory -> db`.
A service's dependency is DOWNSTREAM of it; its callers are upstream.

Normal settings, which are the same in every run unless a fault changes one:

- Timeouts: gateway waits 3000 ms for orders, orders waits 1500 ms for inventory/payments, payments and inventory
  wait 1000 ms for a db statement, db cancels any statement running longer than 2000 ms.
- Retries with exponential backoff: payments and inventory retry a failed db call twice, orders retries a failed
  call to inventory or payments once, gateway never retries.
- Connection pools: payments and inventory each keep a pool of 10 db connections, db has 20 connection slots.
  A request that cannot get a connection within 1000 ms fails.

Each process uses about 60 MB of memory. Only one scenario runs at a time, and all five processes are stopped at
the end of every run.

## 2. The telemetry they write

Every service writes three kinds of records, in the formats of `docs/CONTRACT.md` 2.2:

- **Logs.** The gateway writes one access-log line per request (INFO when it works, WARN when it took more than
  1 s, ERROR for a 5xx). Every service writes WARN when it retries a call, ERROR when a call finally fails
  (with the reason: timeout after N ms, connection refused, status 500), ERROR when an unexpected exception
  happens inside a request, and ordinary housekeeping lines (checkpoint complete, cache refreshed, batch flushed).
- **Spans.** One span per service per request. The trace id and the caller's span id travel in HTTP headers
  (`x-trace-id`, `x-parent-span`), so a span's `parent_span_id` is the span of the service that called it.
  Status is `ok`, `error` (the service answered with a 5xx) or `timeout` (it gave up waiting for a dependency).
- **Metrics,** every 5 seconds on the clock, per service: `request_rate` (requests/s), `error_rate` (share of
  5xx), `p95_latency_ms` (95th percentile of the requests finished in those 5 s; a request still running counts
  with its current age), `cpu_pct` (process CPU, 100 = one full core), `mem_mb` (resident memory), and for
  payments, inventory and db also `pool_in_use` (most connections in use at once during those 5 s) and
  `pool_size` (the configured maximum).

Background noise is always there: catalog cache misses, the occasional slow db statement, about 0.4% of requests
failing for no lasting reason and being retried, slow gateway requests, housekeeping lines. In decoy scenarios one
service additionally has a chatty but harmless problem the whole time (inventory's supplier stock feed keeps
failing and it serves cached stock; or payments logs card declines from the card issuer as errors). These errors
do not affect request handling and are present before and after the real fault.

Telemetry never mentions the fault, the scenario or the run. The fault controller talks to a private control
endpoint on each service that is never recorded, and uvicorn's own access log is off.

## 3. How a run works (`python -m env.run_scenario scenarios/S01.json`)

1. Start db, payments, inventory, orders, gateway (dependencies first) and wait until all answer.
2. Start the load generator: users arrive at random (Poisson) at about 1.5 requests/s, 55% checkouts and 45%
   catalog reads. It is "open loop": new users keep arriving even when the system is slow, like real users.
3. Let the system settle for 6 s (not recorded). Then the telemetry window opens.
4. At `timing.inject_at_s` seconds into the window, apply the scenario's single fault.
5. Keep the load going for `timing.duration_s` more seconds, then stop the load and every service.
6. Merge the five services' records, keep only the window, sort by time, and write
   `runs/<scenario_id>-<seed>/telemetry/{logs,metrics,spans}.jsonl`. Evidence ids are line numbers in these files.

During the run a memory watchdog acts like a container memory limit: if a service's memory goes over the limit
(250 MB by default) it is killed outright, with no chance to log anything, exactly like a kernel OOM kill.

The scenario file (ground truth) stays in `scenarios/`. A benchmark run is generated once, copied to
`benchmark/<scenario_id>-<seed>/telemetry/`, hashed in `docs/dataset_hashes.txt` and never regenerated.

## 4. The five faults (exactly one per scenario)

| Mechanism | What really happens | What it looks like in telemetry |
|---|---|---|
| latency_injection | Every request of the service waits an extra `delay_ms` before doing its work (optionally growing slowly over `ramp_s`). | Its own spans and p95 get slow while its downstream calls stay fast. CPU, memory and pool stay flat. It does not fail by itself; callers may time out. |
| error_injection | A share `rate` of the service's requests throw an exception and go through the normal "unhandled error" 500 path. | error_rate jumps, failing spans are short (a few ms) with status error, latency stays normal. The log line is the same generic one that natural errors produce. |
| bad_config_value | One live setting changes: payments' db timeout to 8 ms, orders' call timeout to 12 ms, or db's statement timeout to 9 ms. | The service gives up after a short fixed time: failures are `timeout` spans clustered at that duration and logs "timeout calling X after N ms", while the dependency's own span for the same request completes ok. No resource saturates. |
| resource_exhaustion | `connection_leak`: a pooled connection is borrowed every few seconds and never returned. `cpu`: busy worker threads eat the CPU, ramping up. `memory`: the process allocates memory until the memory limit kills it. | The resource metric moves FIRST: pool_in_use climbs to pool_size, or cpu_pct climbs to saturation, while latency is still normal; only afterwards do latency and errors start (waits for a connection, slow handling). |
| process_crash | The process exits. "logged": it hits a fatal error, logs it (CRITICAL) and exits. "silent": it just disappears (as with a kill signal). | All of its telemetry stops; callers log "could not connect to X within N ms" (on Windows a dead local port answers slowly, so this shows up as a connect timeout; elsewhere it would be "connection refused"). Memory was normal at the last sample. |

How each one is told apart from the other four (what the scenario author records in `distinguishing_evidence`):

- Latency vs resource exhaustion: which moves first. If a resource (pool, CPU, memory) saturates BEFORE latency or
  errors start, it is exhaustion. If latency starts while every resource metric is still at its baseline, it is latency.
- Latency vs bad config (timeout): latency makes the faulty service's own spans long. A too-short timeout makes the
  CALLER's spans short timeouts while the callee's spans are normal.
- Errors vs bad config: random generic 500s that end immediately are errors. Timeouts that all stop at the same
  short duration point to a limit that is set too low.
- Crash vs everything else: the service stops reporting entirely. A logged fatal error with normal memory is a crash.
- Crash vs memory exhaustion is the hard case: if memory grows fast enough to hit the limit between two 5 s samples
  and the process dies without a log line, a silent crash and an out-of-memory kill look the same. Those scenarios
  are labelled **ambiguous** (consistent set: the same service with process_crash or resource_exhaustion). What
  would separate them is information we do not collect: the process exit reason (OOM kill vs exit code), a
  kernel/container OOM event, or memory sampled every second.

## 5. How a fault propagates (example: S01, the signature case)

payments starts taking 1.8 s per charge. payments' own spans become slow, but its db statements still take ~15 ms,
and its CPU, memory and pool stay flat. orders waits 1.5 s for payments, times out, retries once, times out again
and fails; it logs one ERROR per failed order. The gateway waits 3 s for orders, gives up, and logs two ERROR
lines per failed checkout (the failed call and the 5xx access line). Result: the gateway has by far the most error
logs and payments has none, yet payments is where it starts. A "blame the service with the most errors" rule
picks the gateway; following the timing (payments p95 moves first) and the call graph finds payments.

Other propagation shapes in the benchmark:

- From the leaf (db): payments and inventory both retry and time out, so both look sick (fan-in, patterns P1/P5).
- Retry storm (P6): db fails a share of statements; every layer retries, so db's request_rate rises above its
  baseline although users send the same load (clearly at 40% failures in S14, barely at 25% in S13, where the
  retries mostly just hide the failures from users).
- Slow degradation (P7): latency or CPU creeps up over a minute without errors.
- Missing telemetry (P8 and S10): the root service's telemetry shipper is down for the whole window (its records are
  left out). Callers clearly suffer, but what happened inside the root service cannot be seen: the honest answer
  is to abstain.
- Decoy (P9): one harmless service is noisy the whole time; the real fault is elsewhere.

## 6. Scenario classes

- diagnosable: the telemetry contains an ordinary signal (timing, ordering, span durations) that separates the true
  mechanism from the other four. The exact eids are written into the scenario file.
- ambiguous: two causes produce the same telemetry at the resolution we collect (here: silent crash vs fast OOM).
- insufficient: the root service's telemetry is missing.

See `docs/scenario_catalog.md` for every scenario, its class and the reason.

## 7. Questions you may get

- *Is the telemetry simulated?* No. The services are real processes doing real HTTP calls; the fault changes how a
  running process behaves (sleeps, raises, exits, holds connections, burns CPU, allocates memory) and the records
  are what the services observe about themselves.
- *Can a method cheat by spotting the fault controller?* The control endpoint is never logged, no record mentions
  faults, scenario ids or mechanism names (a test checks this), and the error message of an injected failure is
  the same one natural failures produce.
- *Why only 1.5 requests/s and a 60-70 s window?* So the full telemetry of one incident (107-274 KB, at most ~70k tokens) fits the
  prompt budget of baseline B without truncation, and the committed benchmark stays small.
- *Why 5 s metrics?* That is a common scrape interval. It is also why a very fast memory blow-up cannot be told
  apart from a silent crash, which we label honestly as ambiguous.
