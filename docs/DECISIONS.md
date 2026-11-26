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
