# Results reading rule

Fixed on 2026-11-27, before any final result exists (no `--final` run has been made). This rule decides how the final results are read and worded. It changes only with a dated entry in docs/DECISIONS.md, and never after a final result has been seen.

## 1. Headline
- Metric: exact match on BOTH root_cause_component and mechanism, on the diagnosable scenarios of the test split only.
- Reported for B and C, each as k/n (n = number of diagnosable test scenarios). Failures count as wrong and stay in n (SCORING_SPEC §3).
- Paired table over the same n scenarios:

  | | C right | C wrong |
  |---|---|---|
  | **B right** | both right | only B |
  | **B wrong** | only C | both wrong |

- Paired difference = (only-C − only-B) / n.
- Significance: exact McNemar test on the discordant counts only (only-B = b, only-C = c). Two-sided p = min(1, 2 · Σ_{i=0..min(b,c)} C(b+c, i) · 0.5^(b+c)), and p = 1 when b + c = 0. Report b, c and p.

## 2. Secondary (reported separately, never folded into the headline)
- Invented or non-resolving citations (integrity violations), per method.
- Correct abstention on the insufficient and ambiguous scenarios: raw counts, labelled exploratory.
- Cost, latency and call counts, each given end-to-end (whole incident) and incremental (C's extra cost over B).

## 3. Wording when no difference is established
If the paired test does not establish a difference, write: "superiority was not established on this small benchmark". Never write "equivalent", "no difference" or "as good as".

## 4. Unfavourable results are disclosed
If B beats C on the headline, or on any secondary figure, the report says so plainly, in the same place and with the same prominence as a favourable result would get.

## 5. Secondary improvements
Secondary improvements are described as observed results on this benchmark, not as proven general superiority.

## 6. Intervals
Overlapping independent confidence intervals are never used as a decision rule. The decision on the headline comes only from the paired McNemar test above.

## 7. No tuning after test results
No prompt, ranking weight or threshold is changed after test results have been looked at. The final run happens once, after the freeze (SCORING_SPEC §5). Any later change makes the old test scenarios development data and needs new scenarios from scenarios/reserve/.

## 8. Fixed in advance
This rule was fixed on 2026-11-27, before any final result existed. Its SHA-256 belongs in eval/manifest.json at the freeze, alongside SCORING_SPEC.md.
