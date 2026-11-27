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
