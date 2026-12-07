# Evaluation summary (FINAL)

## Run history

- **This final run was interrupted and resumed** (1 resume(s); DECISIONS E30). It started at 2026-12-07T12:05:41Z.
- Resumed at 2026-12-07T12:53:56Z (same freeze tag `eval-freeze`, manifest and code commit as at the start): 63 pair(s) with a recorded attempt were not attempted again; 90 pair(s) never attempted before were run; 1 pair(s) cut off mid-attempt: A on inc-eac16ce2cf.
- A pair cut off mid-attempt is never re-attempted; unless its result file had been written, it is recorded as an `interrupted` failure, which counts wrong and stays in n.

## Sensitivity: interrupted pairs excluded (not the headline; DECISIONS E32)

1 (incident, method) pair(s) were cut off by an interruption and are counted wrong in the headline. Here every incident on which either method of a comparison was cut off is dropped from that comparison.

| Split | Comparison | n | Other correct | C correct | b | c | Exact McNemar p | Conclusion |
|---|---|---|---|---|---|---|---|---|
| test | B vs C, interrupted pairs excluded (0 incident(s) dropped) | 8 | 4/8 | 5/8 | 1 | 2 | 1.000 | superiority was not established on this small benchmark |
| test | A vs C, interrupted pairs excluded (1 incident(s) dropped) | 8 | 6/8 | 5/8 | 3 | 2 | 1.000 | superiority was not established on this small benchmark |
| test | B+ vs C, interrupted pairs excluded (0 incident(s) dropped) | 8 | 5/8 | 5/8 | 2 | 2 | 1.000 | superiority was not established on this small benchmark |
| test | C0 vs C, interrupted pairs excluded (0 incident(s) dropped) | 8 | 5/8 | 5/8 | 0 | 0 | 1.000 | superiority was not established on this small benchmark |
| dev | B vs C, interrupted pairs excluded (0 incident(s) dropped) | 8 | 4/8 | 5/8 | 0 | 1 | 1.000 | superiority was not established on this small benchmark |
| dev | A vs C, interrupted pairs excluded (1 incident(s) dropped) | 8 | 6/8 | 5/8 | 1 | 0 | 1.000 | superiority was not established on this small benchmark |
| dev | B+ vs C, interrupted pairs excluded (0 incident(s) dropped) | 8 | 5/8 | 5/8 | 1 | 1 | 1.000 | superiority was not established on this small benchmark |
| dev | C0 vs C, interrupted pairs excluded (0 incident(s) dropped) | 8 | 5/8 | 5/8 | 0 | 0 | 1.000 | superiority was not established on this small benchmark |

- Results: `results/final/` (154 scored results). Model: `gemini-3.5-flash-lite`. Client: real Gemini only (mock and fixture results are refused).
- Commit(s) that produced the results: 11f569b2f255.
- Scoring: docs/SCORING_SPEC.md v1.1 (`eval/scoring/scorer.py`). Every percentage shows k/n and a 95% Wilson interval for that method alone; such intervals are never used to compare methods (that is done only by the paired tests). API failures and investigation failures both stay in every denominator.
- Ambiguous and insufficient scenarios are few, so their figures are raw counts only and exploratory.
- Per-scenario rows, including every miss and the scorer's reason: `results/per_scenario.csv`.

## dev split (development figures, not the headline)

Scenarios: diagnosable n=8, ambiguous n=1, insufficient n=1

### Exact match on (component, mechanism), diagnosable scenarios (development figures, not the headline)

| Method | Exact match, original denominator (single-method 95% interval; not for comparing methods) | Exact match, audited denominator (after exclusions) | Role |
|---|---|---|---|
| B | 4/8 = 50.0% [95% CI 21.5-78.5] | 4/8 = 50.0% [95% CI 21.5-78.5] | baseline (headline comparison) |
| C | 5/8 = 62.5% [95% CI 30.6-86.3] | 5/8 = 62.5% [95% CI 30.6-86.3] | our pipeline (headline comparison) |
| A | 6/8 = 75.0% [95% CI 40.9-92.9] | 6/8 = 75.0% [95% CI 40.9-92.9] | reference (raw logs only) |
| B+ | 5/8 = 62.5% [95% CI 30.6-86.3] | 5/8 = 62.5% [95% CI 30.6-86.3] | B plus one bounded evidence repair (added 2026-11-27 after inspecting dev failures; DECISIONS E21, E27, E28) |
| C0 | 5/8 = 62.5% [95% CI 30.6-86.3] | 5/8 = 62.5% [95% CI 30.6-86.3] | ablation: C's first output before verification (same investigation as C) |
| R | component localization only: 2/8 = 25.0% [95% CI 7.1-59.1] | component localization only: 2/8 = 25.0% [95% CI 7.1-59.1] | no-LLM most-errors rule; excluded from the exact-match headline |
| always-abstain | 0/8 = 0.0% [95% CI 0.0-32.4] | 0/8 = 0.0% [95% CI 0.0-32.4] | reference |

### Exclusions (RESULTS_READING_RULE 9.3)

Excluded scenarios (original scenario id and reason; decided from telemetry and ground-truth validity only, applied equally to every method): none.


### Original vs audited denominator (RESULTS_READING_RULE 9.2; development figures, not the headline)

| Comparison | Denominator | n | Other correct | C correct | b (only other) | c (only C) | Paired difference | Exact McNemar p | Conclusion |
|---|---|---|---|---|---|---|---|---|---|
| B vs C (headline) | original | 8 | 4/8 | 5/8 | 0 | 1 | +12.5 points | 1.000 | superiority was not established on this small benchmark |
| B vs C (headline) | audited | 8 | 4/8 | 5/8 | 0 | 1 | +12.5 points | 1.000 | superiority was not established on this small benchmark |
| A vs C | original | 8 | 6/8 | 5/8 | 1 | 0 | -12.5 points | 1.000 | superiority was not established on this small benchmark |
| A vs C | audited | 8 | 6/8 | 5/8 | 1 | 0 | -12.5 points | 1.000 | superiority was not established on this small benchmark |
| B+ vs C | original | 8 | 5/8 | 5/8 | 1 | 1 | +0.0 points | 1.000 | superiority was not established on this small benchmark |
| B+ vs C | audited | 8 | 5/8 | 5/8 | 1 | 1 | +0.0 points | 1.000 | superiority was not established on this small benchmark |
| C0 vs C | original | 8 | 5/8 | 5/8 | 0 | 0 | +0.0 points | 1.000 | superiority was not established on this small benchmark |
| C0 vs C | audited | 8 | 5/8 | 5/8 | 0 | 0 | +0.0 points | 1.000 | superiority was not established on this small benchmark |

### Paired comparisons: exact component + mechanism match, diagnosable scenarios (development figures; the headline is the test split of the logged final run)

All methods ran on the same incidents, so every comparison is paired, incident by incident. Every attempted result is in n: a failure (API error, 503 or timeout after retries, parse failure, invalid or unverifiable output) counts as wrong. An incident is left out of a pair only if one method was never attempted on it, and every such incident is listed below with the reason. b = only the other method right, c = only C right; paired difference = (c - b) / n; p = two-sided exact McNemar on b and c (p = 1 when b + c = 0). Differences between methods are judged ONLY here, never by comparing intervals.

Wording rule: unless the paired test establishes a difference (p < 0.05), the result is reported as "superiority was not established on this small benchmark".

#### B vs C (headline comparison; development figures)

B correct: 4/8. C correct: 5/8. Failures counted as wrong (in n): B 3, C 0.

| | C right | C wrong |
|---|---|---|
| **B right** | both right: 4 | only B: 0 |
| **B wrong** | only C: 1 | both wrong: 3 |

b (only B) = 0, c (only C) = 1, n = 8. Paired difference (C minus B) = (c - b) / n = +12.5 points. Exact McNemar p = 1.000.

Conclusion: superiority was not established on this small benchmark.

Excluded incidents (never attempted by one of the two methods): none.

#### A vs C (development figures)

A correct: 6/8. C correct: 5/8. Failures counted as wrong (in n): A 0, C 0.

| | C right | C wrong |
|---|---|---|
| **A right** | both right: 5 | only A: 1 |
| **A wrong** | only C: 0 | both wrong: 2 |

b (only A) = 1, c (only C) = 0, n = 8. Paired difference (C minus A) = (c - b) / n = -12.5 points. Exact McNemar p = 1.000.

Conclusion: superiority was not established on this small benchmark.

Excluded incidents (never attempted by one of the two methods): none.

#### B+ vs C (development figures)

B+ correct: 5/8. C correct: 5/8. Failures counted as wrong (in n): B+ 2, C 0.

| | C right | C wrong |
|---|---|---|
| **B+ right** | both right: 4 | only B+: 1 |
| **B+ wrong** | only C: 1 | both wrong: 2 |

b (only B+) = 1, c (only C) = 1, n = 8. Paired difference (C minus B+) = (c - b) / n = +0.0 points. Exact McNemar p = 1.000.

Conclusion: superiority was not established on this small benchmark.

Excluded incidents (never attempted by one of the two methods): none.

#### C0 vs C (development figures)

C0 correct: 5/8. C correct: 5/8. Failures counted as wrong (in n): C0 0, C 0.

| | C right | C wrong |
|---|---|---|
| **C0 right** | both right: 5 | only C0: 0 |
| **C0 wrong** | only C: 0 | both wrong: 3 |

b (only C0) = 0, c (only C) = 0, n = 8. Paired difference (C minus C0) = (c - b) / n = +0.0 points. Exact McNemar p = 1.000.

Conclusion: superiority was not established on this small benchmark.

Excluded incidents (never attempted by one of the two methods): none.

### Statistical limit (RESULTS_READING_RULE 9.4)

- original denominator, n = 8 diagnosable scenarios: the smallest split of discordant pairs that can reach p < 0.05 is 6 vs 0 (p = 0.0312; 5 vs 0 gives p = 0.0625).
- audited denominator, n = 8 diagnosable scenarios: the smallest split of discordant pairs that can reach p < 0.05 is 6 vs 0 (p = 0.0312; 5 vs 0 gives p = 0.0625).
- Exclusions reduce power. The exclusion criteria are never adjusted to preserve significance.

### Per class (correct under SCORING_SPEC section 2)

| Method | Diagnosable (single-method interval) | Ambiguous (exploratory, raw counts) | Insufficient (exploratory, raw counts) |
|---|---|---|---|
| B | 4/8 = 50.0% [95% CI 21.5-78.5] | 0/1 | 0/1 |
| C | 5/8 = 62.5% [95% CI 30.6-86.3] | 0/1 | 1/1 |
| A | 6/8 = 75.0% [95% CI 40.9-92.9] | 0/1 | 0/1 |
| B+ | 5/8 = 62.5% [95% CI 30.6-86.3] | 0/1 | 0/1 |
| C0 | 5/8 = 62.5% [95% CI 30.6-86.3] | 0/1 | 0/1 |
| R | 0/8 = 0.0% [95% CI 0.0-32.4] | 0/1 | 0/1 |
| ABSTAIN | 0/8 = 0.0% [95% CI 0.0-32.4] | 0/1 | 1/1 |

### Diagnosable: secondary figures (never the headline)

| Method | Component only | Mechanism only | Top-3 component (weak: 3 of 5 services) | Affected F1 (mean over answered) | Unnecessary abstain |
|---|---|---|---|---|---|
| B | 4/8 = 50.0% [95% CI 21.5-78.5] | 4/8 = 50.0% [95% CI 21.5-78.5] | 5/8 = 62.5% [95% CI 30.6-86.3] | 0.905 (n=5) | 0/8 = 0.0% [95% CI 0.0-32.4] |
| C | 7/8 = 87.5% [95% CI 52.9-97.8] | 5/8 = 62.5% [95% CI 30.6-86.3] | 7/8 = 87.5% [95% CI 52.9-97.8] | 0.923 (n=8) | 0/8 = 0.0% [95% CI 0.0-32.4] |
| A | 6/8 = 75.0% [95% CI 40.9-92.9] | 6/8 = 75.0% [95% CI 40.9-92.9] | 6/8 = 75.0% [95% CI 40.9-92.9] | 0.877 (n=8) | 0/8 = 0.0% [95% CI 0.0-32.4] |
| B+ | 5/8 = 62.5% [95% CI 30.6-86.3] | 5/8 = 62.5% [95% CI 30.6-86.3] | 6/8 = 75.0% [95% CI 40.9-92.9] | 0.921 (n=6) | 0/8 = 0.0% [95% CI 0.0-32.4] |
| C0 | 7/8 = 87.5% [95% CI 52.9-97.8] | 5/8 = 62.5% [95% CI 30.6-86.3] | 7/8 = 87.5% [95% CI 52.9-97.8] | 0.923 (n=8) | 0/8 = 0.0% [95% CI 0.0-32.4] |
| R | 2/8 = 25.0% [95% CI 7.1-59.1] | 0/8 = 0.0% [95% CI 0.0-32.4] | 2/8 = 25.0% [95% CI 7.1-59.1] | 0.000 (n=8) | 0/8 = 0.0% [95% CI 0.0-32.4] |
| ABSTAIN | 0/8 = 0.0% [95% CI 0.0-32.4] | 0/8 = 0.0% [95% CI 0.0-32.4] | 0/8 = 0.0% [95% CI 0.0-32.4] | n=0 | 8/8 = 100.0% [95% CI 67.6-100.0] |

### Ambiguous and insufficient: abstention and secondary diagnostics (exploratory, raw counts only)

| Method | Ambiguous: abstained | Ambiguous: true cause among hypotheses (secondary only) | Insufficient: abstained |
|---|---|---|---|
| B | 0/1 | 1/1 | 0/1 |
| C | 0/1 | 1/1 | 1/1 |
| A | 0/1 | 1/1 | 0/1 |
| B+ | 0/1 | 1/1 | 0/1 |
| C0 | 0/1 | 1/1 | 0/1 |
| R | 0/1 | 0/1 | 0/1 |
| ABSTAIN | 1/1 | 0/1 | 1/1 |

### Coverage, abstention and failures (all scenarios of this split)

| Method | Coverage (answered) | Accuracy on answered | correct_abstain (ambiguous+insufficient; exploratory, raw counts) | unnecessary_abstain (diagnosable) | API failures | Investigation failures (incl. invalid output) |
|---|---|---|---|---|---|---|
| B | 7/10 = 70.0% [95% CI 39.7-89.2] | 4/7 = 57.1% [95% CI 25.0-84.2] | 0/2 | 0/8 = 0.0% [95% CI 0.0-32.4] | 0 of 10 | 6 of 10 (3 invalid output) |
| C | 9/10 = 90.0% [95% CI 59.6-98.2] | 5/9 = 55.6% [95% CI 26.7-81.1] | 1/2 | 0/8 = 0.0% [95% CI 0.0-32.4] | 0 of 10 | 4 of 10 (0 invalid output) |
| A | 9/10 = 90.0% [95% CI 59.6-98.2] | 6/9 = 66.7% [95% CI 35.4-87.9] | 0/2 | 0/8 = 0.0% [95% CI 0.0-32.4] | 0 of 10 | 4 of 10 (1 invalid output) |
| B+ | 8/10 = 80.0% [95% CI 49.0-94.3] | 5/8 = 62.5% [95% CI 30.6-86.3] | 0/2 | 0/8 = 0.0% [95% CI 0.0-32.4] | 0 of 10 | 5 of 10 (2 invalid output) |
| C0 | 10/10 = 100.0% [95% CI 72.2-100.0] | 5/10 = 50.0% [95% CI 23.7-76.3] | 0/2 | 0/8 = 0.0% [95% CI 0.0-32.4] | 0 of 10 | 5 of 10 (0 invalid output) |
| R | 10/10 = 100.0% [95% CI 72.2-100.0] | 0/10 = 0.0% [95% CI 0.0-27.8] | 0/2 | 0/8 = 0.0% [95% CI 0.0-32.4] | 0 of 10 | 10 of 10 (0 invalid output) |
| ABSTAIN | 0/10 = 0.0% [95% CI 0.0-27.8] | n=0 (no data) | 2/2 | 8/8 = 100.0% [95% CI 67.6-100.0] | 0 of 10 | 9 of 10 (0 invalid output) |

### Evidence integrity (automatic `resolves` only; `supports` is the manual sample)

| Method | Cited eids that resolve | Outputs with an unresolved eid (integrity violation) |
|---|---|---|
| B | 81/97 = 83.5% [95% CI 74.9-89.6] | 4/10 = 40.0% [95% CI 16.8-68.7] |
| C | 84/84 = 100.0% [95% CI 95.6-100.0] | 0/10 = 0.0% [95% CI 0.0-27.8] |
| A | 77/77 = 100.0% [95% CI 95.2-100.0] | 0/9 = 0.0% [95% CI 0.0-29.9] |
| B+ | 84/97 = 86.6% [95% CI 78.4-92.0] | 4/10 = 40.0% [95% CI 16.8-68.7] |
| C0 | 84/84 = 100.0% [95% CI 95.6-100.0] | 0/10 = 0.0% [95% CI 0.0-27.8] |
| R | 30/30 = 100.0% [95% CI 88.6-100.0] | 0/10 = 0.0% [95% CI 0.0-27.8] |
| ABSTAIN | n=0 (no data) | n=0 (no data) |

### Per pattern (correct / n)

| Method | P1 | P2 | P3 | P4 |
|---|---|---|---|---|
| B | 1/2 | 2/4 | 1/2 | 0/2 |
| C | 2/2 | 3/4 | 1/2 | 0/2 |
| A | 2/2 | 3/4 | 1/2 | 0/2 |
| B+ | 1/2 | 3/4 | 1/2 | 0/2 |
| C0 | 2/2 | 2/4 | 1/2 | 0/2 |
| R | 0/2 | 0/4 | 0/2 | 0/2 |
| ABSTAIN | 0/2 | 1/4 | 0/2 | 0/2 |
### End-to-end cost per method (totals over the incidents of this split)

Latency is the model-call time of every call the method made, including C's repair calls, HTTP retries and their backoff waits. It excludes the time spent waiting on the shared rate limiter (`spacing_wait_s`), which is shown in its own column. Calls that failed after their retries have no latency recorded; they still appear in the call count.

| Method | Incidents | Calls | Input tokens | Output tokens | Latency (s) | Latency per incident (s) | Cost (USD) | Rate-limiter wait (s, not in latency) |
|---|---|---|---|---|---|---|---|---|
| A | 10 | 9 | 268278 | 4645 | 214.0 | 21.40 | 0.0000 | 522.6 |
| B | 10 | 10 | 972851 | 6105 | 87.5 | 8.75 | 0.0000 | 796.9 |
| B+ | 10 | 13 | 1288910 | 7856 | 121.9 | 12.19 | 0.0000 | 1215.3 |
| C0 | 10 | 10 | 62527 | 5622 | 79.8 | 7.98 | 0.0000 | 140.6 |
| C | 10 | 10 | 62527 | 5622 | 79.8 | 7.98 | 0.0000 | 140.6 |
| **B+ over B (B+'s repair calls only)** | 10 | 3 | 316059 | 1751 | 34.3 | 3.43 | 0.0000 | 418.4 |
| **C over B (incremental: C's extra cost over B)** | 10 | 0 | -910324 | -483 | -7.7 | -0.77 | 0.0000 | -656.3 |
| **C over C0 (incremental overhead of verification)** | 10 | 0 | 0 | 0 | 0.0 | 0.00 | 0.0000 | 0.0 |

C0 is C's first call from the same investigation, so C0's row is part of C's row, and the overhead row is exactly what verification added (repair calls; the verifier and gates themselves make no model call). Its rate-limiter wait is that of the repair calls.

### Secondary observations, B vs C (observed on this benchmark; not proven general superiority)

- Outputs with a non-resolving citation (integrity violations): B 4/10, C 0/10. C had the lower rate on this figure.
- Correct abstention on ambiguous + insufficient (exploratory, raw counts): B 0/2, C 1/2. C was better on this figure.
- Calls, end to end: B 10, C 10 (the same).
- Input tokens, end to end: B 972851, C 62527. C was better on this figure.
- Output tokens, end to end: B 6105, C 5622. C was better on this figure.
- Latency (s), end to end: B 87.5, C 79.8. C was better on this figure.
- Cost (USD), end to end: B 0.0000, C 0.0000 (the same).


### Cost (all calls, including C's repair calls and every HTTP retry)

| Method | Calls | Input tokens | Output tokens | Latency (s) | Cost (USD, price config) | HTTP retries | HTTP 429s | Calls per incident |
|---|---|---|---|---|---|---|---|---|
| B | 10 | 972851 | 6105 | 87.5 | 0.0000 | 8 | 0 | 1.00 |
| C | 10 | 62527 | 5622 | 79.8 | 0.0000 | 7 | 0 | 1.00 |
| A | 9 | 268278 | 4645 | 214.0 | 0.0000 | 17 | 0 | 0.90 |
| B+ | 13 | 1288910 | 7856 | 121.9 | 0.0000 | 12 | 0 | 1.30 |
| C0 | 10 | 62527 | 5622 | 79.8 | 0.0000 | 7 | 0 | 1.00 |
| R | 0 | 0 | 0 | 0.0 | 0.0000 | 0 | 0 | 0.00 |
| ABSTAIN | 0 | 0 | 0 | 0.0 | 0.0000 | 0 | 0 | 0.00 |

C call cap per incident: 4. A/B prompt token cap: 120000 (counted at 4 characters per token, about half the real token count; real input tokens are in the cost tables). C0's row is C's first call, already counted in C's row: it is not an extra call.

### Truncated incidents (reported separately)

- none

## held-out scenarios (test split, final run): the headline

Scenarios: diagnosable n=8, ambiguous n=2, insufficient n=2

### Headline: exact match on (component, mechanism), diagnosable scenarios

| Method | Exact match, original denominator (single-method 95% interval; not for comparing methods) | Exact match, audited denominator (after exclusions) | Role |
|---|---|---|---|
| B | 4/8 = 50.0% [95% CI 21.5-78.5] | 4/6 = 66.7% [95% CI 30.0-90.3] | baseline (headline comparison) |
| C | 5/8 = 62.5% [95% CI 30.6-86.3] | 3/6 = 50.0% [95% CI 18.8-81.2] | our pipeline (headline comparison) |
| A | 6/8 = 75.0% [95% CI 40.9-92.9] | 5/6 = 83.3% [95% CI 43.6-97.0] | reference (raw logs only) |
| B+ | 5/8 = 62.5% [95% CI 30.6-86.3] | 5/6 = 83.3% [95% CI 43.6-97.0] | B plus one bounded evidence repair (added 2026-11-27 after inspecting dev failures; DECISIONS E21, E27, E28) |
| C0 | 5/8 = 62.5% [95% CI 30.6-86.3] | 3/6 = 50.0% [95% CI 18.8-81.2] | ablation: C's first output before verification (same investigation as C) |
| R | component localization only: 6/8 = 75.0% [95% CI 40.9-92.9] | component localization only: 6/6 = 100.0% [95% CI 61.0-100.0] | no-LLM most-errors rule; excluded from the exact-match headline |
| always-abstain | 0/8 = 0.0% [95% CI 0.0-32.4] | 0/6 = 0.0% [95% CI 0.0-39.0] | reference |

### Exclusions (RESULTS_READING_RULE 9.3)

Excluded scenarios (original scenario id and reason; decided from telemetry and ground-truth validity only, applied equally to every method): 

- S19: label_not_observable - defect 4 (decided by project lead (Mrinal), 2026-12-02)
- S15: label_not_observable - defect 4 (decided by project lead (Mrinal), 2026-12-02)

Results on the excluded scenarios (reported separately, not in the audited denominator):

| Scenario | Method | Status | Answer | Correct | Scorer reason |
|---|---|---|---|---|---|
| S15 | A | ok | db / resource_exhaustion | False | confident error: component 'db' != 'payments'; mechanism 'resource_exhaustion' != 'latency_injection' |
| S15 | ABSTAIN | ok | abstain | False | abstained on a diagnosable scenario (unnecessary abstain) |
| S15 | B | ok | inventory / error_injection | False | confident error: component 'inventory' != 'payments'; mechanism 'error_injection' != 'latency_injection' |
| S15 | B+ | ok | inventory / error_injection | False | confident error: component 'inventory' != 'payments'; mechanism 'error_injection' != 'latency_injection' |
| S15 | C | ok | payments / latency_injection | True | ok: component and mechanism both match |
| S15 | C0 | ok | payments / latency_injection | True | ok: component and mechanism both match |
| S15 | R | ok | inventory / None | False | mechanism is null (never an exact match); component 'inventory' vs truth 'payments' |
| S19 | A | ok | payments / latency_injection | True | ok: component and mechanism both match |
| S19 | ABSTAIN | ok | abstain | False | abstained on a diagnosable scenario (unnecessary abstain) |
| S19 | B | invalid_output | - | False | invalid output, no credit: schema: diagnosis: hypotheses[0]: malformed eids in supporting_eids: ['L:58', 'M:151']; diagnosis: hypotheses[1]: malformed eids in supporting_eids: ['M:183', 'M:185']; diagnosis: evidence[0] malformed eid 'L |
| S19 | B+ | invalid_output | - | False | invalid output, no credit: repair_rejected_outside_evidence_changed: repair changed fields outside the evidence list: ['hypotheses']; rejected, the invalid original stands |
| S19 | C | ok | payments / latency_injection | True | ok: component and mechanism both match |
| S19 | C0 | ok | payments / latency_injection | True | ok: component and mechanism both match |
| S19 | R | ok | gateway / None | False | mechanism is null (never an exact match); component 'gateway' vs truth 'payments' |

### Headline figures, original vs audited denominator (RESULTS_READING_RULE 9.2)

| Comparison | Denominator | n | Other correct | C correct | b (only other) | c (only C) | Paired difference | Exact McNemar p | Conclusion |
|---|---|---|---|---|---|---|---|---|---|
| B vs C (headline) | original | 8 | 4/8 | 5/8 | 1 | 2 | +12.5 points | 1.000 | superiority was not established on this small benchmark |
| B vs C (headline) | audited | 6 | 4/6 | 3/6 | 1 | 0 | -16.7 points | 1.000 | superiority was not established on this small benchmark |
| A vs C | original | 8 | 6/8 | 5/8 | 3 | 2 | -12.5 points | 1.000 | superiority was not established on this small benchmark |
| A vs C | audited | 6 | 5/6 | 3/6 | 3 | 1 | -33.3 points | 0.625 | superiority was not established on this small benchmark |
| B+ vs C | original | 8 | 5/8 | 5/8 | 2 | 2 | +0.0 points | 1.000 | superiority was not established on this small benchmark |
| B+ vs C | audited | 6 | 5/6 | 3/6 | 2 | 0 | -33.3 points | 0.500 | superiority was not established on this small benchmark |
| C0 vs C | original | 8 | 5/8 | 5/8 | 0 | 0 | +0.0 points | 1.000 | superiority was not established on this small benchmark |
| C0 vs C | audited | 6 | 3/6 | 3/6 | 0 | 0 | +0.0 points | 1.000 | superiority was not established on this small benchmark |

### Paired comparisons: exact component + mechanism match, diagnosable scenarios (headline (docs/RESULTS_READING_RULE.md))

All methods ran on the same incidents, so every comparison is paired, incident by incident. Every attempted result is in n: a failure (API error, 503 or timeout after retries, parse failure, invalid or unverifiable output) counts as wrong. An incident is left out of a pair only if one method was never attempted on it, and every such incident is listed below with the reason. b = only the other method right, c = only C right; paired difference = (c - b) / n; p = two-sided exact McNemar on b and c (p = 1 when b + c = 0). Differences between methods are judged ONLY here, never by comparing intervals.

Wording rule: unless the paired test establishes a difference (p < 0.05), the result is reported as "superiority was not established on this small benchmark".

#### B vs C (headline)

B correct: 4/8. C correct: 5/8. Failures counted as wrong (in n): B 3, C 1.

| | C right | C wrong |
|---|---|---|
| **B right** | both right: 3 | only B: 1 |
| **B wrong** | only C: 2 | both wrong: 2 |

b (only B) = 1, c (only C) = 2, n = 8. Paired difference (C minus B) = (c - b) / n = +12.5 points. Exact McNemar p = 1.000.

Conclusion: superiority was not established on this small benchmark.

Excluded incidents (never attempted by one of the two methods): none.

#### A vs C

A correct: 6/8. C correct: 5/8. Failures counted as wrong (in n): A 0, C 1.

| | C right | C wrong |
|---|---|---|
| **A right** | both right: 3 | only A: 3 |
| **A wrong** | only C: 2 | both wrong: 0 |

b (only A) = 3, c (only C) = 2, n = 8. Paired difference (C minus A) = (c - b) / n = -12.5 points. Exact McNemar p = 1.000.

Conclusion: superiority was not established on this small benchmark.

Excluded incidents (never attempted by one of the two methods): none.

#### B+ vs C

B+ correct: 5/8. C correct: 5/8. Failures counted as wrong (in n): B+ 2, C 1.

| | C right | C wrong |
|---|---|---|
| **B+ right** | both right: 3 | only B+: 2 |
| **B+ wrong** | only C: 2 | both wrong: 1 |

b (only B+) = 2, c (only C) = 2, n = 8. Paired difference (C minus B+) = (c - b) / n = +0.0 points. Exact McNemar p = 1.000.

Conclusion: superiority was not established on this small benchmark.

Excluded incidents (never attempted by one of the two methods): none.

#### C0 vs C

C0 correct: 5/8. C correct: 5/8. Failures counted as wrong (in n): C0 1, C 1.

| | C right | C wrong |
|---|---|---|
| **C0 right** | both right: 5 | only C0: 0 |
| **C0 wrong** | only C: 0 | both wrong: 3 |

b (only C0) = 0, c (only C) = 0, n = 8. Paired difference (C minus C0) = (c - b) / n = +0.0 points. Exact McNemar p = 1.000.

Conclusion: superiority was not established on this small benchmark.

Excluded incidents (never attempted by one of the two methods): none.

The full paired tables for the audited denominator:

### Paired comparisons: exact component + mechanism match, diagnosable scenarios (headline (docs/RESULTS_READING_RULE.md))

All methods ran on the same incidents, so every comparison is paired, incident by incident. Every attempted result is in n: a failure (API error, 503 or timeout after retries, parse failure, invalid or unverifiable output) counts as wrong. An incident is left out of a pair only if one method was never attempted on it, and every such incident is listed below with the reason. b = only the other method right, c = only C right; paired difference = (c - b) / n; p = two-sided exact McNemar on b and c (p = 1 when b + c = 0). Differences between methods are judged ONLY here, never by comparing intervals.

Wording rule: unless the paired test establishes a difference (p < 0.05), the result is reported as "superiority was not established on this small benchmark".

#### B vs C (headline)

B correct: 4/6. C correct: 3/6. Failures counted as wrong (in n): B 2, C 1.

| | C right | C wrong |
|---|---|---|
| **B right** | both right: 3 | only B: 1 |
| **B wrong** | only C: 0 | both wrong: 2 |

b (only B) = 1, c (only C) = 0, n = 6. Paired difference (C minus B) = (c - b) / n = -16.7 points. Exact McNemar p = 1.000.

Conclusion: superiority was not established on this small benchmark.

Excluded incidents (never attempted by one of the two methods): none.

#### A vs C

A correct: 5/6. C correct: 3/6. Failures counted as wrong (in n): A 0, C 1.

| | C right | C wrong |
|---|---|---|
| **A right** | both right: 2 | only A: 3 |
| **A wrong** | only C: 1 | both wrong: 0 |

b (only A) = 3, c (only C) = 1, n = 6. Paired difference (C minus A) = (c - b) / n = -33.3 points. Exact McNemar p = 0.625.

Conclusion: superiority was not established on this small benchmark.

Excluded incidents (never attempted by one of the two methods): none.

#### B+ vs C

B+ correct: 5/6. C correct: 3/6. Failures counted as wrong (in n): B+ 1, C 1.

| | C right | C wrong |
|---|---|---|
| **B+ right** | both right: 3 | only B+: 2 |
| **B+ wrong** | only C: 0 | both wrong: 1 |

b (only B+) = 2, c (only C) = 0, n = 6. Paired difference (C minus B+) = (c - b) / n = -33.3 points. Exact McNemar p = 0.500.

Conclusion: superiority was not established on this small benchmark.

Excluded incidents (never attempted by one of the two methods): none.

#### C0 vs C

C0 correct: 3/6. C correct: 3/6. Failures counted as wrong (in n): C0 1, C 1.

| | C right | C wrong |
|---|---|---|
| **C0 right** | both right: 3 | only C0: 0 |
| **C0 wrong** | only C: 0 | both wrong: 3 |

b (only C0) = 0, c (only C) = 0, n = 6. Paired difference (C minus C0) = (c - b) / n = +0.0 points. Exact McNemar p = 1.000.

Conclusion: superiority was not established on this small benchmark.

Excluded incidents (never attempted by one of the two methods): none.

### Statistical limit (RESULTS_READING_RULE 9.4)

- original denominator, n = 8 diagnosable scenarios: the smallest split of discordant pairs that can reach p < 0.05 is 6 vs 0 (p = 0.0312; 5 vs 0 gives p = 0.0625).
- audited denominator, n = 6 diagnosable scenarios: the smallest split of discordant pairs that can reach p < 0.05 is 6 vs 0 (p = 0.0312; 5 vs 0 gives p = 0.0625).
- Exclusions reduce power. The exclusion criteria are never adjusted to preserve significance.

### Per class (correct under SCORING_SPEC section 2)

| Method | Diagnosable (single-method interval) | Ambiguous (exploratory, raw counts) | Insufficient (exploratory, raw counts) |
|---|---|---|---|
| B | 4/8 = 50.0% [95% CI 21.5-78.5] | 0/2 | 0/2 |
| C | 5/8 = 62.5% [95% CI 30.6-86.3] | 0/2 | 2/2 |
| A | 6/8 = 75.0% [95% CI 40.9-92.9] | 0/2 | 0/2 |
| B+ | 5/8 = 62.5% [95% CI 30.6-86.3] | 0/2 | 0/2 |
| C0 | 5/8 = 62.5% [95% CI 30.6-86.3] | 0/2 | 1/2 |
| R | 0/8 = 0.0% [95% CI 0.0-32.4] | 0/2 | 0/2 |
| ABSTAIN | 0/8 = 0.0% [95% CI 0.0-32.4] | 0/2 | 2/2 |

### Diagnosable: secondary figures (never the headline)

| Method | Component only | Mechanism only | Top-3 component (weak: 3 of 5 services) | Affected F1 (mean over answered) | Unnecessary abstain |
|---|---|---|---|---|---|
| B | 4/8 = 50.0% [95% CI 21.5-78.5] | 4/8 = 50.0% [95% CI 21.5-78.5] | 5/8 = 62.5% [95% CI 30.6-86.3] | 0.960 (n=5) | 0/8 = 0.0% [95% CI 0.0-32.4] |
| C | 7/8 = 87.5% [95% CI 52.9-97.8] | 5/8 = 62.5% [95% CI 30.6-86.3] | 7/8 = 87.5% [95% CI 52.9-97.8] | 0.980 (n=7) | 0/8 = 0.0% [95% CI 0.0-32.4] |
| A | 7/8 = 87.5% [95% CI 52.9-97.8] | 6/8 = 75.0% [95% CI 40.9-92.9] | 7/8 = 87.5% [95% CI 52.9-97.8] | 0.915 (n=8) | 0/8 = 0.0% [95% CI 0.0-32.4] |
| B+ | 5/8 = 62.5% [95% CI 30.6-86.3] | 5/8 = 62.5% [95% CI 30.6-86.3] | 6/8 = 75.0% [95% CI 40.9-92.9] | 0.943 (n=6) | 0/8 = 0.0% [95% CI 0.0-32.4] |
| C0 | 7/8 = 87.5% [95% CI 52.9-97.8] | 5/8 = 62.5% [95% CI 30.6-86.3] | 7/8 = 87.5% [95% CI 52.9-97.8] | 0.980 (n=7) | 0/8 = 0.0% [95% CI 0.0-32.4] |
| R | 6/8 = 75.0% [95% CI 40.9-92.9] | 0/8 = 0.0% [95% CI 0.0-32.4] | 6/8 = 75.0% [95% CI 40.9-92.9] | 0.000 (n=8) | 0/8 = 0.0% [95% CI 0.0-32.4] |
| ABSTAIN | 0/8 = 0.0% [95% CI 0.0-32.4] | 0/8 = 0.0% [95% CI 0.0-32.4] | 0/8 = 0.0% [95% CI 0.0-32.4] | n=0 | 8/8 = 100.0% [95% CI 67.6-100.0] |

### Ambiguous and insufficient: abstention and secondary diagnostics (exploratory, raw counts only)

| Method | Ambiguous: abstained | Ambiguous: true cause among hypotheses (secondary only) | Insufficient: abstained |
|---|---|---|---|
| B | 0/2 | 1/2 | 0/2 |
| C | 0/2 | 1/2 | 2/2 |
| A | 0/2 | 2/2 | 0/2 |
| B+ | 0/2 | 1/2 | 0/2 |
| C0 | 0/2 | 1/2 | 1/2 |
| R | 0/2 | 0/2 | 0/2 |
| ABSTAIN | 2/2 | 0/2 | 2/2 |

### Coverage, abstention and failures (all scenarios of this split)

| Method | Coverage (answered) | Accuracy on answered | correct_abstain (ambiguous+insufficient; exploratory, raw counts) | unnecessary_abstain (diagnosable) | API failures | Investigation failures (incl. invalid output) |
|---|---|---|---|---|---|---|
| B | 8/12 = 66.7% [95% CI 39.1-86.2] | 4/8 = 50.0% [95% CI 21.5-78.5] | 0/4 | 0/8 = 0.0% [95% CI 0.0-32.4] | 0 of 12 | 8 of 12 (4 invalid output) |
| C | 9/12 = 75.0% [95% CI 46.8-91.1] | 5/9 = 55.6% [95% CI 26.7-81.1] | 2/4 | 0/8 = 0.0% [95% CI 0.0-32.4] | 1 of 12 | 4 of 12 (0 invalid output) |
| A | 12/12 = 100.0% [95% CI 75.8-100.0] | 6/12 = 50.0% [95% CI 25.4-74.6] | 0/4 | 0/8 = 0.0% [95% CI 0.0-32.4] | 0 of 12 | 6 of 12 (0 invalid output) |
| B+ | 9/12 = 75.0% [95% CI 46.8-91.1] | 5/9 = 55.6% [95% CI 26.7-81.1] | 0/4 | 0/8 = 0.0% [95% CI 0.0-32.4] | 0 of 12 | 7 of 12 (3 invalid output) |
| C0 | 10/12 = 83.3% [95% CI 55.2-95.3] | 5/10 = 50.0% [95% CI 23.7-76.3] | 1/4 | 0/8 = 0.0% [95% CI 0.0-32.4] | 1 of 12 | 5 of 12 (0 invalid output) |
| R | 12/12 = 100.0% [95% CI 75.8-100.0] | 0/12 = 0.0% [95% CI 0.0-24.2] | 0/4 | 0/8 = 0.0% [95% CI 0.0-32.4] | 0 of 12 | 12 of 12 (0 invalid output) |
| ABSTAIN | 0/12 = 0.0% [95% CI 0.0-24.2] | n=0 (no data) | 4/4 | 8/8 = 100.0% [95% CI 67.6-100.0] | 0 of 12 | 10 of 12 (0 invalid output) |

### Evidence integrity (automatic `resolves` only; `supports` is the manual sample)

| Method | Cited eids that resolve | Outputs with an unresolved eid (integrity violation) |
|---|---|---|
| B | 91/115 = 79.1% [95% CI 70.8-85.6] | 5/12 = 41.7% [95% CI 19.3-68.0] |
| C | 92/92 = 100.0% [95% CI 96.0-100.0] | 0/11 = 0.0% [95% CI 0.0-25.9] |
| A | 109/109 = 100.0% [95% CI 96.6-100.0] | 0/12 = 0.0% [95% CI 0.0-24.2] |
| B+ | 94/115 = 81.7% [95% CI 73.7-87.7] | 5/12 = 41.7% [95% CI 19.3-68.0] |
| C0 | 95/95 = 100.0% [95% CI 96.1-100.0] | 0/11 = 0.0% [95% CI 0.0-25.9] |
| R | 34/34 = 100.0% [95% CI 89.8-100.0] | 0/12 = 0.0% [95% CI 0.0-24.2] |
| ABSTAIN | n=0 (no data) | n=0 (no data) |

### Per pattern (correct / n)

| Method | P5 | P6 | P7 | P8 | P9 | P10 |
|---|---|---|---|---|---|---|
| B | 1/2 | 2/2 | 1/2 | 0/2 | 0/2 | 0/2 |
| C | 0/2 | 2/2 | 2/2 | 2/2 | 1/2 | 0/2 |
| A | 2/2 | 2/2 | 0/2 | 0/2 | 2/2 | 0/2 |
| B+ | 2/2 | 2/2 | 1/2 | 0/2 | 0/2 | 0/2 |
| C0 | 0/2 | 2/2 | 2/2 | 1/2 | 1/2 | 0/2 |
| R | 0/2 | 0/2 | 0/2 | 0/2 | 0/2 | 0/2 |
| ABSTAIN | 0/2 | 0/2 | 0/2 | 2/2 | 0/2 | 0/2 |
### End-to-end cost per method (totals over the incidents of this split)

Latency is the model-call time of every call the method made, including C's repair calls, HTTP retries and their backoff waits. It excludes the time spent waiting on the shared rate limiter (`spacing_wait_s`), which is shown in its own column. Calls that failed after their retries have no latency recorded; they still appear in the call count.

| Method | Incidents | Calls | Input tokens | Output tokens | Latency (s) | Latency per incident (s) | Cost (USD) | Rate-limiter wait (s, not in latency) |
|---|---|---|---|---|---|---|---|---|
| A | 12 | 12 | 291419 | 6991 | 86.0 | 7.17 | 0.0000 | 2831.3 |
| B | 12 | 12 | 1161390 | 7424 | 89.1 | 7.42 | 0.0000 | 617.1 |
| B+ | 12 | 16 | 1593398 | 9877 | 110.7 | 9.22 | 0.0000 | 855.0 |
| C0 | 12 | 12 | 73345 | 6623 | 55.7 | 4.64 | 0.0000 | 160.2 |
| C | 12 | 14 | 88304 | 7700 | 60.7 | 5.06 | 0.0000 | 162.2 |
| **B+ over B (B+'s repair calls only)** | 12 | 4 | 432008 | 2453 | 21.6 | 1.80 | 0.0000 | 237.9 |
| **C over B (incremental: C's extra cost over B)** | 12 | 2 | -1073086 | 276 | -28.3 | -2.36 | 0.0000 | -454.9 |
| **C over C0 (incremental overhead of verification)** | 12 | 2 | 14959 | 1077 | 5.0 | 0.42 | 0.0000 | 2.0 |

C0 is C's first call from the same investigation, so C0's row is part of C's row, and the overhead row is exactly what verification added (repair calls; the verifier and gates themselves make no model call). Its rate-limiter wait is that of the repair calls.

### Secondary observations, B vs C (observed on this benchmark; not proven general superiority)

- Outputs with a non-resolving citation (integrity violations): B 5/12, C 0/11. C had the lower rate on this figure.
- Correct abstention on ambiguous + insufficient (exploratory, raw counts): B 0/4, C 2/4. C was better on this figure.
- Calls, end to end: B 12, C 14. B was better on this figure.
- Input tokens, end to end: B 1161390, C 88304. C was better on this figure.
- Output tokens, end to end: B 7424, C 7700. B was better on this figure.
- Latency (s), end to end: B 89.1, C 60.7. C was better on this figure.
- Cost (USD), end to end: B 0.0000, C 0.0000 (the same).


### Cost (all calls, including C's repair calls and every HTTP retry)

| Method | Calls | Input tokens | Output tokens | Latency (s) | Cost (USD, price config) | HTTP retries | HTTP 429s | Calls per incident |
|---|---|---|---|---|---|---|---|---|
| B | 12 | 1161390 | 7424 | 89.1 | 0.0000 | 4 | 0 | 1.00 |
| C | 14 | 88304 | 7700 | 60.7 | 0.0000 | 6 | 0 | 1.17 |
| A | 12 | 291419 | 6991 | 86.0 | 0.0000 | 6 | 0 | 1.00 |
| B+ | 16 | 1593398 | 9877 | 110.7 | 0.0000 | 4 | 0 | 1.33 |
| C0 | 12 | 73345 | 6623 | 55.7 | 0.0000 | 6 | 0 | 1.00 |
| R | 0 | 0 | 0 | 0.0 | 0.0000 | 0 | 0 | 0.00 |
| ABSTAIN | 0 | 0 | 0 | 0.0 | 0.0000 | 0 | 0 | 0.00 |

C call cap per incident: 4. A/B prompt token cap: 120000 (counted at 4 characters per token, about half the real token count; real input tokens are in the cost tables). C0's row is C's first call, already counted in C's row: it is not an extra call.

### Truncated incidents (reported separately)

- none

## Verifier effect (C vs C0)

C0 is not a separate model call: it is C's FIRST raw model output, parsed into the diagnosis schema, before the verifier, the repair call and the abstention gates. C and C0 therefore come from the same investigation of the same incident, and every comparison here is paired. An unparsable or schema-invalid first output makes C0 an invalid-output failure. 'Verification' means everything C does after its first model call. Repaired incidents are saved in full under `results/repairs/<bucket>/<incident_id>/` (original output, verifier rejection, repair call, final output).

### dev

Citation violations (an output citing at least one eid that does not resolve):

| Method | Before verification | After verification | Unresolved eids before | Unresolved eids after |
|---|---|---|---|---|
| A (no verifier: same output) | 0/9 = 0.0% [95% CI 0.0-29.9] | 0/9 = 0.0% [95% CI 0.0-29.9] | 0/77 = 0.0% [95% CI 0.0-4.8] | 0/77 = 0.0% [95% CI 0.0-4.8] |
| B (no verifier: same output) | 4/10 = 40.0% [95% CI 16.8-68.7] | 4/10 = 40.0% [95% CI 16.8-68.7] | 16/97 = 16.5% [95% CI 10.4-25.1] | 16/97 = 16.5% [95% CI 10.4-25.1] |
| C | 0/10 = 0.0% [95% CI 0.0-27.8] | 0/10 = 0.0% [95% CI 0.0-27.8] | 0/84 = 0.0% [95% CI 0.0-4.4] | 0/84 = 0.0% [95% CI 0.0-4.4] |
| C0 (= C before verification) | 0/10 = 0.0% [95% CI 0.0-27.8] | 0/10 = 0.0% [95% CI 0.0-27.8] | 0/84 = 0.0% [95% CI 0.0-4.4] | 0/84 = 0.0% [95% CI 0.0-4.4] |
| R (no verifier: same output) | 0/10 = 0.0% [95% CI 0.0-27.8] | 0/10 = 0.0% [95% CI 0.0-27.8] | 0/30 = 0.0% [95% CI 0.0-11.4] | 0/30 = 0.0% [95% CI 0.0-11.4] |

- Repair calls made by C: 0 (incidents repaired: 0/10 = 0.0% [95% CI 0.0-27.8]).
- Paired incidents where both C0 and C are valid outputs: n = 10 (of 10 pairs). C0 invalid but C valid after repair: 0.
- Changed diagnoses (C differs from C0): 1/10 = 10.0% [95% CI 1.8-40.4].

| Change | k/n | Cause that fired |
|---|---|---|
| (a) evidence references only: same component and mechanism (or both abstain), different cited eids | 0/10 = 0.0% [95% CI 0.0-27.8] | - |
| (b) predicted component or mechanism changed (including an abstaining first output answered after repair) | 0/10 = 0.0% [95% CI 0.0-27.8] | - |
| (c) flipped to abstention by an abstention gate | 1/10 = 10.0% [95% CI 1.8-40.4] | abstention gate: 1 |
| (d) flipped to abstention without a gate firing (the repaired output itself abstained) | 0/10 = 0.0% [95% CI 0.0-27.8] | - |

Gates that fired in class (c): insufficient_evidence (1).

Extra cost of verification on the 10 paired incidents (C0 = C's first call only, so C minus C0 is exactly what verification added):

| | Calls | Input tokens | Output tokens | Latency (s) | Cost (USD) |
|---|---|---|---|---|---|
| C | 10 | 62527 | 5622 | 79.8 | 0.0000 |
| C0 | 10 | 62527 | 5622 | 79.8 | 0.0000 |
| C minus C0 | 0 | 0 | 0 | 0.0 | 0.0000 |

Repair calls alone: 0 calls, 0 input / 0 output tokens, 0.0 s.

Accuracy, C vs C0 (diagnosable, exact match, paired; same test as in "Paired comparisons"): only C right 0, only C0 right 0, of 8 paired scenarios; exact McNemar p = 1.000; conclusion: superiority was not established on this small benchmark.

### test

Citation violations (an output citing at least one eid that does not resolve):

| Method | Before verification | After verification | Unresolved eids before | Unresolved eids after |
|---|---|---|---|---|
| A (no verifier: same output) | 0/12 = 0.0% [95% CI 0.0-24.2] | 0/12 = 0.0% [95% CI 0.0-24.2] | 0/109 = 0.0% [95% CI 0.0-3.4] | 0/109 = 0.0% [95% CI 0.0-3.4] |
| B (no verifier: same output) | 5/12 = 41.7% [95% CI 19.3-68.0] | 5/12 = 41.7% [95% CI 19.3-68.0] | 24/115 = 20.9% [95% CI 14.4-29.2] | 24/115 = 20.9% [95% CI 14.4-29.2] |
| C | 0/11 = 0.0% [95% CI 0.0-25.9] | 0/11 = 0.0% [95% CI 0.0-25.9] | 0/95 = 0.0% [95% CI 0.0-3.9] | 0/92 = 0.0% [95% CI 0.0-4.0] |
| C0 (= C before verification) | 0/11 = 0.0% [95% CI 0.0-25.9] | 0/11 = 0.0% [95% CI 0.0-25.9] | 0/95 = 0.0% [95% CI 0.0-3.9] | 0/95 = 0.0% [95% CI 0.0-3.9] |
| R (no verifier: same output) | 0/12 = 0.0% [95% CI 0.0-24.2] | 0/12 = 0.0% [95% CI 0.0-24.2] | 0/34 = 0.0% [95% CI 0.0-10.2] | 0/34 = 0.0% [95% CI 0.0-10.2] |

- Repair calls made by C: 2 (incidents repaired: 2/12 = 16.7% [95% CI 4.7-44.8]).
- Paired incidents where both C0 and C are valid outputs: n = 11 (of 12 pairs). C0 invalid but C valid after repair: 0.
- Changed diagnoses (C differs from C0): 1/11 = 9.1% [95% CI 1.6-37.7].

| Change | k/n | Cause that fired |
|---|---|---|
| (a) evidence references only: same component and mechanism (or both abstain), different cited eids | 0/11 = 0.0% [95% CI 0.0-25.9] | - |
| (b) predicted component or mechanism changed (including an abstaining first output answered after repair) | 0/11 = 0.0% [95% CI 0.0-25.9] | - |
| (c) flipped to abstention by an abstention gate | 1/11 = 9.1% [95% CI 1.6-37.7] | verifier repair + abstention gate: 1 |
| (d) flipped to abstention without a gate firing (the repaired output itself abstained) | 0/11 = 0.0% [95% CI 0.0-25.9] | - |

Gates that fired in class (c): insufficient_evidence (1).

Extra cost of verification on the 12 paired incidents (C0 = C's first call only, so C minus C0 is exactly what verification added):

| | Calls | Input tokens | Output tokens | Latency (s) | Cost (USD) |
|---|---|---|---|---|---|
| C | 14 | 88304 | 7700 | 60.7 | 0.0000 |
| C0 | 12 | 73345 | 6623 | 55.7 | 0.0000 |
| C minus C0 | 2 | 14959 | 1077 | 5.0 | 0.0000 |

Repair calls alone: 2 calls, 14959 input / 1077 output tokens, 5.0 s.

Accuracy, C vs C0 (diagnosable, exact match, paired; same test as in "Paired comparisons"): only C right 0, only C0 right 0, of 8 paired scenarios; exact McNemar p = 1.000; conclusion: superiority was not established on this small benchmark.

## Each baseline's specific limitation

- **A**: Sees raw logs only: no metrics, no spans, no topology. It cannot see a latency rise or a resource saturating, and it cannot tell callers from dependencies, so it tends to blame the loudest logger.
- **B**: Sees the same raw telemetry and topology as C, but must find onsets, order them and follow the call graph itself inside one prompt. Long windows can exceed the token cap (truncation reported), and it has no verifier: invented or wrong eids and over-confident answers pass through unchanged.
- **B+**: Bounded evidence repair, added on 2026-11-27 after inspecting dev failures (DECISIONS E21, E27, E28). B's original first answer plus at most one repair call. The repair is accepted only if every field outside the evidence list is byte-identical to the first answer (except a malformed id in a hypothesis restored by exactly the same substitution as in the evidence list), the evidence list keeps its count and order, and only evidence ids and claim texts change; changed ids and claims are recorded. A wrong diagnosis is never recovered. The repair call re-sends B's whole input (roughly doubling B's tokens on repaired incidents).
- **C0**: Not a separate call: C's first raw output from the evidence bundle, before the verifier, the repair call and the abstention gates. Citation errors and confident answers on ambiguous or insufficient incidents are not caught. It isolates what C's verification adds (paired, same investigation).
- **R**: No model and no mechanism: blames the service with the most ERROR log lines. In a cascade the most visible service (often the gateway) is usually a victim, not the origin. Scored on component localization only; it never abstains, so it fails every ambiguous and insufficient scenario.
- **ABSTAIN**: Always abstains. It passes insufficient scenarios and nothing else; it is the floor that shows abstention alone cannot win (ambiguous needs 2-3 valid hypotheses).
- **C**: Our pipeline. Its deterministic pre-analysis can be wrong (onset thresholds, ranking), and its abstention gates can over-abstain; it makes more calls than B (repair retry), reported in the cost table.

## Reading these numbers

- Fixture runs are plumbing tests and never appear here.
- Dev scenarios may have been used for tuning; only test-split numbers from a logged `--final` run (eval/final_runs.log) are held-out results. Say "held-out scenarios", not "unknown patterns".
- Manual `supports` review sample: `results/supports_sample.csv` (30 cited claims, seed 20261126); `resolves` and `supports` are never merged into one score.
