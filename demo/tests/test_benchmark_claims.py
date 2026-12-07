"""Benchmark claims in the demo layer: only the approved held-out figures (run a2cf42354b694fada41ea6adc86bcf1e),
both denominators shown, no parity/superiority wording, and no old figures anywhere under demo/."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from test_demo_server import REPO, env, make_app  # noqa: F401  (fixture reuse)

DEMO = REPO / "demo"
PANEL = DEMO / "static" / "benchmark.html"
REHEARSAL = DEMO / "REHEARSAL.md"


def demo_texts():
    """Every user-facing demo file (page, panel, docs, server strings); not the tests, not the uncommitted design/."""
    for p in [*DEMO.glob("*.md"), *DEMO.glob("static/*.html"), DEMO / "server.py"]:
        yield p, p.read_text(encoding="utf-8")


@pytest.mark.parametrize("bad", [r"\bparity\b", r"superior", r"\b16(\.\d)?\s*[x×]", r"proven explanation",
                                 r"77 of 77", r"65 of 81", r"6\.5k", r"99k", r"tying B", r"on par with"])
def test_no_old_or_forbidden_benchmark_claims(bad):
    hits = [f"{p.relative_to(REPO)}" for p, t in demo_texts() if re.search(bad, t, re.I)]
    assert not hits, (bad, hits)


EXACT_ORIGINAL = {"A": "6/8", "B+": "5/8", "C": "5/8", "B": "4/8"}
EXACT_AUDITED = {"A": "5/6", "B+": "5/6", "B": "4/6", "C": "3/6"}


def _table(html: str, section_id: str) -> dict:
    sec = re.search(rf'<section class="card s6" id="{section_id}">(.*?)</section>', html, re.S).group(1)
    return dict(re.findall(r'<tr><td>([^<]+)</td><td class="n">([^<]+)</td></tr>', sec))


def test_panel_shows_both_denominators_equally_and_only_approved_figures():
    html = PANEL.read_text(encoding="utf-8")
    assert _table(html, "original") == EXACT_ORIGINAL and _table(html, "audited") == EXACT_AUDITED
    assert "original n = 8" in html and "audited n = 6" in html and "S15 and S19" in html and "2 Dec" in html
    assert "No statistically significant paired difference" in html and "does not establish equivalence" in html
    for fig in ("88,304", "1,161,390", "1,593,398", "291,419", "13.2×", "18.0×", "3.3×", "0/92", "24/115", "21/115",
                "2/2", "0/2", "14,959", "6/6", "Traceable, resolvable evidence citations", "not rated yet",
                "Input-token efficiency only"):
        assert fig in html, fig
    assert "not unique to C" in html                     # A also has 0 unresolved: never claim uniqueness
    assert min(float(x) for x in re.findall(r"font(?:-size)?:\s*(?:\d{3}\s+)?(\d+(?:\.\d+)?)px", html)) >= 13
    assert not re.search(r"""(?:src|href)\s*=\s*["']https?://""", html)


def test_rehearsal_states_the_approved_result_and_honest_limits():
    t = REHEARSAL.read_text(encoding="utf-8")
    for fig in ("A 6/8, B+ 5/8, C 5/8, B 4/8", "A 5/6, B+ 5/6, B 4/6, C 3/6", "88,304", "1,161,390", "13.2×",
                "0 of C's 92", "24/115", "21/115", "2/2 insufficient-evidence", "0/2 ambiguous", "14,959",
                "does not establish equivalence", "## Honest limits", "S10/A pair", "S20", "4/12", "3/12", "resumed",
                "DECISIONS #91", "because the saved\n    C result is correct", "S09"):
        assert fig in t, fig
    # rehearsal order: S06, drawer, graph, S05, S10, mock fresh incident, benchmark panel
    script = t[t.index("## Script"):t.index("## Live validation")]
    order = ["S06-7", "L:payments:43", "Inferred root cause", "S05-7", "S10-7", "mock client", "/demo/benchmark"]
    pos = [script.index(x) for x in order]
    assert pos == sorted(pos), dict(zip(order, pos))


def test_benchmark_panel_is_served(env):
    r = make_app().get("/demo/benchmark")
    assert r.status_code == 200 and "Held-out benchmark result" in r.text
