# Test map: which tests cover which failure

For each failure type this file lists the tests that cover it. It separates two kinds of coverage:
- **detection**: the harness notices the failure and scores it correctly;
- **prevention**: the method itself avoids the failure.

Offline tests run on the two plumbing fixtures with a mock model (or the real client behind a fake HTTP
endpoint). They prove plumbing and rules, not accuracy. Tests marked **data** read stored real-client
results; they **skip until the benchmark exists** (status on 2026-11-27: no scenarios or benchmark runs yet).

File prefixes: `contract` = tests/test_contract.py, `rules` = tests/test_scoring_rules.py,
`pipeline` = tests/test_pipeline.py, `harness` = tests/test_eval_harness.py,
`scorer` = tests/test_eval_scorer.py, `veffect` = tests/test_eval_verifier_effect.py, `paired` = tests/test_eval_paired.py, `nontrunc` = tests/test_eval_no_truncation.py, `bplus` = tests/test_eval_bplus.py, `sec9` = tests/test_eval_section9.py, `c0keys` = tests/test_eval_c0_ignored_keys.py, `resume` = tests/test_eval_resume.py, `defs` = tests/test_shared_definitions.py, `devsplit` = tests/test_eval_dev_split.py,
`acc1`-`acc4` = tests/acceptance/test_check1_localization.py ... test_check4_fair_reproducible.py.

## 1. Wrong origin service

| Covers | Test |
|---|---|
| detection: scored wrong, with component-only as a secondary figure | scorer `test_confident_errors_are_wrong_with_secondary_figures`, `test_exact_match_on_both_is_correct`, `test_top3_is_component_level_and_weak` |
| detection: R (most errors) blames the loud victim, scored on component only | harness `test_r_blames_the_most_errors_and_has_no_mechanism`; scorer `test_method_r_null_mechanism_never_exact_but_component_scored` |
| prevention (deterministic part of C): ranking puts the origin above the noisy gateway | pipeline `test_ranking_prefers_payments_over_gateway_on_fixture_cascade` |
| prevention (deterministic part of C): flags a root whose onset is after an affected service | pipeline `test_consistency_violation_is_recorded`, `test_consistency_flags_root_whose_onset_is_after_an_affected_service` |
| prevention (precondition): S01's gateway has more error lines than the origin | acc1 `test_precondition_helper_on_the_fixture_stand_in` (fixture); acc1 `test_s01_precondition_gateway_has_more_error_lines_than_the_origin` (**data**, skips) |
| prevention (real model, end to end): C names the true component on S01, three runs | acc1 `test_c_names_true_component_and_mechanism_three_times` (**data**, skips) |

**Gap:** offline tests do not check whether the real model chooses the right origin. Only acceptance check 1
and the dev/final metrics can show that, and they need real runs.

## 2. Wrong mechanism

| Covers | Test |
|---|---|
| detection: scored wrong, with mechanism-only as a secondary figure | scorer `test_confident_errors_are_wrong_with_secondary_figures` |
| detection: a null mechanism (R) is never an exact match | scorer `test_method_r_null_mechanism_never_exact_but_component_scored`; contract `test_null_mechanism_is_valid_for_method_r` |
| the data can separate mechanisms (the fixture's saturation follows the latency onset) | contract `test_fixture_cascade_pool_saturates_after_latency_onset`, `test_diagnosable_distinguishing_evidence_resolves`, `test_diagnosable_without_eids_is_rejected`, `test_benchmark_run_emits_cpu_and_memory_per_service` |
| prevention (real model, end to end) | acc1 `test_c_names_true_component_and_mechanism_three_times` (**data**, skips) |

**NOT COVERED offline: whether C picks the right mechanism.** The pipeline has no deterministic mechanism
classifier to unit-test: the model chooses the mechanism. The mock's mechanism guess is plumbing, not a
method. This is covered only by real runs (acceptance check 1, then the dev and final metrics).

## 3. Unsupported evidence references (cited eids that do not exist)

| Covers | Test |
|---|---|
| detection: eid format and resolution against the telemetry | contract `test_eid_format`, `test_eids_resolve_against_fixture`, `test_every_record_yields_a_valid_resolvable_eid`, `test_invented_eid_is_flagged`, `test_contract_example_eids_resolve_against_fixture_cascade` |
| detection: the scorer counts unresolved eids (integrity violations) | scorer `test_resolves_counts_and_unresolved_eids` |
| detection: an ambiguous hypothesis without a resolving supporting eid fails | rules `test_other_ambiguous_failures`; scorer `test_ambiguous_rule_matches_the_reference_exactly`, `test_ambiguous_end_to_end_through_score_result` |
| prevention (C's verifier): invented eids are rejected, repaired or removed and flagged, never silently kept | pipeline `test_verifier_rejects_invented_eid`, `test_mock_invented_eids_are_caught_then_repaired`; harness `test_invented_eids_are_flagged_by_the_verifier_and_not_kept`; acc2 `test_invented_eid_is_rejected_or_flagged_never_silently_kept` |
| measurement: violation rate before vs after verification (C0 = C's first output vs C), saved repair records | veffect `test_class_a_evidence_only_change_after_repair`, `test_repaired_incident_is_saved_in_full`, `test_no_repair_folder_without_a_repair_call` |
| prevention (real model, end to end): zero violations in C's accepted dev outputs; S01 citations exist in B's input | acc2 `test_every_eid_in_cs_accepted_dev_outputs_resolves`, acc1 `test_c_cites_only_what_b_received` (**data**, skip) |

**Gap:** "supports" (the cited record really backs the claim) is a manual review of
`results/supports_sample.csv`. No automated test checks it, by design (CONVENTIONS).

## 4. Ground-truth leakage

| Covers | Test |
|---|---|
| telemetry holds no scenario id, mechanism name, "inject", ground-truth key, pattern id or canary | contract `test_no_leakage`, `test_leakage_check_catches_violations`, `test_leakage_check_uses_run_folder_name`, `test_telemetry_with_canary_is_caught`; harness `test_telemetry_holds_no_ground_truth` |
| stored prompts hold no ids, paths or scenario text | contract `test_stored_prompts_do_not_leak`, `test_prompt_audit_allows_schema_enum_and_catches_leaks`; harness `test_prompts_of_every_llm_method_do_not_leak`; pipeline `test_prompt_never_contains_ground_truth_or_run_id`, `test_prompt_log_matches_contract_format` |
| canary appears nowhere outside scenario files and eval/audit/ | contract `test_every_scenario_has_a_unique_canary`, `test_no_canary_outside_scenario_files`, `test_canary_scan_catches_leaks`; harness `test_result_files_on_disk_record_client_and_diagnosis` |
| investigators open nothing but the staged folder, the topology and config | harness `test_staged_folder_is_opaque_and_byte_identical`, `test_investigators_open_nothing_outside_the_staged_folder`; pipeline `test_investigator_reads_only_the_staged_folder_topology_and_config` |
| no code under pipeline/ or eval/baselines/ references scenario files | contract `test_pipeline_and_baselines_never_reference_scenarios`, `test_static_scan_catches_scenario_references` |
| split discipline: dev/test separation, test only via a logged --final run, frozen inputs (including the SHA-256 of docs/RESULTS_READING_RULE.md) | contract `test_no_scenario_in_both_splits`, `test_dev_split_has_insufficient_and_ambiguous`, `test_test_split_has_its_own_insufficient_and_ambiguous`; scorer `test_report_builder_refuses_mock_missing_fixture_and_unfrozen_test`; acc4 `test_final_refuses_when_any_frozen_file_differs`, `test_final_refuses_a_changed_model_and_a_second_final_on_the_same_set`, `test_freeze_without_the_reading_rule_records_no_hash_and_final_refuses` |

## 5. Wrong abstention decision

| Covers | Test |
|---|---|
| detection: abstaining on diagnosable is wrong (unnecessary abstain) and never a success | scorer `test_abstain_on_diagnosable_is_unnecessary_and_never_a_success` |
| detection: a confident answer on insufficient or ambiguous is wrong; abstaining with 0-1 or more than 3 hypotheses fails ambiguous | scorer `test_insufficient_abstain_is_correct_even_without_hypotheses`, `test_ambiguous_confident_single_answer_and_empty_needed_fail`, `test_ambiguous_end_to_end_through_score_result`; rules `test_empty_hypotheses_fails`, `test_one_hypothesis_fails`, `test_other_ambiguous_failures` |
| detection: a failure that ends in abstention earns no credit | harness `test_verifier_failure_on_insufficient_is_not_credited_as_abstention`; scorer `test_api_failure_is_incorrect_even_where_abstention_would_pass` |
| detection: always-abstain cannot win | scorer `test_failures_stay_in_every_denominator_and_kinds_are_separate` (aggregation); the summary always shows the always-abstain row |
| prevention (C's gates): missing telemetry forces abstention even against a confident model | pipeline `test_abstention_triggers_on_fixture_missing`, `test_mock_on_missing_abstains`; acc3 `test_c_abstains_on_missing_telemetry_even_if_the_model_is_confident`; veffect `test_class_c_flip_to_abstention_by_gate_names_the_gate` |
| prevention (C's gates): near-equal hypotheses force abstention with the competitors listed | pipeline `test_ambiguous_hypotheses_force_abstention_with_competitors_listed` |
| prevention (C's gates): a good answer on the diagnosable fixture is not abstained | pipeline `test_diagnosis_on_cascade_is_valid_and_correct_with_good_answer` |
| prevention (real model, end to end) | acc3 `test_c_abstains_on_every_insufficient_scenario`, `test_c_does_not_abstain_on_s01`, `test_c_passes_at_least_one_ambiguous_scenario` (**data**, skip) |

**Gap:** no offline test checks C's gate thresholds (`ambiguity_margin`, `min_confidence`) against realistic
model outputs. Only the dev split can show whether C over-abstains. The dev split now includes abstention
cases (CONVENTIONS, split composition).

## 6. Scoring mistakes

| Covers | Test |
|---|---|
| ambiguous rule identical to the reference on every case | scorer `test_ambiguous_rule_matches_the_reference_exactly` (all cases of rules); rules (the reference itself) |
| hand-made cases for every class, including abstention | scorer `test_exact_match_on_both_is_correct` ... `test_true_cause_in_hypotheses_is_secondary_only` |
| invalid output and API failures stay in the denominator; the two failure kinds are counted separately | scorer `test_invalid_output_is_wrong_and_treated_as_not_abstaining`, `test_api_failure_is_incorrect_even_where_abstention_would_pass`, `test_failures_stay_in_every_denominator_and_kinds_are_separate`; harness `test_verifier_failure_path_invalid_output_twice_is_an_investigation_failure`, `test_api_failure_after_retries_is_counted_and_logged`, `test_baseline_invalid_output_is_an_investigation_failure`, `test_crash_inside_a_method_is_recorded_not_dropped` |
| secondary figures | scorer `test_affected_f1`, `test_top3_is_component_level_and_weak`, `test_true_cause_in_hypotheses_is_secondary_only` |
| statistics and reporting: k/n beside every percentage, Wilson intervals for single methods only (labelled), exact McNemar | scorer `test_summary_shows_counts_with_every_percentage`, `test_wilson_interval_known_values`; veffect `test_exact_mcnemar_known_values`, `test_summary_section_is_paired_with_classes_and_causes` |
| paired method comparisons (B vs C, A vs C, C vs C0) as in docs/RESULTS_READING_RULE.md: 2x2 table, b, c, paired difference (c - b)/n, exact McNemar (p = 1 when b + c = 0) | paired `test_counts_and_difference_are_paired`, `test_each_comparison_has_the_2x2_table_b_c_and_p`, `test_p_is_one_when_there_are_no_discordant_pairs`, `test_only_diagnosable_scenarios_enter_the_headline_test`; veffect `test_class_b_component_change_after_repair_and_paired_accuracy` |
| exclusion rule: only a never-attempted method excludes an incident, listed with the reason; a method that failed (503 or timeout after retries, parse failure, unverifiable output, crash) counts as wrong and stays in n | paired `test_never_attempted_incidents_are_the_only_exclusions_and_are_listed_with_the_reason`, `test_failures_count_as_wrong`, `test_a_method_that_failed_counts_as_wrong_and_stays_in_n`, `test_timeout_after_retries_with_the_real_client_counts_as_wrong`, `test_a_crashed_method_counts_as_wrong_and_stays_in_n` |
| incremental cost of C over B, and secondary figures stated plainly whichever method is better | paired `test_incremental_cost_of_c_over_b_and_unfavourable_secondary_results_are_stated` |
| wording rule: a difference is claimed only when the paired test establishes it; the report never says "equivalent", "no difference" or "as good as"; single-method intervals are labelled and not used to compare methods | paired `test_a_difference_is_claimed_only_when_the_paired_test_establishes_it`, `test_report_never_says_equivalent_or_no_difference`, `test_single_method_intervals_are_labelled_and_never_used_to_compare` |
| ambiguous and insufficient figures are raw counts only, labelled exploratory | paired `test_ambiguous_and_insufficient_are_raw_counts_labelled_exploratory` |
| determinism: the same stored outputs give byte-identical scores | scorer `test_scores_are_byte_identical_when_rerun`; acc4 `test_scorer_rerun_on_stored_outputs_is_byte_identical` |
| mock or unlabelled results never reach the report | scorer `test_report_builder_refuses_mock_missing_fixture_and_unfrozen_test`, `test_build_report_refuses_mock_results_on_disk`; acc4 `test_report_and_audit_refuse_mock_results`; contract `test_result_files_record_client` |
| the rule text is consistent across docs | contract `test_ambiguous_hypothesis_rule_is_consistent_across_docs` |

**Gap:** a second person re-scoring real scenarios by hand (docs/VERIFICATION.md, part 2) is a manual check,
not an automated test. It needs real results first.

## 7. Verifier effect: C0 derivation and change classes

C0 is not a separate model call. It is C's first raw output, taken from the same investigation record. These
tests check that derivation and the paired analysis built on it.

| Covers | Test |
|---|---|
| C0 is C's first raw output from the same investigation; no extra call or prompt | veffect `test_c0_is_cs_first_raw_output_from_the_same_investigation`, `test_c0_has_no_call_path_of_its_own`, `test_asking_for_c0_alone_still_runs_and_records_c`, `test_c0_is_in_every_standard_and_final_run` |
| an invalid or failed first output makes C0 a failure (invalid JSON, schema, API) | veffect `test_c0_invalid_first_output_is_an_invalid_output_failure`, `test_c0_schema_invalid_first_output_is_an_invalid_output_failure`, `test_c0_api_failure_follows_cs_first_call` |
| each changed diagnosis falls into one class, (a) evidence references only, (b) component or mechanism, (c) gate flip to abstention, or (d) flip to abstention without a gate, and its cause is recorded | veffect `test_classify_change`, `test_class_a_evidence_only_change_after_repair`, `test_class_b_component_change_after_repair_and_paired_accuracy`, `test_class_c_flip_to_abstention_by_gate_names_the_gate` |
| failed or invalid pairs are not compared, but still count as wrong in paired accuracy | veffect `test_failed_or_invalid_pairs_are_not_comparable_but_stay_in_accuracy` |
| the extra cost of verification is exactly C's calls after the first | veffect `test_extra_cost_of_verification_is_c_minus_its_first_call` |
| end-to-end totals per method (A, B, C0, C) next to the C-over-C0 overhead; latency includes repair calls and excludes the rate-limiter wait, which is reported separately | veffect `test_end_to_end_table_latency_includes_repairs_and_excludes_rate_limiter_wait` |

## 8. Truncation guard

| Covers | Test |
|---|---|
| no benchmark incident is truncated for A or B at the configured token cap (the cap is counted at 4 characters per token, about half the real count; DECISIONS E20) | nontrunc `test_no_benchmark_incident_is_truncated_for_a_or_b`, `test_there_are_benchmark_runs_to_guard` |
| truncation, when it happens, is reported per incident | harness `test_b_truncation_is_reported` |

## 9. Method B+ (DECISIONS E21)

| Covers | Test |
|---|---|
| B+ is a separate default method; B is never replaced | bplus `test_b_plus_is_a_separate_default_method`, `test_b_plus_alone_reuses_the_stored_b_result_and_never_touches_it` |
| no new first call: B+ reuses B's original response (stored result); valid B means B+ = B with no extra call | bplus `test_valid_b_means_b_plus_equals_b_with_no_extra_call`, `test_b_plus_alone_reuses_the_stored_b_result_and_never_touches_it` |
| one bounded repair, only after a validation failure; prompt = B's input + original answer + errors | bplus `test_repair_that_only_fixes_evidence_ids_is_accepted` |
| a repair that changes the top answer is rejected and the invalid original counts wrong | bplus `test_repair_that_changes_the_answer_is_rejected_and_the_invalid_original_stands` |
| a still-invalid, unparsable or failed repair counts wrong; no repair after an API failure or an unparsable original | bplus `test_repair_still_invalid_or_unparsable_counts_wrong`, `test_repair_api_failure_keeps_the_invalid_original`, `test_no_repair_after_an_api_failure_or_an_unparsable_original` |
| B+ vs C has the same full paired table as A vs C, after the B vs C headline; B+ over B repair cost | bplus `test_b_plus_is_paired_against_c_with_the_same_prominence_as_a` |

## 10. Reading rule section 9: denominators, exclusions, power (docs/RESULTS_READING_RULE.md 9)

| Covers | Test |
|---|---|
| exclusion list: only the five 9.3 validity defects, a known scenario id, a reason, who decided and when; no duplicates | sec9 `test_valid_exclusion_entries_pass`, `test_invalid_exclusion_entries_are_refused`, `test_the_allowed_categories_are_exactly_the_rule_9_3_defects` |
| exclusions section lists excluded ids and reasons, says "none" while empty, and still reports the excluded scenarios' results separately | sec9 `test_exclusions_section_says_none_while_empty`, `test_two_denominators_side_by_side_and_excluded_results_reported_separately` |
| original and audited denominators side by side for every headline figure (headline table and every paired comparison) | sec9 `test_two_denominators_side_by_side_and_excluded_results_reported_separately`, `test_summary_shows_both_denominators_in_the_headline_table_and_the_power_note` |
| exclusions apply equally to every method | sec9 `test_exclusions_apply_equally_to_every_method` |
| power note: smallest split that reaches p < 0.05 per denominator, matching the 9.4 example | sec9 `test_power_note_numbers_match_rule_9_4`, `test_summary_shows_both_denominators_in_the_headline_table_and_the_power_note` |
| the freeze records the whole rule doc (sections 1-8 and section 9) and the exclusion list; --final refuses if either changes | sec9 `test_manifest_records_the_whole_rule_doc_and_the_exclusion_list`; acc4 `test_final_refuses_when_any_frozen_file_differs` |

## 11. C0 ignores `alternatives_audit` (DECISIONS E23)

| Covers | Test |
|---|---|
| a C first output carrying the top-level key `alternatives_audit` still gives a valid C0; the key is dropped and recorded, and the raw output is kept as returned | c0keys `test_key_present_c0_drops_it_and_stays_valid` |
| only that key is dropped; any other unexpected key still fails the schema check | c0keys `test_only_the_listed_key_is_dropped_other_unexpected_keys_still_fail` |
| a no-op when the key is absent (also for unparsable, non-object and nested cases); no record field is added | c0keys `test_no_op_when_the_key_is_absent`, `test_record_has_no_dropped_keys_field_when_nothing_was_dropped` |
| every stored real C0 result is reproduced unchanged from its C record | c0keys `test_every_stored_real_c0_result_is_reproduced_unchanged` |

## 12. Acceptance check 4, schema fairness as reinterpreted (DECISIONS E24)

| Covers | Test |
|---|---|
| the final diagnosis schema (CONTRACT 2.4) is identical for A, B and C; the audit never reaches a diagnosis | acc4 `test_final_diagnosis_schema_is_identical_for_a_b_and_c` |
| the shared part of the request response schema is byte-identical between B and C (and A uses B's exactly); C adds only declared C-specific fields | acc4 `test_shared_request_schema_is_byte_identical_between_b_and_c`; harness `test_b_prompt_holds_the_same_telemetry_and_topology_as_c_reads` |
| the check fails on a one-byte change, a reordering, an undeclared added field or an undeclared required entry, and if A and B differ | acc4 `test_fairness_check_accepts_identical_and_declared_c_specific_schemas`, `test_fairness_check_fails_on_any_other_difference`, `test_fairness_check_fails_if_a_and_b_differ` |
| A, B and C use the same model and generation settings and read identical data | acc4 `test_b_and_c_read_identical_data_with_the_same_model_and_settings` |

## 13. B+ as bounded evidence repair (bplus-contract-v2, DECISIONS E27)

| Covers | Test |
|---|---|
| accepted only if every field outside the evidence list is byte-identical (keys, key order, values) | bplus `test_every_other_change_is_rejected`, `test_repair_touching_hypothesis_eids_is_rejected_outside_evidence_changed` |
| evidence list: same item count and order, only eid and claim text may change; any other change rejected | bplus `test_every_other_change_is_rejected`, `test_repair_that_only_fixes_evidence_ids_is_accepted` |
| top answer unchanged | bplus `test_every_other_change_is_rejected`, `test_repair_that_changes_the_answer_is_rejected_and_the_invalid_original_stands` |
| every changed eid and claim text is recorded (incl. the S09-like move of a valid id to another service) | bplus `test_changed_claim_texts_are_recorded_and_allowed`, `test_s09_like_repair_switching_a_valid_id_to_another_service_is_recorded` |
| an unchanged repair is accepted and records nothing | bplus `test_unchanged_repair_is_accepted_and_changes_nothing` |
| re-derivation from stored responses only: no call, previous record kept, logged | bplus `test_rederivation_uses_only_stored_responses_and_keeps_the_previous_record` |

## 14. B+ id-only fixes inside hypotheses (bplus-contract-v3, DECISIONS E28)

| Covers | Test |
|---|---|
| a malformed hypothesis id may change only to the identical substitution applied to an evidence item (same kind, same line number); recorded | bplus `test_mirrored_id_only_fix_in_a_hypothesis_is_accepted_and_recorded`, `test_mirrored_fix_end_to_end_makes_b_plus_valid` |
| rejected: a hypothesis fix not mirrored in the evidence list (S07), a well-formed id moved even if mirrored (S09), kind or line number changed, any other character of a hypothesis changed, an id added | bplus `test_hypothesis_changes_beyond_mirrored_id_only_fixes_are_rejected` |
| re-derivation keeps every previous contract's records as recorded variants | bplus `test_rederivation_keeps_each_previous_contract_variant` |

## 15. Resume of an interrupted final run (DECISIONS E30)

| Covers | Test |
|---|---|
| simulated interruption (mock client raises KeyboardInterrupt mid-call), then resume: only pairs with no recorded attempt are run; every pair ends with exactly one outcome and a result file | resume `test_simulated_interruption_then_resume_attempts_only_pairs_without_a_recorded_attempt`, `test_interruption_on_the_last_call_closes_only_that_pair` |
| a pair cut off mid-attempt is closed as an `interrupted` failure without a call (counts wrong); a derived method then fails with its source | resume `test_simulated_interruption_then_resume_attempts_only_pairs_without_a_recorded_attempt` |
| negative: a recorded failure (API error) is never re-attempted, even with its result file gone | resume `test_resume_cannot_reattempt_a_recorded_failure` |
| a resume with everything recorded makes no call | resume `test_resume_when_every_pair_is_recorded_makes_no_call` |
| resume requires the same freeze tag and tag commit, manifest SHA-256, code commit (clean tree) and methods | resume `test_resume_allowed_only_with_the_same_tag_manifest_commit_and_methods`, `test_interrupted_run_is_the_last_started_without_completed` |
| a plain `--final` restart is refused while a run is interrupted; refusals are logged with timestamps | resume `test_main_refuses_a_restart_and_a_mismatched_resume_and_logs_both` |
| the report states that the run was interrupted and resumed, with timestamps | resume `test_report_states_that_the_run_was_interrupted_and_resumed` |
| sensitivity row: each paired comparison without incidents whose pair was cut off (E32) | resume `test_report_sensitivity_row_excludes_interrupted_pairs` |

## 16. Shared mechanism definitions (shared/mechanism_definitions.txt, DECISIONS E31)

| Covers | Test |
|---|---|
| the file is LF, UTF-8, no title, one trailing newline | defs `test_block_file_is_lf_utf8_with_one_trailing_newline_and_no_title` |
| the block cannot change without RECORDED_SHA256 (and DECISIONS) being updated; a one-byte or line-ending change is caught | defs `test_block_cannot_change_without_the_recorded_hash_being_updated`, `test_hash_check_detects_a_one_byte_change` |
| A, B and B+ send the block byte for byte (system text as sent, and as logged) | defs `test_a_and_b_send_the_block_byte_for_byte`, `test_b_plus_repair_sends_the_block_byte_for_byte` |
| nothing else in the A, B and B+ prompts changed (rules text and repair text pinned) | defs `test_nothing_else_in_the_a_b_and_b_plus_prompts_changed` |
| C embeds the block: **expected to fail** (strict xfail) until the pipeline chat changes C's prompt | defs `test_c_sends_the_block_byte_for_byte` |
| MECHANISMS.md header claims every method only when true; status taken from the texts methods send; never overwrites | defs `test_mechanisms_md_header_claims_every_method_only_when_true`, `test_mechanisms_md_status_reflects_the_texts_methods_send`, `test_mechanisms_md_writer_never_overwrites` |
| E34: rule 2's removed recognition examples never return (system, repair text, requests as sent); no mechanism name or recognition word outside the block; ab-v3 / bplus-repair-v3 hashes pinned | defs `test_removed_hints_do_not_return_in_any_a_b_or_b_plus_prompt`, `test_no_mechanism_recognition_words_outside_the_shared_block`, `test_sent_a_b_and_b_plus_requests_carry_no_removed_hint`, `test_prompt_versions_and_hashes_are_the_e34_ones` |

## 17. Dev mode opens only the dev scenarios (DECISIONS E36)

| Covers | Test |
|---|---|
| the dev list is S01-S10; a listed non-dev file is refused | devsplit `test_dev_scenarios_file_lists_exactly_s01_to_s10`, `test_dev_list_refuses_a_listed_file_that_is_not_a_dev_scenario` |
| dev selection, dev report and an offline dev run open only S01-S10 and no held-out run (file-open spy); same runs as before | devsplit `test_dev_run_selection_opens_only_the_listed_dev_scenarios`, `test_dev_run_selection_is_the_same_runs_as_before`, `test_dev_report_opens_only_the_listed_dev_scenarios_even_with_held_out_exclusions`, `test_offline_dev_run_end_to_end_opens_only_dev_scenarios`, `test_dev_report_refuses_results_outside_the_dev_list` |
| importing the contract validator reads no scenario file | devsplit `test_importing_the_contract_validator_reads_no_scenario_file` |
| --final still loads every scenario; scorer, prompts, shared block and manifest logic unchanged | devsplit `test_final_selection_still_loads_every_held_out_scenario`, `test_final_report_still_loads_every_scenario`, `test_scoring_prompts_shared_block_and_manifest_logic_are_unchanged` |
