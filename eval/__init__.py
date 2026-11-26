"""Evaluation harness (docs/CONTRACT.md 2.5, docs/SCORING_SPEC.md).

Layout
  eval/common.py        paths, config (no secrets), hashing, git info, the append-only attempts log
  eval/staging.py       copies a run's telemetry into an opaque temp folder (CONTRACT 2.7)
  eval/baselines/       every investigator: A, B, C (pipeline adapter), R, always-abstain; C0 is derived from C's record
  eval/run.py           the runner: stage -> run methods -> write result files (+ prompt log)
  eval/scoring/         the ONLY code that reads scenario (ground-truth) files; the scorer
  eval/report.py        results/summary.md, results/per_scenario.csv, supports sample
  eval/freeze.py        eval/manifest.json, the eval-freeze tag and the --final guard
  eval/smoke.py         side-by-side smoke test and the S01 evidence package
  eval/audit.py         eval/audit/ hand-scoring sheets
"""
