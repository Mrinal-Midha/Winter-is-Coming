# Smoke evidence package: S01

**THIS IS A SMOKE TEST, NOT EVIDENCE OF HIGHER ACCURACY. One or two scenarios, one run each, show that the plumbing works end to end; accuracy claims come only from the frozen final evaluation with n stated.**


| Path | What it is |
|---|---|
| input/telemetry/*.jsonl, input/topology.json | the exact telemetry and topology given to B and C |
| input/hashes.json | SHA-256 of what B and C received (identical) |
| B/prompts/B-1.json, B/response.txt | B's exact prompt (prompt-log record) and raw response |
| B/truncation.json | records offered / included / dropped for B |
| C/evidence_bundle.json, C/hypotheses.json, C/verifier_report.json | C's bundle, hypotheses, verifier |
| C/prompts/, C/llm_calls.json | every C call (prompt, tokens, latency, retries) |
| A/, R/ | the reference methods' results (only when they were run) |
| attempts.jsonl | every attempt of this smoke run from results/attempts.log, failed ones included |
| eids_resolved.json | every cited eid, resolved against the telemetry (or marked unresolved) |
| ground_truth.json | the scenario file without evaluator_only |
| score.json | the scorer's verdict and reason per method |
| run_info.json | model, config (no key), calls, tokens, latency, retries, 429s, cost, git commit |

## Correction note (added 2026-11-27, after the run; recorded values left unchanged)

`run_info.json` records `"dirty": true`. That flag is a false positive caused by a harness bug, fixed in the
next commit (`eval/common.py`, `changed_path`). At run time the only modified tracked file was
`results/attempts.log`, the append-only log the dirty check is meant to ignore (verified with
`git status --porcelain --untracked-files=no`). The code that ran is exactly commit
8c356760c6fa. The run was not repeated and no recorded value was edited.
