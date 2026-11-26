# Environment build plan (dev-env, work in progress)

Status: docs read (main a015cab, branch up to date). Nothing under env/ or scenarios/ built yet.

## Decisions taken so far
- Stack: FastAPI + uvicorn + httpx, psutil (installed, 7.1.0) for cpu_pct/mem_mb. Python 3.12.
- Ports 8101-8105 (gateway, orders, payments, inventory, db). One scenario at a time; all processes stopped at end.
- Each service writes per-service part files; the runner merges, filters to the window, sorts by ts and writes
  runs/<sid>-<seed>/telemetry/{logs,metrics,spans}.jsonl, then deletes the parts. Services never log paths.
- Size budget: baseline B token cap is 120k tokens (~4 chars/token, wt-eval eval/common.py). Target <= ~250 KB per
  run: ~1.5 rps open-loop load, 60-80 s window, metrics every 5 s, access logs at gateway only, WARN/ERROR elsewhere.
- Ids: span/trace ids random lowercase hex (never uppercase S/P + digits, so no scenario or pattern id can appear).
- Admin interface: /__admin/* on each service, token-guarded, excluded from all telemetry.
- Mechanisms (one injector action per scenario):
  - latency_injection: delay in handler (optionally ramped for P7 creep).
  - error_injection: fraction of requests fail fast with 500; services retry 5xx with backoff (P6 amplification).
  - bad_config_value: db client pool_size shrink (visible in pool_size/pool_in_use) or tiny downstream timeout
    (caller timeouts cluster at a fixed short duration while the callee completes ok).
  - resource_exhaustion: leaked db connections (pool_in_use climbs before latency), or memory growth killed by the
    runner's memory-limit watchdog (OOM-style SIGKILL, no log).
  - process_crash: "logged" mode (CRITICAL fatal error then exit) or "silent" mode (abrupt kill, no log).
- Ambiguity family: a silent crash and a fast OOM kill look the same (service vanishes, last mem_mb normal)
  -> consistent_set {(X, process_crash), (X, resource_exhaustion)}.
- Decoy (P9): one service emits a constant stream of harmless WARN/ERROR noise (configured at startup, not an injector action).
- P8 / dev insufficient: runner drops all records of the root-cause service (its log shipper is down).

## Scenario list (class fixed before any method runs)
Dev (10): S01 P2 payments latency (signature, diag); S02 P1 db latency (diag); S03 P1 db error (diag);
S04 P2 inventory resource_exhaustion leak (diag); S05 P2 orders error (diag); S06 P3 payments crash logged (diag);
S07 P4 payments bad_config pool size (diag); S08 P4 orders bad_config tiny timeout (diag);
S09 P3 orders silent crash (ambiguous); S10 P2 inventory latency, inventory telemetry dropped (insufficient).
Test (12): S11 P5 db resource_exhaustion leak; S12 P5 db bad_config pool size; S13/S14 P6 db error 10%/25%;
S15 P7 payments latency creep; S16 P7 payments slow connection leak; S17 P8 inventory error (dropped);
S18 P8 payments leak (dropped); S19 P9 payments latency + inventory decoy; S20 P9 inventory error + payments decoy;
S21 P10 payments silent crash (ambiguous); S22 P10 inventory fast OOM (ambiguous).
Diagnosable 16/22 = 72.7%.

## Open issue: reserve specs
validate_scenario requires inline eids for every diagnosable scenario, including scenarios/reserve/, but a sealed
spec that has never been generated has no eids. Options: (a) generate reserve telemetry once now (env runs are not
methods) and store it somewhere the test-set final run does not read; (b) label reserves with planned evidence and
relax the validator for reserve (integrator decision, tests are not env-owned). Needs an integrator decision.

## Remaining work
env/ services + common telemetry lib, injector, load generator, env.run_scenario; 22 scenario files with canaries;
generate runs, validate with tests/test_contract.py, write distinguishing_evidence with real eids; copy to benchmark/,
docs/dataset_hashes.txt; 6 reserve specs + docs/reserve_hashes.txt; docs/scenario_catalog.md; docs/env_explainer.md;
report memory per process and runtime per scenario.
