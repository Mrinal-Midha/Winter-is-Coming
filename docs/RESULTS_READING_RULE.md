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

## 9. Addendum, 2026-11-27 (pre-freeze)
Added on 2026-11-27, before the freeze and before any final result exists. Sections 1–8 above are unchanged.

### 9.1 Methods: B+ is a separate control
- B+ is B plus at most one bounded schema/evidence-id repair, which may not change the top hypothesis. It is a separate control, introduced after dev failures were inspected.
- The headline comparison remains B vs C (section 1).
- A vs C and B+ vs C are reported with equal prominence, in the same paired tables.
- No method is chosen as "strongest baseline" after seeing test results.

### 9.2 Two denominators, side by side
- Every headline figure is reported for both the original denominator (all 8 diagnosable test scenarios) and the audited denominator (after exclusions), side by side.
- Excluded scenarios are listed with their original scenario id and the reason for exclusion, and their results are still reported separately.

### 9.3 Exclusion rule for held-out scenarios
This rule is fixed before the test audit pack is opened.
- A scenario may be excluded only for an independently documented validity defect:
  - missing or corrupted essential telemetry;
  - contradictory timestamps or impossible event relationships;
  - invalid or nonexistent distinguishing eids;
  - a diagnosable label for which no available evidence uniquely distinguishes the declared mechanism;
  - ground-truth metadata inconsistent with the observations.
- A valid but difficult scenario stays.
- Disagreement between the blind reviewer and the author is not, on its own, grounds for exclusion. The author must demonstrate observability.
- If they disagree, the project lead decides from the telemetry and both written arguments. Any scenario kept over the reviewer's objection is disclosed in the final report, together with the dissent.
- Exclusions are:
  - decided from telemetry and ground-truth validity only, never from method outputs;
  - finalized before the final run;
  - applied equally to every method;
  - never followed by regeneration or replacement of the excluded scenario.

### 9.4 Statistical limit
Exclusions reduce power. For example, with 6 diagnosable scenarios only a 6 vs 0 split of discordant pairs reaches p < 0.05 under the exact McNemar test of section 1 (p = 0.031; 5 vs 0 gives p = 0.0625). The exclusion criteria are never adjusted to preserve significance.

### 9.5 Independence of the blind review
The blind reviewer's test-split findings must not reach the pipeline-development chats before the final run. Only scenario ids and defect categories are recorded.

## 10. Predeclarations, 2026-11-30 (before the sealed test truth is shared with the reviewer)
Added on 2026-11-30, before the sealed test truth is shared with the independent reviewer and before any final result exists. Sections 1–9 above are unchanged.

### 10.1 Primary class source
- The primary class of each held-out scenario is the author's class in the sealed truth, adjudicated under section 9.
- The reviewer's strict and closed-world class readings are reported side by side with it, as sensitivity denominators.
- A class disagreement alone is not a reason for exclusion. Only the five validity defects of section 9.3 are.

### 10.2 Sensitivity analyses
- (a) The headline B vs C result is also reported excluding the held-out scenarios exposed to the pipeline chat, as listed in DECISIONS #83: S11, S13, S14, S16, S21, S22. (#83 also lists the dev scenario S09, which (b) covers.)
- (b) For the dev set, results are reported both with and without the three dev scenarios that have recorded dissent or disputed labels: S01, S02, S09.

### 10.3 Final-run resume policy and interrupted pairs
As in the final-run runbook (docs/FINAL_RUN_RUNBOOK.md) and DECISIONS E30, both on branch dev-eval when this was written:
- A resume attempts only pairs that have no recorded attempt.
- An interrupted pair counts as a recorded failure.
- The report adds a sensitivity row that excludes interrupted pairs.

### 10.4 Locked mechanism definitions v1.1
The shared mechanism definitions v1.1 are locked: no wording change after any re-run result, except to fix a substantive defect that is found and recorded before the final run. They live in shared/mechanism_definitions.txt (DEFINITIONS_VERSION "v1.1", DECISIONS E31) on branch dev-eval, where at commit 9eaf247 the file's SHA-256 is a11f1c89ececa4ff23dfae0885391a7002771affb758d2a2b985ad10bd1d88af.
