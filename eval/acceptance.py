"""Produce the stored real-client data that ACCEPTANCE check 1 needs (the other checks read results/dev and
the logged final run).

  python -m eval.acceptance check1      # run C three times and B three times on S01 (no cache), store under
                                        # results/acceptance/check1/

Needs S01 in benchmark/ (or runs/) and a working GEMINI_MODEL. The tests under tests/acceptance/ skip, with the
reason, until this data exists.
"""
from __future__ import annotations

import sys

from .baselines.llm import make_client
from .common import RESULTS, EvalConfig, log_attempt
from .run import run_incident
from .scoring.truth import find_run

CHECK1 = RESULTS / "acceptance" / "check1"


def check1() -> int:
    cfg = EvalConfig.load(client="gemini")
    ref = find_run("S01")
    if ref is None or ref.source == "fixtures":
        log_attempt("acceptance-check1", "refused: S01 has no run", config=cfg.public())
        print("S01 has no run in benchmark/ or runs/ yet.")
        return 2
    cfg.settings.use_cache = False          # three independent live runs, not cache replays
    client = make_client(cfg)
    for i in (1, 2, 3):
        run_incident(ref, ["C"], cfg, CHECK1 / f"run{i}", client=client)
    for i in (1, 2, 3):                     # three live B runs too, for a like-for-like view of run-to-run variation
        run_incident(ref, ["B"], cfg, CHECK1 / "B" / f"run{i}", client=client)
    print(f"stored under {CHECK1}")
    return 0


if __name__ == "__main__":
    if sys.argv[1:] != ["check1"]:
        print(__doc__)
        sys.exit(2)
    sys.exit(check1())
