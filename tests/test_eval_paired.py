"""Paired method comparisons (B vs C, A vs C, C vs C0), the fixed wording rule, and exploratory raw counts for
ambiguous and insufficient scenarios (statistics correction from review)."""
from __future__ import annotations

import re

import pytest

from eval_helpers import CASCADE, run
from pipeline.mock_client import MockClient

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


def test_never_attempted_incidents_are_the_only_exclusions_and_are_listed_with_the_reason():
    rows = rows_for({"B": "rr", "C": "rrr"})                    # B has no result at all for inc-002
    c = paired_comparison(rows, "dev", "B")
    assert c["n"] == 2 and c["excluded"] == [{"scenario_id": "S90", "incident_id": "inc-002",
                                              "reason": "B was never attempted (no result); C was"}]
    text = "\n".join(render_paired(rows, "dev"))
    assert "- S90 (inc-002): B was never attempted (no result); C was" in text


def test_only_diagnosable_scenarios_enter_the_headline_test():
    rows = rows_for({"B": "rr", "C": "rr"}) + rows_for({"B": "r", "C": "r"}, sc=INS_SC)
    assert paired_comparison(rows, "dev", "B")["n"] == 2


def test_each_comparison_has_the_2x2_table_b_c_and_p():
    rows = rows_for({"A": "wwrw", "B": "rwrw", "C0": "rwwr", "C": "rrrw"})
    text = "\n".join(render_paired(rows, "dev"))
    for name in ("#### B vs C (headline comparison; development figures)", "#### A vs C (development figures)",
                 "#### C0 vs C (development figures)"):
        assert name in text                                                 # dev figures are labelled as such
    test_rows = [{**r, "split": "test"} for r in rows]
    t = "\n".join(render_paired(test_rows, "test"))
    assert "#### B vs C (headline)" in t and "#### A vs C\n" in t and "headline (docs/RESULTS_READING_RULE.md)" in t
    assert "| | C right | C wrong |" in text
    assert "| **B right** | both right: 2 | only B: 0 |" in text
    assert "| **B wrong** | only C: 1 | both wrong: 1 |" in text
    assert "b (only B) = 0, c (only C) = 1, n = 4." in text and "(c - b) / n = +25.0 points" in text
    assert "Exact McNemar p = 1.000." in text
    assert f"Conclusion: {NOT_ESTABLISHED}." in text and f'"{NOT_ESTABLISHED}"' in text


def test_p_is_one_when_there_are_no_discordant_pairs():
    c = paired_comparison(rows_for({"B": "rwrw", "C": "rwrw"}), "dev", "B")
    assert (c["b"], c["c"], c["p"]) == (0, 0, 1.0)


def _summary(rows):
    return render_summary(aggregate(rows), rows, META)


def test_report_never_says_equivalent_or_no_difference():
    for pattern in ({"B": "rrrr", "C": "rrrr"}, {"B": "rwrw", "C": "rrrw"}, {"B": "w" * 10, "C": "r" * 10}):
        text = _summary(rows_for(pattern)).lower()
        assert "equivalent" not in text and "no difference" not in text and "as good as" not in text


def test_single_method_intervals_are_labelled_and_never_used_to_compare():
    text = _summary(rows_for({"B": "rw", "C": "rr"}))
    assert "Exact match, original denominator (single-method 95% interval; not for comparing methods)" in text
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


# ---------------------------------------------------------------- exclusion rule on real runner records

FAILURE_CASES = {
    "503 after retries": ("B", lambda: MockClient(["503"])),
    "parse failure": ("B", lambda: MockClient(["invalid_json"])),
    "unverifiable output (no valid output after repair)": ("C", lambda: MockClient(["invalid_json", "invalid_json"])),
}


def _runner_rows(tmp_path, failing: str, client) -> list[dict]:
    from eval.common import REPO
    from eval.scoring.evidence import eid_index
    from eval.scoring.scorer import score_all
    from eval.scoring.truth import load_scenarios
    other = "C" if failing == "B" else "B"
    recs = [run(CASCADE, [failing], tmp_path / "fail", client=client)[failing],
            run(CASCADE, [other], tmp_path / "ok", client=MockClient(["ok"]))[other]]
    return recs, score_all(recs, load_scenarios(), lambda r: eid_index(REPO / r["run_path"]))


def _assert_counted_wrong_not_excluded(recs, rows, failing):
    assert recs[0]["status"] != "ok"
    c = paired_comparison(rows, "fixture", "B")
    assert c["n"] == 1 and c["excluded"] == []                 # attempted -> never excluded
    assert c["failures_counted_wrong"][failing] == 1
    assert (c["other_correct"] if failing == "B" else c["base_correct"]) == 0   # wrong, and still in n
    text = "\n".join(render_paired(rows, "fixture"))
    assert "Excluded incidents (never attempted by one of the two methods): none." in text


@pytest.mark.parametrize("case", list(FAILURE_CASES))
def test_a_method_that_failed_counts_as_wrong_and_stays_in_n(case, tmp_path):
    failing, client = FAILURE_CASES[case]
    recs, rows = _runner_rows(tmp_path, failing, client())
    _assert_counted_wrong_not_excluded(recs, rows, failing)


def test_timeout_after_retries_with_the_real_client_counts_as_wrong(tmp_path):
    import httpx
    from eval_helpers import cfg, real_client

    def timeout(request):
        raise httpx.ReadTimeout("simulated timeout", request=request)
    c = cfg("gemini", tmp=tmp_path)
    client = real_client(c, httpx.MockTransport(timeout))
    rec = run(CASCADE, ["B"], tmp_path / "fail", client=client, c=c)["B"]
    assert rec["status"] == "api_failure" and rec["failure"]["kind"] == "retries_exhausted"
    assert rec["usage"]["http_retries"] == c.settings.max_http_retries
    other = run(CASCADE, ["C"], tmp_path / "ok", client=MockClient(["ok"]))["C"]
    from eval.common import REPO
    from eval.scoring.evidence import eid_index
    from eval.scoring.scorer import score_all
    from eval.scoring.truth import load_scenarios
    rows = score_all([rec, other], load_scenarios(), lambda r: eid_index(REPO / r["run_path"]))
    _assert_counted_wrong_not_excluded([rec, other], rows, "B")


def test_a_crashed_method_counts_as_wrong_and_stays_in_n(tmp_path, monkeypatch):
    import eval.baselines.registry as reg
    monkeypatch.setitem(reg.METHODS, "B", lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
    recs, rows = _runner_rows(tmp_path, "B", MockClient())
    _assert_counted_wrong_not_excluded(recs, rows, "B")


# ---------------------------------------------------------------- secondary figures and incremental cost

def test_incremental_cost_of_c_over_b_and_unfavourable_secondary_results_are_stated():
    from eval.report import render_end_to_end, secondary_observations
    rows = rows_for({"B": "rr", "C": "rr"})
    for r in rows:                                           # C costs more than B
        r["calls"], r["cost_usd"] = (2, 0.02) if r["method"] == "C" else (1, 0.01)
    per = aggregate(rows)["dev"]
    e2e = "\n".join(render_end_to_end(per))
    assert "| **C over B (incremental: C's extra cost over B)** | 2 | 2 |" in e2e
    sec = "\n".join(secondary_observations(per))
    assert "- Calls, end to end: B 2, C 4. B was better on this figure." in sec
    assert "not proven general superiority" in sec
