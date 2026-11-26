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
