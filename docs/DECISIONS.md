# Decisions log

Integrator decisions made while scaffolding the repo (2026-11-26). Newest at the bottom. Other chats: add yours under a dated heading.

## 2026-11-26: scaffold (integrator)

1. **Repo location.** `C:\codered\incident-investigator`, default branch `main`. Worktrees are siblings: `C:\codered\wt-env`, `C:\codered\wt-pipeline`, `C:\codered\wt-eval`.
2. **Empty folders** (`env/ pipeline/ eval/ ui/ scenarios/`) hold a `.gitkeep` so they exist in every worktree. `runs/` is created locally but is entirely git-ignored (as required), so it does not exist in fresh worktrees. Each tool should `mkdir` it on demand.
3. **.gitignore** also ignores `.env.*` (except `.env.example`), `venv/`, `*.py[cod]`, `.pytest_cache/`. This adds to what was asked and narrows nothing.
4. **.env.example** price variables: `PRICE_INPUT_PER_1M_TOKENS`, `PRICE_OUTPUT_PER_1M_TOKENS` (USD per 1M tokens, default 0.0). These are placeholders. Real prices go in the local `.env`. No `.env` was created.
5. **CONTRACT.md / CONVENTIONS.md** are verbatim copies of the text supplied by the user, with no edits and no headings added.
6. **Fixture layout.** `fixtures/<run_id>/telemetry/{logs,metrics,spans}.jsonl` + `fixtures/<run_id>/scenario.json`, as instructed. The scenario file sits beside `telemetry/`, not inside it, so anything that only reads `telemetry/` never sees ground truth.
7. **Fixture scenario ids are `FX01`, `FX02`**, chosen so they never collide with the real `S01..S20` ids. Fixtures are for plumbing and contract tests only. **They are not part of the evaluation set and must not be used for tuning.**
8. **fixture_cascade labelled `P1`, split `dev`, `(payments, latency_injection)`**, matching the contract's §2.3 example. Strictly, payments is mid-chain (db is the leaf), so the story is also close to P2. We followed the contract example. The real scenario author should decide whether payments-latency cascades are filed under P1 or P2.
9. **fixture_missing labelled `P8`, split `test`, `insufficient`.** Its split follows its pattern so the split rule stays consistent. P8 is a held-out pattern, so this fixture is only a schema and plumbing check (does the pipeline emit a valid `abstain: true` output?). Do not tune abstention thresholds on it.
10. **fixture_missing removes every record whose `service` is `payments`** (logs, metrics and spans). db spans whose parent was a payments span are kept with an orphaned `parent_span_id`. That is realistic for missing telemetry, so consumers must tolerate orphan parents. Orders logs still say "timeout calling payments". That is the point: you can suspect payments, but you cannot observe it.
11. **Fixture timeline.** 10:00:00–10:01:30 UTC on 2026-01-01, 30 s warm-up, fault active from 30 s for 60 s, metrics every 15 s. Benign noise: cache misses, an inventory retry, slow gateway requests, a db checkpoint. In the cascade fixture, gateway has the most ERROR logs (9), then orders (5), then payments (0, WARN only). This is a deliberate trap for "most errors = root cause".
12. **Fixtures were hand-designed** (every log line and metric value chosen by hand). A throwaway formatter turned the tables into JSONL and was not committed. If you edit a fixture by hand, keep it free of blank lines, because eids are line numbers.
13. **Validation rules beyond the literal contract** (`tests/test_contract.py`). Each is easy to relax if a teammate objects:
    - `service` must be one of the 5 topology services.
    - Log `level` must be in {DEBUG, INFO, WARN, WARNING, ERROR, CRITICAL}.
    - Timestamps must be ISO-8601 ending in `Z`.
    - `span_id` must be unique per run, because `S:<span_id>` must identify exactly one record.
    - No blank lines in JSONL, because they would shift line-number eids.
    - Scenario: P1–P4 ⇒ `split=dev`, P5–P9 ⇒ `split=test`. P8 ⇒ `insufficient`, P9 ⇒ `conflicting`. The root cause may not appear in `affected_services`. `expected_evidence` must be non-empty. `timing` needs `warmup_s`, `inject_at_s` and `duration_s`.
    - Scenario ids must be unique across `scenarios/` and `fixtures/`.
14. **Leakage test scope.** Checks are case-insensitive except the pattern-id check. A telemetry line fails if it contains:
    - the substring `inject` (this also catches "Injecting", "injector");
    - any mechanism enum name;
    - any ground-truth key name (`scenario_id`, `initiating_component`, `root_cause`, `evidence_sufficiency`, `expected_evidence`);
    - a pattern id `P1`–`P9` as a whole word;
    - any known scenario id as a whole token. Known ids are collected from all `scenarios/*.json` and fixture `scenario.json` files, so `S070` does not match `S07`.
15. **Eid validation.** The regex is `L:<svc>:<n>` / `M:<svc>:<metric>:<n>` / `S:<span_id>`, with n ≥ 1. `build_eid_index(run_dir)` returns every eid that resolves. A log eid resolves only if the service in the eid matches the service on that line. Pipeline and eval should import this rather than re-implement it.
16. **Tests discover runs** in `fixtures/*` and, when present locally, `runs/*`. There is no pairing between `runs/<run_id>` and its scenario yet, because the contract does not define one. Runs are leakage-checked against all known scenario ids. The env chat should decide how run_id maps to scenario_id (e.g. `run_id = <scenario_id>-<seed>`), and the leakage test can then be tightened.
17. **Runner.** `check.ps1`, not a Makefile, because `make` is not standard on Windows. It prefers `.venv\Scripts\python.exe` when present and refuses to pass if `.env` is tracked. If the execution policy blocks it, run `powershell -ExecutionPolicy Bypass -File .\check.ps1`. That bypass applies to one process only and is not a system change.
18. **Diagnosis-output (§2.4) schema validation is not written yet.** That is intentional: it belongs to the pipeline and eval owners. The eid helpers above are the shared piece they need.
19. **Commit order.** This file was written before the first commit (instead of after the worktrees), so all three branches start with it.
20. **`.gitattributes`** pins `*.jsonl/*.json/*.py/*.md` to LF and `*.ps1` to CRLF. `core.autocrlf` on this machine would otherwise rewrite fixtures to CRLF in worktrees. Line-number eids would survive that, but byte offsets and hashes would differ between machines.

## 2026-11-26: contract v2 (integrator, on main)

Driven by the updated conventions and contract and by the answers to the five open questions above (#8, #9, #10, #16, #13).

21. **Docs replaced or added verbatim:** CONVENTIONS.md and CONTRACT.md were overwritten, and SCORING_SPEC.md and ACCEPTANCE.md were created. Both CONVENTIONS and ACCEPTANCE refer to files that do not exist yet: `docs/VERIFICATION.md`, `eval/manifest.json`, `tests/acceptance/` and `scenarios/reserve/`. They are owned by the eval/verification work and were deliberately not created here.
22. **`docs/topology.json`** is the single source for services and call edges. Edges are `[caller, dependency]`, so the dependency is DOWNSTREAM. The tests, baseline B and the pipeline all read it. The tests derive entry (gateway), leaf (db), mid-chain (orders, payments, inventory) and shared-dependency (db) services from it instead of hard-coding them. Supersedes #13's hard-coded service list.
23. **Fixtures** (supersedes #7–#9):
    - Both use `split: "fixture"`. They are never benchmark data and never count in metrics.
    - `fixture_cascade` is now P2 / diagnosable, because payments is mid-chain and P1 means the fault is at the leaf (db).
    - `fixture_missing` stays P8 / insufficient.
    - `evidence_sufficiency` was renamed to `diagnosability`, and `reviewed_by: null` was added. Telemetry is unchanged, so every eid is unchanged.
    - Each fixture got a free-text `note` field. For `fixture_missing` it says it mimics the insufficient-evidence pattern P8. `note` is not in the §2.3 example. The validator accepts extra scenario keys, so env may use `note` too. Diagnosis outputs, by contrast, are exact.
24. **Orphan parent spans** (answer to #10) are valid. A test now asserts that an orphan parent is accepted, so the pipeline must handle it.
25. **Run naming** (supersedes #16): `runs/<scenario_id>-<seed>`.
    - A folder that doesn't match, or whose scenario id has no scenario file, fails.
    - Leakage per run checks the run's own scenario id (from the folder name), the full run id (e.g. `S01-7`) and every known scenario id. Fixtures take their own id from `scenario.json`.
    - Scenario ids must match `[A-Za-z0-9_]+`, so the `-<seed>` suffix parses unambiguously.
26. **Leakage vocabulary updated:** pattern ids now go up to P10 (`P11`, `P100` are not matched). The ground-truth keys checked are `scenario_id`, `initiating_component`, `root_cause`, `diagnosability`, `evidence_sufficiency` (legacy), `expected_evidence` and `reviewed_by`.
27. **Scenario rules** (supersedes #13's scenario part):
    - split is one of dev, test, fixture. The pattern-to-split rule does not apply to fixtures.
    - diagnosability is one of diagnosable, ambiguous, insufficient. P8 ⇒ insufficient, P9 ⇒ diagnosable (changed from "conflicting"), P10 ⇒ ambiguous.
    - `reviewed_by` is required and is either null or a non-empty string.
    - Structural rules taken from CONVENTIONS and derived from topology.json:
      - P1: the root is a leaf.
      - P2: the root is a mid-chain service.
      - P3: process_crash, not at gateway.
      - P4: bad_config_value at a mid-chain service.
      - P5: the root is a shared dependency.
    - All of these are easy to relax if the env chat needs to.
    - `scenarios/**/*.json` is validated recursively, so `scenarios/reserve/` is covered. No scenario under `scenarios/` may use split "fixture".
28. **70% diagnosable rule** is enforced only over top-level `scenarios/*.json` with split dev or test (reserve excluded), and only once there are ≥ 20 of them. Below 20 it skips, so the env chat can add scenarios incrementally without a red build. Fixtures never count.
29. **Diagnosis-output validation added** (supersedes #18), because the contract now fixes the schema. `validate_diagnosis()` checks:
    - the exact key set (unknown top-level keys are rejected);
    - ≤ 3 hypotheses, plus `additional_evidence_needed` as a required list of strings;
    - eid formats, and enums from topology.json and the mechanism list;
    - abstain=false requires a component and mechanism, and abstain=true requires an abstain_reason;
    - confidence and likelihood in [0, 1];
    - `proposed_action.requires_approval == true`, non-negative usage counters and the human_review enum.

    `diagnosis_eid_violations()` returns cited eids that do not resolve, which is ACCEPTANCE check 2. A test shows an invented eid is flagged, including a real line number paired with the wrong service.
    It deliberately does **not** check scoring rules (non-empty `additional_evidence_needed` for ambiguous, hypotheses ranked by likelihood, true cause in the list). Those belong to the eval scorer under SCORING_SPEC §2. Treating them as schema errors would turn "wrong" into "invalid".
    CLI: `python tests/test_contract.py diagnosis <file.json> [<run_dir>]`.
30. **Kept:** the `.gitattributes` LF rule (#20), unique span ids, no blank lines in JSONL, and the `check.ps1` runner.
31. **Order:** this entry was written before the commit and the worktree merges (same reason as #19), so all three branches receive it.

## 2026-11-26: contract v2.1, consistent_set (integrator, on main)

The prompt was re-issued with revised CONVENTIONS, CONTRACT, SCORING_SPEC and ACCEPTANCE texts. The ambiguous class is now scored against an author-declared `consistent_set`, and the freeze now hashes every scenario and benchmark telemetry file.

32. **Docs re-overwritten verbatim** (all four). Each differs from v2 only where the supplied text changed. ACCEPTANCE Check 4 now has two bullets that both start "eval/manifest.json documents the configuration". This was kept exactly as supplied. Merging them is the author's call. `docs/topology.json` was unchanged and verified byte-identical to the spec.
33. **Fixtures gained `consistent_set` and `distinguishing_evidence`:**
    - `fixture_cascade`: the set is just the truth, `[(payments, latency_injection)]`. The distinguishing evidence has three points: payments onset precedes the orders timeout; payments spans are slow but ok; db and inventory stay flat.
    - `fixture_missing`: the set is `[]`. Its distinguishing evidence names the missing payments metrics, spans and logs.
    - Key order follows CONTRACT §2.3, with `note` last.
34. **consistent_set rules** in `validate_scenario`:
    - Required, at most 3 pairs, each exactly `{component, mechanism}` with a known service and a known mechanism, no duplicates.
    - When non-empty, it must contain the true cause.
    - Per class:
      - diagnosable: exactly `[truth]` ("just the truth").
      - ambiguous: at least 2 pairs. That is our reading of "several causes fit", because a 1-pair set would make it diagnosable.
      - insufficient: may be empty. If filled in, it still has to include the truth.
35. **distinguishing_evidence** is required and must be a list of strings. It must be non-empty for diagnosable and ambiguous, because the manual review of `additional_evidence_needed` is checked against it. It may be empty for insufficient.
36. **Leakage keys** now also include `consistent_set` and `distinguishing_evidence`.
37. **`consistent_pairs(scenario)`** is exported for the eval scorer. With it, the scorer can check "every hypothesis is in the consistent_set" without re-parsing. Supersedes part of #29: whether the true cause is among the hypotheses is now a *secondary* diagnostic (SCORING_SPEC §2/§4), not a pass condition. The schema validator still checks neither. Both remain the scorer's job.
38. **Not created (owned elsewhere):** `eval/manifest.json` and its hashing of every scenario and benchmark telemetry file, `--final`, `tests/acceptance/`, `docs/VERIFICATION.md`, `scenarios/reserve/`. Note for env: SCORING_SPEC §5 says benchmark telemetry is generated once and stored. Because `runs/` is git-ignored, the eval chat must decide where the stored, hashed benchmark telemetry lives. Options are a tracked folder, or keeping it in `runs/` and relying on the manifest hashes alone.

## 2026-11-26: benchmark/ folder (integrator, on main)

39. **Resolves #38: stored benchmark telemetry lives in the TRACKED folder `benchmark/<run_id>/telemetry/*.jsonl`.** `runs/` stays git-ignored scratch space and is never used for final results. A benchmark run is generated once, copied into `benchmark/`, hashed in `eval/manifest.json` and never regenerated. `--final` reads `benchmark/` only.
    **Reason: integrity.** The frozen inputs are:
    - tracked in git history, so any change is visible and attributable;
    - hashed in the manifest, so `--final` refuses to run if a byte changed;
    - inspectable by the independent reviewer, straight from the repo without regenerating anything.

    Hashes alone over a git-ignored folder would detect a change, but could not show what the inputs were or who changed them.
40. **Docs edited exactly as instructed:**
    - CONTRACT §2.1 adds the `benchmark/` layout line and the runs-vs-benchmark sentence.
    - SCORING_SPEC §5 and the CONVENTIONS freeze bullet now point at `benchmark/`.
    - The ACCEPTANCE Check 4 duplicate bullets (#32) were replaced by the two supplied bullets.
41. **`benchmark/.gitkeep`** was added. `.gitignore` already ignored only `runs/`, so nothing needed to change. A test now asserts that `benchmark/` is not ignored and `runs/` is.
42. **Tests:** `named_run_errors()` applies the same checks to every run under `runs/` and `benchmark/`:
    - naming `<scenario_id>-<seed>`;
    - a scenario file must exist for that id, and it must not be a fixture (fixtures never become benchmark data);
    - schema, including topology services, unique span ids and no blank lines;
    - leakage, covering the own scenario id, the full run id, all scenario ids, mechanism names, "inject", ground-truth keys and pattern ids.

    `benchmark/` and `runs/` each have their own parametrized test, which skips when the folder has no runs. A self-test builds bad benchmark runs in a temp dir and confirms every violation is reported. As a manual end-to-end check, a deliberately bad `benchmark/S01-7` made the suite fail, and it was then deleted.
43. **Size note for env:** benchmark telemetry is committed to git, so keep each run small (fixtures are under 200 lines). Around 22 scenarios × a few seeds of JSONL is fine for git. If runs grow to many MB, raise it with the integrator before committing, rather than switching to Git LFS silently.

## 2026-11-26: reviewer patch (integrator, on main)

An independent reviewer found gaps in scoring, labelling and isolation. Only docs, tests and one fixture value changed; pipeline/, eval/ and env/ were not touched.

44. **Ambiguous-class loophole closed** (SCORING_SPEC §2 and new §2.1). A pass now needs all of: abstain=true; 2–3 hypotheses; distinct (component, mechanism) pairs; every pair inside the consistent_set; every hypothesis with ≥ 1 resolving supporting eid; non-empty additional_evidence_needed.
    - Zero or one hypothesis fails, and duplicates fail. The insufficient rule is unchanged (abstain=true; hypotheses may be empty).
    - **Reason:** before, abstaining with one safe hypothesis, or the same pair twice, passed. That rewarded hedging, not recognising real ambiguity.
    - The spec says "root_cause_component + mechanism", but hypothesis objects have a `component` field, so the scorer compares `(component, mechanism)`.
    - Reference implementation: `ambiguous_pass()` / `insufficient_pass()` in the new `tests/test_scoring_rules.py`, including the four required cases. The eval scorer must agree with it. It lives in tests/ because eval/ was out of scope for this patch.
45. **Failures stay in the denominator** (SCORING_SPEC §3). API or transport failures, and invalid output after the retry budget, count as incorrect in every headline end-to-end metric, and are also reported as a per-method failure count. This replaces the earlier "excluded from accuracy" wording.
    **Reason:** dropping failures inflates accuracy for the method that fails most, which is usually the one making the most calls (C).
46. **Method R is scored on component localization only** (SCORING_SPEC §4). It is shown in its own row labelled "component localization only" and excluded from the exact-match headline.
    - R emits `mechanism: null`. `validate_diagnosis()` now accepts a null mechanism with abstain=false (null never counts as an exact match). CONTRACT §2.4 gained one line saying so.
    - **Reason:** R has no mechanism. Scoring it on exact match would always give 0, which is meaningless, and putting it in the headline would make C look better against a strawman.
47. **"Resolves" and "supports" are never merged** (SCORING_SPEC §4).
    **Reason:** "resolves" is automatic and near-certain. "supports" is a sampled human judgment. A blend would hide which one is weak.
48. **Diagnosable needs mechanism-distinguishing evidence** (CONVENTIONS).
    - A scenario may be labelled diagnosable only if `distinguishing_evidence` cites eids for a pattern that separates its mechanism from the other four. Otherwise it is ambiguous, and its consistent_set lists every mechanism that can't be ruled out. If that set would exceed 3 pairs, the scenario cannot be in the primary benchmark (SCORING_SPEC §2).
    - Format, added to CONTRACT §2.3 because the rule needs a place to put the eids: one string per entry, with eids cited inline (2.2 format), then a one-line reason. The §2.3 example now shows this.
    - `validate_scenario` rejects a diagnosable scenario whose distinguishing_evidence cites no eid. A new test checks that every cited eid resolves in the scenario's telemetry: the fixture's own telemetry, or **every** `benchmark/<scenario_id>-<seed>` run. It skips while a scenario has no benchmark run.
    - **Consequence for env:** eids are line numbers, so if one scenario has several benchmark seeds, the cited lines must be the same in every seed. Otherwise use one benchmark seed per scenario.
    - **Reason:** without this, a scenario could be called diagnosable when the telemetry cannot actually tell its mechanism apart from another one.
49. **fixture_cascade, pool vs latency.**
    - **Found:** payments `pool_in_use` rose in the same 10:00:30 sample as the latency onset: line 28 went 3 → 9 while line 26 `p95_latency_ms` went 95 → 812. So saturation began *at* the onset and did not separate latency_injection from resource_exhaustion.
    - **Changed:** one value only. `metrics.jsonl` line 28, `pool_in_use` at 10:00:30, went from 9.0 to 3.0 (baseline). The pool now first rises at line 37 (10:00:45, 10/10), one sample after the latency onset. No line was added or moved, so every eid is unchanged.
    - **Kept diagnosable**, with 5 eid-backed distinguishing_evidence entries: pool ordering (vs resource_exhaustion), normal pool_size and an idle pool before saturation (vs bad_config_value), slow-but-ok spans and a flat error_rate (vs error_injection), payments still serving (vs process_crash), and flat db/inventory (component).
    - **Remaining gap:** payments has no `cpu_pct` / `mem_mb` metrics in this fixture, so CPU or memory exhaustion is ruled out only through the pool ordering. A reviewer could reasonably ask for those metrics. Adding them would mean appending lines. That keeps eids stable but puts out-of-order timestamps at the end of the file, so it was not done without a decision.
    - Test `test_fixture_cascade_pool_saturates_after_latency_onset` guards the ordering. fixture_missing was not changed; it has no payments telemetry.
50. **Window sizing and truncation** (CONTRACT §2.5). Benchmark windows must fit baseline B's token cap. The runner records `records_offered` / `records_included` / `records_dropped` / `truncated` per incident and per method, and truncated incidents are reported separately.
    **Reason:** if B silently loses records that C's bundle keeps, B vs C measures truncation, not reasoning.
51. **Isolation and prompt audit** (new CONTRACT §2.7).
    - Methods get only an opaque incident id, the telemetry staged into an opaque-named temp folder, topology.json and permitted config. They never get scenario files, scenarios/, or names containing the scenario or run id. Only the scorer reads scenario files.
    - Every model call is stored as `results/prompt_log/<opaque_incident_id>/<method>-<call_index>.json` = `{incident_id, method, call_index, sha256, text}`. This format is our definition, because the request named only the folder.
    - `test_stored_prompts_do_not_leak` scans every stored prompt and its path, and verifies each sha256. It looks for:
      - scenario ids, run ids and fixture folder names (whole tokens);
      - `scenario.json` and `scenarios/`;
      - ground-truth keys;
      - any distinguishing_evidence or expected_evidence string of at least 20 characters;
      - the serialized consistent_set or its pairs.
    - Mechanism names are allowed. `root_cause` is deliberately not forbidden in prompts, because the output schema contains `root_cause_component`. The test skips while results/prompt_log/ is empty, and a self-test shows each kind of leak is caught.
    - **Limitation:** copied text is detected as an exact case-insensitive substring. A paraphrase would not be caught, so the manual audit still matters.
52. **CONTRACT example eids now resolve against fixtures/fixture_cascade.** §2.4 changed from `M:payments:p95_latency_ms:41` / `L:orders:12` (which did not resolve) to `M:payments:p95_latency_ms:26` / `L:orders:10`, and the new §2.3 example cites lines 26/28/37. A note under §2.4 says so, and `test_contract_example_eids_resolve_against_fixture_cascade` enforces it. Resolving was chosen over marking them illustrative, so a reviewer can follow every example into real data.
53. **Not changed, but now inconsistent (flagged for the doc owner):**
    - CONVENTIONS' ambiguous bullet and ACCEPTANCE Check 3 still say "at most 3 ranked hypotheses" without the new minimum of 2 and the distinctness rule. SCORING_SPEC is the binding text ("Full rules: docs/SCORING_SPEC.md"), but ACCEPTANCE Check 3 could pass a 1-hypothesis output that the scorer fails.
    - SCORING_SPEC keeps "v1.0". It isn't frozen yet, so no bump was made. Bump it if you treat pre-freeze edits as versions.
    - `docs/VERIFICATION.md` is still referenced but does not exist.
54. **wt-pipeline was not merged** (another chat is working there). It still needs `git merge main`. Note for that chat: §2.7 defines the prompt-log path and format, and §2.5 the truncation counters.

## 2026-11-26: reviewer patch addendum (integrator, on main)

Follow-up commit to the reviewer patch (#44–#54), which was already committed. Docs, tests and the two fixture scenario files only. No code under pipeline/, eval/ or env/ was changed.

55. **A. Realistic distinguishing evidence** (CONVENTIONS, diagnosable rule). distinguishing_evidence must be ordinary operational behaviour an on-call engineer could see. No metric, log text, field or label may exist only to reveal the injector, and no pattern may be reserved for one mechanism by construction. Faults act on the running service, and telemetry comes from the services themselves. The independent reviewer may reject a label that depends on a simulator fingerprint.
    **Reason:** otherwise "diagnosable" could be satisfied by an artefact of the simulator rather than by the reasoning we claim to measure.
    This is enforced by review, not by a test. The existing telemetry leakage test still catches the obvious fingerprints ("inject", mechanism names, ground-truth keys).
    fixture_cascade's evidence (metric ordering, span status, error rate) is ordinary behaviour of this kind.
56. **B1. Canary per scenario file.** CONTRACT §2.3 adds `"evaluator_only": {"canary": "CANARY-GT-<hex>"}`. It is required, must match `CANARY-GT-[0-9a-f]{6,}`, and must be unique per scenario file. Both fixtures got a random canary. The values are deliberately not written in any doc or test, because writing them anywhere would itself be a leak.
    - `test_no_canary_outside_scenario_files` scans every file under the repository root, including git-ignored ones such as stored prompts (results/prompt_log/), model outputs (results/), the pipeline response cache and decision log (.pipeline/, as in the pipeline branch) and logs. It fails on any canary outside the scenario files and eval/audit/. Only `.git`, virtualenvs, `node_modules` and bytecode caches are pruned.
    - Telemetry leakage and the prompt audit also forbid `canary-gt` and `evaluator_only`. The plain word "canary" is not forbidden, because "canary release" is ordinary ops text.
    - A self-test plants the canary in a prompt, an output, the cache and a log, and checks that exactly those four files are reported. As a manual end-to-end check, a real fixture canary planted in `results/` made the suite fail, and it was then deleted.
    - **Limit:** the scan covers the repository tree only. A cache or log written outside the repo (e.g. %TEMP%) is not seen, so all investigator state must stay inside the repo.
    - **Reason:** a canary is a cheap, unambiguous tripwire. If ground truth reaches a model by any path (prompt, cache, copy-paste), it shows up as an exact string.
57. **B2. Static scan for scenario references.**
    - **Scope:** code under `pipeline/`, plus any file whose path contains `baseline`. CONTRACT §2.7 now says baselines must live under such a path, e.g. `eval/baselines/`. tests/, docs/ and data folders are out of scope.
    - **Rule:** `test_pipeline_and_baselines_never_reference_scenarios` fails on `scenarios/`, `scenarios\`, a quoted `"scenarios"`, or `scenario.json`. The scorer and the runner are not scanned, since they may read scenario files.
    - **Pre-check:** the current wt-pipeline branch (read-only) is clean under this scan. Its `tests/test_pipeline.py` reads `fixture_cascade/scenario.json` only to assert that prompts don't leak, and tests/ is out of scope.
    - **Reason:** "only the scorer reads scenario files" was a promise. Now it is checked.
58. **B3. Read-only staging** (CONTRACT §2.7). Investigators receive telemetry only from the staged opaque temp folder and must not open any path outside it, except docs/topology.json and permitted config. Topology and config are added because §2.5 gives B the topology and every method needs its config.
59. **C. Model client and mock** (new CONTRACT §2.8).
    - One client interface for every model call. It matches the pipeline's existing `generate(system, contents, schema) -> LLMResult` / `LLMError`, rather than inventing a second interface.
    - A deterministic mock returns canned diagnosis JSON and can be scripted per call to produce 429, 503, invalid JSON and invented eids. Tests run on it without Gemini.
    - Every result file records `"client": "gemini" | "mock"`. The field sits next to the diagnosis, because the §2.4 diagnosis schema is exact and gets no new key. The report builder and `--final` refuse mock results.
    - **Not implemented here:** the mock is code, and this patch was docs and tests only. The pipeline chat owns it, and the eval chat owns the refusal in the report builder.
    - **Test added:** `test_result_files_record_client` fails on any JSON under results/ (outside prompt_log/) that holds a `diagnosis` without a valid `client`. It passes vacuously until results exist.
    - **Reason:** deterministic tests without quota, and no way for canned answers to reach a reported metric.
60. **D. Two failure kinds** (SCORING_SPEC §3). API failures (HTTP errors, timeouts, quota) and investigation failures (invalid JSON, verifier rejection, wrong answer) are counted separately per method. Both stay in the headline denominator as incorrect results.
    **Reason:** one merged failure count hides whether a method is unreliable infrastructure or unreliable reasoning.
61. **Still open (unchanged from #53):**
    - CONVENTIONS' ambiguous bullet and ACCEPTANCE Check 3 don't state the minimum of 2 distinct hypotheses.
    - `docs/VERIFICATION.md` does not exist yet.
    - wt-pipeline still needs `git merge main`. After it merges, its .pipeline/ cache is covered by the canary scan.

## 2026-11-26: consistency follow-up (integrator, on main)

Docs and tests only. Nothing under pipeline/, eval/ or env/ changed. env/.env.example in wt-eval stays untracked.

62. **Ambiguous hypothesis rule aligned** (resolves the first item in #53 and #61). In CONVENTIONS' ambiguous bullet and ACCEPTANCE Check 3, "at most 3 ranked hypotheses" now reads "2 to 3 distinct hypotheses, all inside the scenario's consistent_set, ranked", matching SCORING_SPEC §2.1. "ranked" was kept after the supplied wording so the ranking requirement in SCORING_SPEC §2 is not lost.
    Every remaining "at most 3" was checked:
    - the consistent_set size cap (CONTRACT §2.3, CONVENTIONS, SCORING_SPEC §2);
    - the cap on every output of every class (SCORING_SPEC §3);
    - SCORING_SPEC §2's own "at least 2 and at most 3";
    - the matching test assertions;
    - historical DECISIONS text.
    None of these is the ambiguous pass rule, so none changed. `test_ambiguous_hypothesis_rule_is_consistent_across_docs` guards against regression.
63. **SCORING_SPEC is now v1.1**, with a one-line changelog under the status line (2026-11-26, still before the first --final run). The changelog covers the ambiguous 2–3 distinct rule, failures kept in the denominator (split API vs investigation), R scored on component localization only, and resolves/supports kept separate. This supersedes #53's "no bump".
64. **One benchmark seed per scenario** (CONTRACT §2.1 Run naming, and a new CONVENTIONS bullet). Each scenario has exactly one frozen run `benchmark/<scenario_id>-<seed>`. Other seeds may exist only in runs/ scratch space.
    **Reason:** eids are line numbers, so the eids cited in a scenario's distinguishing_evidence are only stable within one run. This resolves the consequence flagged in #48.
    `test_benchmark_has_one_seed_per_scenario` enforces it, with a self-test.
65. **Resource telemetry requirement for env** (new CONVENTIONS bullet), instead of adding CPU/memory lines to fixture_cascade (per instruction, the fixture is unchanged):
    - every service emits process `cpu_pct` and `mem_mb` throughout the window;
    - a resource_exhaustion scenario must show the resource saturating BEFORE the latency or error onset;
    - a scenario without this ordering, or without the metrics, is labelled ambiguous.

    **Reason:** this makes resource_exhaustion and latency_injection separable by ordering in real benchmark data. That closes the gap noted in #49.
    `test_benchmark_run_emits_cpu_and_memory_per_service` checks that every service with any telemetry in a benchmark run emits both metrics. A service whose telemetry is entirely missing (P8) is exempt, and fixtures are exempt. There is a self-test.
    The saturation-before-onset ordering is not machine-checked, because "saturation" depends on the resource and the scenario. The scenario author records it in distinguishing_evidence with eids, which must resolve, and the independent reviewer verifies it.
66. **Still open:** `docs/VERIFICATION.md` does not exist yet, and wt-pipeline still needs `git merge main`.

## 2026-11-26: evaluation harness (eval chat, branch dev-eval)

E1. **dev-pipeline merged into dev-eval** (no edits to pipeline/). Before the merge, the pipeline existed only on dev-pipeline. C is called only through `pipeline.investigate.investigate(run_dir, settings, client, run_id, prompt_log_dir)`. C0 builds the bundle through the same functions the pipeline's offline CLI path uses. The pipeline's own `MockClient` is the mock for every offline test.
E2. **Staging and ids.** The runner copies `telemetry/*.jsonl` byte for byte into `<tmp>/<random>/<inc-id>/`. `inc-id` is the pipeline's `opaque_incident_id` (a hash of the telemetry bytes). It is identical for every method and every re-run, which cache replay (ACCEPTANCE check 4) needs.
E3. **B's prompt.** Every raw record is prefixed by its eid (its line number, CONTRACT 2.2) so B can cite evidence. This is not a derived feature. B also gets docs/topology.json verbatim.
    - Token cap: `EVAL_TOKEN_CAP`, default 120000, estimated at 4 characters per token. If the prompt is over the cap, the oldest records are dropped first.
    - Counts are recorded per incident and per method (`records_offered/included/dropped/truncated`).
    - A gets the same cap, on logs only.
    - A/B prompt version `ab-v1`, hashed into the manifest.
    - A, B and C0 make one call each, with no repair. A schema-invalid output is an investigation failure.
E4. **Result files.**
    - Location: `results/<bucket>/<method>/<inc-id>.json`. Buckets: dev, fixture, smoke, final, final_reserve, acceptance.
    - `client` is the pipeline's `client_label` ("gemini" only for the real GeminiClient). R and always-abstain carry the run's client label and `llm_used: false`, so a mock run is excluded as a whole.
    - The runner (not an investigator) validates every diagnosis with `tests/test_contract.validate_diagnosis`.
E5. **Scoring choices not fixed by the spec.**
    - top-3 = the true component is among the first three distinct components (stated root, then hypotheses). It is labelled weak.
    - Affected F1 is averaged over answered diagnosable outputs; both sides empty counts as 1.0.
    - A crash inside a method gets status `error` and counts as an investigation failure.
    - Invalid outputs are treated as abstain=false with no credit (SCORING_SPEC 3), so they never count as appropriate abstention.
E6. **Acceptance check 3 vs split discipline.** Insufficient (P8) and ambiguous (P10) scenarios are test-split.
    - Their data checks read only dev results or the results of a logged --final run, and skip before that.
    - The insufficient gate is also checked offline on fixture_missing, with a mock model that answers confidently.
    - The smoke test uses fixture_missing as the insufficient stand-in when no dev-split insufficient scenario exists. It never runs a test scenario.
E7. **Audit logs are tracked**: `.gitignore` now un-ignores `results/attempts.log` and `eval/final_runs.log`. Both are append-only, never contain the key, and never contain a canary.
E8. **Gemini status on 2026-11-26.**
    - The pipeline client's retry sent the previous error text as the request body, which produced HTTP 400 "Root element must be a message". That is fixed on dev-pipeline (b023094) and merged.
    - Both `gemini-4-hydrogen` and `gemini-3.8-flash` then returned HTTP 429 RESOURCE_EXHAUSTED: the free-tier daily limit of 20 requests per model.
    - No real evaluation run exists yet. Everything was built and tested on fixtures with the mock.

## 2026-11-26: split composition (integrator, on main)

67. **Split-composition rule** (new CONVENTIONS bullet after Anti-gaming).
    - The dev split holds at least 1 insufficient and at least 1 ambiguous scenario, besides diagnosable ones.
    - The test split holds its own insufficient and ambiguous scenarios, at least 2 of each.
    - No scenario is in both splits.
    - About 22 in total, at least 70% diagnosable.

    **Reason:** without dev abstention cases, abstention thresholds could only be tuned on test data (forbidden) or not at all.

    **Clarification added:** P8 (insufficient) and P10 (ambiguous) are held-out test patterns, and the validator requires them to have `split: test`. So dev insufficient and ambiguous scenarios must be built on dev patterns P1–P4 (e.g. a P2 cascade with the root service's telemetry removed). The validator already allows any diagnosability on P1–P4. Note: a dev "missing telemetry" scenario is close in spirit to P8. The env chat should make it differ in propagation (different root, different pattern) so P8 stays meaningfully held-out.

    **Tests:**
    - `test_dev_split_has_insufficient_and_ambiguous` (≥ 1 diagnosable, ≥ 1 insufficient, ≥ 1 ambiguous in dev) and `test_test_split_has_its_own_insufficient_and_ambiguous` (≥ 2 of each in test). Both apply to top-level `scenarios/*.json` with split dev or test, and both skip with a stated reason below 20 benchmark scenarios. This is the same gate as the 70% rule (#28).
    - `test_no_scenario_in_both_splits` runs always. It fails if a dev and a test scenario share identical ground truth (pattern, component, mechanism, affected services, params, timing). A single scenario_id appearing in both splits was already caught by `test_scenario_ids_unique`.
    - A self-test covers all three.

## 2026-11-27: reserve scenarios are spec-only (integrator, on main)

68. **Reserve scenarios (`scenarios/reserve/`) are spec-only** until activated (new CONVENTIONS bullet after the freeze bullet).
    - **Marker:** the validator had none; eval identifies reserve by location only (`eval/scoring/truth.py`, `is_reserve`). So an explicit `"reserve": true` was added, and it must agree with the location. A file under `scenarios/reserve/` needs it, and no other file may carry it.
    - **A reserve scenario requires:**
      - `"eids_pending": true`, which no other scenario may carry, because benchmark scenarios cite real eids;
      - non-empty prose `distinguishing_evidence`, with no eids required;
      - a valid, unique canary (the existing canary checks already cover `scenarios/**`);
      - no `runs/` or `benchmark/` folder for its id (`test_reserve_scenarios_have_no_telemetry`).
    - **Exclusions:** the diagnosable eid-resolution test skips reserve files. Reserve is excluded from the dev/test composition checks and from the 70% rule, all of which now go through one loader (`_benchmark_scenarios`) that drops `scenarios/reserve/`.
    - `eids_pending` was added to the telemetry and prompt leakage key lists.
    - **Lifecycle rule (CONVENTIONS):** before its first `--final` use, a reserve scenario must be run once, re-labelled by the reviewer from its telemetry, and have its eids filled in. Relabelling before any method has run on it is allowed; after that, it is not.
    - **Reason:** reserve scenarios exist only to replace test data that has been tuned on (SCORING_SPEC §5). They cannot have eids before their telemetry exists, but must still be fully specified, sealed (canary) and untouched by any run.
    - **Self-tests:**
      - a valid reserve spec passes;
      - a missing marker, missing `eids_pending`, empty prose or a bad canary each fail;
      - the reserve flags are rejected outside `reserve/`;
      - the location check and loader exclusion work;
      - reserve runs are caught in both `runs/` and `benchmark/`.
    - **Forecast for env (read-only check of wt-env):** env's generated reserve files S23–S28 currently fail. They lack `"reserve": true` and `"eids_pending": true`, and have empty `distinguishing_evidence`. `env/scenario_specs.py` `to_doc()` needs to set both fields for RESERVE specs and write prose distinguishing evidence.
    - **Open, activation step:** once a reserve scenario is run (as the lifecycle rule requires), it has telemetry and real eids. That conflicts with `eids_pending: true` and the no-telemetry check. Activation therefore needs a defined transition, e.g. set `eids_pending: false`, cite eids, allow exactly one benchmark run, and record it in DECISIONS. The validator should accept that state for reserve files. This was not defined here because the request specified only the spec-only state.

## 2026-11-27: results reading rule (integrator, on main)

69. **`docs/RESULTS_READING_RULE.md` added, dated 2026-11-27, before any final result exists.** CONVENTIONS has a one-line pointer to it (above the acceptance-checks bullet).
    - **Headline:** exact component + mechanism match on the diagnosable test scenarios, for B and C. Each is given as k/n with the paired table (both right / both wrong / only-B / only-C), an exact two-sided McNemar p on the discordant counts, and the paired difference (only-C − only-B)/n.
    - **Secondary, kept separate:** invented or non-resolving citations; correct abstention on insufficient and ambiguous scenarios (raw counts, exploratory); cost, latency and calls (end-to-end and incremental).
    - **Wording:**
      - no established difference → "superiority was not established on this small benchmark", never "equivalent";
      - B beating C is disclosed;
      - secondary gains are observed results, not proven superiority;
      - overlapping independent intervals are never a decision rule;
      - no tuning after looking at test results, and one final run after the freeze.
    - **Reason:** with about 8 diagnosable test scenarios, an unpaired comparison or eyeballed intervals would let almost any outcome be spun. Fixing the reading rule before results exist removes that freedom.
    - **Added beyond the request:**
      - The rule restates that failures count as wrong and stay in n (SCORING_SPEC §3).
      - It gives the exact McNemar formula, including p = 1 when there are no discordant pairs.
      - It says its SHA-256 belongs in eval/manifest.json at the freeze, next to SCORING_SPEC.md. The eval chat owns the manifest and should add it.
      - A guard test, `test_results_reading_rule_is_dated_and_referenced`, checks that the file is dated, contains the McNemar rule and the required wording, and is referenced from CONVENTIONS.

## 2026-11-27: C0 derived from C, paired verifier effect (eval chat, branch dev-eval)

E9. **C0 is no longer a separate model call.**
    - What it is: C0 is C's first raw model output (`llm_calls[0].response_text` in the record `pipeline.investigate.investigate()` returns), parsed into the diagnosis schema. It is not verified, repaired or gated.
    - Failures: an unparsable or schema-invalid first output makes C0 an invalid-output failure. A failed first call makes it an API failure.
    - Code: the separate C0 call path (`method_c0`, `c_bundle`) is removed, and `run_method("C0")` raises.
    - Runs: asking for C0 runs C. C0 stays in the default methods and in reports, with `derived_from: "C"` in its result file.
    - Cost: its usage is C's first call only, so C minus C0 is exactly what verification added.
E10. **The verifier effect is paired.** C and C0 come from the same investigation of each incident.
    - Accuracy reports the discordant counts (only C right, only C0 right), the two-sided exact McNemar p-value, and the paired difference (b - c)/n. Its 95% interval is conditional on the number of discordant pairs: a Wilson interval for b/(b+c), mapped to the difference. This replaces the earlier independent-sample (Newcombe) interval.
    - Failures count as wrong in this paired accuracy. Pairs where either side failed or is invalid are left out of the change classes and counted separately.
E11. **Change classes.** Every difference between C0 and C (on pairs where both are valid outputs) falls into exactly one class:
    - (a) evidence references only: same answer, a different set of cited eids;
    - (b) component or mechanism changed, including an abstaining first output that is answered after repair;
    - (c) flipped to abstention while an abstention gate fired (the fired gates are listed);
    - (d) flipped to abstention with no gate firing (the repaired output itself abstained). This class exists so that every change is classified.

    The cause is recorded per change: verifier repair, abstention gate, both, or post-processing only (no repair call and no gate). `no_llm_output` is not counted as a gate here, because such pairs are already excluded as failures.

## 2026-11-27: paired statistics (eval chat, branch dev-eval, review correction)

E12. **All method comparisons are paired.** Every method answers the same incidents.
    - Comparisons: B vs C (headline), A vs C and C vs C0, on the exact component + mechanism match for diagnosable scenarios.
    - Each reports: both methods' k/n, both correct, both wrong, only the other method right, only C right, the paired difference (only C minus only other) / n, and the two-sided exact McNemar p-value on the discordant counts.
    - Failures count as wrong. Incidents scored for only one of the two methods are left out of the pair and reported.
    - Single-method Wilson intervals are still shown. They are labelled "single-method" and are never used to decide a difference.
    - The earlier Newcombe interval and the conditional interval on the C vs C0 difference are removed. The verifier-effect section now reuses the same C vs C0 paired comparison.
E13. **Fixed wording rule.** A difference is stated only when the exact McNemar test gives p < 0.05, with the winner named and p given. Otherwise the report says "superiority was not established on this small benchmark". It never says "equivalent" or "no difference"; a test enforces this.
E14. **Ambiguous and insufficient figures are exploratory.** They are shown as raw counts (k/n) with no percentage and no interval, and are labelled exploratory. This applies to the per-class table, the abstention table and correct_abstain. The paired headline tests use diagnosable scenarios only.

## 2026-11-27: results reading rule in the harness (eval chat, branch dev-eval)

E15. **The report follows docs/RESULTS_READING_RULE.md** (committed on main as ae02818; it reaches dev-eval only with the final merge and is not copied here).
    - Each paired comparison shows the 2x2 table, b (only the other method right), c (only C right), n, the paired difference (c - b)/n, and the exact two-sided McNemar p (p = 1 when b + c = 0).
    - The fixed sentence "superiority was not established on this small benchmark" is used verbatim, and "as good as" is now banned alongside "equivalent" and "no difference".
    - Dev sections are labelled as development figures. The headline is the test split of the logged final run.
    - The end-to-end cost table adds C over B (C's extra cost over B), next to C over C0.
    - A "Secondary observations, B vs C" list states which method did better on integrity violations, correct abstention (raw counts) and cost, latency and calls, whichever it is, as observations on this benchmark (rule sections 4 and 5).
E16. **Exclusion rule.** An incident leaves a pair only when one of the two methods has no result at all (never attempted). Each excluded incident is listed in the summary with its scenario id and the reason. Any attempted method that failed counts as wrong and stays in n. That covers an API error, a 503 or timeout after retries, a parse failure, an invalid or unverifiable output, or a crash. The runner writes a result for every attempt, so these always have a row. Tests cover each of these failures on real runner records.
E17. **Freeze.** eval/manifest.json gets `results_reading_rule_sha256`. `python -m eval.freeze` refuses while the doc is missing, so main must be merged before the freeze. `--final` refuses if the doc is missing, if its hash is absent from the manifest, or if it has changed.

## 2026-11-27: test environment and benchmark data (env chat, dev-env)

70. **Environment** (`env/`, explained in docs/env_explainer.md). Five FastAPI/uvicorn processes on ports 8101-8105 (8000 left free), httpx calls with timeouts and bounded retries, psutil for `cpu_pct`/`mem_mb`. No Docker, no OpenTelemetry. Each process uses about 60 MB; one scenario runs at a time and every process is stopped at the end of a run. `python -m env.run_scenario scenarios/<id>.json` writes `runs/<id>-<seed>/telemetry/*.jsonl` plus `run_meta.json` (bookkeeping only, outside telemetry/).
71. **Fault control.** One action per scenario through a token-guarded `/__ctl/` endpoint that never appears in telemetry (uvicorn access log off). Injected errors use the same generic 500 path and log line as the natural background errors (about 0.4% of requests), so the message is not a fingerprint. A memory watchdog in the runner plays the container memory limit (kill without a log line). Mechanism -> action table: env/injector.py.
72. **Windows note.** Connecting to a dead port on 127.0.0.1 takes ~1-2 s on Windows, so callers of a crashed service mostly log "could not connect to X within N ms" (connect timeout) rather than "connection refused". Timer resolution (~15 ms) makes very short timeouts fire at 10-30 ms.
73. **Window and size.** 1.5 req/s open-loop Poisson load, 6 s unrecorded pre-warm, 60 s window (70 s for slow build-ups), metrics on 5 s wall-clock ticks, window start half-way between ticks. Benchmark runs are 107-274 KB of telemetry (at most ~70k estimated tokens at 4 chars/token, under baseline B's 120k cap).
74. **Ambiguous class = silent crash vs fast memory kill.** At 5 s metric resolution a process that dies silently and one whose memory hits the limit within one interval leave the same telemetry (routine last log, normal last mem_mb, then silence). S09 (dev, P3), S21 and S22 (test, P10) use this pair. Consequently every diagnosable crash (S03, S06) is the "logged" variant (CRITICAL fatal-error line before exit) and every diagnosable resource_exhaustion shows the saturation before the onset (S04, S11 pool leaks; S16 CPU ramp).
75. **Regenerated before hashing** (allowed: no method had run and nothing was hashed yet): S07-7 (a wall-clock jump during the run cut metrics short; the runner now records `clock_drift_s` and per-service metric tick counts and warns), S08 (40 ms call timeout almost never fired; now 12 ms), S13/S14 (P6 error rates 15%/30% gave no visible retry amplification; now 25%/40%), S03 (changed from db error_injection to db process_crash so db error_injection is only used by the held-out P6 scenarios).
76. **Reserve S23-S28** stay spec-only as decided (#68): `"reserve": true`, `"eids_pending": true`, prose evidence, no runs/benchmark folders.
77. **Hashes.** docs/dataset_hashes.txt lists the SHA-256 of every scenarios/*.json and benchmark/*/telemetry/*.jsonl plus a tree hash; docs/reserve_hashes.txt does the same for scenarios/reserve/*.json. `python -m env.hash_dataset --check` verifies them. Benchmark runs are never regenerated after hashing.

## 2026-11-27: token-aware call spacing and the rate-limiter re-attempt rule (eval chat, approved by the user)

E18. **Token-aware call spacing (harness only; approved 2026-11-27).**
    - **Why:** in the first dev run, B on S02 failed with HTTP 429. The cause was the free tier's input-token limit of 250,000 tokens per minute for gemini-3.5-flash-lite; B prompts are 61k to 149k real tokens. The pipeline's request spacing (4.5 s) does not limit tokens.
    - **What:** `eval/token_spacing.py`. `TokenSpacedGeminiClient` is the pipeline's `GeminiClient`, with its `CallSpacer` wrapped by a rolling input-token budget. `make_client` returns it for A, B and C (C0 is C's first call, so it is covered too). The probe uses it as well.
    - **Budget:** 150,000 estimated input tokens per 65 s window (60% of the limit). The ledger is shared machine-wide in `PIPELINE_RATE_STATE_DIR`.
    - **Estimate:** payload characters / 2.0. The measured ratio on the dev run was 2.25 to 3.6 characters per real token, so the estimate is conservative. Two ~100k-token B prompts can never share a window.
    - **Accounting:** every HTTP attempt is charged, retries included; cache hits are not. The wait is part of `spacing_wait_s`, which is excluded from latency and reported separately.
    - **Configuration:** `EVAL_INPUT_TOKENS_PER_MIN`, `EVAL_TOKEN_WINDOW_S` and `EVAL_TOKEN_EST_CHARS_PER_TOKEN` are recorded in every result's config.
    - **Unchanged:** pipeline/, prompts, ranking weights and thresholds. The client label stays "gemini".
E19. **Rule: rate-limiter API failures before the freeze.** An API failure caused by our own rate limiter before the freeze is re-attempted once after the fix. Any API failure in the final run counts as wrong and stays in n (SCORING_SPEC section 3; RESULTS_READING_RULE section 1).
    - The original result file is kept byte for byte under `results/superseded/`. The report builder does not read that folder.
    - The original attempt stays in `results/attempts.log`, which is append-only.
    - **Applied once:** S02 / B, dev split. The original was HTTP 429 with retries exhausted at 2026-11-26T20:52:36Z. The re-attempt at 2026-11-26T21:12:16Z was ok, with one HTTP 503 retry recovered.

## 2026-11-27: token-cap label corrected (eval chat)

E20. **The A/B "token cap" is counted at 4 characters per token, about half the real token count.** This corrects the label only; the behaviour is unchanged.
    - `EVAL_TOKEN_CAP` (default 120,000) is compared against the prompt's characters / 4.
    - Measured on the dev run, B's prompts were 61,212 to 149,154 real input tokens, while this count gave 30,707 to 74,938. So "120,000" allows roughly 210,000 to 240,000 real tokens.
    - No benchmark incident is truncated for A or B. `tests/test_eval_no_truncation.py` guards this over every benchmark run, so the label correction does not change any result.
    - The summary label, code comments and E3 now say how the cap is counted. CONTRACT and CONVENTIONS are the integrator's documents and were not edited.

## 2026-11-27: method B+ (eval chat, approved by the user; introduced AFTER inspecting dev failures)

E21. **B+ is a separate method, introduced on 2026-11-27 after inspecting the dev failures.** In those failures, B's log and metric eids had lost their service segment (for example `L:117`). B is never replaced, changed or re-run for B+, and B vs C stays the headline (RESULTS_READING_RULE section 1).
    - **Source:** B+ is derived from B's ORIGINAL first response, the stored B result, which is identical to the cached response. It makes no new first call.
    - **Repair:** at most one repair call, made only when B's response failed schema or evidence-id format validation (status invalid_output). The repair prompt (`bplus-repair-v1`, hashed into the freeze manifest) has three parts:
      - B's original input, unchanged, so the valid eids are visible;
      - B's original answer;
      - the validation errors, with a request to correct ONLY the evidence ids.
    - **Rejection:** the repair is rejected if it changes the top answer (abstain flag, root_cause_component, mechanism, or the first hypothesis' (component, mechanism)). The invalid original then stands and counts wrong.
    - **Other failures:** a repair that is still invalid, unparsable or an API failure also leaves the invalid original standing. No repair is attempted after an API failure or an unparsable original.
    - **Cost:** B+'s usage is end to end (B's first call plus the repair). The report also shows "B+ over B", the repair calls alone.
    - **Reporting:** B+ is reported with the same prominence as A: the same headline-table row and the same full paired 2x2 table vs C.
    - **Unchanged:** no prompt, ranking or threshold of any other method.
    - **Dev run (development figures):** 3 repairs (S04, S07, S09), all accepted with the top answer unchanged, none rejected.
      - Repair cost: 3 calls, 275,114 input and 1,653 output tokens, 10.1 s of latency and 120.8 s of rate-limiter wait.
      - B+ vs C: 5/8 vs 6/8, b = 0, c = 1, exact McNemar p = 1.000, so superiority was not established on this small benchmark.
      - The check1 runs on S01 were not part of this run.

## 2026-11-27: reading-rule addendum (integrator, on main)

78. **`docs/RESULTS_READING_RULE.md` gained section 9, "Addendum, 2026-11-27 (pre-freeze)".** It was appended at the end. Sections 1–8 are byte-for-byte unchanged from ae02818, and their SHA-256 is still `3770f4e9…57965d7d`. The whole document's SHA-256 is now `3709522cb0002079d1c97c83567fe4691568792b956ef151c21bdfa4673a0a27`, and that is the value the freeze manifest will record (`results_reading_rule_sha256`).
    - **9.1:** B+ (B plus at most one bounded schema/evidence-id repair that may not change the top hypothesis) is a separate control. It was introduced after dev failures were inspected, which the doc states openly. The headline stays B vs C. A vs C and B+ vs C get equal prominence in the same paired tables, and no "strongest baseline" is chosen after seeing test results.
    - **9.2:** the original denominator (all 8 diagnosable test scenarios) and the audited denominator are reported side by side. Excluded scenarios are listed by original id and reason, and are still reported separately.
    - **9.3:** the exclusion rule for held-out scenarios is fixed before the test audit pack is opened.
      - Exclusion is allowed only for an independently documented validity defect, in one of five listed categories. A valid but difficult scenario stays.
      - Reviewer–author disagreement alone does not exclude a scenario. The author must demonstrate observability, the project lead decides from the telemetry and both written arguments, and any scenario kept over an objection is disclosed together with the dissent.
      - Exclusions are decided from validity only, never from method outputs. They are final before the final run, apply equally to every method, and the excluded scenario is never regenerated or replaced.
    - **9.4:** exclusions reduce power. With 6 diagnosable scenarios, only 6 vs 0 reaches p < 0.05 under the exact McNemar test (p = 0.031; 5 vs 0 gives 0.0625). Both figures were checked with the section 1 formula. The criteria are never adjusted to preserve significance.
    - **9.5:** the blind reviewer's test-split findings must not reach the pipeline-development chats before the final run. Only scenario ids and defect categories are recorded.
    - **Reason:** B+ and the exclusion rule were proposed while dev data was being inspected. Writing them down, dated, before the freeze and before the test audit pack is opened is what keeps them from being chosen after the results.
    - **Guard test:** the new `test_results_reading_rule_original_text_unchanged_and_addendum_present` pins the SHA-256 of sections 1–8 (the ae02818 text) and checks that the addendum is present, dated and contains its key rules. Any edit to sections 1–8 now fails CI; additions must be new dated sections.
    - **For the eval chat:** B+ itself, the two-denominator tables and the exclusion listing still have to be implemented in eval/ (eval/report.py). This commit changes docs and tests only.

## 2026-11-27: frozen dev blind audit stored (integrator, on main)

79. **The independent reviewer's frozen dev blind audit is stored in `docs/audit/`, byte-for-byte as received.**
    - **Files:**
      - `dev_blind_predictions_FROZEN.json`, SHA-256 `a0099ac923d7afca4f442df2277dfd603c0dd8cf1a5b713a8cb36cbaea962575`. This is the authoritative prediction record. The hash was verified against the value supplied with it before committing.
      - `dev_blind_audit_REPORT.md`, SHA-256 `d8ee0be842659f5e189d5210078b31083513c00b6c313c99c4c9d6117eed6c64`, its human-readable report.
    - **Frozen at 2026-11-27T06:56:33Z (UTC)**, before the sealed dev truth was shared with the reviewer. The record says the reviewer opened no ground truth, no model outputs and no held-out test data.
    - **Source pack:** `audit_dev.zip`, SHA-256 `35c14bab140ecea4bec3357c1b11ddca2df83a7823d35d6620bc7d6c6e7e32a8`. It contains ten opaque dev cases, and the reviewer classed them as 6 diagnosable, 3 ambiguous and 1 insufficient. These are the reviewer's judgments, not ground truth.
    - **Never edited.** Comparing these predictions to the sealed truth, and any adjudication, goes in a NEW, separately saved report, as the record itself requires.
      - `test_frozen_dev_blind_audit_is_unchanged` pins both SHA-256s and checks the JSON's `frozen_at_utc`, `source_archive_sha256` and FROZEN status.
      - `.gitattributes` marks `docs/audit/** -text`, so git never normalises line endings on these files. Both are LF-only, so nothing changed on commit.
    - **Independence (RESULTS_READING_RULE §9.5):** this audit covers dev cases only. §9.5 restricts the reviewer's *test-split* findings, so sharing this dev audit with the pipeline and eval chats is allowed. A test-split audit must not be committed where those chats can read it before the final run.

## 2026-11-27: reviewer's dev truth-comparison and fairness reports stored (integrator, on main)

80. **Two more reports from the independent reviewer, stored in `docs/audit/` byte-for-byte as received:**
    - `codered_dev_truth_comparison_REPORT.md`, SHA-256 `a51c2cd3e8dfd6fe042d5fa8b88cd470ba31a54f68fe37c67c967bd0068724c7`. It compares the frozen blind predictions (#79) with the sealed dev truth. It is the "new, separately saved report" that the frozen record requires; the frozen files themselves are unchanged.
    - `codered_dev_model_fairness_REPORT.md`, SHA-256 `b517302b457819f326860861aa8c3aaee3f3d3d8eb548db4ef0faec40f9704d8`. It is the reviewer's development-only fairness audit of the methods.
    - **Before committing**, both hashes were verified against the values supplied with them. Both files are LF-only and covered by `docs/audit/** -text`, and the committed blobs hash identically.
    - **Checks before putting them where the pipeline and eval chats can read them:**
      - Neither file contains a scenario canary.
      - Both mention only dev scenarios (S01–S10) and state that the held-out test pack was not opened. That is consistent with RESULTS_READING_RULE §9.5, which restricts only test-split findings.
    - **Never edited.** `test_frozen_dev_blind_audit_is_unchanged` now pins all four `docs/audit/` files. The new `test_every_audit_file_is_pinned` fails if a file in `docs/audit/` is added without being pinned, or a pinned file goes missing.

## 2026-11-27: frozen test blind audit, hash only (integrator, on main)

81. **The independent reviewer's frozen test blind audit is recorded by hash only. The file is deliberately NOT in the repository.**
    - **File:** `codered_test_blind_predictions_FROZEN.json`, SHA-256 `4b4605f5bf2f7278546b010283ef9dfa1802787e66ce26194366ec347f0ab77c`. When recorded, the copy held outside the repository hashed to this value. It was hashed without being opened, and no content was read.
    - **Stated freeze time:** 2026-11-27T13:49:00Z. This is self-reported by the reviewer, not independently clocked.
    - **Source pack:** `audit_test.zip`, SHA-256 `9a076e4cd092b829f514ba004f6a62a42fa8c48909a3ffb22640dfd360dc6789`, re-checked against the copy in `C:\codered\review-pack` when recorded.
    - **Frozen before the sealed test truth was shared** with the reviewer.
    - **Kept outside the repository until after the final run** (RESULTS_READING_RULE §9.5), so the pipeline and eval chats cannot read test-split findings. This entry deliberately contains no content about any test scenario.
    - **After the final run**, the file can be stored in `docs/audit/` byte-for-byte, verified against this hash, and pinned in `FROZEN_AUDIT_SHA256`, the same procedure as #79 and #80. Until then, `test_every_audit_file_is_pinned` rejects any unpinned file placed in `docs/audit/`.

## 2026-11-30: test-design exposure to the pipeline chat; integration direction (integrator, on main)

83. **The pipeline chat was exposed to test-scenario design notes through the integrator's merges of main.** (This entry was asked for as #82; dev-env already has its own unmerged #82, so the next free number was used.)
    - **What was exposed:** the env chat's design-note entries #70–77 in docs/DECISIONS.md, and the diagnosability class of one dev scenario. Scenarios concerned: S09 (dev), S11, S13, S14, S16, S21, S22.
    - **How:** #70–77 reached main when dev-env was integrated. Main was then merged into the pipeline branch, which put them on disk in wt-pipeline. On 2026-11-27, a grep the pipeline chat ran to find the next entry number printed them.
    - **Not seen,** per the pipeline chat: no test telemetry, no ground-truth file and no score of any test scenario.
    - **Timing:** the pipeline's rule C1 was designed before the exposure.
    - **Since then:** the pipeline chat reads only the last DECISIONS heading.
    - **Its own account** is entry C6 on branch dev-pipeline-c-v3.
    - **Structural risk:** main carries the full ground truth for the test scenarios. Every merge of main into a development branch puts that ground truth on disk in that branch's worktree, where the only barrier is the chat's self-restraint.
    - **Integration rule from now on:** development branches are merged INTO main only. Main is not merged into dev-pipeline or dev-eval.
    - **Reporting:** the final report must state this exposure openly. A sensitivity analysis for the exposed scenarios is planned. The reading rule (docs/RESULTS_READING_RULE.md) is not changed by this entry.

## 2026-11-30: held-out v1.1 class addendum, hash only (integrator, on main)

84. **The independent reviewer's held-out v1.1 class addendum is recorded by hash only. The file is deliberately NOT in the repository.**
    - **File:** `codered_test_v1_1_class_addendum.json`, SHA-256 `36769d68557a12a67aa689e1e5f9005edb7f12ff41bf8897da1fad85ebbd1e41`. It is kept outside the repository at `C:\codered\review-pack\test_audit\`. When recorded, it was verified against this hash with `sha256sum`, without the content being printed or read.
    - **Stated creation time:** 2026-11-30T16:47:22Z, taken from a system date command the reviewer ran. It is self-reported, not independently clocked.
    - **Made under the locked mechanism definitions v1.1.** The reviewer's original frozen test predictions (#81, SHA-256 `4b4605f5bf2f7278546b010283ef9dfa1802787e66ce26194366ec347f0ab77c`) are unchanged; this is a separate addendum.
    - **Produced before the sealed test truth was shared** with the reviewer.
    - **Not copied into the repository and not described.** This entry deliberately gives no class counts and no per-scenario content, so test-split findings cannot reach the pipeline and eval chats (RESULTS_READING_RULE §9.5).

## 2026-11-30: reading rule section 10, predeclarations (integrator, on main)

85. **`docs/RESULTS_READING_RULE.md` gained section 10, "Predeclarations, 2026-11-30".** It was appended before the sealed test truth is shared with the independent reviewer and before any final result exists.
    - Sections 1–9 are byte-for-byte unchanged: the previous file is an exact prefix of the new one, and sections 1–8 still hash to the ae02818 value pinned by the guard test.
    - The whole document's SHA-256 is now `4600c545a11d6b40a9a4098296d16b99731ff14ceb6cbf9f612bd53735da4bf3`, replacing `3709522c…a0a27` from #78. That is fine before the freeze, which records the hash current at that time.
    - **10.1 Primary class:**
      - The primary class of each held-out scenario is the author's class in the sealed truth, adjudicated under section 9.
      - The reviewer's strict and closed-world class readings are reported side by side with it, as sensitivity denominators.
      - A class disagreement alone is not an exclusion reason. Only the five section 9.3 validity defects are.
    - **10.2 Sensitivity:**
      - (a) the headline B vs C result is also reported excluding the held-out scenarios listed in #83 (S11, S13, S14, S16, S21, S22);
      - (b) the dev set is reported with and without S01, S02 and S09 (recorded dissent or disputed labels).
    - **10.3 Final-run resume:** follows the runbook and E30, both on dev-eval. A resume attempts only pairs with no recorded attempt, an interrupted pair counts as a recorded failure, and the report adds a sensitivity row that excludes interrupted pairs.
    - **10.4 Locked definitions:** the shared mechanism definitions v1.1 are locked. There is no wording change after any re-run result, except to fix a substantive defect found and recorded before the final run. The section names the file (`shared/mechanism_definitions.txt` on dev-eval, E31) and its SHA-256 at dev-eval commit 9eaf247 (`a11f1c89…d88af`), so the lock can be checked.
    - **Not changed here:** the guard test, which still pins sections 1–8 and does not yet pin section 9 or 10; the runbook; and E30/E31, which are on dev-eval and not yet on main.

## 2026-11-27: span onset timing (pipeline chat, dev-pipeline, approved by the user)

C1. **Span anomalies are time-stamped when they become observable** (span start + duration), and a span
    belongs to the baseline only if it ended before the baseline cutoff (PARAMS `span_onset_time = "end"`;
    `"start"` reproduces the earlier behaviour). Reason: an anomaly cannot be detected before it is
    observable; stamping at span start biased onsets towards callers, because a caller's span always starts
    before its callee's. This corrects the onset definition; no threshold changed. Measured before the change
    (deterministic stages only, the 10 dev runs): top suspect, explained_by sets and the missing-data gate
    unchanged; victim order changed in 5 runs; bundle onset times changed in all runs. Risk: span-derived
    onsets move later by up to the span duration, which can affect onset-order checks when a timeout
    exceeds the onset tolerance.
C3. **Evaluation of C1 (only).** Before any live call, offline checks on the 10 dev runs: diff of the
    deterministic stages and the number of onset_after_affected penalties (x0.7) under old versus new
    timestamps; any change of a top suspect stops the work for review. Then one re-run of C on the dev split
    only, through the eval runner, reported paired against the earlier C results (exact match, abstentions,
    calls, tokens), which are kept unchanged. C0 is derived from C's first output, so it changes too. The
    adopt/reject decision is taken on dev before any test-split run; no threshold is changed after seeing the
    results. The competing-hypotheses change (c-v2) is held and not part of this evaluation.
C3a. **C1 adopted (user decision, 2026-11-27).** Dev re-run of C through the eval runner (gemini-3.5-flash-lite,
    live, branch rerun/c1-span-onset, results commit 2861cad), paired against c-v1 (n=10, dev): correct 7 vs 7
    with 0 discordant; diagnosable exact match 6/8 vs 6/8; abstentions 1 vs 1 (unnecessary 0, appropriate 1);
    failures 0; calls 10 vs 10; tokens 60,639/5,362 vs 61,107/5,217; every cited eid resolves (72/72, 68/68).
    C0 is derived from the new first outputs and is identical to C in both runs. Offline checks before the run:
    no top suspect, explained_by set or gate changed; onset_after_affected penalties 1 incident under both. The
    c-v1 results stay preserved on dev-eval. Development figure only. span_onset_time = "end" is the C setting
    from now on.
C7. **Review pack audit_dev_c_source_v1.zip (dev only; pipeline chat, 2026-11-27).** For the independent reviewer:
    (a) the pipeline source at execution commit ca11de79b527e485b8d75aeb183014e3d6abe3e6 (extracted with git show,
    blob hashes checked), with a map of which files compute baseline_until, first_anomaly_per_service,
    silent_services, time_aware_ranking, error_span_chains and deterministic_missing_data_check, and a standalone
    script that rebuilds C's bundle offline from an audit_dev case folder. Verified: all 10 dev bundles in
    audit_dev_model_records_2.zip are reproduced byte-for-byte (against request_bundle.json and against the bundle
    text inside C's recorded prompt), with no code change. (b) The Change T replay: first_anomaly_per_service under
    span_onset_time start versus end for the 10 dev cases (T source at 864ea8e, identical in pipeline/ to the T
    run commit c54ff4c; "start" reproduces the sent bundles byte-for-byte), a table of moved entries with deltas,
    and the STORED predictions of the T re-run (results commit 2861cad; no new model call; scenario ids, run ids,
    split and run paths removed). Built from dev data only: no test scenario, no sealed truth, no injector
    internals, no Gemini call, no pipeline code change, no branch switch.
    Pack: C:\codered\review-pack\audit_dev_c_source_v1.zip, 43 files, SHA-256
    7276d3c0277df37f0648d6c44f31aa5350a233d9dbd8ba4a63a0c6b48d67022e (per-file SHA-256 in its MANIFEST.json).

## 2026-11-30: shared mechanism definitions in C's prompt (pipeline chat, dev-pipeline, approved by the user)

C8. **C's system prompt embeds the shared mechanism definitions v1.1 byte for byte (prompt c-v1-sd1.1).**
    shared/mechanism_definitions.txt and shared/definitions.py were brought in from dev-eval 9eaf247 as a
    file-level copy (git checkout dev-eval -- <two files>), not a merge; the block (SHA-256
    a11f1c89ececa4ff23dfae0885391a7002771affb758d2a2b985ad10bd1d88af) is byte-identical to the reference block
    supplied by the user. dev-eval's .gitattributes rule "shared/mechanism_definitions.txt text eol=lf" was also
    added (user-approved), because core.autocrlf otherwise checks the block out with CRLF and definitions.py
    refuses it. SYSTEM = SYSTEM_RULES + mechanism_definitions(), the same layout as A and B; response_schema is
    unchanged. Old SYSTEM (c-v1): 3240 characters, SHA-256
    ef435b8fcbed87a4b75eb9ec2aa1235b6ff3d6fa15e5af8d931e64b288bc374f. New SYSTEM (c-v1-sd1.1): 4282 characters,
    SHA-256 66e7e7f617eb4db89cdd801043ae286d66fad18719b5f30bf094e12a5e69b41b. Removed, so the shared block is the
    only mechanism text: (1) rule 2's example "(timeouts and 500s at callers, a pool filling up because calls got
    slow)" (separates resource_exhaustion from latency); (2) the heading "Mechanisms (exactly one is the
    origin's):"; (3)-(7) the five per-mechanism bullets (process_crash: telemetry stops, connection refused,
    request_rate drops; latency_injection: p95 and span durations rise while own requests succeed;
    error_injection: errors without a latency rise first; bad_config_value: configuration-related log lines or
    configuration-like metrics; resource_exhaustion: the resource runs out first). All other rules are unchanged.
    C's earlier results (c-v1, including 6/8 exact match on the diagnosable dev cases, and the Change T re-run)
    were produced under the old prompt and must be re-run before any C figure is reported with this prompt.
    The eval chat's test_c_sends_the_block_byte_for_byte (dev-eval, xfail strict) passes against this change when
    its marker is ignored; the marker must be removed on dev-eval. Note for parity: A/B rule 2 on dev-eval still
    contains "a pool filling up because calls got slow". The c-v3 branch (dev-pipeline-c-v3) is not updated.

## 2026-11-27: reading-rule section 9 in the harness (eval chat)

E22. **docs/RESULTS_READING_RULE.md section 9 is implemented in eval/report.py.** Main (e954523) was merged into dev-eval. Sections 1-8 are untouched and still pinned by the contract test.
    - **Exclusions (9.3):** `eval/exclusions.json` is tracked and empty (`[]`). Each entry needs the scenario id, one of the five 9.3 validity-defect categories, a reason, who decided and the date. The loader refuses anything else. Exclusions apply to every method alike and are decided before the final run, from telemetry and ground-truth validity only.
    - **Report (9.2):** an "Exclusions" section lists the excluded ids and reasons, or "none.". It still shows every method's result on the excluded scenarios, separately.
    - **Two denominators (9.2):** every headline figure appears for the original and the audited denominator side by side, both in the headline table and in a two-row-per-comparison paired table (B vs C, A vs C, B+ vs C, C0 vs C). When exclusions exist, the full 2x2 tables for the audited denominator are added.
    - **Power note (9.4):** for each denominator, the smallest split of discordant pairs that can reach p < 0.05, plus the fixed statement that the exclusion criteria are never adjusted to preserve significance.
    - **Freeze:** the manifest records the SHA-256 of the WHOLE rule doc (3709522c..., sections 1-9) and of `eval/exclusions.json`. `python -m eval.freeze` refuses without the exclusion list, and `--final` refuses if either file changes.
    - **Scope:** no method, prompt, ranking, threshold or pipeline code changed, and there were no model calls.

## 2026-11-27: C0 ignores a top-level `alternatives_audit` key (eval chat, harness only)

E23. **`derive_c0` drops the top-level key `alternatives_audit` from C's raw first output before parsing it into C0's diagnosis.** Without this, a future C output carrying that key would make every C0 invalid, because CONTRACT 2.4's key set is exact.
    - **Scope:** only this one key (`C0_IGNORED_KEYS` in eval/baselines/registry.py), and only at the top level. Any other unexpected key still fails the schema check, as before.
    - **Record:** C0's raw output (`raw_responses`) is kept exactly as returned. When the key is dropped, C0's result file records `c0_dropped_keys`.
    - **No-op when absent:** the original text is used unchanged and no field is added. A test re-derives every stored real C0 result from its C record and gets identical diagnoses, statuses, raw outputs and usage, so no existing result changes.
    - **Unchanged:** C's pipeline code, every prompt, ranking and threshold. No model calls were made.

## 2026-11-27: acceptance check 4 reinterpreted for C's method-specific request fields (eval chat; user's choice "Option A, eval adapts")

E24. **Acceptance check 4 is reinterpreted, narrowly.** Pipeline prompt c-v3 (branch dev-pipeline-c-v3, DECISIONS C4/C4a there) sends C's request with `c_response_schema`. That is the shared `response_schema` plus a top-level `alternatives_audit` property and its `required` entry.
    - **Old rule and why it changed:** check 4 used to demand one identical request schema for B and C. That would forbid any method-specific component in C. The reading that keeps the check meaningful is that the outputs and the shared request contract must be identical, and the method may add only declared extras of its own.
    - **New rule, as tested:**
      - the FINAL diagnosis schema (CONTRACT 2.4) is identical for A, B and C (exact key set, the same validator);
      - the SHARED part of the request response schema is byte-identical between B and C: C's schema minus the declared C-specific fields (property and required entry), serialized with key order preserved, compared byte for byte;
      - A's request schema is byte-identical to B's;
      - C may add only the fields declared in `eval/fairness.py` `C_SPECIFIC_FIELDS` (now: `alternatives_audit`).
    - **Failure cases (tested):** the check fails on a one-byte change, a reordering, an undeclared added field or an undeclared required entry.
    - **Works for both versions:** it passes with c-v1 (C adds nothing) and with c-v3.
    - **Scripted test answers:** eval's scripted C answers (`c_answer` in tests/eval_helpers.py) carry a valid audit, so they pass c-v3's verifier without a repair call. c-v1 ignores the key. `derive_c0` still drops the key (E23).
E25. **The alternatives audit is a C-method component; B and B+ do not get it.**
    - A, B and B+ keep the shared `response_schema` and their own prompts, unchanged. They are never asked for an audit, and their outputs are never checked for one.
    - The audit never appears in any final diagnosis (CONTRACT 2.4), so every method is scored on the same output schema.
    - Any cost of the audit (output tokens, an extra repair call when it is incomplete) is C's own and is reported in C's end-to-end cost.
    - Verification: the full suite was run on dev-eval and on a temporary worktree that merged dev-pipeline-c-v3 into a copy of dev-eval. The worktree was deleted afterwards, and the branch was not merged into dev-eval.

## 2026-11-27: check 4 as decided by Mrinal; negative tests (eval chat)

E26. **Check 4 as decided by Mrinal.** The dated amendment to docs/ACCEPTANCE.md will be added by the git chat, not here.
    - **The rule:** the diagnosis output schema is identical for A, B and C. C's request schema is the shared request schema plus exactly one C-only field, `alternatives_audit`, and nothing else.
    - **Already in place:** E24 and E25 (ce6b9f9, aa5c150) implemented this rule. This entry adds the remaining negative cases. `eval/fairness.py` now also fails when A's or B's request schema carries `alternatives_audit`, alone or together, and the tests check each case.
    - **Behaviour, by test:**
      - **The two comparison tests:** `test_shared_request_schema_is_byte_identical_between_b_and_c` (check 4) and `test_b_prompt_holds_the_same_telemetry_and_topology_as_c_reads` compare the shared part byte for byte.
      - **Negative tests:** the check fails for a one-byte change, a reordering, an undeclared field, an undeclared required entry, a shared field altered while the audit is added, and A or B gaining the C-only field.
    - **Ambiguity, resolved in favour of both pipelines:** "exactly one C-only field" is read as "at most this one". C's request schema WITHOUT the audit (c-v1, the current pipeline) still passes, so the suite runs against both c-v1 and c-v3. Requiring the field would fail every c-v1 run.
    - **Scripted answers (aa5c150):** `c_answer` adds a valid `alternatives_audit`. No expected call count or C-vs-C0 class was changed; the only assertions removed were the two old "B and C schemas identical" checks, replaced by the shared-part check. On the missing-telemetry fixture the audit uses status `unknown`, since payments has no record to cite.
    - **Left as is:** `test_c_passes_at_least_one_ambiguous_scenario` stays failing; it reflects the stored c-v1 S09 result.

## 2026-11-27: B+ redefined as "bounded evidence repair" (eval chat)

E27. **B+ is a "bounded evidence repair"** (`bplus-contract-v2`, `eval/baselines/bplus.py` `judge_repair`). It replaces the acceptance rule of E21.
    - **Acceptance rule:** after the repair call, a repair is accepted only if:
      - every field outside the evidence list is byte-identical to the first response (same keys, key order and serialized values);
      - within the evidence list, the item count and order are unchanged and only each item's `eid` and `claim` text change;
      - the top answer is unchanged, as before.
    - **Recording:** every changed eid and claim text is recorded in the repair record (`bplus.eid_changes`, `bplus.claim_changes`), accepted or not. B+ is never described as an id-only repair.
    - **Unchanged:** the repair PROMPT (`bplus-repair-v1`) is unchanged, so the stored repair responses could be re-judged without new calls. The contract version is in the manifest's B+ prompt hash. B's results are unchanged.
    - **Why: the reviewer's S09 finding.** The finding's text was not given to this chat, so it is not quoted here. What the stored S09 repair shows:
      - it rewrote a WELL-FORMED evidence id to another service, `M:orders:request_rate:163` -> `M:inventory:request_rate:163`;
      - it rewrote that item's claim, "Orders request rate drops to 0 at 19:52:00" -> "Inventory request rate drops to 0 at 19:52:00";
      - it changed the hypotheses' supporting eids in the same way, while keeping the top answer.

      Under E21 this was accepted as an "eid repair", even though it changed what the evidence says.
    - **Re-derivation (dev):** done with `python -m eval.rederive_bplus` from the stored first and repair responses, with no model call. The previous records are kept byte for byte under `results/superseded/dev/B+/`, and each re-derivation is logged in `results/attempts.log`.
      - **S04:** accepted -> rejected (`outside_evidence_changed: hypotheses`). B+ goes from correct to wrong.
      - **S07:** accepted -> rejected (hypotheses); stays wrong.
      - **S09:** accepted -> rejected (hypotheses), with the changed id and claim recorded; stays wrong.
      - **Development figures:** B+ is now 4/8, the same as B. B+ vs C: only C right 2, only B+ right 0, exact McNemar p = 0.500, so superiority was not established on this small benchmark.
    - **Ambiguity:** "outside the evidence list" was read literally, so `hypotheses[].supporting_eids` must stay byte-identical. On dev every malformed id also appears in the hypotheses, so no dev repair can now be accepted. A reading that also allows id-only changes inside the hypotheses would accept S04 again, and is a decision for the user.

## 2026-11-27: B+ allows mirrored id-only fixes inside hypotheses (eval chat, user's decision)

E28. **B+ contract v3** (`bplus-contract-v3`). It is E27 plus one allowance, and everything else in E27 stands.
    - **The allowance:** an id string inside a hypothesis' `supporting_eids` or `contradicting_eids` may change, but only if:
      - (a) it is an id-only fix: a malformed id restored to a well-formed one of the same kind (L/M/S) and, for L and M, the same line number;
      - (b) the IDENTICAL old->new substitution was applied to an evidence item in the same response.
    - **Everything else is still rejected:** no other character of any hypothesis may change, including list length and order, rationale, likelihood and every other key. Each accepted fix is recorded in `bplus.hypothesis_eid_fixes`.
    - **Reason:** B+ is a format repair. The same malformed id appears both in the evidence list and in the hypotheses, so a format repair must correct it in both places. The strict reading (E27) therefore rejected every dev repair, which would understate the baseline. The mirror requirement keeps the allowance to format fixes: a hypothesis id cannot be pointed at a different record than the evidence list now cites.
    - **Re-derived dev B+ again** from the stored responses, with no model call:
      - **S04:** accepted (`L:69` -> `L:inventory:69` in the evidence list and in the hypothesis), so B+ is correct.
      - **S07:** rejected; the second hypothesis' fixed ids (`L:48`, `M:307`) appear in no evidence item.
      - **S09:** rejected; its hypothesis changes include ids the evidence list did not change in the same way, and a well-formed id moved to another service.
    - **The strict variant is kept** byte for byte under `results/superseded/dev/B+/bplus-contract-v2/`; the contract-v1 records stay in `results/superseded/dev/B+/`.
    - **Both figures (development figures, diagnosable, n = 8):**
      - B+ strict (v2): 4/8; vs C: only C right 2, only B+ right 0, exact McNemar p = 0.500.
      - B+ bounded (v3, now reported as B+): 5/8; vs C: only C right 1, only B+ right 0, exact McNemar p = 1.000.
      - Both: superiority was not established on this small benchmark.

## 2026-11-27: review packs are never overwritten (eval chat)

E29. **A review pack that has been given out is never overwritten.**
    - **New versions:** each new version gets a new file name (`<pack>_v<N>.zip`) and an appended entry in `C:\codered\review-pack\SUPERSESSION_LOG.md`. That entry records the version, the dev-eval commit it was built from, the SHA-256 and the status. Pack build scripts refuse to write over an existing file.
    - **Admission:** before this rule, `smoke_S01_review.zip` and `audit_dev_model_records.zip` were rebuilt in place. Version 2 of `audit_dev_model_records.zip` (SHA-256 f8f6f5eb...a052), which the reviewer's report cites, was overwritten and no longer exists; so were `smoke_S01_review.zip` v3 (4821fbce...7fc) and earlier unhashed versions of both.
      - The exact bytes cannot be restored, because zip files embed build timestamps.
      - The content can be regenerated from the dev-eval commit listed in the log.
    - **Current versions (built from 18dbf2e):** `smoke_S01_review_v5.zip` (5c13d224...9873) and `audit_dev_model_records_v4.zip` (7d6045bc...24a5). The overwritten names keep their last versions (v4 and v3) unchanged.

## 2026-11-30: resume mode for an interrupted final run (eval chat)

E30. **An interrupted `--final` run is continued with `python -m eval.run --final --resume`, never restarted** (`eval/resume.py`). This replaces the runbook's earlier "the harness has no resume mode" (FINAL_RUN_RUNBOOK section 5). Policy as given by the user:
    - **What a resume attempts:** only the (scenario, method) pairs that have NO recorded attempt of this final run in `results/attempts.log`. Any recorded attempt (success, failure or API error) means the pair is never attempted again.
    - **Run identity:** every `"started"` event now records a `final_run_id`, the freeze tag and the commit the tag points to. Every attempts-log line of the run carries the `final_run_id`, and a `"begin"` line is written just before each method starts.
    - **Same state required:** the same freeze tag and tag commit, the same `eval/manifest.json` SHA-256 (plus the full `--final` guard on every recorded hash), the same code commit with a clean tree, and the same method list as the `"started"` event. Otherwise the resume is refused and the refusal is logged.
    - **Logging:** every resume is logged in `eval/final_runs.log` with a timestamp (`"resumed"`, then `"resume_pairs"` with the counts and the cut-off pairs); Ctrl+C logs `"interrupted"`. A plain `--final` is refused while a run is interrupted.
    - **Report:** the final report's "Run history" section states that the run was interrupted and resumed, with every timestamp.
    - **Ambiguity, resolved conservatively (eval chat's reading):** a pair whose `"begin"` line has no outcome line was cut off mid-attempt and a request may have been sent. It counts as a recorded attempt, so it is NOT re-attempted. The resume records it as an `interrupted` failure (counts wrong and stays in n, as every attempted failure under E16), or keeps its result file if one was already written. A derived method whose source was cut off (B+ from B, C0 from C) then fails with `source_failed`. The other reading, re-attempting a pair with no outcome line, could send a second request for the same pair.
    - **Limit:** a run started before this change has no `final_run_id` and cannot be resumed. No final run has been started yet.
    - **Scope:** harness only; no prompt, method, ranking, threshold or pipeline code changed, and no model call was made. The harness hash in a future manifest changes because `eval/run.py`, `eval/report.py` and the new `eval/resume.py` changed; no freeze exists yet.

## 2026-11-30: shared mechanism definitions in the A, B and B+ prompts (eval chat, user's text v1.1)

E31. **A, B and B+ now embed the shared mechanism definitions block, byte for byte, in place of their own mechanism list.**
    - **The block:** `shared/mechanism_definitions.txt`, version v1.1 as given by the user (used instead of the planned v0): no title line, LF line endings, one trailing newline, 1,918 bytes, SHA-256 `a11f1c89ececa4ff23dfae0885391a7002771affb758d2a2b985ad10bd1d88af`. `shared/definitions.py` loads it as raw bytes (it refuses CR characters) and pins `RECORDED_SHA256`; `.gitattributes` forces LF for the file.
    - **What was replaced:** in `BASELINE_SYSTEM` (`eval/baselines/prompts.py`), the section from "Mechanisms (exactly one is the origin's):" to the end (the heading and five bullets). The heading was replaced as well, because it belongs to the old list; the new block starts directly after the blank line that ends rule 8. A and B send `BASELINE_SYSTEM`; B+ sends it as the system text of its repair call, so all three embed the same block.
    - **Nothing else changed in these prompts:** the text before the block (`BASELINE_SYSTEM_RULES`) has SHA-256 `f5e0ddcadd0d61a1041d89b3a9c655c6b6652c4603a3d93b32405b79289fbaae`, identical to ab-v1's text before its old list; B+'s `REPAIR_TEXT` is unchanged (`20ab4df488096a222e951a8f4590ce4a866584f4164322c7ee7128e4f92cb971`); the user message, the response schema and the repair contract (`bplus-contract-v3`) are unchanged. Both are pinned by tests.
    - **Version labels:** `ab-v1` -> `ab-v2`, `bplus-repair-v1` -> `bplus-repair-v2`. The labels are recorded, not sent to the model.
    - **Prompt hashes (as the freeze manifest will record them):**

      | Prompt | Old | New |
      |---|---|---|
      | A/B (`prompts.prompt_hash`) | ab-v1 `7ea344b2c038e4e0bade782d3b68ea94a2663afe4c8e662043468e58c388b668` | ab-v2 `86e0ac640792191a2838813830d364df7158e636504d8235c8ad16ff22d2a375` |
      | B+ repair (`bplus.repair_template_hash`) | bplus-repair-v1 `20313d4f8e2a55060e598e073880d44a59803ecdff0770b3df66e941e672f484` | bplus-repair-v2 `1526a004be87a107b1349fcb377fbcf75a773b2f60f2a5c01a12887d9ab9ca74` |
      | A/B/B+ system text (`BASELINE_SYSTEM`) | `4b23012f71eac000c7b71bf93ef5821cb43df7745e87a57fc7c3eaf4b300cbcc` | `170364ff1db59c3e8f5062d63222c8b10d6a1a1bbb7c0a7eac59cdc9e2e44abc` |
      | C (`pipeline.prompt.prompt_hash`, c-v1) | `d2041ea61db0b72830d1d4f7f8501e0bc6e44952df0f2e01843779499a07fe1b` | unchanged (not touched here) |
    - **C:** C's prompt lives in `pipeline/prompt.py` and will be changed by the pipeline chat. `tests/test_shared_definitions.py::test_c_sends_the_block_byte_for_byte` is a strict expected failure until C embeds the block; when it does, the test passes unexpectedly and fails the suite, so the marker must be removed then.
    - **Audit pack:** `python -m shared.write_mechanisms_md --out <path>` writes MECHANISMS.md from the file. Its header says every model-using method embeds the block only when the system texts A, B, B+, C and C0 send all contain it; today it says "NOT every method embeds this block" and names C and C0. It refuses to overwrite an existing file (E29). No pack was built in this change.
    - **Consequences:** the stored dev results of A, B and B+ were produced with ab-v1 and bplus-repair-v1 and are development data for the old prompts; a re-run of A and B no longer matches cached responses and needs fresh calls. No model call was made here.

## 2026-11-30: interruption sensitivity row; power and network line in the runbook (eval chat, user's request)

E32. **The E30 reading stands** (a pair cut off mid-attempt is not re-attempted and counts wrong). Added:
    - **Sensitivity row:** the final report has a section "Sensitivity: interrupted pairs excluded (not the headline)". For each paired comparison and split it drops every incident on which either method's pair was cut off and gives n, correct counts, b, c, exact McNemar p and the fixed-wording conclusion. With no interrupted pair it says that the sensitivity analysis equals the paired comparisons. The headline is unchanged.
    - **Derived methods:** a method derived from a cut-off pair (B+ from B, C0 from C) now fails with kind `source_interrupted` instead of `source_failed`, so the sensitivity row drops it too.
    - **Runbook:** precondition 6 now says to disable sleep and hibernation, run on mains power and use a stable network for the whole run.

## 2026-11-30: exposure to held-out scenario design notes in this chat (eval chat)

E33. **Exposure record.** While reading DECISIONS entries for this task, this chat read the env chat's entries 74-75 (2026-11-27), which describe the design of held-out scenarios: S21 and S22 (test, P10) and the held-out P6 scenarios S13 and S14 (regenerated error rates). It also read the same entries' notes on S11 and S16, whose split this chat does not know. No scenario file, telemetry file, ground truth, `docs/scenario_catalog.md`, test audit pack or test result was opened. The test suite read benchmark and scenario files programmatically, and only pass/fail output was seen. Nothing was sent outside this repository. This chat changed only harness code and the A, B and B+ prompts (with text supplied by the user, not derived from these notes); it did not change C, ranking or thresholds.

## 2026-11-30: the shared block is the only mechanism text in A, B and B+ (eval chat, user-approved)

E34. **Rule 2's recognition examples are removed from the A/B system text** (prompt ab-v3; B+ sends the same system text with its repair, bplus-repair-v3). This gives A, B and B+ the same parity as C after dev-pipeline db78c4e (DECISIONS C8 there): the shared block (unchanged, SHA-256 a11f1c89...88af) is the only text that tells the model how a mechanism looks.
    - **Audit (shown to and approved by the user before editing):** every sentence of the A/B rules, the B+ repair text and the user-message frame was checked. Only rule 2's bracket tells the model how to recognise or tell apart a mechanism:
      - "a pool filling up because calls got slow": tells the model a pool that fills after a slowdown is a symptom of latency, not resource exhaustion;
      - "timeouts and errors at callers": tells the model how latency and error injection look from the caller.
    - **Kept:** rules 1 and 3-8 (citing, format, abstention, confidence, dry-run action), the rest of rule 2 (origin versus propagation, without an example), the B+ repair text (names fields only; unchanged since v1, SHA-256 20ab4df4...b971), the user-message frame (topology direction) and the shared response schema (mechanism names as allowed values, no description; shared with C).
    - **Removed text (exact):** rule 2 changed from
      "   Propagated effects (timeouts and errors at callers, a pool filling up because calls got slow) are evidence,\n   not the label."
      to "   Propagated effects are evidence, not the label." It is now worded exactly as C's rule 2 after db78c4e.
    - **Size:** the text before the block went from 1,422 characters and 18 lines to 1,344 characters and 17 lines; the full system text is now 3,262 characters and 35 lines (36 before).
    - **Hashes:**

      | Prompt | Old | New |
      |---|---|---|
      | A/B (`prompts.prompt_hash`) | ab-v2 `86e0ac640792191a2838813830d364df7158e636504d8235c8ad16ff22d2a375` | ab-v3 `07e6a04e32968c9d067b6b20b6404d8f24f0704acab980d0dec9883a0c322ecb` |
      | B+ repair (`bplus.repair_template_hash`) | bplus-repair-v2 `1526a004be87a107b1349fcb377fbcf75a773b2f60f2a5c01a12887d9ab9ca74` | bplus-repair-v3 `70d6b8daf2c79c1a7c9990b76c7dd1c6e16cc95993c7c0dee20f03fbe1a5c213` |
      | A/B/B+ system text (`BASELINE_SYSTEM`) | `170364ff1db59c3e8f5062d63222c8b10d6a1a1bbb7c0a7eac59cdc9e2e44abc` | `760203410a4744e76bafbd7a73e4050b3d6b149a94c03c29e3dff49de46d1f78` |
      | Text before the block (`BASELINE_SYSTEM_RULES`) | `f5e0ddcadd0d61a1041d89b3a9c655c6b6652c4603a3d93b32405b79289fbaae` | `551d193cb0d460f3fd80f95d0a89b1c0a14b2038d585e6b8b6ace0422e895e02` |
    - **Guard tests** (tests/test_shared_definitions.py): the two removed phrases may not return in the A/B/B+ system text, the repair text or any A, B or B+ request as sent; no mechanism name or recognition word (pool, slow, timeout, latency, crash, memory, cpu, config, resource, saturation, exhaustion, delay, leak, retry, unavailable, refused, queue, spike) may appear outside the block; the versions and hashes above are pinned.
    - **Not changed:** the shared block and its hash, C, the response schema, the B+ contract (bplus-contract-v3). No model call. Stored A, B and B+ dev results were made with ab-v1 / bplus-repair-v1 and are development data for those prompts.
    - **DECISIONS.md line count:** 568 lines before this entry, 591 after (append only; the earlier 568 lines are byte-identical).

## 2026-11-30: strict xfail marker removed after integrating dev-pipeline and dev-eval (integrator, on main)

86. **The strict expected-failure marker on `tests/test_shared_definitions.py::test_c_sends_the_block_byte_for_byte` was removed. Only the marker changed; the test body is unchanged.**
    - The eval chat marked the test `xfail(strict=True)` until C's prompt embeds `shared/mechanism_definitions.txt`.
    - dev-pipeline (C8, prompt c-v1-sd1.1) now embeds the block byte for byte. So after dev-pipeline and dev-eval were merged into main, the test passed unexpectedly, and the strict marker turned that into a suite failure, as the marker's own text anticipated.
    - The test now runs as an ordinary test and passes.

## 2026-11-30: sealed-truth comparison and section 9 audit report, hash only (integrator, on main)

87. **The independent reviewer's sealed-truth comparison and section 9 audit report is recorded by hash only. The file is deliberately NOT in the repository.**
    - **File:** `CodeRed_PS2_Sealed_Test_Truth_Comparison_Section9.md`, SHA-256 `a24dee8c26c863935d229eebb04d1509c3faea3ca5da09386e346bdb74536d2f`.
    - **Stated creation time:** 2026-11-30T17:58:51Z, from the reviewer's own date command. It is self-reported, not independently clocked.
    - **Order:** the report was produced after the frozen test predictions (#81, `4b4605f5…`) and after the v1.1 class addendum (#84, `36769d68…`), before any A, B, B+ or C held-out output was read, and before any adjudication.
    - **Where it was verified:** the intended location is `C:\codered\review-pack\test_audit\`, but at recording time the file was not there; that folder held only the frozen predictions and the v1.1 addendum. The copy that matches this hash was found at `C:\Users\asus\Downloads\` and was verified there with `sha256sum`, without its content being printed or read. It was not moved or copied. Placing it in `test_audit\` is left to the project lead.
    - **Not copied into the repository and not described.** This entry deliberately gives no content.

## 2026-11-30: case-to-scenario mapping shown in the integrator's tool output (integrator, on main)

88. **During the integration check on 2026-11-30, the integrator chat's tool output briefly showed the mapping between opaque review-pack case ids and benchmark scenarios.**
    - **How:** the check confirmed that no file had been copied from `C:\codered\review-pack` into the repository by comparing SHA-256 hashes. Its first version printed each byte-identical pair, which paired pack case folders with `benchmark/` run folders.
    - **Packs concerned:** `audit_dev.zip` (all of its cases) and `audit_test.zip` (part of its cases, because the printed list was cut off).
    - **Contained:** it appeared only in this chat's tool output, shown to the project lead. It was not written to any file or commit and was not repeated. The follow-up checks printed only counts and file-type summaries.
    - **No model outputs:** this integrator chat reads no model outputs. Stored results were merged as files and never displayed.

## 2026-12-02: section 9 adjudication, S19 and S15 (project lead, recorded by the integrator on main)

89. **Section 9 adjudication by the project lead (Mrinal) on 2026-12-02: S19 and S15 are excluded from the exact-mechanism headline.** The decision was made before any A, B, B+ or C held-out output was read.
    - **Inputs:**
      - the independent reviewer's sealed-truth comparison and section 9 audit report (hash recorded in #87);
      - the scenario author's written rebuttal and concession, `author_rebuttal_S19_S15.md`, SHA-256 `4fa027efde5660bdc730ff886b0f7c99df3b1cb24a1a1c29b55be676073c46c5`. It is kept outside the repository at `C:\codered\review-pack\test_audit\`, was verified there by hash without its content being read, and is not copied or described;
      - the reviewer's written reply of 2026-12-02, after reading the rebuttal and verifying its hash. He agrees and has no objections. The dissent is resolved for the exclusion decision, and his identifiability concern remains documented as the reason for exclusion. He states that he read no A, B, B+ or C held-out output.
    - **Finding:** for S19 and S15 the author and the reviewer agree that the fourth validity defect listed in RESULTS_READING_RULE section 9.3 applies:
      > a diagnosable label for which no available evidence uniquely distinguishes the declared mechanism;

      Component localization is uncontested.
    - **Decision:**
      - S19 and S15 are excluded from the exact-mechanism headline, so the audited primary n is 6. They remain in component-level scoring.
      - Their original ground-truth labels are unchanged: they are not relabelled, regenerated or replaced. The mechanism definitions v1.1 are unchanged.
      - The exclusion applies identically to A, B, B+ and C.
      - The author also proposed treating them as ambiguous. The lead chose exclusion as the smaller step.
    - **Reporting requirement (agreed with the reviewer):** the original n = 8 and audited n = 6 results are reported side by side with comparable prominence. The final report discloses the original disagreement, the author's concession and this adjudication.
    - **Predeclared sensitivity analyses stay:** strict classes, closed-world classes, and the section 10 rows (exposed scenarios, interrupted pairs).
    - **Recorded in `eval/exclusions.json`:** both ids, with category `label_not_observable` (the schema's code for the fourth 9.3 defect, `eval/exclusions.py`) and reason "defect 4" only.

## 2026-11-30: the section-9 manifest test no longer hard-codes the rule doc's hash (eval chat)

E35. **`tests/test_eval_section9.py::test_manifest_records_the_whole_rule_doc_and_the_exclusion_list` compares the manifest against the CURRENT SHA-256 of `docs/RESULTS_READING_RULE.md`, computed in the test; it no longer asserts `startswith("3709522c")`.**
    - **Why:** 3709522c... is the doc's hash with sections 1-9 (E22, integrator entry 78). Main added section 10 (fecc407, integrator entry 85), and the doc there hashes to `4600c545a11d6b40a9a4098296d16b99731ff14ceb6cbf9f612bd53735da4bf3`. With the hard-coded prefix, the test would fail after merging main, although the manifest records the right hash.
    - **What the test still checks:** the manifest that `build_manifest` would write records exactly the hash of the doc as it is now (the whole doc, every dated section); section 9's heading is inside that hash; the exclusion list's hash is recorded. The test was already computing the hash; only the hard-coded line was removed.
    - **Unchanged:** the contract test that pins sections 1-8 (integrator entry 78) stays as it is: those sections must never change. The rule doc, `eval/manifest.json` (not created) and the freeze code were not touched. No freeze, no model call. On dev-eval the doc still hashes to 3709522c...; the 4600c545... value applies once main is merged.

## 2026-12-02: dev mode opens only the dev scenarios (eval chat, user-approved, before the dev re-run)

E36. **A dev run and a dev report now open only `scenarios/S01.json` ... `scenarios/S10.json` (the ids in the tracked `eval/dev_scenarios.json`) and only the dev runs `benchmark/S01-7` ... `benchmark/S10-7`. No held-out scenario file (S11-S22), reserve scenario file (S23-S28) or held-out run is opened. `--final` still opens every scenario file, as designed.**
    - **Before:** dev mode read every scenario file, held-out and reserve included, in two places: `eval.scoring.truth.benchmark_runs`, which loads all scenarios to look up splits, and the dev report's `load_scenarios`. A third place: the scorer and the runner import `tests/test_contract.py` for `validate_diagnosis`, and that import read every scenario file (18 held-out/reserve, 10 dev, 2 fixtures) to build a parametrized test list. Nothing was printed or sent to a model, but the contents were read.
    - **Dev runner:** `select_runs("dev")` uses `eval/dev_split.py` `dev_benchmark_runs`. It opens only the listed scenario files, refuses a listed file that is not a dev, non-reserve scenario, and skips other run folders by name without reading inside them. It returns exactly the runs the old selection returned (tested).
    - **Dev report:** `build_report(final=False)` loads only the listed scenarios and refuses results for any other scenario. Exclusion ids are checked against scenario file names only (no file opened), so an exclusion list naming held-out ids (main lists S15 and S19) does not force those files open.
    - **Validator import:** in `tests/test_contract.py`, the cases of `test_diagnosable_distinguishing_evidence_resolves` are built in a module-level `pytest_generate_tests` hook at pytest collection, instead of a module-level `@pytest.mark.parametrize(... _diagnosable_cases() ...)`. No line of `validate_diagnosis` or anything else the scorer uses changed. `pytest --collect-only`: 564 test ids before and after, identical (244 in test_contract.py both times).
    - **`--final` unchanged:** selection still loads every scenario through `eval.scoring.truth` and the final report still calls `load_scenarios()` (tested). The scorer (`eval/scoring/*.py`), `eval/freeze.py`, `eval/baselines/*.py`, the shared block and `shared/definitions.py` are byte-identical (normalized hashes pinned by test), the manifest keys are unchanged, and the new `eval/dev_split.py` is part of `harness_code`. No prompt, threshold, label or pipeline file changed.
    - **Guard tests** (tests/test_eval_dev_split.py): `test_dev_scenarios_file_lists_exactly_s01_to_s10`, `test_dev_list_refuses_a_listed_file_that_is_not_a_dev_scenario`, `test_dev_run_selection_opens_only_the_listed_dev_scenarios`, `test_dev_run_selection_is_the_same_runs_as_before`, `test_dev_report_opens_only_the_listed_dev_scenarios_even_with_held_out_exclusions`, `test_dev_report_refuses_results_outside_the_dev_list`, `test_offline_dev_run_end_to_end_opens_only_dev_scenarios`, `test_importing_the_contract_validator_reads_no_scenario_file`, `test_final_selection_still_loads_every_held_out_scenario`, `test_final_report_still_loads_every_scenario`, `test_scoring_prompts_shared_block_and_manifest_logic_are_unchanged`. A spy records every file opened.
    - **Not covered:** other dev-side tools that still load every scenario (`eval.audit`, `eval.smoke`, `eval.acceptance`) and the offline test suite itself, which reads all scenario files by design. They are not part of the dev run.
    - **DECISIONS.md line count:** 598 lines before this entry, 610 after (append only).

## 2026-12-02: the freeze hashes the scorer's validator (eval chat, user-approved)

E37. **`tests/test_contract.py` is hashed into the freeze manifest under `scorer_code`, next to `eval/scoring/*.py`.** The scorer validates every output with `validate_diagnosis`, which lives in that file, but the manifest did not hash it, so the validator could change after the freeze without `--final` noticing. Now `--final` refuses with "scorer_code: tests/test_contract.py changed" if it differs from the frozen value (tested on a frozen copy). One line in `eval/freeze.py` `build_manifest`; nothing in scoring changed. The pinned normalized hash of `eval/freeze.py` in E36's test is updated to `974a6171b6b84d5516803d050d9cfda3942c11ccac9383ca0cd18a070095d892`. No freeze exists yet. DECISIONS.md: 610 lines before this entry, 614 after (append only).

## 2026-12-02: dev re-run of all methods under the current prompts (eval chat, branch run/dev-v3, approved by the user)

E38. **Fresh live dev run of A, B, B+, C (with C0, R, always-abstain) on S01-S10 only, under ab-v3, bplus-repair-v3 / bplus-contract-v3 and c-v1-sd1.1.** Development figures only; the headline is the test split of the logged final run.
    - **Tree:** worktree `C:\codered\wt-devrun`, branch `run/dev-v3`, created from main `3a741e773c292002bf3ee860c97239a3a89094b8`. Checked before any call: HEAD; A/B `ab-v3` (`07e6a04e...2ecb`); B+ `bplus-repair-v3` (`70d6b8da...c213`) with `bplus-contract-v3`; C `c-v1-sd1.1` (`9681369ce880fad3825a9db052dcdcd5a1800488b200738272f968bfcffc15cd`), which embeds the block; shared block `a11f1c89...88af` = RECORDED_SHA256; model `gemini-3.5-flash-lite`, temperature 0.0, thinking level model default, max output tokens 8192, `span_onset_time` "end", C call cap 4, HTTP retries 4, spacing 4.5 s plus 150,000 estimated input tokens per 65 s; the guard tests of E36 and the shared-definition tests passed in that tree (26 passed). `env.hash_dataset` was not run. `env\.env` was copied in (git-ignored, never printed).
    - **Old results:** moved first, with `git mv` and a script that refuses to overwrite, in commit c5479d7 (107 files: 70 records, 33 prompt logs, 4 report files) to `results/superseded/dev/<method>/<prompt label>/`, `results/superseded/prompt_log/dev-2026-11-27/` and `results/superseded/dev_report/2026-11-27/`; rows appended to `results/superseded/README.md`. The result records carry code commit c5479d7, whose code is identical to 3a741e7 (that commit only moved result files); dirty = false.
    - **Run:** `python -m eval.run --dev` (default methods A, B, B+, C, C0, R, ABSTAIN; response cache empty, so every call was fresh). All 70 pairs produced a result; no pair was missing, so no re-run was needed. 70 lines were appended to `results/attempts.log` (103 -> 173). B+ used this run's B output.
    - **Calls:** A 10, B 10, B+ 3 repair calls (S04, S08, S09), C 10 (no C repair call), C0/R/always-abstain 0; 33 model calls. HTTP retries 0, HTTP 429 0, API failures 0, cache hits 0, truncations 0.
    - **Invalid outputs (count wrong, stay in n):** B on S04, S08 and S09 (malformed eids without a service segment, for example `L:69`). B+ repaired S04 (accepted: one evidence eid and the mirrored hypothesis eid, `L:69` -> well-formed); S08 and S09 rejected (`outside_evidence_changed: hypotheses`), so their invalid originals stand.
    - **Exact match (component + mechanism), development figures:**

      | Method | Diagnosable (8) | All 10 | Diagnosable without S01, S02, S09 (6) | All without S01, S02, S09 (7) |
      |---|---|---|---|---|
      | A | 6/8 | 6/10 | 4/6 | 4/7 |
      | B | 5/8 | 5/10 | 3/6 | 3/7 |
      | B+ | 6/8 | 6/10 | 4/6 | 4/7 |
      | C | 5/8 | 6/10 | 3/6 | 4/7 |
      | C0 | 5/8 | 6/10 | 3/6 | 4/7 |
      | R | 0/8 | 0/10 | 0/6 | 0/7 |
      | always-abstain | 0/8 | 1/10 | 0/6 | 1/7 |
    - **Paired vs C (diagnosable, exact McNemar):** B vs C b = 0, c = 0, p = 1.000; A vs C b = 1, c = 0, p = 1.000; B+ vs C b = 1, c = 0, p = 1.000; C0 vs C b = 0, c = 0, p = 1.000. Without S01, S02, S09 the discordant counts are the same. Every comparison: superiority was not established on this small benchmark.
    - **Mean input tokens per incident (n = 10 each):** A 29,660.1; B 97,285.1; B+ 124,350.8 end to end (repair calls alone: 270,657 over 3 calls); C 6,252.7.
    - **Cited eids that resolve (scorer count):** A 67/67, B 65/81 (16 unresolved, 3 outputs), B+ 67/81 (14 unresolved, 3 outputs), C 77/77, C0 77/77, R 30/30.
    - **Abstention (raw counts):** S09 (ambiguous) no method abstained except always-abstain, and none scored correct; S10 (insufficient) C and C0 abstained (correct), A, B and B+ named inventory / latency_injection; no method abstained on a diagnosable case except always-abstain.
    - **No change because of these results:** no prompt, block, code, threshold or label was changed. Results committed on `run/dev-v3`, not pushed. DECISIONS.md: 795 lines before this entry, 820 after (append only).

## 2026-12-03: a contract-test fixture copied a reserve design; replaced by a synthetic document (eval chat)

E39. **The fixture `_reserve_doc` in `tests/test_contract.py` copied a reserve scenario design in some fields (the author confirmed). It is replaced by a purely synthetic reserve-shaped document.**
    - **Fields of the fixture:** `scenario_id`, `pattern`, `initiating_component`, `mechanism`, `affected_services`, `diagnosability`, `consistent_set`, `distinguishing_evidence`, `expected_evidence`, `timing`, `params`, `evaluator_only`. This chat did not compare the fixture with the reserve file and does not know which of these fields were copied; no value is recorded here.
    - **Who read it:** this chat (eval chat) read the fixture's code on 2026-12-02 while building review packs, and shipped it unchanged in `audit_devrun_v3_scores_v1.zip`; that pack was withdrawn and not distributed (`SUPERSESSION_LOG.md`), and `audit_devrun_v3_scores_v2.zip` ships the file with the fixture body replaced by a placeholder. The fixture has been in the repository since 8a0ebdf.
    - **The reserve set is not part of the final run:** `--final` runs the frozen non-reserve benchmark only; reserve scenarios run only in a later `--final --reserve` with its own freeze (FINAL_RUN_RUNBOOK section 3).
    - **The replacement:** a synthetic id, a different pattern, component and mechanism, different timings and params, and placeholder texts; the two tests that use it (`test_reserve_scenario_rules`, `test_reserve_location_runs_and_exclusion`) use the synthetic id and an eid of the synthetic component. With five services and five mechanisms, a (component, mechanism) pair can coincide with some scenario by chance; the rest of the document is artificial.
    - **Unchanged:** every validator definition (the 16 definitions `validate_diagnosis` depends on hash identically before and after) and every module-level statement; only those three test-only functions changed. `pytest --collect-only`: 568 test ids before and after, identical. Because the freeze hashes this file under `scorer_code` (E37), its hash in a future manifest changes; no freeze exists yet.
    - **Other scenario-shaped test documents** in `tests/test_contract.py` (in `test_scenario_validator_catches_violations`, `_scenario`, `test_pattern_rules`, `test_split_composition_checks_catch_violations`): checked by the scenario author on 2026-12-03: coarse-field overlaps only (up to four coarse fields); none copies timing, params, consistent_set or evidence text; no action needed.

## 2026-11-30: author documents move out of docs/audit/ (env chat, dev-env)

82. **`docs/audit/` is reserved for the reviewer's pinned files (#80).** The scenario author's response to the dev comparison and the S04 erratum (Option D) moved from `docs/audit/` to `docs/author/` (`dev_author_response.md`, `dev_s04_erratum.md`), unchanged. `docs/LABELING_CONVENTIONS.md` (Option A, labeling document only) stays in `docs/`. None of these files is hashed dataset content, and no scenario or benchmark file changed.

## 2026-12-03: numbering of the dev-env docs-move entry (integrator, on main)

90. **Correction (numbering only):** the docs-move entry stays #82; ignore the earlier suggestion to read it as #83.

## 2026-12-03: known failing acceptance test and freeze policy (project lead, recorded by the integrator on main)

91. **Lead decision by the project lead (Mrinal), 2026-12-03: the freeze proceeds with exactly one known failing test.**
    - **The one known failure:** the offline suite has exactly one failing test, `tests/acceptance/test_check3_uncertainty.py::test_c_passes_at_least_one_ambiguous_scenario`. It is an acceptance check that C abstains correctly on at least one ambiguous dev case.
    - **The criterion is unmet:** the fresh dev results under the shared mechanism definitions v1.1 (E38) show that C did not. The criterion is reported as unmet in the final report.
    - **The test is not touched:** it is not changed, deleted, skipped or marked (no xfail).
    - **Freeze policy:**
      - The freeze and `--final` do not run tests. The freeze proceeds with this single known failure.
      - Any other failing test blocks the freeze.
    - **Known limitation, disclosed before the freeze and not to be corrected after it:** C's uncertainty-margin gate compares two hypotheses only when at least two survive.
    - **Documents now on main, to be listed in the final report:** `docs/LABELING_CONVENTIONS.md`, `docs/author/dev_author_response.md` and `docs/author/dev_s04_erratum.md` (integrated with dev-env, #82 and #90).

## 2026-12-04: reserve scenario S23 exposed through a test fixture (integrator, on main)

92. **The design of reserve scenario S23 was exposed to developers through a test fixture before commit 6ecc45b (E39).**
    - **How:** the fixture `_reserve_doc` in `tests/test_contract.py` was introduced by the integrator in commit 8a0ebdf (2026-11-27, the reserve-scenario rules). It copied fields of S23's design. Because it was in a test file merged across branches, it was readable by the development chats until 6ecc45b.
    - **Fixed, not erased:** 6ecc45b replaced the fixture with a purely synthetic reserve-shaped document, and that change is on main. The earlier fixture remains in git history; the exposure is not erased.
    - **Consequence:**
      - The reserve set is not part of the final run.
      - S23 will not be presented as an unseen scenario in any report.
    - This entry deliberately quotes no value of the fixture or of S23.
