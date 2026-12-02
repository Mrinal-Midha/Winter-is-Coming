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

HEADLINE_LLM = ("B", "C", "A", "B+", "C0")
CLASSES = ("diagnosable", "ambiguous", "insufficient")
SUPPORTS_SAMPLE_SIZE = 30
SUPPORTS_SEED = 20261126

LIMITATIONS = {
    "A": "Sees raw logs only: no metrics, no spans, no topology. It cannot see a latency rise or a resource "
         "saturating, and it cannot tell callers from dependencies, so it tends to blame the loudest logger.",
    "B": "Sees the same raw telemetry and topology as C, but must find onsets, order them and follow the call "
         "graph itself inside one prompt. Long windows can exceed the token cap (truncation reported), and it "
         "has no verifier: invented or wrong eids and over-confident answers pass through unchanged.",
    "B+": "Bounded evidence repair, added on 2026-11-27 after inspecting dev failures (DECISIONS E21, E27, E28). B's "
          "original first answer plus at most one repair call. The repair is accepted only if every field outside "
          "the evidence list is byte-identical to the first answer (except a malformed id in a hypothesis restored by "
          "exactly the same substitution as in the evidence list), the evidence list keeps its count and order, "
          "and only evidence ids and claim texts change; changed ids and claims are recorded. A wrong diagnosis is "
          "never recovered. The repair call re-sends B's "
          "whole input (roughly doubling B's tokens on repaired incidents).",
    "C0": "Not a separate call: C's first raw output from the evidence bundle, before the verifier, the repair "
          "call and the abstention gates. Citation errors and confident answers on ambiguous or insufficient "
          "incidents are not caught. It isolates what C's verification adds (paired, same investigation).",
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
    return [m for m in ("B", "C", "A", "B+", "C0", "R", "ABSTAIN") if m in present]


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
                      ("calls", "input_tokens", "output_tokens", "latency_s", "spacing_wait_s", "http_retries",
                       "http_429", "cost_usd")},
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
            "output_tokens", "latency_s", "spacing_wait_s", "http_retries", "http_429", "cost_usd", "incident_id", "run_id"]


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


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value: a binomial test of b successes in b+c discordant pairs at p=0.5."""
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def _parse(text):
    try:
        out = json.loads(text) if isinstance(text, str) else None
    except json.JSONDecodeError:
        return None
    return out if isinstance(out, dict) else None


def _answer(d: dict | None):
    if not isinstance(d, dict):
        return None
    if d.get("abstain") is True:
        return ("abstain",)
    return (d.get("root_cause_component"), d.get("mechanism"))


# ---------------------------------------------------------------- paired method comparisons

ALPHA = 0.05
NOT_ESTABLISHED = "superiority was not established on this small benchmark"
PAIRED_COMPARISONS = (("B", "C"), ("A", "C"), ("B+", "C"), ("C0", "C"))   # B vs C is the headline; A and B+ alike


def counts(k: int, n: int) -> str:
    """Raw counts only, no percentage or interval (exploratory figures)."""
    return f"{k}/{n}" if n else "n=0"


def paired_comparison(rows: list[dict], split: str, other: str, base: str = "C",
                      cls: str = "diagnosable") -> dict | None:
    """Paired comparison (docs/RESULTS_READING_RULE.md section 1): exact component + mechanism match on the
    diagnosable scenarios. Every ATTEMPTED result is in n; a failure (API error, 503 or timeout after retries,
    parse failure, invalid or unverifiable output, crash) counts as wrong and stays in n. An incident is left out
    only if one of the two methods was never attempted on it (no result at all); each exclusion is listed.
    b = only-other right, c = only-base right; diff = (c - b) / n; exact two-sided McNemar on (b, c)."""
    sel = lambda m: {r["incident_id"]: r for r in rows
                     if r["split"] == split and r["method"] == m and r["class"] == cls}
    a, bb = sel(other), sel(base)
    ids = sorted(set(a) & set(bb))
    excluded = ([{"scenario_id": a[i]["scenario_id"], "incident_id": i,
                  "reason": f"{base} was never attempted (no result); {other} was"} for i in sorted(set(a) - set(bb))] +
                [{"scenario_id": bb[i]["scenario_id"], "incident_id": i,
                  "reason": f"{other} was never attempted (no result); {base} was"} for i in sorted(set(bb) - set(a))])
    if not ids:
        return None if not excluded else {"other": other, "base": base, "n": 0, "excluded": excluded}
    ok_a = {i: bool(a[i]["correct"]) for i in ids}
    ok_b = {i: bool(bb[i]["correct"]) for i in ids}
    both = sum(ok_a[i] and ok_b[i] for i in ids)
    neither = sum(not ok_a[i] and not ok_b[i] for i in ids)
    only_other = sum(ok_a[i] and not ok_b[i] for i in ids)
    only_base = sum(ok_b[i] and not ok_a[i] for i in ids)
    failed = {m: sum(1 for i in ids if d[i]["status"] != "ok") for m, d in ((other, a), (base, bb))}
    n = len(ids)
    return {"other": other, "base": base, "n": n, "other_correct": both + only_other, "base_correct": both + only_base,
            "both_correct": both, "both_wrong": neither, "only_other": only_other, "only_base": only_base,
            "b": only_other, "c": only_base,
            "diff": (only_base - only_other) / n, "p": mcnemar_exact(only_base, only_other),
            "failures_counted_wrong": failed, "excluded": excluded}


def paired_verdict(c: dict) -> str:
    """Fixed wording (RESULTS_READING_RULE section 3): a difference is claimed only when the exact McNemar test
    establishes it, and an unfavourable result (the other method wins) is stated just as plainly (section 4)."""
    if not c.get("n"):
        return "no paired scenarios"
    if c["p"] < ALPHA and c["only_base"] != c["only_other"]:
        win, lose = (c["base"], c["other"]) if c["only_base"] > c["only_other"] else (c["other"], c["base"])
        return (f"{win} was more accurate than {lose} on these {c['n']} paired scenarios "
                f"(exact McNemar p = {c['p']:.3f})")
    return NOT_ESTABLISHED


def render_paired(rows: list[dict], split: str) -> list[str]:
    head = ("headline (docs/RESULTS_READING_RULE.md)" if split == "test"
            else "development figures; the headline is the test split of the logged final run")
    L = [f"### Paired comparisons: exact component + mechanism match, diagnosable scenarios ({head})", "",
         "All methods ran on the same incidents, so every comparison is paired, incident by incident. Every "
         "attempted result is in n: a failure (API error, 503 or timeout after retries, parse failure, invalid or "
         "unverifiable output) counts as wrong. An incident is left out of a pair only if one method was never "
         "attempted on it, and every such incident is listed below with the reason. b = only the other method "
         "right, c = only C right; paired difference = (c - b) / n; p = two-sided exact McNemar on b and c "
         "(p = 1 when b + c = 0). Differences between methods are judged ONLY here, never by comparing intervals.", "",
         f"Wording rule: unless the paired test establishes a difference (p < {ALPHA}), the result is reported as "
         f"\"{NOT_ESTABLISHED}\".", ""]
    any_row = False
    for other, base in PAIRED_COMPARISONS:
        c = paired_comparison(rows, split, other, base)
        if c is None:
            continue
        any_row = True
        name = f"{other} vs {base}" + ((" (headline)" if split == "test" else " (headline comparison; development figures)")
                                       if other == "B" else ("" if split == "test" else " (development figures)"))
        L += [f"#### {name}", ""]
        if c["n"]:
            L += [f"{other} correct: {c['other_correct']}/{c['n']}. {base} correct: {c['base_correct']}/{c['n']}. "
                  f"Failures counted as wrong (in n): {other} {c['failures_counted_wrong'][other]}, "
                  f"{base} {c['failures_counted_wrong'][base]}.", "",
                  f"| | {base} right | {base} wrong |", "|---|---|---|",
                  f"| **{other} right** | both right: {c['both_correct']} | only {other}: {c['only_other']} |",
                  f"| **{other} wrong** | only {base}: {c['only_base']} | both wrong: {c['both_wrong']} |", "",
                  f"b (only {other}) = {c['b']}, c (only {base}) = {c['c']}, n = {c['n']}. "
                  f"Paired difference ({base} minus {other}) = (c - b) / n = {100 * c['diff']:+.1f} points. "
                  f"Exact McNemar p = {c['p']:.3f}.", "",
                  f"Conclusion: {paired_verdict(c)}.", ""]
        L += ["Excluded incidents (never attempted by one of the two methods): " +
              ("none." if not c["excluded"] else ""), ""]
        L += [f"- {x['scenario_id']} ({x['incident_id']}): {x['reason']}" for x in c["excluded"]]
        if c["excluded"]:
            L.append("")
    if not any_row:
        L += ["No paired results.", ""]
    return L


def secondary_observations(per: dict) -> list[str]:
    """RESULTS_READING_RULE sections 2, 4 and 5: secondary figures for B vs C, stated plainly whichever method
    comes out ahead, as observations on this benchmark (never proven general superiority)."""
    if "B" not in per or "C" not in per:
        return []
    b, c = per["B"], per["C"]
    L = ["### Secondary observations, B vs C (observed on this benchmark; not proven general superiority)", ""]

    def cmp(label, vb, vc, lower_is_better, fmt):
        if vb == vc:
            return f"- {label}: B {fmt(vb)}, C {fmt(vc)} (the same)."
        better = ("B" if vb < vc else "C") if lower_is_better else ("B" if vb > vc else "C")
        return f"- {label}: B {fmt(vb)}, C {fmt(vc)}. {better} was better on this figure."
    rate = lambda k, n: (k / n) if n else 0.0
    rb, rc = rate(b["outputs_with_violation"], b["outputs_citing"]), rate(c["outputs_with_violation"], c["outputs_citing"])
    vb, vc = f"{b['outputs_with_violation']}/{b['outputs_citing']}", f"{c['outputs_with_violation']}/{c['outputs_citing']}"
    L.append(f"- Outputs with a non-resolving citation (integrity violations): B {vb}, C {vc}" +
             (" (the same rate)." if rb == rc else f". {'B' if rb < rc else 'C'} had the lower rate on this figure."))
    L.append(cmp("Correct abstention on ambiguous + insufficient (exploratory, raw counts)",
                 b["correct_abstain"], c["correct_abstain"], False, lambda v: f"{v}/{b['n_nondiag']}"))
    for key, label in (("calls", "Calls"), ("input_tokens", "Input tokens"), ("output_tokens", "Output tokens"),
                       ("latency_s", "Latency (s)"), ("cost_usd", "Cost (USD)")):
        L.append(cmp(f"{label}, end to end", b["cost"][key], c["cost"][key], True,
                     (lambda v: f"{v:.4f}") if key == "cost_usd" else (lambda v: f"{v:.1f}") if key == "latency_s"
                     else (lambda v: f"{int(v)}")))
    L.append("")
    return L


VERIFIED_METHODS = ("A", "B", "C", "C0", "R")
CHANGE_CLASSES = {
    "a": "(a) evidence references only: same component and mechanism (or both abstain), different cited eids",
    "b": "(b) predicted component or mechanism changed (including an abstaining first output answered after repair)",
    "c": "(c) flipped to abstention by an abstention gate",
    "d": "(d) flipped to abstention without a gate firing (the repaired output itself abstained)",
}


def classify_change(c0: dict, c: dict, repaired: bool, gates: list[str]) -> tuple[str | None, str]:
    """Class of the difference between C0 (C's first output) and C's final diagnosis, and its cause."""
    from .scoring.evidence import cited_eids
    k0, k1 = _answer(c0), _answer(c)
    if k0 == k1:
        if sorted(set(cited_eids(c0))) == sorted(set(cited_eids(c))):
            return None, ""
        cls = "a"
    elif k1 == ("abstain",) and k0 != ("abstain",):
        cls = "c" if gates else "d"
    else:
        cls = "b"
    cause = ("verifier repair + abstention gate" if repaired and gates else "verifier repair" if repaired
             else "abstention gate" if gates else "verifier post-processing (no repair call, no gate)")
    return cls, cause


def verifier_effect(results: list[dict], rows: list[dict], index_for) -> dict:
    """Per split: what verification (everything C does after its first model call: verifier, at most one repair
    call, abstention gates) changes. C0 is C's first output from the SAME investigation, so everything is paired."""
    from .scoring.evidence import cited_eids
    out = {}
    for split in sorted({r["split"] for r in rows}):
        rs = [r for r in results if r["split"] == split]
        sec = {"citations": {}, "c": {}, "cost": {}, "accuracy": None}
        for m in VERIFIED_METHODS:
            mr = [r for r in rs if r["method"] == m]
            if not mr:
                continue
            b_out = b_viol = a_out = a_viol = b_cited = b_unres = a_cited = a_unres = 0
            for r in mr:
                idx = index_for(r)
                if m == "C":
                    calls = (r.get("pipeline") or {}).get("llm_calls") or []
                    before = _parse(calls[0].get("response_text")) if calls and calls[0].get("ok") else None
                else:
                    before = r.get("diagnosis")          # no verifier: the output is used as returned
                after = r.get("diagnosis")
                for which, d in (("b", before), ("a", after)):
                    ce = cited_eids(d)
                    if not ce:
                        continue
                    unres = [e for e in ce if e not in idx]
                    if which == "b":
                        b_out += 1; b_viol += bool(unres); b_cited += len(ce); b_unres += len(unres)
                    else:
                        a_out += 1; a_viol += bool(unres); a_cited += len(ce); a_unres += len(unres)
            sec["citations"][m] = {"before": (b_viol, b_out), "after": (a_viol, a_out),
                                   "eids_before": (b_unres, b_cited), "eids_after": (a_unres, a_cited),
                                   "has_verifier": m == "C"}
        c_recs = {r["incident_id"]: r for r in rs if r["method"] == "C"}
        c0_recs = {r["incident_id"]: r for r in rs if r["method"] == "C0"}
        pairs = [(c_recs[i], c0_recs[i]) for i in sorted(c_recs) if i in c0_recs]
        if c_recs:
            calls_of = lambda r: (r.get("pipeline") or {}).get("llm_calls") or []
            classes = {k: 0 for k in CHANGE_CLASSES}
            causes: dict[str, dict[str, int]] = {k: {} for k in CHANGE_CLASSES}
            gates_in_c: dict[str, int] = {}
            comparable = c0_invalid_c_ok = 0
            for c, c0 in pairs:
                if c0.get("status") == "invalid_output" and c.get("status") == "ok":
                    c0_invalid_c_ok += 1
                if c.get("status") != "ok" or c0.get("status") != "ok":
                    continue
                comparable += 1
                v = (c.get("pipeline") or {}).get("verifier") or {}
                gates = [g for g in v.get("gates_fired") or [] if g != "no_llm_output"]
                repaired = any(x.get("kind") == "repair" for x in calls_of(c))
                cls, cause = classify_change(c0["diagnosis"], c["diagnosis"], repaired, gates)
                if cls:
                    classes[cls] += 1
                    causes[cls][cause] = causes[cls].get(cause, 0) + 1
                    if cls == "c":
                        for g in gates:
                            gates_in_c[g] = gates_in_c.get(g, 0) + 1
            sec["c"] = {"n": len(c_recs), "pairs": len(pairs), "comparable": comparable,
                        "repair_calls": sum(1 for r in c_recs.values() for x in calls_of(r) if x.get("kind") == "repair"),
                        "incidents_repaired": sum(1 for r in c_recs.values()
                                                  if any(x.get("kind") == "repair" for x in calls_of(r))),
                        "classes": classes, "causes": causes, "gates_in_c": gates_in_c,
                        "changed": sum(classes.values()), "c0_invalid_c_ok": c0_invalid_c_ok}
            keys = ("calls", "input_tokens", "output_tokens", "latency_s", "cost_usd")
            sec["cost"] = {"n_pairs": len(pairs),
                           "C": {k: round(sum((x.get("usage") or {}).get(k, 0) or 0 for x, _ in pairs), 6) for k in keys},
                           "C0": {k: round(sum((y.get("usage") or {}).get(k, 0) or 0 for _, y in pairs), 6) for k in keys}}
            rc = [x for r in c_recs.values() for x in calls_of(r) if x.get("kind") == "repair"]
            sec["cost"]["repair_calls_only"] = {"calls": len(rc),
                                                "input_tokens": sum(x.get("input_tokens", 0) or 0 for x in rc),
                                                "output_tokens": sum(x.get("output_tokens", 0) or 0 for x in rc),
                                                "latency_s": round(sum(x.get("latency_s", 0) or 0 for x in rc), 3)}
        cc0 = paired_comparison(rows, split, "C0", "C")
        if cc0:
            sec["accuracy"] = cc0          # the same paired comparison as in "Paired comparisons" (diagnosable)
        out[split] = sec
    return out


def render_verifier_effect(ve: dict) -> list[str]:
    L = ["## Verifier effect (C vs C0)", "",
         "C0 is not a separate model call: it is C's FIRST raw model output, parsed into the diagnosis schema, "
         "before the verifier, the repair call and the abstention gates. C and C0 therefore come from the same "
         "investigation of the same incident, and every comparison here is paired. An unparsable or "
         "schema-invalid first output makes C0 an invalid-output failure. 'Verification' means everything C does "
         "after its first model call. Repaired incidents are saved in full under "
         "`results/repairs/<bucket>/<incident_id>/` (original output, verifier rejection, repair call, final output).", ""]
    if not ve:
        L += ["No C results yet, so there are no figures.", ""]
    for split, sec in ve.items():
        L += [f"### {split}", "", "Citation violations (an output citing at least one eid that does not resolve):", "",
              "| Method | Before verification | After verification | Unresolved eids before | Unresolved eids after |",
              "|---|---|---|---|---|"]
        for m, x in sec["citations"].items():
            note = "" if x["has_verifier"] else (" (= C before verification)" if m == "C0" else " (no verifier: same output)")
            L.append(f"| {m}{note} | {pct(*x['before'])} | {pct(*x['after'])} | {pct(*x['eids_before'])} | "
                     f"{pct(*x['eids_after'])} |")
        c = sec.get("c") or {}
        if c:
            n = c["comparable"]
            L += ["", f"- Repair calls made by C: {c['repair_calls']} (incidents repaired: {pct(c['incidents_repaired'], c['n'])}).",
                  f"- Paired incidents where both C0 and C are valid outputs: n = {n} (of {c['pairs']} pairs). "
                  f"C0 invalid but C valid after repair: {c['c0_invalid_c_ok']}.",
                  f"- Changed diagnoses (C differs from C0): {pct(c['changed'], n)}.", "",
                  "| Change | k/n | Cause that fired |", "|---|---|---|"]
            for k, label in CHANGE_CLASSES.items():
                cz = "; ".join(f"{cause}: {v}" for cause, v in sorted(c["causes"][k].items())) or "-"
                L.append(f"| {label} | {pct(c['classes'][k], n)} | {cz} |")
            if c["gates_in_c"]:
                L += ["", "Gates that fired in class (c): " +
                      ", ".join(f"{g} ({v})" for g, v in sorted(c["gates_in_c"].items())) + "."]
        cost = sec.get("cost") or {}
        if cost.get("n_pairs"):
            L += ["", f"Extra cost of verification on the {cost['n_pairs']} paired incidents (C0 = C's first call only, "
                      "so C minus C0 is exactly what verification added):", "",
                  "| | Calls | Input tokens | Output tokens | Latency (s) | Cost (USD) |", "|---|---|---|---|---|---|"]
            for name in ("C", "C0"):
                v = cost[name]
                L.append(f"| {name} | {v['calls']} | {v['input_tokens']} | {v['output_tokens']} | {v['latency_s']:.1f} | {v['cost_usd']:.4f} |")
            dv = {k: cost["C"][k] - cost["C0"][k] for k in cost["C"]}
            L.append(f"| C minus C0 | {dv['calls']} | {dv['input_tokens']} | {dv['output_tokens']} | {dv['latency_s']:.1f} | {dv['cost_usd']:.4f} |")
            rc = cost["repair_calls_only"]
            L += ["", f"Repair calls alone: {rc['calls']} calls, {rc['input_tokens']} input / {rc['output_tokens']} output "
                      f"tokens, {rc['latency_s']:.1f} s."]
        if sec["accuracy"]:
            x = sec["accuracy"]
            L += ["", f"Accuracy, C vs C0 (diagnosable, exact match, paired; same test as in \"Paired comparisons\"): "
                      f"only C right {x['only_base']}, only C0 right {x['only_other']}, of {x['n']} paired scenarios; "
                      f"exact McNemar p = {x['p']:.3f}; conclusion: {paired_verdict(x)}."]
        L.append("")
    return L


E2E_METHODS = ("A", "B", "B+", "C0", "C")


def render_end_to_end(per: dict) -> list[str]:
    """Per-method end-to-end totals (A, B, C0, C) next to the incremental cost of C over B (RESULTS_READING_RULE
    section 2) and of C over C0 (what verification added)."""
    ms = [m for m in E2E_METHODS if m in per]
    if not ms:
        return []
    L = ["### End-to-end cost per method (totals over the incidents of this split)", "",
         "Latency is the model-call time of every call the method made, including C's repair calls, HTTP retries "
         "and their backoff waits. It excludes the time spent waiting on the shared rate limiter "
         "(`spacing_wait_s`), which is shown in its own column. Calls that failed after their retries have no "
         "latency recorded; they still appear in the call count.", "",
         "| Method | Incidents | Calls | Input tokens | Output tokens | Latency (s) | Latency per incident (s) | "
         "Cost (USD) | Rate-limiter wait (s, not in latency) |", "|---|---|---|---|---|---|---|---|---|"]
    def row(name, n, c):
        per_inc = f"{c['latency_s'] / n:.2f}" if n else "n/a"
        return (f"| {name} | {n} | {c['calls']} | {c['input_tokens']} | {c['output_tokens']} | {c['latency_s']:.1f} | "
                f"{per_inc} | {c['cost_usd']:.4f} | {c.get('spacing_wait_s', 0):.1f} |")
    for m in ms:
        L.append(row(m, per[m]["n_total"], per[m]["cost"]))
    if "B+" in per and "B" in per:
        bp, bb = per["B+"]["cost"], per["B"]["cost"]
        L.append(row("**B+ over B (B+'s repair calls only)**", per["B+"]["n_total"],
                     {k: round(bp.get(k, 0) - bb.get(k, 0), 6) for k in bp}))
    if "C" in per and "B" in per:
        c, cb = per["C"]["cost"], per["B"]["cost"]
        L.append(row("**C over B (incremental: C's extra cost over B)**", per["C"]["n_total"],
                     {k: round(c.get(k, 0) - cb.get(k, 0), 6) for k in c}))
    if "C" in per and "C0" in per:
        c, c0 = per["C"]["cost"], per["C0"]["cost"]
        diff = {k: round(c.get(k, 0) - c0.get(k, 0), 6) for k in c}
        L.append(row("**C over C0 (incremental overhead of verification)**", per["C"]["n_total"], diff))
        L += ["", "C0 is C's first call from the same investigation, so C0's row is part of C's row, and the overhead "
                  "row is exactly what verification added (repair calls; the verifier and gates themselves make no "
                  "model call). Its rate-limiter wait is that of the repair calls."]
    L.append("")
    return L


# ---------------------------------------------------------------- RESULTS_READING_RULE section 9

def min_one_way_split(n: int) -> tuple[int, float] | None:
    """Smallest k <= n such that k vs 0 discordant pairs reach p < ALPHA under the exact McNemar test."""
    for k in range(1, n + 1):
        p = mcnemar_exact(k, 0)
        if p < ALPHA:
            return k, p
    return None


def render_power_note(n_orig: int, n_aud: int) -> list[str]:
    L = ["### Statistical limit (RESULTS_READING_RULE 9.4)", ""]
    for label, n in (("original", n_orig), ("audited", n_aud)):
        m = min_one_way_split(n)
        if m is None:
            L.append(f"- {label} denominator, n = {n} diagnosable scenarios: no split of discordant pairs can reach "
                     f"p < {ALPHA} under the exact McNemar test.")
        else:
            k, p = m
            prev = f"; {k - 1} vs 0 gives p = {mcnemar_exact(k - 1, 0):.4f}" if k > 1 else ""
            L.append(f"- {label} denominator, n = {n} diagnosable scenarios: the smallest split of discordant pairs "
                     f"that can reach p < {ALPHA} is {k} vs 0 (p = {p:.4f}{prev}).")
    L += ["- Exclusions reduce power. The exclusion criteria are never adjusted to preserve significance.", ""]
    return L


def render_exclusions(rows: list[dict], split: str, exclusions: list[dict]) -> list[str]:
    ex = {e["scenario_id"]: e for e in exclusions}
    here = [e for e in exclusions if any(r["scenario_id"] == e["scenario_id"] and r["split"] == split for r in rows)]
    L = ["### Exclusions (RESULTS_READING_RULE 9.3)", "",
         "Excluded scenarios (original scenario id and reason; decided from telemetry and ground-truth validity only, "
         "applied equally to every method): " + ("none." if not here else ""), ""]
    for e in here:
        L.append(f"- {e['scenario_id']}: {e['category']} - {e['reason']} (decided by {e['decided_by']}, {e['date']})")
    if here:
        L += ["", "Results on the excluded scenarios (reported separately, not in the audited denominator):", "",
              "| Scenario | Method | Status | Answer | Correct | Scorer reason |", "|---|---|---|---|---|---|"]
        for r in sorted((r for r in rows if r["split"] == split and r["scenario_id"] in ex),
                        key=lambda r: (r["scenario_id"], r["method"])):
            ans = "abstain" if r["abstain"] else (f"{r['pred_component']} / {r['pred_mechanism']}"
                                                  if r["status"] == "ok" else "-")
            L.append(f"| {r['scenario_id']} | {r['method']} | {r['status']} | {ans} | {r['correct']} | "
                     f"{str(r['reason']).replace('|', '/')} |")
    L.append("")
    return L


def render_two_denominators(rows: list[dict], audited: list[dict], split: str) -> list[str]:
    """Every headline figure for the original and the audited denominator, side by side (rule 9.2)."""
    title = ("### Headline figures, original vs audited denominator (RESULTS_READING_RULE 9.2)" if split == "test" else
             "### Original vs audited denominator (RESULTS_READING_RULE 9.2; development figures, not the headline)")
    L = [title, "",
         "| Comparison | Denominator | n | Other correct | C correct | b (only other) | c (only C) | "
         "Paired difference | Exact McNemar p | Conclusion |", "|---|---|---|---|---|---|---|---|---|---|"]
    for other, base in PAIRED_COMPARISONS:
        for label, rs in (("original", rows), ("audited", audited)):
            c = paired_comparison(rs, split, other, base)
            if not c or not c.get("n"):
                L.append(f"| {other} vs {base} | {label} | 0 | | | | | | | no paired scenarios |")
                continue
            L.append(f"| {other} vs {base}{' (headline)' if other == 'B' else ''} | {label} | {c['n']} | "
                     f"{c['other_correct']}/{c['n']} | {c['base_correct']}/{c['n']} | {c['b']} | {c['c']} | "
                     f"{100 * c['diff']:+.1f} points | {c['p']:.3f} | {paired_verdict(c)} |")
    L.append("")
    return L


def render_summary(agg: dict, rows: list[dict], meta: dict, ve: dict | None = None,
                   exclusions: list[dict] | None = None) -> str:
    exclusions = exclusions or []
    ex_ids = {e["scenario_id"] for e in exclusions}
    audited_rows = [r for r in rows if r["scenario_id"] not in ex_ids]
    agg_aud = aggregate(audited_rows) if audited_rows else {}
    L = [f"# Evaluation summary ({meta['label']})", ""]
    L += [f"- Results: `{meta['bucket']}` ({len(rows)} scored results). Model: `{meta['model']}`. "
          f"Client: real Gemini only (mock and fixture results are refused).",
          f"- Commit(s) that produced the results: {', '.join(meta['commits']) or 'n/a'}.",
          f"- Scoring: docs/SCORING_SPEC.md v1.1 (`eval/scoring/scorer.py`). Every percentage shows k/n and a 95% "
          f"Wilson interval for that method alone; such intervals are never used to compare methods (that is "
          f"done only by the paired tests). API failures and investigation failures both stay in every denominator.",
          f"- Ambiguous and insufficient scenarios are few, so their figures are raw counts only and exploratory.",
          f"- Per-scenario rows, including every miss and the scorer's reason: `results/per_scenario.csv`.", ""]
    if not rows:
        L += ["**No results to report.** No benchmark scenario has been run with the real client yet, so there are "
              "no accuracy figures. Nothing in this repository supports any accuracy claim until this table is "
              "filled from actual runs.", ""]
    for split, per in agg.items():
        title = {"test": "held-out scenarios (test split, final run): the headline",
                 "dev": "dev split (development figures, not the headline)"}.get(split, split)
        L += [f"## {title}", ""]
        n_cls = {c: per[next(iter(per))][c]["n"] for c in CLASSES} if per else {}
        L += [f"Scenarios: " + ", ".join(f"{c} n={n_cls.get(c, 0)}" for c in CLASSES), ""]
        L += [("### Headline: exact match on (component, mechanism), diagnosable scenarios" if split == "test" else
               "### Exact match on (component, mechanism), diagnosable scenarios (development figures, not the headline)"), "",
              "| Method | Exact match, original denominator (single-method 95% interval; not for comparing methods) | "
              "Exact match, audited denominator (after exclusions) | Role |", "|---|---|---|---|"]
        per_aud = agg_aud.get(split, {})
        aud = lambda m, key="correct": (pct(per_aud[m]["diagnosable"][key], per_aud[m]["diagnosable"]["n"])
                                        if m in per_aud else "n=0 (no data)")
        roles = {"B": "baseline (headline comparison)", "C": "our pipeline (headline comparison)",
                 "A": "reference (raw logs only)",
                 "B+": "B plus one bounded evidence repair (added 2026-11-27 after inspecting dev failures; DECISIONS E21, E27, E28)", "C0": "ablation: C's first output before verification (same investigation as C)"}
        for m in HEADLINE_LLM:
            if m in per:
                d = per[m]["diagnosable"]
                L.append(f"| {m} | {pct(d['correct'], d['n'])} | {aud(m)} | {roles[m]} |")
        if "R" in per:
            d = per["R"]["diagnosable"]
            L.append(f"| R | component localization only: {pct(d['component'], d['n'])} | "
                     f"component localization only: {aud('R', 'component')} | no-LLM most-errors rule; "
                     f"excluded from the exact-match headline |")
        if "ABSTAIN" in per:
            d = per["ABSTAIN"]["diagnosable"]
            L.append(f"| always-abstain | {pct(d['correct'], d['n'])} | {aud('ABSTAIN')} | reference |")
        L.append("")
        L += render_exclusions(rows, split, exclusions)
        L += render_two_denominators(rows, audited_rows, split)
        L += render_paired(rows, split)
        if any(r["split"] == split and r["scenario_id"] in ex_ids for r in rows):
            L += ["The full paired tables for the audited denominator:", ""] + render_paired(audited_rows, split)
        n_orig = per[next(iter(per))]["diagnosable"]["n"] if per else 0
        n_aud = per_aud[next(iter(per_aud))]["diagnosable"]["n"] if per_aud else 0
        L += render_power_note(n_orig, n_aud)
        L += ["### Per class (correct under SCORING_SPEC section 2)", "",
              "| Method | Diagnosable (single-method interval) | Ambiguous (exploratory, raw counts) | "
              "Insufficient (exploratory, raw counts) |", "|---|---|---|---|"]
        for m, d in per.items():
            L.append(f"| {m} | {pct(d['diagnosable']['correct'], d['diagnosable']['n'])} | "
                     f"{counts(d['ambiguous']['correct'], d['ambiguous']['n'])} | "
                     f"{counts(d['insufficient']['correct'], d['insufficient']['n'])} |")
        L += ["", "### Diagnosable: secondary figures (never the headline)", "",
              "| Method | Component only | Mechanism only | Top-3 component (weak: 3 of 5 services) | "
              "Affected F1 (mean over answered) | Unnecessary abstain |", "|---|---|---|---|---|---|"]
        for m, d in per.items():
            x = d["diagnosable"]
            f1 = x["f1_answered"]
            f1s = f"{sum(f1) / len(f1):.3f} (n={len(f1)})" if f1 else "n=0"
            L.append(f"| {m} | {pct(x['component'], x['n'])} | {pct(x['mechanism'], x['n'])} | "
                     f"{pct(x['top3_weak'], x['n'])} | {f1s} | {pct(x['unnecessary_abstain'], x['n'])} |")
        L += ["", "### Ambiguous and insufficient: abstention and secondary diagnostics (exploratory, raw counts only)", "",
              "| Method | Ambiguous: abstained | Ambiguous: true cause among hypotheses (secondary only) | "
              "Insufficient: abstained |", "|---|---|---|---|"]
        for m, d in per.items():
            a, i = d["ambiguous"], d["insufficient"]
            L.append(f"| {m} | {counts(a['abstain'], a['n'])} | {counts(a['true_cause_in_hyps'], a['n'])} | "
                     f"{counts(i['abstain'], i['n'])} |")
        L += ["", "### Coverage, abstention and failures (all scenarios of this split)", "",
              "| Method | Coverage (answered) | Accuracy on answered | correct_abstain (ambiguous+insufficient; exploratory, raw counts) | "
              "unnecessary_abstain (diagnosable) | API failures | Investigation failures (incl. invalid output) |",
              "|---|---|---|---|---|---|---|"]
        for m, d in per.items():
            dg = d["diagnosable"]
            L.append(f"| {m} | {pct(d['answered'], d['n_total'])} | {pct(d['correct_answered'], d['answered'])} | "
                     f"{counts(d['correct_abstain'], d['n_nondiag'])} | {pct(dg['unnecessary_abstain'], dg['n'])} | "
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
        L += render_end_to_end(per)
        L += secondary_observations(per)
        L += ["", "### Cost (all calls, including C's repair calls and every HTTP retry)", "",
              "| Method | Calls | Input tokens | Output tokens | Latency (s) | Cost (USD, price config) | "
              "HTTP retries | HTTP 429s | Calls per incident |", "|---|---|---|---|---|---|---|---|---|"]
        for m, d in per.items():
            c = d["cost"]
            L.append(f"| {m} | {c['calls']} | {c['input_tokens']} | {c['output_tokens']} | {c['latency_s']:.1f} | "
                     f"{c['cost_usd']:.4f} | {c['http_retries']} | {c['http_429']} | "
                     f"{(c['calls'] / d['n_total']) if d['n_total'] else 0:.2f} |")
        L += ["", f"C call cap per incident: {meta['call_cap']}. A/B prompt token cap: {meta['token_cap']} (counted at 4 characters per token, about half the real token count; real input tokens are in the cost tables). "
                  "C0's row is C's first call, already counted in C's row: it is not an extra call.", ""]
        L += ["### Truncated incidents (reported separately)", ""]
        tr = {m: d["truncated"] for m, d in per.items() if d["truncated"]}
        L += ([f"- {m}: {', '.join(v)}" for m, v in tr.items()] if tr else ["- none"]) + [""]
    L += render_verifier_effect(ve or {})
    L += ["## Each baseline's specific limitation", ""]
    L += [f"- **{m}**: {LIMITATIONS[m]}" for m in ("A", "B", "B+", "C0", "R", "ABSTAIN", "C")]
    L += ["", "## Reading these numbers", "",
          "- Fixture runs are plumbing tests and never appear here.",
          "- Dev scenarios may have been used for tuning; only test-split numbers from a logged `--final` run "
          "(eval/final_runs.log) are held-out results. Say \"held-out scenarios\", not \"unknown patterns\".",
          f"- Manual `supports` review sample: `results/supports_sample.csv` ({meta['supports_n']} cited claims, "
          f"seed {SUPPORTS_SEED}); `resolves` and `supports` are never merged into one score.", ""]
    return "\n".join(L)


INTERRUPTED_KINDS = ("interrupted", "source_interrupted")   # DECISIONS E30/E32


def render_interruption_sensitivity(results: list[dict], rows: list[dict]) -> list[str]:
    """Sensitivity row per paired comparison with every incident dropped on which either method's pair was cut off
    by an interruption (failure kind interrupted, or source_interrupted for a method derived from such a pair).
    The headline keeps those pairs as wrong (E30); this row is a sensitivity check, never the headline."""
    cut = {(r["incident_id"], r["method"]) for r in results
           if (r.get("failure") or {}).get("kind") in INTERRUPTED_KINDS}
    L = ["## Sensitivity: interrupted pairs excluded (not the headline; DECISIONS E32)", ""]
    if not cut:
        return L + ["No pair was cut off by an interruption, so this sensitivity analysis equals the paired "
                    "comparisons.", ""]
    L += [f"{len(cut)} (incident, method) pair(s) were cut off by an interruption and are counted wrong in the "
          "headline. Here every incident on which either method of a comparison was cut off is dropped from that "
          "comparison.", "",
          "| Split | Comparison | n | Other correct | C correct | b | c | Exact McNemar p | Conclusion |",
          "|---|---|---|---|---|---|---|---|---|"]
    for split in ("test", "dev"):
        for other, base in PAIRED_COMPARISONS:
            drop = {i for (i, m) in cut if m in (other, base)}
            kept = [r for r in rows if r["incident_id"] not in drop]
            c = paired_comparison(kept, split, other, base)
            if not c or not c.get("n"):
                continue
            L.append(f"| {split} | {other} vs {base}, interrupted pairs excluded ({len(drop)} incident(s) dropped) | "
                     f"{c['n']} | {c['other_correct']}/{c['n']} | {c['base_correct']}/{c['n']} | {c['b']} | "
                     f"{c['c']} | {c['p']:.3f} | {paired_verdict(c)} |")
    return L + [""]


def run_history(final_log_entries: list[dict], reserve: bool = False) -> list[str]:
    """Report lines on how the latest final run of this set ran: uninterrupted, or interrupted and resumed
    (DECISIONS E30). Every resume is stated with its timestamp; it is never left out."""
    want = "reserve" if reserve else "test"
    mine = [e for e in final_log_entries if e.get("final_set") == want]
    started = [e for e in mine if e.get("event") == "started"]
    if not started:
        return []
    s = started[-1]
    rid = s.get("final_run_id")
    later = mine[mine.index(s) + 1:]
    resumed = [e for e in later if e.get("event") == "resumed" and rid and e.get("final_run_id") == rid]
    pairs = [e for e in later if e.get("event") == "resume_pairs" and rid and e.get("final_run_id") == rid]
    stops = [e for e in later if e.get("event") == "interrupted" and rid and e.get("final_run_id") == rid]
    L = ["## Run history", ""]
    if not resumed:
        return L + [f"- The final run started at {s.get('timestamp')} and ran without interruption "
                    "(no resume).", ""]
    L += [f"- **This final run was interrupted and resumed** ({len(resumed)} resume(s); DECISIONS E30). "
          f"It started at {s.get('timestamp')}."]
    for e in stops:
        L.append(f"- Interruption logged at {e.get('timestamp')}.")
    for i, e in enumerate(resumed):
        st = pairs[i] if i < len(pairs) else {}
        cut = st.get("pairs_cut_off") or []
        L.append(f"- Resumed at {e.get('timestamp')} (same freeze tag `{e.get('freeze_tag')}`, manifest and code "
                 f"commit as at the start): {st.get('pairs_skipped', '?')} pair(s) with a recorded attempt were "
                 f"not attempted again; {st.get('pairs_attempted', '?')} pair(s) never attempted before were run; "
                 f"{len(cut)} pair(s) cut off mid-attempt" + (": " + ", ".join(f"{m} on {i}" for i, m in cut)
                                                              if cut else "") + ".")
    L += ["- A pair cut off mid-attempt is never re-attempted; unless its result file had been written, it is "
          "recorded as an `interrupted` failure, which counts wrong and stays in n.", ""]
    return L


def build_report(final: bool = False, reserve: bool = False, results_dir: Path = RESULTS,
                 out_dir: Path | None = None, final_log: Path | None = None) -> Path:
    bucket = "final_reserve" if (final and reserve) else ("final" if final else "dev")
    out_dir = Path(out_dir or results_dir)
    results = load_results(Path(results_dir) / bucket)
    check_results(results, final)
    if final:
        scen = load_scenarios()                 # --final: every scenario, as before
    else:                                       # dev: only eval/dev_scenarios.json (DECISIONS E36)
        from .dev_split import load_dev_scenarios
        scen = load_dev_scenarios()
        stray = sorted({r.get("scenario_id") for r in results} - set(scen))
        if stray:
            raise RefusedResults(f"refusing to build the dev report: results for scenarios outside "
                                 f"eval/dev_scenarios.json: {stray}")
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
    ve = verifier_effect(results, rows, lambda r: eid_index(REPO / r["run_path"]))
    from .exclusions import load as load_exclusions
    if final:
        exclusions = load_exclusions(set(scen))
    else:                                       # ids checked against file names only; no held-out file opened
        from .dev_split import scenario_ids_by_name
        exclusions = load_exclusions(scenario_ids_by_name())
    text = render_summary(agg, rows, meta, ve, exclusions)
    if final:
        from .freeze import read_final_log
        hist = (run_history(read_final_log(final_log), reserve=reserve) +
                render_interruption_sensitivity(results, rows))
        if hist:
            head, sep, rest = text.partition("\n\n")     # after the title line
            text = head + sep + "\n".join(hist) + "\n" + rest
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
