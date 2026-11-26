# Superseded results (kept unchanged)

Result files replaced by a re-attempt under docs/DECISIONS.md E19: an API failure caused by our own rate
limiter before the freeze is re-attempted once after the fix. The original file is kept here byte for byte,
and the original attempt stays in results/attempts.log. These files are not read by the report builder.

| File | Scenario / method | Original outcome | Replaced by |
|---|---|---|---|
| dev/B/inc-18a56a86f7.json | S02 / B | api_failure: HTTP 429, free-tier input tokens per minute (250,000) exceeded, retries exhausted | results/dev/B/inc-18a56a86f7.json (re-attempt after token-aware spacing, E18) |
