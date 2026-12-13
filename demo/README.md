# Demo backend (Round 2, adapter only)

A small FastAPI app in front of the unchanged investigation engine (`pipeline/`), with one investigation page. It
does not import or mount `pipeline.api`, whose routes accept any run folder.

## Run it

From the repository root (no `env/.env` is needed or read for the demo modes below):

```powershell
python -m uvicorn demo.server:app --port 8010
```

Then open http://127.0.0.1:8010/demo/app (deep links: `#key=<incident key>` and `&record=<eid>`).

- `PIPELINE_CLIENT=mock`: the deterministic mock client (canned answers, labelled "Mock client (no model)").
- `PIPELINE_CLIENT` unset: the real Gemini client in **cache-replay-only** mode. It always gets `api_key=None`
  unless `DEMO_ALLOW_LIVE=1`, so it can only replay `.pipeline/cache`; a cache miss fails with a config error and
  sends no request. The 10 dev incidents S01-S10 replay from the cache (copied, verified entries; git-ignored).
- `DEMO_STATE_DIR`: where live investigations and the registry of created incidents are kept
  (default `.pipeline/demo/`, git-ignored).

## Routes

| Route | What it returns |
|---|---|
| `GET /demo/app` | the investigation page (`demo/static/index.html`, one file, no external assets, works offline) |
| `GET /demo/benchmark` | one static panel with the approved held-out benchmark figures (`demo/static/benchmark.html`; reads nothing from results/) |
| `GET /demo/incidents` | `startable` (dev S01-S10 and registered fresh incidents), `saved` (results/dev/C), `live` (started here) |
| `POST /demo/investigate` | `{run, alert_service?, alert_summary?, use_cache?, sync?}`; empty alert fields send the benchmark prompt |
| `GET /demo/incidents/{key}` | execution fields (status, client, cache hits, calls attempted, responses, HTTP requests sent), mode, diagnosis, three causal layers (topology, symptoms, inferred), verifier |
| `GET /demo/generator` | what a fresh synthetic incident can be made of: the five env services, the five mechanisms `env.injector` supports (one fixed parameter set each), the fixed topology |
| `POST /demo/generate` | `{component, mechanism, sync?}`; runs `python -m env.run_scenario` unchanged on a spec kept in `DEMO_STATE_DIR/created_specs/`, moves the output out of `runs/` into `DEMO_STATE_DIR/created/`, registers it (`created-<12 hex>`). One at a time; about 2 minutes |
| `GET /demo/generate/{id}` | generation status; when done, the new run name |
| `GET /demo/incidents/{key}/records/{eid}` | the verbatim original line n of the right jsonl file, its timestamp, level or span status, service, where the diagnosis cites it, plus `collector.describe()` |
| `POST /demo/incidents/{key}/review` | `{decision: confirm\|correct\|reject, reviewer, note?, correction?: {component, mechanism}}`; same rules as `pipeline/api.py`; 409 when there is no diagnosis (failed or running) |
| `POST /demo/incidents/{key}/actions/{aid}/decision` | `{decision: approve\|block, reviewer, note?}`; only for a suggested step with a dry-run command; decided once (409 after); never executed |

`POST /demo/investigate` also takes `confirm_live`. When this server could reach the model (real client and
`DEMO_ALLOW_LIVE=1` with a key), a fresh incident (never cached) or a run with the cache off is refused with 409 unless
`confirm_live=true`. The page asks "This will make one live model call" first. Every view carries `incident_set`
("Dev incident Sxx (development split; not held-out evaluation)" or "Fresh synthetic incident"). For a fresh incident it
also carries `injected_fault`, which is kept server-side and never sent to the model.

`key` is `saved-<incident_id>` for a stored dev result (analysis and bundle are recomputed from telemetry with the
saved run's parameters) or the 12-hex id of an investigation started here.

## Isolation

Allowed runs: `benchmark/S01-7` ... `benchmark/S10-7` (eval/dev_scenarios.json intersected with S01-S10) and fresh
incident folders registered by the server itself (`register_created_incident`). Everything else is 404 server-side:
S11-S22, reserve ids, fixtures, runs/, any path or traversal, unknown keys or eids, the old pipeline routes, and
`/docs`, `/redoc`, `/openapi.json`. Suggested actions are shown on the page as dry runs only. The review and
decision routes below only record a person's decision; nothing is ever executed.

## Tests

```powershell
python -m pytest demo/tests -q
```

- `test_demo_server.py`: isolation (404s), routes, raw records, mode labels.
- `test_human_control.py`: confirm / correct / reject and approve / block are recorded in `DEMO_STATE_DIR` (`reviews/`, `decisions.jsonl`), validated like `pipeline/api.py`, and never execute anything.
- `test_p1.py`:
  - S05 and S10 (abstention).
  - Configuration vs provider failure wording; the provider error comes from the real GeminiClient on an
    in-process fake HTTP transport, with no network.
  - The fresh-incident flow (creation, registration, 404s, Mock / Failed / Fresh labels, live confirmation).
  - Cache replay of every dev incident S01-S10.
- `test_browser_render.py`: loads the page in headless Chrome or Edge for all ten cached dev incidents, all ten
  saved replays and the Failed state. It fails on any uncaught error, an unfinished render or an Unknown badge.
- The real `env.run_scenario` generator test starts the five services for about 2 minutes, so it runs only with
  `DEMO_RUN_GENERATOR=1`.

Judges' script: `demo/REHEARSAL.md`.

`demo/tests/test_frontend.py` runs the page's view logic (the `view-logic` script block) under Node against real
server responses for each state (Cached, Replay, Failed, Loading, Empty, Mock); it needs `node` on the PATH.

## Hosted mode (`DEMO_HOSTED=1`)

For a public hosted copy (for example a free web service started with
`python -m uvicorn demo.server:app --host 0.0.0.0 --port $PORT`):

- **Saved replays only.** `POST /demo/investigate` and `POST /demo/generate` return 403 with "Hosted copy: saved
  results only. Run locally for live investigation." The page hides those controls and shows the same note.
- **No key is ever used,** even if one is set.
- **Visitor decisions are not stored.** All visitors would share the server state, so review, approve and block are
  validated by the server but never stored. They carry no name or note typed by a visitor. The page keeps them in the
  visitor's own browser tab (sessionStorage) only.
- **Without `DEMO_HOSTED` nothing changes.**
