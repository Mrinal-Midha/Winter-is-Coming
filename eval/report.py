"""Report builder: scores the stored results and writes
  results/summary.md          headline B vs C (A as reference), every class, pattern, failure, cost figure
  results/per_scenario.csv    one row per (scenario, method), EVERY miss included, with the scorer's reason
  results/scores_<bucket>.json  the raw scores (byte-identical when re-run on the same stored outputs)
  results/supports_sample.csv  a sample of cited evidence for the manual "supports" review

  python -m eval.report              # dev results (results/dev/)
  python -m eval.report --final      # results of the logged final run (results/final/)

Refuses any result whose "client" is not "gemini" (mock or missing), any fixture result, and test-split
results outside a final report. Every percentage is printed with its count n and a 95% Wilson interval.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import sys
from collections import defaultdict
from pathlib import Path

from .common import RESULTS, read_json, sha256_text, write_json
from .scoring.evidence import eid_index, resolve
from .scoring.scorer import score_all
from .scoring.truth import load_scenarios
from .common import REPO

HEADLINE_LLM = ("B", "C", "A", "C0")
CLASSES = ("diagnosable", "ambiguous", "insufficient")
SUPPORTS_SAMPLE_SIZE = 30
SUPPORTS_SEED = 20261126

LIMITATIONS = {
    "A": "Sees raw logs only: no metrics, no spans, no topology. It cannot see a latency rise or a resource "
         "saturating, and it cannot tell callers from dependencies, so it tends to blame the loudest logger.",
    "B": "Sees the same raw telemetry and topology as C, but must find onsets, order them and follow the call "
         "graph itself inside one prompt. Long windows can exceed the token cap (truncation reported), and it "
         "has no verifier: invented or wrong eids and over-confident answers pass through unchanged.",
    "C0": "Gets C's evidence bundle (onsets, ranking, traces) but makes one call with no verifier and no "
          "abstention gates, so citation errors and confident answers on ambiguous or insufficient incidents "
          "are not caught. It isolates how much comes from the bundle versus the multi-step pipeline.",
    "R": "No model and no mechanism: blames the service with the most ERROR log lines. In a cascade the "
         "most visible service (often the gateway) is usually a victim, not the origin. Scored on component "
         "localization only; it never abstains, so it fails every ambiguous and insufficient scenario.",
    "ABSTAIN": "Always abstains. It passes insufficient scenarios and nothing else; it is the floor that shows "
               "abstention alone cannot win (ambiguous needs 2-3 valid hypotheses).",
    "C": "Our pipeline. Its deterministic pre-analysis can be wrong (onset thresholds, ranking), and its "
         "abstention gates can over-abstain; it makes more calls than B (repair retry), reported in the cost table.",
}


class RefusedResults(Exception):
    pass


# ---------------------------------------------------------------- statistics

def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, centre - half), min(1.0, centre + half))


def pct(k: int, n: int) -> str:
    if n == 0:
        return "n=0 (no data)"
    lo, hi = wilson(k, n)
    return f"{k}/{n} = {100 * k / n:.1f}% [95% CI {100 * lo:.1f}-{100 * hi:.1f}]"


# ---------------------------------------------------------------- loading

def load_results(bucket_dir: Path) -> list[dict]:
    out = []
    for f in sorted(Path(bucket_dir).rglob("*.json")):
        rec = read_json(f)
        if isinstance(rec, dict) and "diagnosis" in rec:
            rec["_file"] = f.relative_to(REPO).as_posix() if f.is_relative_to(REPO) else str(f)
            out.append(rec)
    return out


def check_results(results: list[dict], final: bool) -> None:
    """The report builder refuses mock or unlabelled results, fixtures, and test results outside --final."""
    problems = []
    for r in results:
        where = r.get("_file", "?")
        if r.get("client") != "gemini":
            problems.append(f"{where}: client is {r.get('client')!r}; only real (gemini) results may be reported")
        if r.get("split") == "fixture":
            problems.append(f"{where}: fixture result; fixtures never count in reported metrics")
        if r.get("split") == "test" and not final:
            problems.append(f"{where}: test-split result outside a --final report")
    if problems:
        raise RefusedResults("refusing to build the report:\n  - " + "\n  - ".join(problems[:30]))


# ---------------------------------------------------------------- aggregation

def _rows(rows, **match):
    return [r for r in rows if all(r.get(k) == v for k, v in match.items())]


def method_order(rows) -> list[str]:
    present = {r["method"] for r in rows}
    return [m for m in ("B", "C", "A", "C0", "R", "ABSTAIN") if m in present]


def aggregate(rows: list[dict]) -> dict:
    """Every figure in the summary, per split and method (and class / pattern), with k and n."""
    agg = {}
    for split in sorted({r["split"] for r in rows}):
        s_rows = _rows(rows, split=split)
        per = {}
        for m in method_order(s_rows):
            mr = _rows(s_rows, method=m)
            d = {"n_total": len(mr)}
            for cls in CLASSES:
                cr = _rows(mr, **{"class": cls})
                d[cls] = {"n": len(cr), "correct": sum(r["correct"] for r in cr)}
            dg = _rows(mr, **{"class": "diagnosable"})
            d["diagnosable"].update(
                component=sum(bool(r["component_correct"]) for r in dg),
                mechanism=sum(bool(r["mechanism_correct"]) for r in dg),
                top3_weak=sum(bool(r["top3_component_weak"]) for r in dg),
                unnecessary_abstain=sum(r["unnecessary_abstain"] for r in dg),
                f1_answered=[r["affected_f1"] for r in dg if r["affected_f1"] is not None])
            amb = _rows(mr, **{"class": "ambiguous"})
            d["ambiguous"].update(abstain=sum(r["abstain"] for r in amb),
                                  true_cause_in_hyps=sum(r["true_cause_in_hypotheses"] for r in amb))
            ins = _rows(mr, **{"class": "insufficient"})
            d["insufficient"].update(abstain=sum(r["abstain"] for r in ins))
            answered = [r for r in mr if r["answered"]]
            nd = [r for r in mr if r["class"] in ("ambiguous", "insufficient")]
            d.update(
                answered=len(answered), correct_answered=sum(r["correct"] for r in answered),
                correct_abstain=sum(r["abstain"] for r in nd), n_nondiag=len(nd),
                api_failures=sum(r["failure_kind"] == "api" for r in mr),
                investigation_failures=sum(r["failure_kind"] == "investigation" for r in mr),
                invalid_outputs=sum(r["status"] in ("invalid_output", "error") for r in mr),
                cited=sum(r["n_cited"] for r in mr), resolved=sum(r["n_resolved"] for r in mr),
                outputs_with_violation=sum(bool(r["unresolved_eids"]) for r in mr),
                outputs_citing=sum(r["n_cited"] > 0 for r in mr),
                truncated=[r["scenario_id"] for r in mr if r["truncated"]],
                cost={k: round(sum(r[k] or 0 for r in mr), 6) for k in
                      ("calls", "input_tokens", "output_tokens", "latency_s", "http_retries", "http_429", "cost_usd")},
                patterns={p: (sum(r["correct"] for r in _rows(mr, pattern=p)), len(_rows(mr, pattern=p)))
                          for p in sorted({r["pattern"] for r in mr}, key=lambda x: int(str(x)[1:]) if str(x)[1:].isdigit() else 99)},
            )
            per[m] = d
        agg[split] = per
    return agg


# ---------------------------------------------------------------- writing

CSV_COLS = ["split", "scenario_id", "pattern", "class", "method", "client", "status", "failure_kind", "correct",
            "reason", "abstain", "answered", "pred_component", "pred_mechanism", "truth_component",
            "truth_mechanism", "n_hypotheses", "component_correct", "mechanism_correct", "top3_component_weak",
            "affected_f1", "unnecessary_abstain", "appropriate_abstain", "true_cause_in_hypotheses", "n_cited",
            "n_resolved", "unresolved_eids", "truncated", "records_dropped", "calls", "input_tokens",
            "output_tokens", "latency_s", "http_retries", "http_429", "cost_usd", "incident_id", "run_id"]


def write_csv(rows: list[dict], path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_COLS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: (";".join(v) if isinstance(v, list) else v) for k, v in r.items()})


def supports_sample(results: list[dict], path: Path, k: int = SUPPORTS_SAMPLE_SIZE) -> int:
    """Random (seeded) sample of cited evidence claims for the manual 'supports' review."""
    items = []
    for r in results:
        d = r.get("diagnosis") or {}
        for ev in d.get("evidence") or []:
            if isinstance(ev, dict) and isinstance(ev.get("eid"), str):
                rec = resolve(REPO / r["run_path"], ev["eid"])
                items.append({"split": r["split"], "scenario_id": r["scenario_id"], "method": r["method"],
                              "eid": ev["eid"], "claim": ev.get("claim", ""), "resolves": rec is not None,
                              "record": rec["text"] if rec else "", "supports (yes/no/partly)": "",
                              "reviewer": "", "notes": ""})
    items.sort(key=lambda x: (x["split"], x["scenario_id"], x["method"], x["eid"], x["claim"]))
    sample = random.Random(SUPPORTS_SEED).sample(items, min(k, len(items))) if items else []
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = ["split", "scenario_id", "method", "eid", "claim", "resolves", "record", "supports (yes/no/partly)",
            "reviewer", "notes"]
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(sample)
    return len(sample)


def render_summary(agg: dict, rows: list[dict], meta: dict) -> str:
    L = [f"# Evaluation summary ({meta['label']})", ""]
    L += [f"- Results: `{meta['bucket']}` ({len(rows)} scored results). Model: `{meta['model']}`. "
          f"Client: real Gemini only (mock and fixture results are refused).",
          f"- Commit(s) that produced the results: {', '.join(meta['commits']) or 'n/a'}.",
          f"- Scoring: docs/SCORING_SPEC.md v1.1 (`eval/scoring/scorer.py`). Every percentage shows k/n and a 95% "
          f"Wilson interval. API failures and investigation failures both stay in every denominator.",
          f"- Per-scenario rows, including every miss and the scorer's reason: `results/per_scenario.csv`.", ""]
    if not rows:
        L += ["**No results to report.** No benchmark scenario has been run with the real client yet, so there are "
              "no accuracy figures. Nothing in this repository supports any accuracy claim until this table is "
              "filled from actual runs.", ""]
    for split, per in agg.items():
        title = {"test": "held-out scenarios (test split, final run)", "dev": "dev split"}.get(split, split)
        L += [f"## {title}", ""]
        n_cls = {c: per[next(iter(per))][c]["n"] for c in CLASSES} if per else {}
        L += [f"Scenarios: " + ", ".join(f"{c} n={n_cls.get(c, 0)}" for c in CLASSES), ""]
        L += ["### Headline: exact match on (component, mechanism), diagnosable scenarios", "",
              "| Method | Exact match | Role |", "|---|---|---|"]
        roles = {"B": "baseline (headline comparison)", "C": "our pipeline (headline comparison)",
                 "A": "reference (raw logs only)", "C0": "ablation (bundle, one call, no verifier)"}
        for m in HEADLINE_LLM:
            if m in per:
                d = per[m]["diagnosable"]
                L.append(f"| {m} | {pct(d['correct'], d['n'])} | {roles[m]} |")
        if "R" in per:
            d = per["R"]["diagnosable"]
            L.append(f"| R | component localization only: {pct(d['component'], d['n'])} | no-LLM most-errors rule; "
                     f"excluded from the exact-match headline |")
        if "ABSTAIN" in per:
            d = per["ABSTAIN"]["diagnosable"]
            L.append(f"| always-abstain | {pct(d['correct'], d['n'])} | reference |")
        L.append("")
        L += ["### Per class (correct under SCORING_SPEC section 2)", "",
              "| Method | Diagnosable | Ambiguous | Insufficient |", "|---|---|---|---|"]
        for m, d in per.items():
            L.append(f"| {m} | " + " | ".join(pct(d[c]["correct"], d[c]["n"]) for c in CLASSES) + " |")
        L += ["", "### Diagnosable: secondary figures (never the headline)", "",
              "| Method | Component only | Mechanism only | Top-3 component (weak: 3 of 5 services) | "
              "Affected F1 (mean over answered) | Unnecessary abstain |", "|---|---|---|---|---|---|"]
        for m, d in per.items():
            x = d["diagnosable"]
            f1 = x["f1_answered"]
            f1s = f"{sum(f1) / len(f1):.3f} (n={len(f1)})" if f1 else "n=0"
            L.append(f"| {m} | {pct(x['component'], x['n'])} | {pct(x['mechanism'], x['n'])} | "
                     f"{pct(x['top3_weak'], x['n'])} | {f1s} | {pct(x['unnecessary_abstain'], x['n'])} |")
        L += ["", "### Ambiguous and insufficient: abstention and secondary diagnostics", "",
              "| Method | Ambiguous: abstained | Ambiguous: true cause among hypotheses (secondary only) | "
              "Insufficient: abstained |", "|---|---|---|---|"]
        for m, d in per.items():
            a, i = d["ambiguous"], d["insufficient"]
            L.append(f"| {m} | {pct(a['abstain'], a['n'])} | {pct(a['true_cause_in_hyps'], a['n'])} | "
                     f"{pct(i['abstain'], i['n'])} |")
        L += ["", "### Coverage, abstention and failures (all scenarios of this split)", "",
              "| Method | Coverage (answered) | Accuracy on answered | correct_abstain (ambiguous+insufficient) | "
              "unnecessary_abstain (diagnosable) | API failures | Investigation failures (incl. invalid output) |",
              "|---|---|---|---|---|---|---|"]
        for m, d in per.items():
            dg = d["diagnosable"]
            L.append(f"| {m} | {pct(d['answered'], d['n_total'])} | {pct(d['correct_answered'], d['answered'])} | "
                     f"{pct(d['correct_abstain'], d['n_nondiag'])} | {pct(dg['unnecessary_abstain'], dg['n'])} | "
                     f"{d['api_failures']} of {d['n_total']} | {d['investigation_failures']} of {d['n_total']} "
                     f"({d['invalid_outputs']} invalid output) |")
        L += ["", "### Evidence integrity (automatic `resolves` only; `supports` is the manual sample)", "",
              "| Method | Cited eids that resolve | Outputs with an unresolved eid (integrity violation) |",
              "|---|---|---|"]
        for m, d in per.items():
            L.append(f"| {m} | {pct(d['resolved'], d['cited'])} | {pct(d['outputs_with_violation'], d['outputs_citing'])} |")
        L += ["", "### Per pattern (correct / n)", "", "| Method | " + " | ".join(
            sorted({p for d in per.values() for p in d['patterns']}, key=lambda x: int(str(x)[1:]))) + " |"]
        pats = sorted({p for d in per.values() for p in d["patterns"]}, key=lambda x: int(str(x)[1:]))
        L.append("|---|" + "---|" * len(pats))
        for m, d in per.items():
            L.append(f"| {m} | " + " | ".join(
                (f"{d['patterns'][p][0]}/{d['patterns'][p][1]}" if p in d["patterns"] else "-") for p in pats) + " |")
        L += ["", "### Cost (all calls, including C's repair calls and every HTTP retry)", "",
              "| Method | Calls | Input tokens | Output tokens | Latency (s) | Cost (USD, price config) | "
              "HTTP retries | HTTP 429s | Calls per incident |", "|---|---|---|---|---|---|---|---|---|"]
        for m, d in per.items():
            c = d["cost"]
            L.append(f"| {m} | {c['calls']} | {c['input_tokens']} | {c['output_tokens']} | {c['latency_s']:.1f} | "
                     f"{c['cost_usd']:.4f} | {c['http_retries']} | {c['http_429']} | "
                     f"{(c['calls'] / d['n_total']) if d['n_total'] else 0:.2f} |")
        L += ["", f"C call cap per incident: {meta['call_cap']}. A/B prompt token cap: {meta['token_cap']}.", ""]
        L += ["### Truncated incidents (reported separately)", ""]
        tr = {m: d["truncated"] for m, d in per.items() if d["truncated"]}
        L += ([f"- {m}: {', '.join(v)}" for m, v in tr.items()] if tr else ["- none"]) + [""]
    L += ["## Each baseline's specific limitation", ""]
    L += [f"- **{m}**: {LIMITATIONS[m]}" for m in ("A", "B", "C0", "R", "ABSTAIN", "C")]
    L += ["", "## Reading these numbers", "",
          "- Fixture runs are plumbing tests and never appear here.",
          "- Dev scenarios may have been used for tuning; only test-split numbers from a logged `--final` run "
          "(eval/final_runs.log) are held-out results. Say \"held-out scenarios\", not \"unknown patterns\".",
          f"- Manual `supports` review sample: `results/supports_sample.csv` ({meta['supports_n']} cited claims, "
          f"seed {SUPPORTS_SEED}); `resolves` and `supports` are never merged into one score.", ""]
    return "\n".join(L)


def build_report(final: bool = False, reserve: bool = False, results_dir: Path = RESULTS,
                 out_dir: Path | None = None) -> Path:
    bucket = "final_reserve" if (final and reserve) else ("final" if final else "dev")
    out_dir = Path(out_dir or results_dir)
    results = load_results(Path(results_dir) / bucket)
    check_results(results, final)
    scen = load_scenarios()
    if final and reserve:       # old test scenarios are development data after a reserve final
        for r in results:
            if not r.get("reserve"):
                r["split"] = "dev"
    rows = score_all(results, scen, lambda r: eid_index(REPO / r["run_path"]))
    if final and reserve:
        for row in rows:
            row["split"] = "test" if any(r.get("reserve") and r["scenario_id"] == row["scenario_id"]
                                         for r in results) else "dev"
    write_json(out_dir / f"scores_{bucket}.json", rows, sort_keys=True)
    write_csv(rows, out_dir / "per_scenario.csv")
    n_sample = supports_sample(results, out_dir / "supports_sample.csv")
    agg = aggregate(rows)
    cfgs = [r.get("config") or {} for r in results]
    meta = {"label": "FINAL" if final else "development (dev split)", "bucket": f"results/{bucket}/",
            "model": ", ".join(sorted({c.get("model", "?") for c in cfgs})) or "n/a",
            "commits": sorted({r.get("commit", "?")[:12] for r in results}),
            "call_cap": ", ".join(sorted({str(c.get("call_cap_C")) for c in cfgs})) or "n/a",
            "token_cap": ", ".join(sorted({str(c.get("token_cap_A_B")) for c in cfgs})) or "n/a",
            "supports_n": n_sample}
    text = render_summary(agg, rows, meta)
    path = out_dir / "summary.md"
    path.write_text(text, encoding="utf-8")
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--final", action="store_true")
    ap.add_argument("--reserve", action="store_true")
    a = ap.parse_args(argv)
    if a.final:
        from .freeze import completed_final_runs
        if not completed_final_runs(reserve=a.reserve):
            print("REFUSED: test-split metrics are printed only from a logged --final run "
                  "(python -m eval.run --final).")
            return 2
    try:
        p = build_report(final=a.final, reserve=a.reserve)
    except RefusedResults as e:
        print(str(e))
        return 2
    print(p.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
