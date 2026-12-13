# Larger-environment scaling test (mock client only)

**What this is:** a test of how the investigator's **input size, estimated prompt size and processing time** grow
when the system has more services and more log lines.

**What this is not:**
- **It does not measure diagnosis accuracy.** The mock client returns a canned answer, and that answer is not
  looked at.
- **No model call was made.** No network was used and no API key was read for use.

Script: `tools/larger_env_test.py`. Run it with `python tools/larger_env_test.py`. It takes under a minute and
uses the median of 3 repeats.

## Setup

- **Synthetic telemetry**, written to a temporary folder outside the repository and deleted after the run:
  - a tree of N services with fan-out 3;
  - 6 requests per second for 90 s, each taking a random path, with half of them going through the faulty branch;
  - one error fault in the deepest leaf service from 30 s, with errors travelling back up the caller chain;
  - the same seven metrics as the real services, every 5 s;
  - "log volume ×k" means k INFO lines per service per request hop.
- **Pipeline**: the unchanged stages, from loading the telemetry to building the evidence bundle, then
  `investigate()` end to end with `MockClient`.
- **Machine**: one Windows 11 laptop, Python 3.12. Times are wall-clock and will differ on other machines.
- **How prompt tokens are estimated**: characters ÷ 4, the pipeline's own `estimate_tokens` rule. It is applied to
  the exact text of the first model call: system prompt + user message + response schema.
- **Calibration**:
  - For the real dev incident S06-7, this estimate gives **4,183** tokens. Gemini recorded **5,448** input tokens
    for that call, so the real count was **about 1.3× the estimate** on that one call.
  - The 1.3× is from one call only.
  - Raw-telemetry estimates are probably further off: `results/summary.md` notes that the 4-characters rule was
    about half the real count for raw-telemetry prompts.

## Results (13 Dec 2026, run of `tools/larger_env_test.py`)

| Services | Log volume | Log lines | Metric lines | Span lines | Input (MB) | Raw telemetry, est. tokens | Evidence bundle, est. tokens (compact) | First-call prompt, est. tokens | of which schema | Evidence items dropped by the cap | Load (s) | End to end with mock (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | ×1 | 1,863 | 558 | 1,455 | 0.70 | 173,792 | 2,099 | 4,036 | 480 | 0 | 0.07 | 0.09 |
| 10 | ×1 | 1,823 | 1,152 | 1,529 | 0.75 | 188,003 | 2,342 | 4,360 | 521 | 0 | 0.08 | 0.09 |
| 25 | ×1 | 2,378 | 2,862 | 2,014 | 1.11 | 276,259 | 3,283 | 5,591 | 645 | 0 | 0.10 | 0.13 |
| 50 | ×1 | 2,943 | 5,688 | 2,468 | 1.55 | 388,048 | 4,637 | 7,382 | 851 | 0 | 0.15 | 0.25 |
| 100 | ×1 | 3,128 | 11,412 | 2,638 | 2.12 | 530,502 | 5,996 | 9,386 | 1,263 | 24 | 0.20 | 0.33 |
| 200 | ×1 | 3,567 | 22,788 | 3,057 | 3.28 | 821,035 | 5,992 | 10,307 | 2,088 | 156 | 0.35 | 0.63 |
| 25 | ×4 | 8,464 | 2,862 | 2,019 | 2.22 | 554,970 | 3,262 | 5,565 | 645 | 0 | 0.29 | 0.30 |
| 25 | ×16 | 32,536 | 2,862 | 2,012 | 6.62 | 1,655,023 | 3,289 | 5,597 | 645 | 0 | 0.81 | 1.28 |
| 100 | ×4 | 10,997 | 11,412 | 2,643 | 3.56 | 890,125 | 6,000 | 9,389 | 1,263 | 24 | 0.38 | 0.59 |

## What the numbers say

1. **More log lines, same services.** Take 25 services, from ×1 to ×16 log volume:
   - Raw telemetry grows about 6× (276k to 1.66M estimated tokens).
   - **The prompt stays flat** at about 5,600 estimated tokens.
   - Processing time grows roughly with input size: 0.13 s to 1.28 s end to end, mostly loading.
2. **More services.** From 5 to 200 services:
   - **The prompt grows about 2.5×**, from 4,036 to 10,307 estimated tokens, or roughly 5,200 to 13,400 with the
     1.3× calibration.
   - The evidence bundle grows until it reaches its **6,000-token cap at about 100 services**.
   - The rest of the growth comes from parts the cap does not cover:
     - the response schema lists every service name, growing from 480 to 2,088 tokens;
     - the topology section grows;
     - the bundle is sent pretty-printed, which is longer than the compact form the cap measures.
3. **The cap drops evidence.**
   - At 100 services, 24 evidence items were dropped; at 200 services, 156.
   - Whether this hurts diagnoses is **not measured here**.
   - This is a known risk for large systems: a real deployment would need per-service filtering, for example only
     services on the alert's call path.
4. **Processing time** (excluding the model call) stayed below 1.3 s in every case on this laptop. In real use the
   model call (about 5 s per incident in the final run) and the telemetry query would dominate.

## Limits

- **Synthetic data only**: one fault, a clean tree topology, clean JSON, and one 90-second window. Real systems
  have overlapping faults, noisy and mixed-format logs, sampling and gaps.
- **No accuracy, no model latency, no cost in USD.** Token counts are estimates.
- **One machine, 3 repeats.**
