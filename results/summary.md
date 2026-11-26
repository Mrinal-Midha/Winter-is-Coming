# Evaluation summary (development (dev split))

- Results: `results/dev/` (0 scored results). Model: `n/a`. Client: real Gemini only (mock and fixture results are refused).
- Commit(s) that produced the results: n/a.
- Scoring: docs/SCORING_SPEC.md v1.1 (`eval/scoring/scorer.py`). Every percentage shows k/n and a 95% Wilson interval. API failures and investigation failures both stay in every denominator.
- Per-scenario rows, including every miss and the scorer's reason: `results/per_scenario.csv`.

**No results to report.** No benchmark scenario has been run with the real client yet, so there are no accuracy figures. Nothing in this repository supports any accuracy claim until this table is filled from actual runs.

## Verifier effect (C vs C0)

C0 gets C's evidence bundle in one call with no verifier, no repair and no abstention gates. 'Verification' below means everything C does after its first model call: the verifier, at most one repair call, and the deterministic abstention gates. Repaired incidents are saved in full under `results/repairs/<bucket>/<incident_id>/` (original output, verifier rejection, repair call, final output).

No C or C0 results yet, so there are no figures.

## Each baseline's specific limitation

- **A**: Sees raw logs only: no metrics, no spans, no topology. It cannot see a latency rise or a resource saturating, and it cannot tell callers from dependencies, so it tends to blame the loudest logger.
- **B**: Sees the same raw telemetry and topology as C, but must find onsets, order them and follow the call graph itself inside one prompt. Long windows can exceed the token cap (truncation reported), and it has no verifier: invented or wrong eids and over-confident answers pass through unchanged.
- **C0**: Gets C's evidence bundle (onsets, ranking, traces) but makes one call with no verifier and no abstention gates, so citation errors and confident answers on ambiguous or insufficient incidents are not caught. It isolates how much comes from the bundle versus the multi-step pipeline.
- **R**: No model and no mechanism: blames the service with the most ERROR log lines. In a cascade the most visible service (often the gateway) is usually a victim, not the origin. Scored on component localization only; it never abstains, so it fails every ambiguous and insufficient scenario.
- **ABSTAIN**: Always abstains. It passes insufficient scenarios and nothing else; it is the floor that shows abstention alone cannot win (ambiguous needs 2-3 valid hypotheses).
- **C**: Our pipeline. Its deterministic pre-analysis can be wrong (onset thresholds, ranking), and its abstention gates can over-abstain; it makes more calls than B (repair retry), reported in the cost table.

## Reading these numbers

- Fixture runs are plumbing tests and never appear here.
- Dev scenarios may have been used for tuning; only test-split numbers from a logged `--final` run (eval/final_runs.log) are held-out results. Say "held-out scenarios", not "unknown patterns".
- Manual `supports` review sample: `results/supports_sample.csv` (0 cited claims, seed 20261126); `resolves` and `supports` are never merged into one score.
