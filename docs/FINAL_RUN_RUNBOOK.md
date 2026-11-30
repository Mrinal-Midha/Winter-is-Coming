# Final-run runbook

This runbook is for a fresh session that has not seen any earlier conversation. Follow it top to bottom. Every
command is run from the repository root (the worktree that holds the merged code), in PowerShell or Git Bash.

The evaluation has exactly ONE final run. Read section 6 ("Do not") before you start.

## 1. Preconditions (check every item; stop if one fails)

1. **The integrated code is on one branch.** The eval harness (`eval/`), the pipeline version to be evaluated
   (`pipeline/`), the benchmark (`benchmark/`, `scenarios/`) and the docs, including `docs/RESULTS_READING_RULE.md`
   (all sections) and `eval/exclusions.json`, are merged and committed. Prove there are no uncommitted changes to
   tracked files:
   ```powershell
   git status --porcelain --untracked-files=no
   ```
   This prints nothing, or only `results/attempts.log` and `eval/final_runs.log`, which are append-only and allowed.
2. **The exclusion list is final** (`eval/exclusions.json`, RESULTS_READING_RULE 9.3). It is decided from telemetry
   and ground-truth validity only, before the final run. `[]` means no exclusions. It cannot change after the freeze.
3. **The independent verification is signed off** (`docs/VERIFICATION.md` parts 1-3 and 5).
4. **`env\.env` exists** with `GEMINI_API_KEY` set and `GEMINI_MODEL=gemini-3.5-flash-lite` (the model used for every
   method). Fill in `PRICE_INPUT_PER_1M_TOKENS` and `PRICE_OUTPUT_PER_1M_TOKENS` if costs should be non-zero.
   Never print, log or commit the key. There is no model fallback: if the model fails, the call fails.
5. **The free-tier budget for today is unused** (see section 3). Start at the beginning of the quota day, with no
   other session calling Gemini on this machine or with this key.
6. **The machine stays awake for the whole run:** disable sleep and keep the network up.
   - Disable sleep, hibernation and display-off sleep for the duration of the run (Windows: Settings > System >
     Power, "Never" while plugged in), and close the laptop lid only if lid-close is set to "Do nothing".
   - Use stable power: keep the machine plugged in on mains power (not battery) for the whole run.
   - Use a stable network: a wired or reliable connection; no VPN switch, network change or metered-data limit
     during the run. An interruption is still recoverable with `--final --resume` (section 5), but it is disclosed
     in the report.
7. **No `--final` run has been completed:** `eval/final_runs.log` has no line with `"event": "completed"`.
   ```powershell
   Select-String -Path eval\final_runs.log -Pattern '"event": "completed"'
   ```
   This must print nothing.

## 2. Commands, in order

1. **Dataset hash check.** The benchmark must be byte-identical to what was generated and hashed once. This must print `OK`:
   ```powershell
   python -m env.hash_dataset --check
   ```
2. **Full test suite**, offline (no model call). Every test passes except
   `tests/acceptance/test_check3_uncertainty.py::test_c_passes_at_least_one_ambiguous_scenario` while it reflects
   stored dev results:
   ```powershell
   .\check.ps1
   ```
3. **Mock dry run on the plumbing fixtures.** It makes no model call and writes only `results/fixture/`. Never dry-run
   with `--dev --client mock`, which would overwrite the real dev results.
   ```powershell
   python -m eval.run --fixtures --client mock
   ```
   Every method must print `ok`, apart from expected mock failures. Then delete only `results/fixture/` and the
   mock prompt-log entries it created (`git status` shows them), so that mock material never sits next to real
   results. Never delete `results/attempts.log` lines.
4. **Freeze and tag.** This writes `eval/manifest.json`, commits it and tags the commit `eval-freeze`. It refuses if
   tracked files are uncommitted, if `benchmark/` or `scenarios/` is empty, if `GEMINI_MODEL` is unset, or if
   `eval/exclusions.json` or `docs/RESULTS_READING_RULE.md` is missing.
   ```powershell
   python -m eval.freeze --commit-and-tag
   ```
5. **Confirm the freeze.** This must print `OK`:
   ```powershell
   python -m eval.freeze --check
   ```
6. **One tiny live call** to confirm the model and key work. It uses 1 request, and its outcome is appended to
   `results/attempts.log`. If it fails with a quota error, stop and wait for the next quota day. Do not switch models.
   ```powershell
   python -m eval.probe
   ```
7. **The single final run.** It reads `benchmark/` only and runs every non-reserve benchmark scenario: 10 dev and 12
   held-out test scenarios. The default methods are A, B, B+, C, C0, R and always-abstain, with C0 derived from
   C's record and B+ from B's record. Results go to `results/final/`. When it finishes, it builds the final report
   and appends `"completed"` to `eval/final_runs.log`. Run it in the background, or in a terminal that stays open:
   ```powershell
   python -m eval.run --final
   ```
8. **After it completes:** print the final report and build the hand-scoring sheets for the reviewer.
   ```powershell
   python -m eval.report --final
   ```
   ```powershell
   python -m eval.audit --final
   ```
9. **Commit the results** (step 9 of section 5). Do not push unless told to.

## 3. What `--final` refuses (it then logs the refusal to `eval/final_runs.log` and exits)

- `eval/manifest.json` is missing, or any recorded value differs from the current state:
  - the SHA-256 of `docs/SCORING_SPEC.md`, of the WHOLE `docs/RESULTS_READING_RULE.md`, and of `eval/exclusions.json`;
  - the scorer, harness and pipeline code;
  - the prompts (C, A/B, and the B+ repair prompt with its contract version), the topology, the analysis parameters (`params_sha256`);
  - the model, temperature, thinking level, max output tokens, the A/B token cap and the C call cap;
  - any scenario file, any benchmark telemetry file, or either tree hash (a file added, removed or changed).
- The tag `eval-freeze` is missing, or does not contain this exact `eval/manifest.json`.
- A final run on the same scenario set was already completed. A later final run needs NEW sealed scenarios from
  `scenarios/reserve/` (`--reserve`, with its own freeze and the tag `eval-freeze-reserve`).
- The client is the mock, or `--source` or `--scenarios` was given (`--final` always runs the whole frozen set from `benchmark/`).
- `--reserve` is given but the manifest is not a reserve manifest, or it lists no reserve scenarios.

`python -m eval.report --final` refuses unless `eval/final_runs.log` holds a completed final run. The report builder
refuses any result whose client is not `gemini`, any fixture result, and any test-split result outside a final report.

## 4. Free-tier budget arithmetic (gemini-3.5-flash-lite)

**Limits.**
- 15 requests per minute and 500 requests per day (free tier).
- 250,000 input tokens per minute (this is the limit in the HTTP 429 message seen during the dev run).

**What the harness enforces.**
- At least 4.5 s between any two requests from this machine, so at most 13.3 requests per minute (`pipeline/ratelimit.py`).
- An input-token budget of 150,000 estimated tokens per 65 s window (`eval/token_spacing.py`), estimated at 2
  characters per token. The real ratio is 2.25 to 3.6 characters per token, so the estimate is 1.1 to 1.8 times the
  real count. A single larger request goes alone in its window.
- Every HTTP attempt, retries included, counts against both. Cache hits count against neither.

**Measured on the dev run** (10 dev scenarios; real input tokens per call):

| Method | Calls | Mean input tokens | Range | Est. tokens charged (sum) | Mean latency |
|---|---|---|---|---|---|
| A | 10 | 29,450 | 17,437 to 63,258 | ~390,000 | 6.7 s |
| B | 10 | 97,075 | 61,212 to 149,154 | ~1,107,000 | 33 s (one call included a long retry) |
| B+ repair | 3 (only after an invalid B) | 91,705 | 61,809 to 108,101 | ~314,000 | 3.4 s |
| C (c-v1) | 10 (one each; at most 2 with a repair) | 6,064 | 3,307 to 7,908 | ~94,000 | 6.6 s |

C0, R and always-abstain make no requests.

**Dev re-run of A, B, B+ and C (fresh, no cache).**
- Requests: about 33. The range is 30 to 50, plus retries, up to 4 per call.
- Estimated tokens: about 1.9 million. At 150,000 per 65 s that is at least 14 minutes of token waiting.
- Total wall-clock with latencies: about 20 to 25 minutes.

**Dev run of C under c-v3** (C only). The alternatives audit can add one repair call per incident.
- Requests: 10 to 20.
- Estimated tokens: 100,000 to 200,000, so token waiting is negligible.
- Request spacing: 45 to 90 s.
- Total wall-clock: about 2 to 4 minutes.

**Final run, the 12 held-out scenarios.** Test-scenario sizes are not looked at; these are dev averages times 12.
- Requests: A 12, B 12, B+ 0 to 12, C 12 to 24, so 36 to 60, plus retries.
- Estimated tokens: about 2.0 million at the dev repair rate. In the worst case (every B invalid, every C repaired)
  about 3.2 million.
- Token waiting: about 15 to 23 minutes. Total wall-clock: about 25 to 35 minutes.

**Final run, all 22 scenarios** (`--final` also re-runs the 10 dev scenarios). A dev request that is byte-identical
to a cached dev request is served from the response cache, using no quota and no time. With every request fresh,
the totals are:
- 69 to 110 requests;
- about 4 to 5 million estimated tokens;
- roughly 45 to 60 minutes.

**Daily quota.** 500 requests per day is far above any of these totals (110 requests at most, plus retries and the
probe). The binding limit is input tokens per minute, which the harness paces.

## 5. During and after the run

- **Rate-limit or temporary errors (429, 503, timeouts):** the client retries with backoff up to its retry limit.
  An error that still fails after the retries, or a daily-quota error (`quota_exhausted`, which fails fast), is
  an API failure.
  - In the final run it counts as WRONG and stays in n (SCORING_SPEC section 3; DECISIONS E19).
  - It is never re-attempted.
  - It appears in the report as an API failure.
- **A pause or an interruption** (the process killed, the machine asleep, the terminal closed, Ctrl+C): do NOT
  start `--final` again; it refuses while a `"started"` event has no `"completed"` one. Continue the SAME run with
  resume mode (DECISIONS E30):
  ```powershell
  python -m eval.run --final --resume
  ```
  - **What a resume attempts:** only the (scenario, method) pairs that have NO recorded attempt of this run in
    `results/attempts.log` (lines carry the run's `final_run_id`). A pair with any recorded attempt (success,
    failure, API error) is never attempted again.
  - **A pair cut off mid-attempt** (its `begin` line has no outcome line; a request may have been sent) is also
    not re-attempted. The resume records it as an `interrupted` failure, which counts wrong and stays in n, unless
    its result file was already written, which is kept.
  - **What a resume requires** (otherwise it refuses and logs `"refused"` with `"resume": true`): the same
    freeze tag and the commit it points to, the same `eval/manifest.json` SHA-256 and the full `--final` guard,
    the same code commit (HEAD) with a clean tree, and the same method list as the `"started"` event. Do not
    commit, pull or edit anything between the interruption and the resume.
  - **What is logged:** `eval/final_runs.log` gets `"resumed"` (timestamp, run id, tag) and `"resume_pairs"`
    (pairs skipped, pairs closed as interrupted, pairs attempted), and `"interrupted"` on Ctrl+C. A resume may
    itself be interrupted and resumed again.
  - **The report** states in its "Run history" section that the run was interrupted and resumed, with every
    timestamp and the cut-off pairs. Its "Sensitivity: interrupted pairs excluded" section repeats each paired
    comparison without the incidents whose pair was cut off; the headline still counts them wrong. Tell the
    project lead.
  - Runs started before resume mode existed have no `final_run_id` and cannot be resumed; that case stays the
    project lead's decision, recorded in `docs/DECISIONS.md` before anything is run again.
- **Files the run produces:**
  - `results/final/<method>/<incident>.json`: one result per scenario and method, each recording the client,
    config, commit, usage and failures;
  - `results/repairs/final/<incident>/`: every C repair (original output, verifier rejection, repair call, final output);
  - `results/prompt_log/<incident>/<method>-<n>.json`: every prompt exactly as sent;
  - `results/summary.md`, `results/per_scenario.csv`, `results/scores_final.json` and `results/supports_sample.csv`;
  - `eval/audit/final/<scenario>.md`, from `python -m eval.audit --final`;
  - appended lines in `results/attempts.log` (every attempt, failed ones included) and in `eval/final_runs.log` (`started`, `completed`);
  - `eval/manifest.json` and the tag `eval-freeze`, from the freeze.
- **Read the results** under docs/RESULTS_READING_RULE.md, and under nothing else:
  - The headline is B vs C, exact match, on the diagnosable test scenarios, from the paired 2x2 table with the exact McNemar test.
  - Unless the test establishes a difference, write "superiority was not established on this small benchmark".
  - Disclose unfavourable results with the same prominence as favourable ones.

## 6. Do not

- Do not send test-scenario content (telemetry, ground truth, the blind reviewer's test findings, per-scenario test
  results) to any other chat or session before the final run is complete (RESULTS_READING_RULE 9.5). Only scenario
  ids and defect categories are recorded.
- Do not regenerate, edit or replace any benchmark telemetry or scenario file. They were generated once and hashed.
- Do not change any prompt, ranking weight, threshold, model or setting after test results have been seen. Any later
  change makes the old test scenarios development data and needs new sealed scenarios (`scenarios/reserve/`).
- Do not run `--final` a second time, and do not restart an interrupted final run: continue it only with
  `--final --resume` (section 5).
- Do not run `--test`, which is refused, and do not run any test-split scenario outside `--final`.
- Do not run `python -m eval.run --dev --client mock`: it overwrites the real dev results with mock ones.
- Do not edit `eval/exclusions.json`, `docs/RESULTS_READING_RULE.md`, `docs/SCORING_SPEC.md` or any frozen file after the freeze.
- Do not switch models or add a fallback if the model fails.
- Do not overwrite a review pack that has been given out. Write a new file name and append to
  `C:\codered\review-pack\SUPERSESSION_LOG.md` (DECISIONS E29).
- Do not delete or rewrite lines in `results/attempts.log` or `eval/final_runs.log`.
- Do not print, log or commit the API key.
