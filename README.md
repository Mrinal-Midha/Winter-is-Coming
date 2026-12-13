# Incident Investigator (CODERED '26, Round 2)

**Team Winter Is Coming** · Track: Niveus Solutions, "AI Incident Investigation for Cloud-Native Systems"

Live demo (saved results only, first load can take about a minute): https://winter-is-coming-eu6r.onrender.com/demo/app

A bounded incident investigator for a small microservices system. You give it an incident window. It then:

1. computes the dependency graph, the first anomaly per service and a time-aware ranking from logs, metrics and
   spans, with no model involved;
2. sends one compact evidence bundle to Gemini, which returns a diagnosis with hypotheses, cited evidence IDs and
   stated uncertainty;
3. checks every cited ID against the raw telemetry, and abstains when the evidence is missing or ambiguous;
4. shows a person the diagnosis and its evidence. The person can **confirm, correct or reject** the diagnosis and
   **approve or block** the suggested step. These decisions are only recorded: **nothing is ever executed.**

This is a research prototype on synthetic, team-generated data. It is **not** production-ready and **not**
autonomous. All results below come from a small benchmark (22 scenarios). No user or practitioner feedback has been
collected yet.

---

## Contents

- [Architecture](#architecture)
- [Where Gemini is used](#where-gemini-is-used-and-which-model)
- [Setup on a clean machine](#setup-on-a-clean-machine)
- [Run the demo](#run-the-demo)
- [Fault injection and scenarios](#fault-injection-and-scenarios)
- [Evaluation](#evaluation)
- [Results, including misses](#results-including-misses)
- [Token use, cost per incident and cost growth](#token-use-cost-per-incident-and-cost-growth)
- [Data provenance](#data-provenance)
- [Security](#security)
- [How this test differs from real operations](#how-this-test-differs-from-real-operations)
- [Limitations and known failures](#limitations-and-known-failures)
- [Roadmap (plans, not done)](#roadmap-plans-not-done)
- [Repository map](#repository-map)

---

## Architecture

```
            target system (env/)                       investigator (pipeline/)                 people
 ┌────────────────────────────────────┐   telemetry   ┌──────────────────────────────┐        ┌──────────────┐
 │ gateway → orders → payments → db   │  logs.jsonl   │ 1 collector  (redaction, IDs)│        │ demo page    │
 │           orders → inventory → db  │──metrics.jsonl│ 2 graph + onsets + ranking   │        │ (demo/)      │
 │ load generator, fault injector     │  spans.jsonl  │ 3 evidence bundle (capped)   │──────▶ │ evidence,    │
 └────────────────────────────────────┘               │ 4 Gemini call ── diagnosis   │        │ uncertainty, │
                                                      │ 5 verifier + abstention gates│        │ confirm /    │
                                                      │ 6 record (actions = dry run) │        │ correct /    │
                                                      └──────────────────────────────┘        │ reject,      │
                                                                                              │ approve /    │
                                                                                              │ block        │
                                                                                              └──────────────┘
```

- **Target system (`env/`)**: five small Python HTTP services (`gateway`, `orders`, `payments`, `inventory`, `db`)
  on ports 8101-8105, a load generator, and a fault injector. Each service writes JSON logs, metrics and spans.
- **Investigator (`pipeline/`)**: the method we call **C**. Only step 4 uses a model. Steps 1-3 and 5 are
  deterministic Python. A plain-language walkthrough is in [docs/pipeline_explainer.md](docs/pipeline_explainer.md).
- **Demo (`demo/`)**: a FastAPI adapter and one offline HTML page in front of the unchanged engine. It exposes only
  the dev incidents S01-S10, the saved dev results, and fresh incidents it generates itself
  ([demo/README.md](demo/README.md)).
- **Evaluation (`eval/`)**: runs C and the baselines on the same incidents, scores them, and writes
  `results/summary.md` and `results/per_scenario.csv`.

Evidence IDs point at one raw record: `L:payments:43` is line 43 of `logs.jsonl` (a payments log line),
`M:<service>:<metric>:<line>` is a metric line and `S:<span id>` is a span. The page opens the verbatim line.

## Where Gemini is used (and which model)

| Feature | Uses Gemini? | Model |
|---|---|---|
| Root-cause diagnosis: component, mechanism, hypotheses, cited evidence, uncertainty, suggested dry-run step (method C, `pipeline/investigate.py`) | **Yes**: 1 call, plus at most one repair call when the verifier finds problems (cap: 4 calls per incident) | `gemini-3.5-flash-lite` |
| Baselines A, B, B+ in the evaluation (`eval/baselines/`) | Yes (comparison only) | `gemini-3.5-flash-lite` |
| Telemetry collection, redaction, evidence IDs | No | none |
| Dependency graph, first anomalies, time-aware ranking | No | none |
| Evidence bundle, verifier, abstention gates | No | none |
| Baseline R ("most ERROR lines"), the demo page, human review, approve/block | No | none |

- **Client**: `pipeline/gemini.py`. Plain REST over `httpx`, with bounded retries and backoff on 429/5xx.
  - The key is sent in the `x-goog-api-key` header. It never goes in a URL, log or cache file.
  - There is no automatic model fallback: only `GEMINI_MODEL` is called.
- **Response cache**: a disk cache keyed by the SHA-256 of the request lives in `.pipeline/cache`. It is
  git-ignored and not in this repository. A cache hit replays the original answer and its original usage
  numbers.
- **Labels**: the demo labels every result as **Cached model response**, **Fresh model execution**,
  **Saved investigation replay**, **Mock client (no model)** or **Failed**. The label comes from the record itself.

## Setup on a clean machine

Requirements: Windows, macOS or Linux; **Python 3.12**; Git. Node.js is optional (needed only for the page-logic
tests). A Gemini API key is optional: the demo's saved replays, the mock client and most tests need no key.

```powershell
git clone https://github.com/Mrinal-Midha/Winter-is-Coming.git incident-investigator
cd incident-investigator
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
```

**Optional, only for live Gemini calls:**
- Copy `.env.example` to `env/.env` (git-ignored) and set `GEMINI_API_KEY` and `GEMINI_MODEL=gemini-3.5-flash-lite`.
- Or set the same two variables in your shell.
- Never commit a key.

Check the install:

```powershell
python -m pytest demo/tests -q      # demo layer: no key, no network
python -m pytest tests -q           # engine, environment, evaluation: one known failure, see "Known failures"
```

## Run the demo

```powershell
python -m uvicorn demo.server:app --port 8010
```

Open http://127.0.0.1:8010/demo/app and http://127.0.0.1:8010/demo/benchmark.

| Mode | How | What you get |
|---|---|---|
| Saved replays | default; click any item under "Saved replays" | the stored dev results (`results/dev/C`), analysis recomputed from telemetry; no model call |
| Cache replay | default; press Investigate on S01-S10 | replays `.pipeline/cache` if present. **In a fresh clone the cache is absent**, so this shows a labelled configuration failure and sends nothing |
| Mock client | `$env:PIPELINE_CLIENT="mock"` before starting | canned answers, labelled "Mock client (no model)"; plumbing test only |
| Live Gemini | `$env:DEMO_ALLOW_LIVE="1"` and a key in your own shell | one real call per investigation; the page asks you to confirm first |

**Human control on the page:**
- Enter your name, then press **Confirm**, **Correct** (choose component and mechanism) or **Reject**.
- For an abstained case the choices are **Confirm abstention**, **Correct: name the cause** and **Reject**.
- The suggested step is a read-only dry-run command. Press **Approve (record only)** or **Block**. Each step can be
  decided once.
- Every decision is saved with the reviewer name, note and time in the demo state folder (default `.pipeline/demo/`,
  set with `DEMO_STATE_DIR`): `reviews/<key>.json` and `decisions.jsonl`.
- **The demo never runs the command, even when it is approved.**

The team's step-by-step demo script is in [demo/REHEARSAL.md](demo/REHEARSAL.md).

## Fault injection and scenarios

```powershell
python -m env.run_scenario scenarios/S01.json --seed 7
```

What the command does:
- Starts the five services and the load generator.
- Opens a telemetry window, injects exactly one fault at `timing.inject_at_s`, and keeps the load running.
- Stops everything, then writes `runs/<scenario>-<seed>/telemetry/{logs,metrics,spans}.jsonl`.
- **The run folder never names the fault**; the ground truth stays in `scenarios/`.

The five fault mechanisms are implemented in `env/injector.py`. Their written definitions are in
`shared/mechanism_definitions.txt`.

| Mechanism | What is injected |
|---|---|
| `process_crash` | the service process exits (after logging a fatal error, or silently) |
| `resource_exhaustion` | memory, CPU or a connection leak grows until the service degrades (a memory watchdog can kill it, like a container limit) |
| `latency_injection` | a fixed delay on the service's requests |
| `error_injection` | a share of requests fail with an error |
| `bad_config_value` | one configuration value (for example a timeout) is set to a bad value |

Scenario files:
- `scenarios/S01.json` … `S22.json` hold the 22 benchmark scenarios. Each names the component, the mechanism,
  the timing and the class: diagnosable, ambiguous (two or more causes are equally consistent) or insufficient
  (the needed telemetry is missing).
- The catalog with the ground truth is in [docs/scenario_catalog.md](docs/scenario_catalog.md).
- The recorded telemetry of every scenario is in `benchmark/<id>-7/` (seed 7).
- The dataset hashes are in `docs/dataset_hashes.txt`. Check them with `python -m env.hash_dataset --check`.

Splits:
- **Dev**: S01-S10 (patterns P1-P4). These may have been used during development.
- **Held-out test**: S11-S22 (patterns P5-P10). These were run once in the logged final run.

## Evaluation

**Methods, all run on the same incidents (paired):**

| Method | What it is |
|---|---|
| **C** | our pipeline (pre-analysis, evidence bundle, Gemini, verifier, abstention gates) |
| **C0** | C's first answer before verification (ablation; same call) |
| **A** | named baseline: Gemini on raw logs only |
| **B** | named baseline (the headline comparison): Gemini on the same raw telemetry and topology as C, no pre-analysis, no verifier |
| **B+** | B plus one bounded evidence repair |
| **R** | no model: blame the service with the most ERROR log lines (component only) |
| **always-abstain** | floor |

**Commands** (the full order and safeguards are in [docs/FINAL_RUN_RUNBOOK.md](docs/FINAL_RUN_RUNBOOK.md)):

```powershell
python -m eval.run --fixtures --client mock   # plumbing check, no key
python -m eval.run --final                    # the logged final run (needs a key; refuses unless frozen)
python -m eval.report --final                 # writes results/summary.md and results/per_scenario.csv
```

**How scoring works:**
- The scoring rules are in [docs/SCORING_SPEC.md](docs/SCORING_SPEC.md) and the reading rules in
  [docs/RESULTS_READING_RULE.md](docs/RESULTS_READING_RULE.md).
- API failures, timeouts and invalid outputs count as wrong and stay in every denominator.
- Methods are compared only with paired exact McNemar tests.
- The final evaluation is frozen (tag `eval-freeze`); its results are not re-run or tuned.

## Results, including misses

Source: [results/summary.md](results/summary.md) and [results/per_scenario.csv](results/per_scenario.csv), from the
logged final run (model `gemini-3.5-flash-lite`, real client only).

**Held-out test split: exact component + mechanism match on diagnosable scenarios**

| Method | Original denominator (n = 8) | Audited denominator (n = 6) |
|---|---|---|
| A (raw logs) | 6/8 | 5/6 |
| B+ | 5/8 | 5/6 |
| **C (ours)** | **5/8** | **3/6** |
| C0 | 5/8 | 3/6 |
| B (raw telemetry) | 4/8 | 4/6 |
| R (most ERROR lines; component only, never an exact match) | component 6/8 | component 6/6 |

- **The audited denominator** excludes S15 and S19. Both were judged `label_not_observable` before scoring, by
  the project lead on 2026-12-02. The rule applies to every method. C was right on both.
- **No difference between methods is statistically significant** on this small benchmark. For example, A vs C on
  the audited set gives p = 0.625. We do **not** claim C is more accurate than any baseline. On the audited set,
  A and B+ scored higher than C.
- **C's misses on the audited held-out set:**
  - S11: right component (db), wrong mechanism.
  - S12: right component (db), wrong mechanism.
  - S20: API failure (HTTP 503 after retries), counted as wrong.

**Other held-out figures (raw counts):**

| Figure | C | A | B | B+ |
|---|---|---|---|---|
| Cited evidence IDs that do not resolve to a real record | 0/92 | 0/109 | 24/115 | 21/115 |
| Correct abstention, insufficient scenarios | 2/2 | 0/2 | 0/2 | 0/2 |
| Correct abstention, ambiguous scenarios | 0/2 | 0/2 | 0/2 | 0/2 |
| API failures (of 12 incidents) | 1 | 0 | 0 | 0 |

- C answered both ambiguous held-out scenarios (S21, S22) instead of abstaining.
- The manual "does the cited record support the claim" sample is in `results/supports_sample.csv` (30 claims).
  **It has not been rated yet.**

The **S06** example used in the demo is a **dev** incident, not a benchmark result:
- gateway has 54 ERROR lines, payments has 2;
- the model names payments, citing `L:payments:43`, the earliest fatal error.

## Token use, cost per incident and cost growth

**Recorded** (held-out final run, 12 incidents, every call including repairs and HTTP retries):

| Method | Calls | Input tokens | Output tokens | Input tokens per incident | Model latency per incident |
|---|---|---|---|---|---|
| C | 14 | 88,304 | 7,700 | ≈ 7,359 | 5.06 s |
| A | 12 | 291,419 (≈ 3.3× C) | 6,991 | ≈ 24,285 | 7.17 s |
| B | 12 | 1,161,390 (≈ 13× C) | 7,424 | ≈ 96,783 | 7.42 s |
| B+ | 16 | 1,593,398 | 9,877 | ≈ 132,783 | 9.22 s |

**Cost per incident:**
- Formula: `input_tokens / 1e6 × input price + output_tokens / 1e6 × output price`.
- The run used the free tier with prices configured as 0, so **no USD figure was recorded**. Use the current
  Gemini price list for your account.
- For C this is about 7,359 input and 642 output tokens per incident.

**Cost-growth estimate. This is an estimate from the recorded token counts, not a measurement; no new model calls
were made.**
- **Growth with incident count is linear.** 1,000 incidents of this size would need about 7.4 M input and 0.64 M
  output tokens with C. B would need about 96.8 M input tokens.
- **Growth with system size depends on the method.**
  - C sends a capped evidence bundle (`bundle_token_cap` 6,000, estimated at 4 characters per token) and at most
    4 calls per incident.
  - B sends raw telemetry, so its input grows with volume up to its 120,000-token prompt cap, and it truncates
    beyond that.
- **Synthetic larger-environment test (mock client only, no model calls):**
  - As log volume grew, C's prompt stayed about flat.
  - From 5 to 200 services, C's prompt grew about 2.5× (estimated, at 4 characters per token).
  - Evidence items were dropped by the bundle cap at 100 and 200 services.
  - **Diagnosis accuracy at that size was not measured.**
  - Details and numbers: [docs/LARGER_ENV_TEST.md](docs/LARGER_ENV_TEST.md).

## Data provenance

All telemetry is **synthetic and generated by the team**:
- It comes from the five services in `env/` running on one machine, with load from `env/loadgen.py` and one
  injected fault per run.
- No customer, production or third-party data is used.
- The scenarios and their ground truth were written by the team before any method was run on them.
- The dataset is pinned by SHA-256 hashes (`docs/dataset_hashes.txt`).
- Decisions about the data, exclusions and known exposures are logged in `docs/DECISIONS.md`. For example,
  entry 92 records that reserve scenario S23 was exposed through a test fixture, so it is not used.

## Security

- **Keys**:
  - Read only from `env/.env` (git-ignored) or the process environment.
  - Sent only in a request header.
  - Never written to the cache, logs, results or this repository.
  - The demo ignores any key unless `DEMO_ALLOW_LIVE=1`.
- **Redaction**: before anything reaches the model, `pipeline/collector.py` redacts bearer/basic tokens,
  password/secret/token fields, Google-style API keys, AWS access keys, Stripe-style keys, JWTs, email addresses,
  card-like numbers and database connection strings in log messages.
  Evidence IDs are file line numbers, so redaction never changes them.
- **Read-only investigation**:
  - The investigator only reads telemetry files.
  - The suggested step must be a read-only or dry-run command (for example `kubectl get` or `describe`).
  - It is shown, never run. Approve and Block only record the decision.
- **Least privilege in the demo**:
  - The demo opens only allowlisted runs. Everything else is 404, including the held-out scenarios, fixtures,
    path traversal and unknown keys.
  - It has no `/docs` or OpenAPI routes.
  - It writes only to its own state folder.
- **What is not covered.** The investigator needs no cloud credentials. In a real deployment, read-only access to
  logs, metrics and traces would still have to be granted and scoped; that is not built yet.

## How this test differs from real operations

| This benchmark | Real operations |
|---|---|
| 5 small services on one machine, fixed topology | dozens to thousands of services, changing topology |
| exactly one injected fault per incident, known ground truth | several overlapping causes, no ground truth |
| 60-90 second windows, clean JSON telemetry | long noisy windows, mixed formats, sampling, gaps |
| 22 scenarios, 12 held out (n = 8 diagnosable) | far larger and more varied incident history |
| offline files | live observability backends with access control |
| no users yet | on-call engineers whose feedback shapes the tool |

## Limitations and known failures

- **Small benchmark**: n = 8 (or 6 audited) diagnosable held-out scenarios. No result is statistically
  significant. Two baselines scored higher than C on the audited set.
- **Mechanism errors**: C often finds the right component but the wrong mechanism (S11, S12).
- **Ambiguous cases**: C did not abstain on either ambiguous held-out scenario (0/2). Its uncertainty-margin gate
  compares two hypotheses only when at least two survive.
- **Known failing test (disclosed, deliberately not changed)**:
  `tests/acceptance/test_check3_uncertainty.py::test_c_passes_at_least_one_ambiguous_scenario`
  (docs/DECISIONS.md #91). `python -m pytest tests -q` shows this one failure.
- **API failures**: one held-out incident (S20) failed with HTTP 503 after retries. It is counted as wrong. The demo
  shows such failures as "Provider error" or "Configuration failure" and still shows the telemetry-only analysis.
- **Not done yet**:
  - a larger-environment test with real model calls. Only a synthetic mock-client scaling test was run
    ([docs/LARGER_ENV_TEST.md](docs/LARGER_ENV_TEST.md)): C's prompt stayed about flat as log volume grew, grew
    about 2.5× (estimated) from 5 to 200 services, and dropped evidence items at 100 and 200 services. Accuracy at
    that size was not measured;
  - no practitioner or user feedback;
  - the manual evidence-support sample is unrated;
  - no USD cost was recorded (free tier).
- **Response cache not included**: the cache is not in the repository, so a fresh clone cannot replay dev
  incidents. Saved replays and the mock client still work.

## Roadmap (plans, not done)

These are plans with target timings. Nothing in this section is built yet.

| Milestone | Target | What |
|---|---|---|
| 1 | +1 month | Rate the evidence-support sample; add more held-out scenarios, including more ambiguous cases, to get a usable n |
| 2 | +2 months | Read-only connectors for real backends (for example OpenTelemetry, Prometheus, Loki); a larger synthetic environment test |
| 3 | +3 months | Pilot with a few on-call engineers; collect structured feedback on the confirm, correct and reject decisions |
| 4 | later | Use recorded corrections to improve mechanism accuracy; role-based access control and audit export |

## Repository map

| Path | What |
|---|---|
| `env/` | target system: services, load generator, fault injector, scenario runner |
| `scenarios/` | 22 scenario specs with ground truth (frozen) |
| `benchmark/` | recorded telemetry for every scenario (frozen) |
| `pipeline/` | the investigator (method C), Gemini client, mock client, original API (`pipeline/api.py`) and UI (`ui/`) |
| `demo/` | Round 2 demo server and page, tests, rehearsal script |
| `eval/` | evaluation harness, baselines, scoring, freeze (frozen) |
| `results/` | final results, per-scenario rows, dev results, prompt logs (frozen) |
| `docs/` | contract, scoring spec, reading rules, decisions log, explainers, audits |
| `tests/` | engine, environment and evaluation tests |
