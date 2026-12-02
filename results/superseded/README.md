# Superseded results (kept unchanged)

Result files replaced by a re-attempt under docs/DECISIONS.md E19: an API failure caused by our own rate
limiter before the freeze is re-attempted once after the fix. The original file is kept here byte for byte,
and the original attempt stays in results/attempts.log. These files are not read by the report builder.

| File | Scenario / method | Original outcome | Replaced by |
|---|---|---|---|
| dev/B/inc-18a56a86f7.json | S02 / B | api_failure: HTTP 429, free-tier input tokens per minute (250,000) exceeded, retries exhausted | results/dev/B/inc-18a56a86f7.json (re-attempt after token-aware spacing, E18) |
| dev/B+/inc-77ad345433.json | S07 / B+ | ok, repair accepted (contract v1: top answer unchanged) | results/dev/B+/inc-77ad345433.json (re-derived under bplus-contract-v2, E27; no model call) |
| dev/B+/inc-86938e2882.json | S09 / B+ | ok, repair accepted (contract v1: top answer unchanged) | results/dev/B+/inc-86938e2882.json (re-derived under bplus-contract-v2, E27; no model call) |
| dev/B+/inc-e2ed033b05.json | S04 / B+ | ok, repair accepted (contract v1: top answer unchanged) | results/dev/B+/inc-e2ed033b05.json (re-derived under bplus-contract-v2, E27; no model call) |
| dev/B+/bplus-contract-v2/inc-77ad345433.json | S07 / B+ | invalid_output, rejected_outside_evidence_changed (strict contract v2, E27: recorded variant) | results/dev/B+/inc-77ad345433.json (re-derived under bplus-contract-v3, E28; no model call) |
| dev/B+/bplus-contract-v2/inc-86938e2882.json | S09 / B+ | invalid_output, rejected_outside_evidence_changed (strict contract v2, E27: recorded variant) | results/dev/B+/inc-86938e2882.json (re-derived under bplus-contract-v3, E28; no model call) |
| dev/B+/bplus-contract-v2/inc-e2ed033b05.json | S04 / B+ | invalid_output, rejected_outside_evidence_changed (strict contract v2, E27: recorded variant) | results/dev/B+/inc-e2ed033b05.json (re-derived under bplus-contract-v3, E28; no model call) |

## Dev run of 2026-11-26/27, superseded by the dev re-run under the current prompts (run/dev-v3, DECISIONS E38)

Moved with `git mv` before the re-run (byte for byte; the move refused to overwrite any existing file). The
report builder does not read this folder.

| Folder | What | Prompt / contract | Code commit in the records |
|---|---|---|---|
| dev/A/ab-v1/ | A, 10 results | ab-v1 | ca11de7 |
| dev/B/ab-v1/ | B, 10 results (S02 is the E19 re-attempt) | ab-v1 | ca11de7; S02 a895fcd |
| dev/B+/bplus-repair-v1-contract-v3/ | B+, 10 results, re-derived under contract v3 (E28) | bplus-repair-v1, bplus-contract-v3 | 38a8974 |
| dev/C/c-v1/, dev/C0/c-v1/ | C and C0, 10 results each | c-v1 | ca11de7 |
| dev/R/run-ca11de7/, dev/ABSTAIN/run-ca11de7/ | R and always-abstain, 10 results each (no prompt) | none | ca11de7 |
| prompt_log/dev-2026-11-27/ | every prompt of that run as sent | | |
| dev_report/2026-11-27/ | summary.md, per_scenario.csv, scores_dev.json, supports_sample.csv | | |

The C "Change T" re-run results are not here: they stay on branch rerun/c1-span-onset (commit 2861cad).
