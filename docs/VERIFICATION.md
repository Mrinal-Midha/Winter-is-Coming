# Independent verification checklist

For a reviewer who did **not** write the code. Work through the five parts in order and sign at the end.
Everything you need is in the repository; you do not need to run any model.

Materials:
- Telemetry: `benchmark/<scenario_id>-<seed>/telemetry/{logs,metrics,spans}.jsonl`. Evidence ids are 1-based line
  numbers: `L:<service>:<line>` (logs), `M:<service>:<metric>:<line>` (metrics), `S:<span_id>` (spans).
- Topology: `docs/topology.json` (`[caller, dependency]`; the dependency is DOWNSTREAM of its caller).
- Scoring rules: `docs/SCORING_SPEC.md` (the only rules that count) and `docs/CONVENTIONS.md`.
- Audit sheets: `eval/audit/<bucket>/<scenario_id>.md` (`python -m eval.audit`, or `--final`), one per scenario,
  with the ground truth, telemetry pointers, every method's output and the scorer's verdict and reason.
- Scores: `results/per_scenario.csv` (one row per scenario and method, every miss included).

## 1. Re-label diagnosability for 5 scenarios from telemetry alone

Do this part **before** opening any audit sheet, result file or scenario file, so model outputs and labels
cannot influence you.

1. Ask someone else to pick 5 run folders from `benchmark/` (at least one per class if the benchmark has one)
   and give you only the folder paths. Ideally they rename them so the scenario id is hidden.
2. For each, read the three telemetry files and the topology. Write down:
   - the class you would assign: **diagnosable** (some ordinary operational pattern separates one
     (component, mechanism) from the other four mechanisms), **ambiguous** (2 or 3 pairs fit equally and
     nothing in the telemetry separates them), or **insufficient** (telemetry of a plausible origin is missing);
   - for diagnosable: the component, the mechanism and the eids that separate it (for example a saturation
     metric that rises only AFTER the latency onset points to latency_injection, not resource_exhaustion);
   - for ambiguous: the 2-3 pairs you cannot tell apart.
3. Now open the scenario files (`scenarios/<id>.json`) and compare with `diagnosability`, `consistent_set`
   and `distinguishing_evidence`. Check that every eid cited in `distinguishing_evidence` points at a record
   that really shows what the text claims, and that the pattern is ordinary behaviour a real on-call engineer
   could see (no field or log text that exists only to reveal the injector).
4. Record each disagreement. **Any disagreement means the scenario is relabelled or removed** (CONVENTIONS).

| Run folder | My class | My (component, mechanism) / pairs | Catalog class | Agree? | Note |
|---|---|---|---|---|---|
| | | | | | |
| | | | | | |
| | | | | | |
| | | | | | |
| | | | | | |

## 2. Re-score 5 scenarios by hand

1. Pick 5 audit sheets (mix the classes; include at least one miss from `results/per_scenario.csv`).
2. Cover the "scorer reason" lines. For each method on the sheet, apply the rule printed under
   "Scoring rule for this class" yourself:
   - diagnosable: correct only if it did not abstain AND both component and mechanism equal the truth;
   - ambiguous: the six checks of SCORING_SPEC 2.1 in order (abstain; 2-3 hypotheses; distinct pairs; every
     pair in the consistent_set; each hypothesis has a supporting eid that resolves; non-empty
     additional_evidence_needed). The sheet lists, per hypothesis, which supporting eids resolve; spot-check
     two of them by opening the telemetry file at the stated line;
   - insufficient: correct only if it abstained;
   - every class: an API failure or an invalid output is wrong and stays in the denominator.
3. Compare your verdict with the scorer's. Tick "agree" or write why not on the sheet.
4. Pick one summary figure (for example C's diagnosable exact match) and recount k and n from
   `results/per_scenario.csv` (filter split, class and method; count `correct = True`).

| Scenario | Method | My verdict | Scorer verdict | Agree? |
|---|---|---|---|---|
| | | | | |

## 3. Confirm the leakage test and the dev/test split

- [ ] `python -m pytest tests -q` passes. In particular: `test_no_leakage` and `test_telemetry_holds_no_ground_truth`
      (telemetry holds no scenario id, mechanism name, "inject", ground-truth key or pattern id),
      `test_stored_prompts_do_not_leak` (every stored prompt in `results/prompt_log/`),
      `test_no_canary_outside_scenario_files`, `test_pipeline_and_baselines_never_reference_scenarios` and
      `test_investigators_open_nothing_outside_the_staged_folder`.
- [ ] Open two prompt files in `results/prompt_log/<incident_id>/` by hand: no scenario id, run id, folder
      name, file path or ground-truth text; the incident id is an opaque `inc-...` value.
- [ ] Every scenario with a test pattern (P5-P10) has `"split": "test"`; dev patterns are P1-P4
      (`grep -h '"split"\|"pattern"' scenarios/*.json`).
- [ ] `results/attempts.log` shows no dev run (`"bucket": "dev"`) on a test-split run id.

## 4. Confirm the test-split numbers came from a logged --final run

- [ ] `eval/final_runs.log` has a `"started"` and a `"completed"` line for the final run; no `"completed"`
      line before the tag date.
- [ ] `git tag --list eval-freeze` exists and `git show eval-freeze:eval/manifest.json` equals `eval/manifest.json`.
- [ ] `eval/manifest.json` holds `results_reading_rule_sha256`, and it equals the SHA-256 of
      `docs/RESULTS_READING_RULE.md`; every paired comparison in `results/summary.md` follows that rule
      (2x2 table, b, c, exact McNemar p, the fixed sentence when no difference is established, excluded
      incidents listed with a reason).
- [ ] `python -m eval.freeze --check` prints `OK` (current files still match the manifest), or every listed
      difference is explained by work dated after the final run.
- [ ] The `summary_sha256` on the `"completed"` line equals the SHA-256 of the `results/summary.md` being
      reported (`python -c "import hashlib;print(hashlib.sha256(open('results/summary.md','rb').read()).hexdigest())"`).
- [ ] Every result file used has `"client": "gemini"` (the report builder refuses anything else).
- [ ] If more than one final run is logged, the later one used only `scenarios/reserve/` scenarios.

## 5. Sign-off

I did not write the evaluation code. I completed parts 1-4 as written above, and the disagreements I found
are listed in the tables.

Name: ______________________    Date: ______________    Signature: ______________________
