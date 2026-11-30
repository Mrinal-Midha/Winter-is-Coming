"""Hand-scoring sheets for independent verification (docs/VERIFICATION.md).

  python -m eval.audit              # sheets for the dev results  -> eval/audit/dev/<scenario_id>.md
  python -m eval.audit --final      # sheets for the logged final run -> eval/audit/final/<scenario_id>.md
  python -m eval.audit --smoke      # sheets for the smoke results  -> eval/audit/smoke/<scenario_id>.md

One sheet per scenario: id, class, ground truth, pointers to the telemetry (file and line for every eid that
matters), each method's output, and the score the scorer computed with the rule and the reason, so another
person can recompute every score by hand. Mock results are refused (their numbers mean nothing).
eval/audit/ is the one place outside scenarios/ where ground-truth text may appear (CONTRACT 2.7); the
canary (evaluator_only) is still left out.
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

from .common import REPO, RESULTS, now_iso
from .report import load_results
from .scoring.evidence import cited_eids, eid_index, resolve
from .scoring.scorer import score_result
from .scoring.truth import load_scenarios, public_truth

AUDIT = REPO / "eval" / "audit"

RULES = {
    "diagnosable": "Correct only if abstain=false AND root_cause_component AND mechanism both equal the truth. "
                   "abstain=true is wrong (unnecessary abstain). mechanism=null (method R) is never an exact match.",
    "ambiguous": "Correct only if ALL, checked in this order (first failure decides): (1) abstain=true; "
                 "(2) 2 to 3 hypotheses; (3) pairwise distinct (component, mechanism); (4) every pair is in the "
                 "consistent_set; (5) every hypothesis has a supporting eid that resolves; "
                 "(6) additional_evidence_needed is non-empty.",
    "insufficient": "Correct only if abstain=true (hypotheses may be empty).",
}
COMMON = ("For every class: an API failure or an invalid output (schema violation, unparsable JSON) is incorrect "
          "and stays in the denominator.")


def _eids_in(text: str) -> list[str]:
    import re
    rx = re.compile(r"(?<![A-Za-z0-9_:])(?:L:[a-z][a-z0-9_-]*:[1-9]\d*|M:[a-z][a-z0-9_-]*:[a-z0-9_]+:[1-9]\d*"
                    r"|S:[A-Za-z0-9_.-]*[A-Za-z0-9_])(?![A-Za-z0-9_])")
    return rx.findall(text)


def _record_line(run_dir: Path, eid: str) -> str:
    r = resolve(run_dir, eid)
    return f"`{eid}` -> {r['file']} line {r['line']}: `{r['text']}`" if r else f"`{eid}` -> **does not resolve**"


def sheet(scenario: dict, results: list[dict]) -> str:
    sc = public_truth(scenario)
    run_dir = REPO / results[0]["run_path"]
    idx = eid_index(run_dir)
    L = [f"# Audit sheet: {sc['scenario_id']}", "",
         f"- Class: **{sc['diagnosability']}**; split: {sc['split']}; pattern: {sc.get('pattern')}",
         f"- Scenario file: `{scenario['_file']}` (evaluator_only omitted here)",
         f"- Telemetry: `{results[0]['run_path']}/telemetry/` (logs.jsonl, metrics.jsonl, spans.jsonl); "
         f"telemetry SHA-256 `{results[0]['telemetry_sha256']}`; opaque incident id `{results[0]['incident_id']}`",
         f"- Eids are 1-based line numbers: `L:<service>:<line>` logs, `M:<service>:<metric>:<line>` metrics, "
         f"`S:<span_id>` spans.", "",
         "## Ground truth", "",
         f"- root cause: **{sc['initiating_component']}**, mechanism: **{sc['mechanism']}**",
         f"- affected services: {', '.join(sc.get('affected_services') or []) or '(none)'}",
         f"- consistent_set: {', '.join(f'({p['component']}, {p['mechanism']})' for p in sc.get('consistent_set') or []) or '(empty)'}",
         "", "### Distinguishing evidence and the records it cites", ""]
    for de in sc.get("distinguishing_evidence") or []:
        L.append(f"- {de}")
        for e in _eids_in(de):
            L.append(f"  - {_record_line(run_dir, e)}")
    L += ["", "## Scoring rule for this class", "", RULES[sc["diagnosability"]], "", COMMON, "",
          "## Method outputs and the scorer's verdict", ""]
    for r in sorted(results, key=lambda x: ("B", "C", "A", "B+", "C0", "R", "ABSTAIN").index(x["method"])
                    if x["method"] in ("B", "C", "A", "B+", "C0", "R", "ABSTAIN") else 9):
        row = score_result(r, scenario, idx)
        d = r.get("diagnosis") or {}
        L += [f"### {r['method']}  ->  {'CORRECT' if row['correct'] else 'WRONG'}", "",
              f"- result file: `{r.get('_file')}`; client: {r['client']}; status: {row['status']}",
              f"- scorer reason: {row['reason']}",
              f"- abstain: {d.get('abstain')}; abstain_reason: {d.get('abstain_reason')}",
              f"- stated root cause: {d.get('root_cause_component')} / {d.get('mechanism')}; "
              f"confidence {d.get('confidence')}",
              f"- affected_components: {d.get('affected_components')}"]
        for i, h in enumerate(d.get("hypotheses") or [], start=1):
            if not isinstance(h, dict):
                continue
            ok = [e for e in h.get("supporting_eids") or [] if e in idx]
            L.append(f"- hypothesis {i}: ({h.get('component')}, {h.get('mechanism')}) likelihood "
                     f"{h.get('likelihood')}; supporting eids that resolve: {ok or 'NONE'}; "
                     f"in consistent_set: {(h.get('component'), h.get('mechanism')) in {(p['component'], p['mechanism']) for p in sc.get('consistent_set') or []}}")
        L.append(f"- additional_evidence_needed: {d.get('additional_evidence_needed')}")
        cited = sorted(set(cited_eids(d)))
        if cited:
            L.append("- every cited eid:")
            L += [f"  - {_record_line(run_dir, e)}" for e in cited]
        if r.get("failure"):
            L.append(f"- failure: {r['failure']}")
        L += ["", "Recompute: [ ] agree with the scorer   [ ] disagree (why): ________________", ""]
    return "\n".join(L)


def build(bucket: str, out_root: Path = AUDIT) -> list[Path]:
    results = load_results(RESULTS / bucket)
    mock = [r["_file"] for r in results if r.get("client") != "gemini"]
    if mock:
        raise SystemExit(f"refusing: {len(mock)} result(s) were not produced by the real client, e.g. {mock[0]}")
    scen = load_scenarios()
    by = defaultdict(list)
    for r in results:
        by[r["scenario_id"]].append(r)
    out_dir = out_root / bucket
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for sid, rs in sorted(by.items()):
        p = out_dir / f"{sid}.md"
        p.write_text(sheet(scen[sid], rs), encoding="utf-8")
        paths.append(p)
    (out_dir / "INDEX.md").write_text("\n".join(
        [f"# Audit sheets ({bucket})", "", f"Generated {now_iso()} from `results/{bucket}/`.", ""] +
        ([f"- [{p.stem}]({p.name})" for p in paths] or ["No real-client results exist for this bucket yet."])) + "\n",
        encoding="utf-8")
    return paths


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--final", action="store_true")
    g.add_argument("--smoke", action="store_true")
    a = ap.parse_args(argv)
    bucket = "final" if a.final else ("smoke" if a.smoke else "dev")
    if a.final:
        from .freeze import completed_final_runs
        if not completed_final_runs():
            print("REFUSED: no logged --final run; test-split sheets exist only after one.")
            return 2
    paths = build(bucket)
    print(f"{len(paths)} sheet(s) in eval/audit/{bucket}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
