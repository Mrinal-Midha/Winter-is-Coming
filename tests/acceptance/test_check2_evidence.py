"""ACCEPTANCE check 2: evidence integrity (docs/ACCEPTANCE.md)."""
from __future__ import annotations

import pytest

from acceptance_data import real_results
from eval_helpers import CASCADE, run
from pipeline.mock_client import MockClient
from eval.common import REPO
from eval.scoring.evidence import cited_eids, eid_index


def test_every_eid_in_cs_accepted_dev_outputs_resolves():
    rs = [r for r in real_results("dev") if r["method"] == "C" and r["status"] == "ok"]
    if not rs:
        pytest.skip("no real C results on dev scenarios yet (python -m eval.run --dev)")
    bad = {r["scenario_id"]: sorted(set(cited_eids(r["diagnosis"])) - eid_index(REPO / r["run_path"])) for r in rs}
    bad = {k: v for k, v in bad.items() if v}
    assert not bad, f"integrity violations (a bug for C): {bad}"


def test_invented_eid_is_rejected_or_flagged_never_silently_kept(tmp_path):
    rec = run(CASCADE, ["C"], tmp_path, client=MockClient(["invented_eids", "invented_eids"]))["C"]
    v = rec["pipeline"]["verifier"]
    flagged = [x for x in v["first_pass"] if "99999" in str(x) or "nosuch" in str(x)]
    assert flagged, v["first_pass"]
    d = rec["diagnosis"]
    assert not any("99999" in e or "nosuch" in e for e in cited_eids(d))          # not kept ...
    assert any("verifier" in u for u in d["uncertainties"])                       # ... and flagged in the output
