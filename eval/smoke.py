"""SMOKE TEST (not evidence of higher accuracy): run S01 (the signature cascade, where the most visible error is
NOT the root cause) and one insufficient scenario through A, B, C and R, print them side by side, and write a
complete evidence package for S01 to results/smoke_S01/.

  python -m eval.smoke                     # S01 + a dev-split insufficient scenario (benchmark/, else runs/)
  python -m eval.smoke --fixture           # plumbing only: fixture_cascade (FX01) + fixture_missing (FX02)
  python -m eval.smoke --fixture --client mock

Split discipline: only dev-split scenarios are used. If no dev-split insufficient scenario exists (P8 is a
held-out test pattern), the insufficient slot is filled with the fixture_missing plumbing fixture and labelled
as such; a test-split scenario is never run outside --final.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from .baselines.llm import make_client
from .common import (ATTEMPTS_LOG, PROMPT_LOG, REPO, RESULTS, TOPOLOGY_FILE, EvalConfig, git_commit, git_dirty, log_attempt,
                     now_iso, sha256_file, write_json)
from .run import run_incident
from .scoring.evidence import cited_eids, eid_index, resolve
from .scoring.scorer import score_result
from .scoring.truth import RunRef, benchmark_runs, find_run, fixture_runs, load_scenarios, public_truth

SMOKE_METHODS = ["A", "B", "C", "R"]
DISCLAIMER = ("THIS IS A SMOKE TEST, NOT EVIDENCE OF HIGHER ACCURACY. One or two scenarios, one run each, "
              "show that the plumbing works end to end; accuracy claims come only from the frozen final "
              "evaluation with n stated.")


def pick_runs(fixture: bool) -> tuple[list[tuple[RunRef, str]], list[str]]:
    """[(run, role)], notes. Roles: 'signature' and 'insufficient'."""
    notes = []
    fx = {r.scenario_id: r for r in fixture_runs()}
    if fixture:
        return [(fx["FX01"], "signature (fixture stand-in for S01)"),
                (fx["FX02"], "insufficient (fixture)")], ["fixture plumbing run: never benchmark data"]
    scen = load_scenarios()
    s01 = find_run("S01")
    if s01 is None or s01.source == "fixtures":
        raise SystemExit("S01 has no run in benchmark/ or runs/ yet: the environment has not produced it. "
                         "Use --fixture for a plumbing smoke test.")
    if s01.split != "dev":
        raise SystemExit(f"S01 is split {s01.split!r}; the smoke test runs dev-split scenarios only.")
    out = [(s01, "signature")]
    ins = [r for r in benchmark_runs("benchmark") + benchmark_runs("runs")
           if r.split == "dev" and scen[r.scenario_id]["diagnosability"] == "insufficient"]
    if ins:
        out.append((ins[0], "insufficient"))
    else:
        out.append((fx["FX02"], "insufficient (fixture stand-in: no dev-split insufficient scenario exists)"))
        notes.append("no dev-split insufficient scenario exists (P8 is held out), so fixture_missing was used")
    return out, notes


def side_by_side(rows: list[dict]) -> str:
    hdr = ["scenario", "method", "status", "abstain", "component", "mechanism", "correct", "calls", "in_tok",
           "out_tok", "latency_s", "cost_usd", "reason"]
    lines = [" | ".join(hdr), " | ".join("---" for _ in hdr)]
    for r in rows:
        lines.append(" | ".join(str(x) for x in (
            r["scenario_id"], r["method"], r["status"], r["abstain"], r["pred_component"], r["pred_mechanism"],
            r["correct"], r["calls"], r["input_tokens"], r["output_tokens"], r["latency_s"], r["cost_usd"],
            r["reason"][:70])))
    return "\n".join(lines)


def _resolve_all(run_dir: Path, diag: dict | None) -> list[dict]:
    out = []
    for e in sorted(set(cited_eids(diag))):
        rec = resolve(run_dir, e)
        out.append({"eid": e, "resolves": rec is not None, **(rec or {"file": None, "line": None, "text": None})})
    return out


def write_package(pkg: Path, ref: RunRef, recs: dict, outs: dict, rows: dict, cfg: EvalConfig,
                  prompt_log_dir: Path, notes: list[str], attempts: list[dict] | None = None):
    if pkg.exists():
        shutil.rmtree(pkg)
    (pkg / "input" / "telemetry").mkdir(parents=True)
    for f in sorted((ref.run_dir / "telemetry").glob("*.jsonl")):
        shutil.copyfile(f, pkg / "input" / "telemetry" / f.name)
    shutil.copyfile(TOPOLOGY_FILE, pkg / "input" / "topology.json")
    inc = recs["B"]["incident_id"]
    write_json(pkg / "input" / "hashes.json", {
        "note": "B and C received exactly these bytes (staged under an opaque folder named after incident_id)",
        "incident_id": inc,
        "telemetry_sha256_B": recs["B"]["telemetry_sha256"], "telemetry_sha256_C": recs["C"]["telemetry_sha256"],
        "topology_sha256_B": recs["B"]["topology_sha256"], "topology_sha256_C": recs["C"]["topology_sha256"],
        "files": {f.name: sha256_file(f) for f in sorted((pkg / "input" / "telemetry").glob("*.jsonl"))},
        "source_run": ref.run_path if hasattr(ref, "run_path") else ref.run_dir.relative_to(REPO).as_posix()})
    for m, rec in recs.items():
        d = pkg / m
        d.mkdir(exist_ok=True)
        write_json(d / "result.json", {k: v for k, v in rec.items() if k != "pipeline"})
        for p in sorted((Path(prompt_log_dir) / inc).glob(f"{m}-*.json")):
            (d / "prompts").mkdir(exist_ok=True)
            shutil.copyfile(p, d / "prompts" / p.name)
        if outs[m].raw_texts:
            (d / "response.txt").write_text("\n\n----- next call -----\n\n".join(outs[m].raw_texts), encoding="utf-8")
    write_json(pkg / "B" / "truncation.json", recs["B"]["truncation"])
    c = outs["C"].extra
    write_json(pkg / "C" / "evidence_bundle.json", c.get("bundle"))
    write_json(pkg / "C" / "hypotheses.json", (recs["C"]["diagnosis"] or {}).get("hypotheses"))
    write_json(pkg / "C" / "verifier_report.json", c.get("verifier"))
    write_json(pkg / "C" / "llm_calls.json", c.get("llm_calls"))
    write_json(pkg / "eids_resolved.json", {m: _resolve_all(ref.run_dir, rec["diagnosis"]) for m, rec in recs.items()})
    write_json(pkg / "ground_truth.json", public_truth(load_scenarios()[ref.scenario_id]))
    write_json(pkg / "score.json", rows)
    write_json(pkg / "run_info.json", {
        "smoke_test": True, "disclaimer": DISCLAIMER, "notes": notes,
        "client": sorted({r["client"] for r in recs.values()}), "model": cfg.settings.model,
        "config": cfg.public(), "git_commit": git_commit(), "dirty": git_dirty(), "timestamp": now_iso(),
        "per_method": {m: {"status": rec["status"], "failure": rec["failure"], **rec["usage"],
                           "wall_s": rec["wall_s"]} for m, rec in recs.items()},
        "failed_attempts": [x for x in (attempts or []) if x.get("outcome") != "ok"]})
    # Every attempt of this smoke run (successful or not), as appended to results/attempts.log.
    (pkg / "attempts.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n"
                                                for x in (attempts or [])), encoding="utf-8")
    mock = any(r["client"] != "gemini" for r in recs.values())
    (pkg / "README.md").write_text("\n".join([
        f"# Smoke evidence package: {ref.scenario_id}" + (" (MOCK CLIENT: plumbing only)" if mock else ""), "",
        f"**{DISCLAIMER}**", "",
        *[f"- Note: {n}" for n in notes], "",
        "| Path | What it is |", "|---|---|",
        "| input/telemetry/*.jsonl, input/topology.json | the exact telemetry and topology given to B and C |",
        "| input/hashes.json | SHA-256 of what B and C received (identical) |",
        "| B/prompts/B-1.json, B/response.txt | B's exact prompt (prompt-log record) and raw response |",
        "| B/truncation.json | records offered / included / dropped for B |",
        "| C/evidence_bundle.json, C/hypotheses.json, C/verifier_report.json | C's bundle, hypotheses, verifier |",
        "| C/prompts/, C/llm_calls.json | every C call (prompt, tokens, latency, retries) |",
        "| A/, R/ | the reference methods' results (only when they were run) |",
        "| attempts.jsonl | every attempt of this smoke run from results/attempts.log, failed ones included |",
        "| eids_resolved.json | every cited eid, resolved against the telemetry (or marked unresolved) |",
        "| ground_truth.json | the scenario file without evaluator_only |",
        "| score.json | the scorer's verdict and reason per method |",
        "| run_info.json | model, config (no key), calls, tokens, latency, retries, 429s, cost, git commit |", ""]),
        encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fixture", action="store_true")
    ap.add_argument("--client", choices=["gemini", "mock"])
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--methods", default=",".join(SMOKE_METHODS), help="subset of A,B,C,R (B and C are required)")
    ap.add_argument("--only-signature", action="store_true",
                    help="run only S01 (or FX01 with --fixture), without the insufficient scenario")
    a = ap.parse_args(argv)
    methods = [m.strip() for m in a.methods.split(",") if m.strip()]
    if not {"B", "C"} <= set(methods) or not set(methods) <= set(SMOKE_METHODS):
        ap.error(f"--methods must include B and C and be a subset of {SMOKE_METHODS}")
    cfg = EvalConfig.load(client=a.client)
    if a.no_cache:
        cfg.settings.use_cache = False
    try:
        runs, notes = pick_runs(a.fixture)
        if a.only_signature:
            runs, notes = runs[:1], [n for n in notes if "insufficient" not in n]
    except SystemExit as e:
        log_attempt("smoke", f"refused: {e}", config=cfg.public())
        print(f"SMOKE TEST NOT RUN: {e}")
        return 2
    print(DISCLAIMER + "\n")
    scen = load_scenarios()
    client = make_client(cfg)
    bucket = RESULTS / "smoke"
    all_rows, first = [], None
    log_start = ATTEMPTS_LOG.stat().st_size if ATTEMPTS_LOG.is_file() else 0
    for ref, role in runs:
        outs: dict = {}
        recs = run_incident(ref, methods, cfg, bucket, prompt_log_dir=PROMPT_LOG, client=client, keep=outs)
        idx = eid_index(ref.run_dir)
        rows = {r["method"]: score_result(r, scen[ref.scenario_id], idx) for r in recs}
        all_rows += list(rows.values())
        print(f"{ref.scenario_id} ({role}, class {scen[ref.scenario_id]['diagnosability']})")
        if first is None:
            first = (ref, {r["method"]: r for r in recs}, outs, rows)
    print(side_by_side(all_rows))
    ref, recs, outs, rows = first
    pkg = RESULTS / (f"smoke_{ref.scenario_id}" if not a.fixture else f"smoke_fixture_{ref.scenario_id}")
    with ATTEMPTS_LOG.open("rb") as f:
        f.seek(log_start)
        attempts = [json.loads(x) for x in f.read().decode("utf-8").splitlines() if x.strip()]
    write_package(pkg, ref, recs, outs, rows, cfg, PROMPT_LOG, notes, attempts)
    print(f"\nevidence package: {pkg.relative_to(REPO).as_posix()}/")
    print("\n" + DISCLAIMER)
    return 0


if __name__ == "__main__":
    sys.exit(main())
