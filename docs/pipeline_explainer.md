# How the investigation pipeline works (method C)

A plain-language guide you can use to explain and defend the design live. The code is in `pipeline/`; the tests that prove each claim are in `tests/test_pipeline.py`.

## The problem in one picture

```
gateway -> orders -> payments -> db
           orders -> inventory -> db
```

An arrow means "calls". The service being called is **downstream**; the caller is **upstream**. When payments gets slow, orders waits on payments and times out. Gateway waits on orders and returns 500s. The damage travels **upstream**, toward the user.

That is why the service that *looks* worst is usually not the one that broke. In our cascade fixture:

| service  | ERROR log lines | what really happened |
|----------|-----------------|----------------------|
| gateway  | 8               | a victim: its calls to orders failed |
| orders   | 5               | a victim: its calls to payments timed out |
| payments | 0 (only WARN)   | **the origin**: it got slow first |

## Why counting errors fails

"Blame the service with the most errors" (baseline R) picks **gateway** here. It is wrong for a structural reason, not by bad luck:

1. Errors pile up at the **top** of the chain. Every failed request is logged again by each caller on the way up.
2. The origin may log **no errors at all**. A slow service still answers "ok", just late. Its callers are the ones that give up and log ERROR.
3. Error counts throw away **time** and **direction**. They cannot say who went bad *first*, or who depends on whom.

## What we do instead: time-aware dependency ranking

We use two facts that error counts ignore.

- **Time.** A cause happens before its effects. So the origin's first anomaly comes no later than its callers' first anomalies.
- **Direction.** Effects travel upstream. So if a service's downstream dependency was already broken, that dependency explains the service's symptoms.

### Step 1: find when each service first went wrong (`pipeline/onset.py`)

We take the first quarter of the time window as "normal" (the baseline). After that we look for four kinds of signal:

- **Metric:** a value leaves its normal band for two samples in a row. The band is the largest of 4 standard deviations, 50% of the normal value, or a small floor per metric. Example: payments p95 latency goes from about 90 ms to 812 ms at 10:00:30.
- **Span:** a call fails or times out, or takes far longer than normal for that operation.
- **Log:** a WARN or ERROR message *type* that never appeared in the baseline. Old noise, like an inventory retry that also happened before the incident, is ignored.
- **Silence:** a service stops sending telemetry well before the window ends (for example, a crash).

A service's onset is its earliest signal. This stage is plain arithmetic with no AI, so it gives the same answer every time.

### Step 2: build the dependency graph (`pipeline/graph.py`)

We read the call edges from the shared `docs/topology.json` (the same file baseline B gets). We also check them against the spans, since each span names its parent.

When data is missing, we record it as evidence instead of crashing:

- A service with **no telemetry at all** is marked *unobserved*.
- A span whose **parent span is missing** is an *orphan*. We note which services could have been the parent.

### Step 3: rank the suspects (`pipeline/ranking.py`)

For every anomalous service we ask two questions:

- **Is it explained by something downstream?** If a dependency further down went bad at the same time or earlier (within one sampling interval), this service is probably a victim.
- **Did any of its callers go bad clearly before it?** That would contradict it being the origin.

Suspects are then sorted by these rules, in order:

1. not explained by a downstream anomaly
2. fewest callers that broke before it
3. earliest onset
4. deepest in the graph (downstream-most)
5. biggest deviation, as a tie-break

On the cascade fixture:

- **payments** comes first: onset at 10:00:30, and nothing below it (db) is anomalous.
- **orders** is second: it also went bad at 10:00:30, but payments explains it.
- **gateway** is last: its onset is 10:00:37.5 and it is explained by both. Error count is never used.

### Why this beats error counting

Error counting answers "who is loudest?". The ranking answers "who broke first, given who depends on whom?". Only the second question has the origin as its answer. The ranking is also *explainable*: every rank comes with a written reason ("likely a victim: downstream payments went anomalous at or before it").

**Honest limits.** Metric samples are 15 s apart, so two services often share the same onset sample. The direction rule breaks those ties. A fault that produces no visible signal before its effects show up would still fool us. A noisy service downstream of the real origin (a decoy) can also be hard. That case is what the held-out P9 scenarios test, and we never tune on them.

## The evidence bundle and the LLM (`pipeline/bundle.py`, `pipeline/prompt.py`)

The LLM (Gemini) never sees the raw telemetry files. It gets a small **evidence bundle**, about 2,000 tokens on the fixtures, capped at 6,000. The bundle contains:

- the data coverage report (missing services, orphan spans)
- each service's first anomaly
- the ranked suspects and their reasons
- key metric points, new log lines, error span chains, and "stayed normal" reference points

Every item carries its **eid**, an evidence id that points to an exact line in the telemetry. Examples: `M:payments:p95_latency_ms:26` is line 26 of metrics.jsonl; `L:orders:10` is line 10 of logs.jsonl.

The LLM's job is what arithmetic does badly:

- decide the **mechanism** (slow? crashing? erroring? misconfigured? out of resources?)
- weigh up to 3 competing hypotheses, with supporting **and** contradicting eids
- say what extra telemetry would settle any doubt

The prompt never contains ground truth, scenario files, the run id or file paths. The incident gets an opaque id (a hash of the telemetry). A test checks this.

## The verifier: never trust, always check (`pipeline/verifier.py`)

LLMs can invent references. So every answer goes through checks the model cannot talk its way past.

**For each cited eid:**

1. **Does it exist?** It is looked up in the actual telemetry. `L:gateway:999` does not exist, so it is *invented* and gets flagged.
2. **Was it in the bundle?** A real line the model was never shown means it guessed a line number. It gets flagged.
3. **Does it belong to the claim?** The record's service must be a component the claim names. Citing an orders log line for a claim that only mentions db is a *mismatch*. (A log line that is *about* another service, such as orders saying "timeout calling payments", counts for payments too.)

**Then, on the answer as a whole:**

4. **Is the timing consistent?** The root cause's first anomaly must not come later than an affected service's (beyond the tolerance).
5. **Is the direction consistent?** Every "affected" service must be a caller (upstream) of the root cause.

**What happens when a check fails:**

- The model gets **one repair retry**, with the list of problems and the list of valid eids.
- If problems remain, invalid references are **removed**. Each removal is written into `uncertainties`, so nothing is dropped silently.
- Confidence is halved.
- If the top hypothesis loses all its support, the system **abstains**.
- Consistency violations are recorded and lower the confidence.

Test: `test_verifier_rejects_invented_eid`.

## Abstention: saying "I don't know" on purpose

After the LLM and the verifier, fixed rules decide whether to abstain. A confident LLM cannot override them.

- **Missing evidence.** The top suspect depends on a service that sent no telemetry. In `fixture_missing`, payments is completely silent: orders looks like the origin, but payments, below it, cannot be seen or ruled out. So the system abstains, names payments, and lists the payments metrics, spans and logs it would need.
  Test: `test_abstention_triggers_on_fixture_missing`. The fake model answers confidently, and the pipeline still abstains.
- **Ambiguity.** The top two hypotheses are within 0.2 likelihood of each other. The system abstains, **keeps** both hypotheses with their evidence, and says what would separate them.
- **Low confidence.** Confidence falls below 0.5 after penalties.
- **Nothing verifiable, or the API failed.** The output is a clear failure or abstention, never a guess.

Abstaining is never scored as a correct diagnosis. The report always includes an "always abstain" reference, so abstaining cannot game the score.

## Safety and cost

- **Read-only.** The proposed action is a dry-run *suggestion*. Approving it only records the decision. No code path executes it. Every review and approve/block decision is logged in `.pipeline/decisions.jsonl` with who made it and when.
- **Budget.** At most 4 Gemini calls per incident (configurable), counting repair retries; in practice it is 1, or 2 with a repair. Tokens, calls, latency, HTTP retries and cost (prices come from config) are reported in `usage`.
- **Robustness.** Temporary API errors (429, 5xx, timeouts) get bounded retries with exponential backoff. After that the investigation is marked `failed` with the exact error. There is no silent fallback to a different model.
- **Reproducibility.** Answers are cached on disk, keyed by a hash of the prompt. Re-running from the cache gives identical output, including the original token counts.
- **Isolation.** The pipeline opens only the telemetry folder it is given, `docs/topology.json` and `env/.env`. It never reads scenario (ground-truth) files, not even indirectly; a test watches every file it opens. Every prompt can be stored in `results/prompt_log/` (`--prompt-log`) so a reviewer can audit exactly what the model saw.
- **Mock client.** `pipeline/mock_client.py` has the same `generate` interface as the real Gemini client. It returns canned answers and can simulate HTTP 429/503, invalid JSON and invented eids, so every stage is tested without an API key. Every result records `"client": "gemini"` or `"client": "mock"`, and mock results never count in reported metrics.

## Settings you can name in a defence

Every threshold is in `pipeline/config.py` (`PARAMS`) and will be recorded in the freeze manifest:

| setting | value |
|---------|-------|
| baseline | first 25% of the window |
| metric band | max(4σ, 50%, floor) |
| onset tolerance | one sampling interval |
| ambiguity margin | 0.2 |
| minimum confidence | 0.5 |
| bundle cap | 6,000 tokens |
| call cap | 4 |

These are untuned defaults. Tuning is allowed only on dev-split scenarios.
