"""Paired method comparisons (B vs C, A vs C, C vs C0), the fixed wording rule, and exploratory raw counts for
ambiguous and insufficient scenarios (statistics correction from review)."""
from __future__ import annotations

import re

import pytest

from test_eval_scorer import AMB_SC, DIAG_SC, IDX, INS_SC, abstain, diag, result
import test_scoring_rules as ref

from eval.report import (NOT_ESTABLISHED, aggregate, mcnemar_exact, paired_comparison, paired_verdict,
                         render_paired, render_summary)
from eval.scoring.scorer import score_result

META = {"label": "t", "bucket": "b", "model": "m", "commits": [], "call_cap": "4", "token_cap": "1", "supports_n": 0}


def rows_for(pattern: dict[str, str], sc=DIAG_SC) -> list[dict]:
    """pattern: method -> string of 'r' (right) / 'w' (wrong) / 'f' (API failure), one char per incident."""
    out = []
    for m, marks in pattern.items():
        for i, ch in enumerate(marks):
            if ch == "f":
                res = result(None, method=m, status="api_failure", failure={"kind": "http", "status": 503})
            else:
                res = result(diag() if ch == "r" else diag(root_cause_component="gateway"), method=m)
            res["incident_id"] = f"inc-{i:03d}"
            out.append(score_result(res, sc, IDX))
    return out


def test_counts_and_difference_are_paired():
    # incidents:      0 1 2 3 4 5 6 7 8 9
    rows = rows_for({"B": "rrrwwwwwrw", "C": "rrrrrrrwww"})
    c = paired_comparison(rows, "dev", "B")
    assert (c["n"], c["other_correct"], c["base_correct"]) == (10, 4, 7)
    assert (c["both_correct"], c["both_wrong"], c["only_other"], c["only_base"]) == (3, 2, 1, 4)
    assert c["diff"] == pytest.approx((4 - 1) / 10)
    assert c["p"] == pytest.approx(mcnemar_exact(4, 1)) == pytest.approx(0.375)
    assert paired_verdict(c) == NOT_ESTABLISHED


def test_failures_count_as_wrong():
    rows = rows_for({"B": "ff", "C": "rf"})
    c = paired_comparison(rows, "dev", "B")
    assert (c["both_wrong"], c["only_base"], c["only_other"]) == (1, 1, 0)


def test_a_difference_is_claimed_only_when_the_paired_test_establishes_it():
    c = paired_comparison(rows_for({"B": "w" * 10, "C": "r" * 10}), "dev", "B")
    assert c["p"] < 0.05 and paired_verdict(c).startswith("C was more accurate than B on these 10 paired")
    c = paired_comparison(rows_for({"A": "r" * 10, "C": "w" * 10}), "dev", "A")
    assert paired_verdict(c).startswith("A was more accurate than C")
    c = paired_comparison(rows_for({"B": "rrrr", "C": "rrrr"}), "dev", "B")
    assert c["p"] == 1.0 and paired_verdict(c) == NOT_ESTABLISHED       # identical results: still not "equivalent"


def test_unpaired_incidents_are_left_out_and_reported():
    rows = rows_for({"B": "rr", "C": "rrr"})
    c = paired_comparison(rows, "dev", "B")
    assert c["n"] == 2 and c["unpaired_base"] == 1
    assert "(unpaired, left out)" in "\n".join(render_paired(rows, "dev"))


def test_only_diagnosable_scenarios_enter_the_headline_test():
    rows = rows_for({"B": "rr", "C": "rr"}) + rows_for({"B": "r", "C": "r"}, sc=INS_SC)
    assert paired_comparison(rows, "dev", "B")["n"] == 2


def test_all_three_comparisons_are_rendered_with_every_count():
    rows = rows_for({"A": "wwrw", "B": "rwrw", "C0": "rwwr", "C": "rrrw"})
    text = "\n".join(render_paired(rows, "dev"))
    for name in ("| B vs C (headline) |", "| A vs C |", "| C0 vs C |"):
        assert name in text
    for col in ("Other correct", "C correct", "Both correct", "Both wrong", "Only other right", "Only C right",
                "Paired difference", "Exact McNemar p"):
        assert col in text
    assert f'"{NOT_ESTABLISHED}"' in text                                   # the wording rule is stated


def _summary(rows):
    return render_summary(aggregate(rows), rows, META)


def test_report_never_says_equivalent_or_no_difference():
    for pattern in ({"B": "rrrr", "C": "rrrr"}, {"B": "rwrw", "C": "rrrw"}, {"B": "w" * 10, "C": "r" * 10}):
        text = _summary(rows_for(pattern)).lower()
        assert "equivalent" not in text and "no difference" not in text


def test_single_method_intervals_are_labelled_and_never_used_to_compare():
    text = _summary(rows_for({"B": "rw", "C": "rr"}))
    assert "Exact match (single-method 95% interval; not for comparing methods)" in text
    assert "never used to compare methods" in text


def test_ambiguous_and_insufficient_are_raw_counts_labelled_exploratory():
    amb = {**AMB_SC, "split": "dev"}
    rows = (rows_for({"B": "r", "C": "r"}) +
            [score_result({**result(abstain([ref.LAT, ref.RES]), method=m), "incident_id": "inc-a"}, amb, IDX)
             for m in ("B", "C")] +
            [score_result({**result(abstain([]), method=m), "incident_id": "inc-i"}, INS_SC, IDX) for m in ("B", "C")])
    text = _summary(rows)
    per_class = text[text.index("### Per class"):text.index("### Diagnosable: secondary")]
    assert "Ambiguous (exploratory, raw counts)" in per_class and "Insufficient (exploratory, raw counts)" in per_class
    b_row = [l for l in per_class.splitlines() if l.startswith("| B |")][0]
    cells = [x.strip() for x in b_row.split("|")[1:-1]]
    assert cells[2] == "1/1" and cells[3] == "1/1"                           # no percentage, no interval
    sec = text[text.index("### Ambiguous and insufficient"):text.index("### Coverage")]
    assert "exploratory, raw counts only" in sec and "%" not in sec.split("\n", 2)[2]
    cov = text[text.index("### Coverage"):text.index("### Evidence integrity")]
    assert "correct_abstain (ambiguous+insufficient; exploratory, raw counts)" in cov
    assert re.search(r"\| B \| [^|]+ \| [^|]+ \| 2/2 \|", cov)
