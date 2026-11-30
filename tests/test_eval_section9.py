"""RESULTS_READING_RULE section 9: two denominators side by side, the exclusions section, the power note, and the
freeze recording the whole rule doc and the exclusion list."""
from __future__ import annotations

import hashlib

import pytest

from test_eval_paired import rows_for
from eval.common import REPO
from eval.exclusions import CATEGORIES, ExclusionError, validate
from eval.report import (NOT_ESTABLISHED, aggregate, min_one_way_split, render_exclusions, render_power_note,
                         render_summary, render_two_denominators)

META = {"label": "t", "bucket": "b", "model": "m", "commits": [], "call_cap": "4", "token_cap": "1", "supports_n": 0}
EXC = {"scenario_id": "S93", "category": "invalid_distinguishing_eids", "reason": "cited eid L:db:999 does not exist",
       "decided_by": "project lead", "date": "2026-11-27"}


def rows_by_scenario(pattern):
    """rows_for(), but each incident is its own scenario (S90, S91, ...), all diagnosable, split dev."""
    rows = rows_for(pattern)
    for r in rows:
        r["scenario_id"] = f"S9{int(r['incident_id'][-3:])}"
    return rows


# ---------------------------------------------------------------- exclusion list validation

def test_valid_exclusion_entries_pass():
    assert validate([EXC], {"S93"}) == [EXC]
    assert validate([], {"S93"}) == []


@pytest.mark.parametrize("bad,needle", [
    ({**EXC, "category": "too_hard"}, "not an allowed validity defect"),
    ({**EXC, "category": "reviewer_disagreed"}, "not an allowed validity defect"),
    ({**EXC, "scenario_id": "S77"}, "unknown scenario id"),
    ({**EXC, "reason": " "}, "needs non-empty"),
    ({k: v for k, v in EXC.items() if k != "decided_by"}, "needs non-empty"),
])
def test_invalid_exclusion_entries_are_refused(bad, needle):
    with pytest.raises(ExclusionError, match=needle):
        validate([bad], {"S93"})
    with pytest.raises(ExclusionError, match="listed twice"):
        validate([EXC, EXC], {"S93"})


def test_the_allowed_categories_are_exactly_the_rule_9_3_defects():
    rule = (REPO / "docs" / "RESULTS_READING_RULE.md").read_text(encoding="utf-8")
    for text in CATEGORIES.values():
        assert text in rule, text
    assert len(CATEGORIES) == 5


# ---------------------------------------------------------------- report

def test_exclusions_section_says_none_while_empty():
    rows = rows_by_scenario({"B": "rwrw", "C": "rrrw"})
    text = "\n".join(render_exclusions(rows, "dev", []))
    assert "### Exclusions (RESULTS_READING_RULE 9.3)" in text and text.rstrip().endswith("none.")


def test_two_denominators_side_by_side_and_excluded_results_reported_separately():
    # incidents 0..4 = S90..S94; C right on all, B right on S90 and S93 only
    rows = rows_by_scenario({"B": "rwwrw", "C": "rrrrr"})
    audited = [r for r in rows if r["scenario_id"] != "S93"]
    two = "\n".join(render_two_denominators(rows, audited, "dev"))
    assert "| B vs C (headline) | original | 5 | 2/5 | 5/5 | 0 | 3 |" in two
    assert "| B vs C (headline) | audited | 4 | 1/4 | 4/4 | 0 | 3 |" in two
    ex = "\n".join(render_exclusions(rows, "dev", [EXC]))
    assert "- S93: invalid_distinguishing_eids - cited eid L:db:999 does not exist (decided by project lead, 2026-11-27)" in ex
    assert "Results on the excluded scenarios (reported separately" in ex
    assert "| S93 | B | ok | payments / latency_injection | True |" in ex and "| S93 | C |" in ex


def test_summary_shows_both_denominators_in_the_headline_table_and_the_power_note():
    rows = rows_by_scenario({"B": "rwwrwww", "C": "rrrrrrr"})          # S90..S96; S93 excluded -> n 7 vs 6
    text = render_summary(aggregate(rows), rows, META, None, [EXC])
    head = [l for l in text.splitlines() if l.startswith("| C |")][0]
    assert "7/7 = 100.0%" in head and "6/6 = 100.0%" in head                       # original, audited
    assert "Exact match, audited denominator (after exclusions)" in text
    assert "The full paired tables for the audited denominator:" in text
    assert ("original denominator, n = 7 diagnosable scenarios: the smallest split of discordant pairs that can "
            "reach p < 0.05 is 6 vs 0 (p = 0.0312; 5 vs 0 gives p = 0.0625)") in text
    assert "audited denominator, n = 6 diagnosable scenarios: the smallest split" in text
    assert "The exclusion criteria are never adjusted to preserve significance." in text
    low = text.lower()
    assert "equivalent" not in low and "no difference" not in low and "as good as" not in low
    assert NOT_ESTABLISHED in text
    small = render_summary(aggregate(rows[:5] + rows[7:12]), rows[:5] + rows[7:12], META, None, [EXC])
    assert "n = 4 diagnosable scenarios: no split of discordant pairs can reach p < 0.05" in small


def test_exclusions_apply_equally_to_every_method():
    rows = rows_by_scenario({"A": "rrrrr", "B": "rwwrw", "B+": "rwrrw", "C": "rrrrr"})
    audited = [r for r in rows if r["scenario_id"] != "S93"]
    per = aggregate(audited)["dev"]
    assert {m: per[m]["diagnosable"]["n"] for m in per} == {"A": 4, "B": 4, "B+": 4, "C": 4}


def test_power_note_numbers_match_rule_9_4():
    assert min_one_way_split(6) == (6, pytest.approx(0.03125))
    assert min_one_way_split(5) is None
    text = "\n".join(render_power_note(8, 6))
    assert "n = 6 diagnosable scenarios: the smallest split of discordant pairs that can reach p < 0.05 is 6 vs 0 " \
           "(p = 0.0312; 5 vs 0 gives p = 0.0625)" in text


# ---------------------------------------------------------------- freeze

def test_manifest_records_the_whole_rule_doc_and_the_exclusion_list():
    from eval.common import EvalConfig
    from eval.freeze import build_manifest
    m = build_manifest(EvalConfig.load(client="mock"))
    raw = (REPO / "docs" / "RESULTS_READING_RULE.md").read_bytes()
    assert b"## 9. Addendum, 2026-11-27 (pre-freeze)" in raw                      # section 9 is inside the hash
    # The manifest must record the hash of the rule doc as it is now (every section, any later dated addendum);
    # no value is hard-coded here, so a new dated section on main does not break this test (DECISIONS E35).
    assert m["results_reading_rule_sha256"] == hashlib.sha256(raw).hexdigest()
    assert m["exclusions_sha256"] == hashlib.sha256((REPO / "eval" / "exclusions.json").read_bytes()).hexdigest()
