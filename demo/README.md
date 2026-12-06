# Demo backend (Round 2, adapter only)

A small FastAPI app in front of the unchanged investigation engine (`pipeline/`). It does not import or mount
`pipeline.api`, whose routes accept any run folder. No UI is included yet: the page design is a separate proposal
awaiting approval.

## Run it

From the repository root (no `env/.env` is needed or read for the demo modes below):

```powershell
$env:PIPELINE_CLIENT="mock"; python -m uvicorn demo.server:app --port 8010
```

- `PIPELINE_CLIENT=mock`: the deterministic mock client (canned answers, labelled "Mock client (no model)").
- `PIPELINE_CLIENT` unset: the real Gemini client in **cache-replay-only** mode. It always gets `api_key=None`
  unless `DEMO_ALLOW_LIVE=1`, so it can only replay `.pipeline/cache`; a cache miss fails with a config error and
  sends no request. The 10 dev incidents S01-S10 replay from the cache (copied, verified entries; git-ignored).
- `DEMO_STATE_DIR`: where live investigations and the registry of created incidents are kept
  (default `.pipeline/demo/`, git-ignored).

## Routes

| Route | What it returns |
|---|---|
| `GET /demo/incidents` | `startable` (dev S01-S10 and registered fresh incidents), `saved` (results/dev/C), `live` (started here) |
| `POST /demo/investigate` | `{run, alert_service?, alert_summary?, use_cache?, sync?}`; empty alert fields send the benchmark prompt |
| `GET /demo/incidents/{key}` | execution fields (status, client, cache hits, calls attempted, responses, HTTP requests sent), mode, diagnosis, three causal layers (topology, symptoms, inferred), verifier |
| `GET /demo/incidents/{key}/records/{eid}` | the verbatim original line n of the right jsonl file, plus `collector.describe()` |

`key` is `saved-<incident_id>` for a stored dev result (analysis and bundle are recomputed from telemetry with the
saved run's parameters) or the 12-hex id of an investigation started here.

## Isolation

Allowed runs: `benchmark/S01-7` ... `benchmark/S10-7` (eval/dev_scenarios.json intersected with S01-S10) and fresh
incident folders registered by the server itself (`register_created_incident`). Everything else is 404 server-side:
S11-S22, reserve ids, fixtures, runs/, any path or traversal, unknown keys or eids, the old pipeline routes, and
`/docs`, `/redoc`, `/openapi.json`. Proposed actions are not exposed and nothing is executed.

## Tests

```powershell
python -m pytest demo/tests -q
```
