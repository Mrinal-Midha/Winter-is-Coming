"""Runner: for each scenario run, stage the telemetry under an opaque temp folder, run each method on it, and
write one result file per (incident, method). Every attempt (success, API error, invalid output, crash,
refusal) is appended to results/attempts.log.

  python -m eval.run --dev                         # dev split from benchmark/ (prints dev results)
  python -m eval.run --dev --source runs           # dev split from runs/ scratch space (development only)
  python -m eval.run --dev --scenarios S01,S03 --methods B,C
  python -m eval.run --fixtures --client mock      # plumbing only (split=fixture, never in metrics)
  python -m eval.run --final                       # frozen final evaluation (checks eval/manifest.json)
  python -m eval.run --final --reserve             # a later final run on sealed scenarios/reserve/ only

Test-split scenarios are never run without --final. Results produced with the mock client are labelled
"client": "mock"; the report builder and --final refuse them.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from .baselines import run_method
from .baselines.bplus import derive_bplus
from .baselines.registry import DERIVED, derive_c0
from .baselines.llm import MethodContext, MethodOutcome, make_client
from .common import (ALL_METHODS, DEFAULT_METHODS, PROMPT_LOG, REPO, RESULTS, TOPOLOGY_FILE, EvalConfig,
                     git_commit, git_dirty, log_attempt, now_iso, sha256_file, write_json)
from .scoring.scorer import schema_errors
from .scoring.truth import RunRef, benchmark_runs, fixture_runs
from .staging import staged


def result_path(bucket_dir: Path, method: str, incident_id: str) -> Path:
    return Path(bucket_dir) / method / f"{incident_id}.json"


def _rel(p: Path) -> str:
    try:
        return Path(p).resolve().relative_to(REPO).as_posix()
    except ValueError:
        return str(p)


def run_incident(ref: RunRef, methods, cfg: EvalConfig, bucket_dir: Path, prompt_log_dir: Path | None = PROMPT_LOG,
                 attempts_log: Path | None = None, client=None, keep: dict | None = None) -> list[dict]:
    """Run `methods` on one run. Returns the result records (also written to bucket_dir).
    `keep`, if given, collects the full MethodOutcome per method (used by the smoke package)."""
    records = []
    methods = list(methods)
    if "C0" in methods and "C" not in methods:   # C0 is derived from C's record: asking for C0 runs C
        methods.insert(methods.index("C0"), "C")
    if "C0" in methods and methods.index("C0") < methods.index("C"):
        methods.remove("C0")
        methods.insert(methods.index("C") + 1, "C0")
    outcomes: dict[str, MethodOutcome] = {}
    if "B+" in methods and "B" not in methods:   # B+ reuses B's ORIGINAL stored result (no new first call)
        from pipeline.investigate import opaque_incident_id
        stored = result_path(bucket_dir, "B", opaque_incident_id(ref.run_dir))
        if stored.is_file():
            r = json.loads(stored.read_text(encoding="utf-8"))
            outcomes["B"] = MethodOutcome(r["diagnosis"], r["status"], failure=r["failure"], usage=r["usage"],
                                          truncation=r["truncation"], raw_texts=r.get("raw_responses") or [],
                                          extra={"from_stored_result": _rel(stored)})
        else:                                     # no stored B: run B first (it is then recorded as B)
            methods.insert(methods.index("B+"), "B")
    if "B+" in methods and "B" in methods and methods.index("B+") < methods.index("B"):
        methods.remove("B+")
        methods.insert(methods.index("B") + 1, "B+")
    client = client if client is not None else make_client(cfg)
    with staged(ref.run_dir) as inc:
        ctx = MethodContext(cfg, client, prompt_log_dir, TOPOLOGY_FILE)
        for m in methods:
            t0 = time.monotonic()
            try:
                if m in DERIVED:
                    src = outcomes.get(DERIVED[m])
                    if src is None or src.status == "error" and not (src.extra or {}).get("llm_calls"):
                        out = MethodOutcome(None, "error", failure={"kind": "source_failed",
                                            "message": f"{DERIVED[m]} produced no investigation record"})
                    elif m == "B+":
                        out = derive_bplus(src, inc.incident_id, ctx, inc.dir)
                    else:
                        out = derive_c0(src, inc.incident_id, ctx)
                else:
                    out = run_method(m, inc.dir, inc.incident_id, ctx)
            except Exception as e:      # a crash is an investigation failure, never a silent drop
                out = MethodOutcome(None, "error", failure={"kind": "exception", "message": f"{type(e).__name__}: {e}"[:500]})
            outcomes[m] = out
            if out.status == "ok":
                errs = schema_errors(out.diagnosis)
                if errs:
                    out.status, out.failure = "invalid_output", {"kind": "schema", "message": "; ".join(errs[:5]),
                                                                 "errors": errs}
                    if m == "B+" and (out.extra or {}).get("repair", {}).get("outcome") == "accepted":
                        out.extra["repair"]["outcome"] = "accepted_but_still_invalid"
            rec = {
                "client": ctx.client_name,                 # "gemini" only for the real client
                "llm_used": m in ("A", "B", "B+", "C", "C0"),
                "method": m,
                "incident_id": inc.incident_id,
                "run_id": ref.run_id, "scenario_id": ref.scenario_id, "split": ref.split,
                "reserve": ref.reserve, "source": ref.source, "run_path": _rel(ref.run_dir),
                "telemetry_sha256": inc.telemetry_sha256,
                "topology_sha256": sha256_file(TOPOLOGY_FILE),
                "status": out.status, "failure": out.failure,
                "diagnosis": out.diagnosis,
                "usage": out.usage, "truncation": out.truncation,
                "raw_responses": out.raw_texts,
                "config": cfg.public(), "commit": git_commit(), "dirty": git_dirty(),
                "timestamp": now_iso(), "wall_s": round(time.monotonic() - t0, 3),
            }
            if m in DERIVED:
                rec["derived_from"] = DERIVED[m]          # computed from that method's record
            if m == "C0" and (out.extra or {}).get("dropped_keys"):
                rec["c0_dropped_keys"] = out.extra["dropped_keys"]   # DECISIONS E23; absent when nothing dropped
            if m == "B+":
                rec["bplus"] = {**(out.extra or {}).get("repair", {}),
                                "b_source": (outcomes.get("B").extra or {}).get("from_stored_result", "this run")
                                if outcomes.get("B") else None}
            if m == "C":
                rec["pipeline"] = {k: out.extra.get(k) for k in ("verifier", "bundle_stats", "prompt", "llm_calls",
                                                                  "schema_errors", "budget_cap_hit")}
            write_json(result_path(bucket_dir, m, inc.incident_id), rec)
            if m == "C":
                save_repair(bucket_dir, rec, prompt_log_dir)
            f = out.failure or {}
            log_attempt(m, out.status if out.status == "ok" else f"{out.status}:{f.get('kind')}",
                        config=cfg.public(), log_path=attempts_log, incident_id=inc.incident_id,
                        run_id=ref.run_id, split=ref.split, bucket=Path(bucket_dir).name,
                        error_status=f.get("status"), error_message=str(f.get("message"))[:300] if f else None,
                        calls=out.usage.get("calls"), http_429=out.usage.get("http_429"),
                        http_retries=out.usage.get("http_retries"))
            if keep is not None:
                keep[m] = out
            records.append(rec)
    return records


def repairs_dir(bucket_dir: Path) -> Path:
    """results/repairs/<bucket>/ : tracked, next to the result buckets (never under .pipeline/)."""
    return Path(bucket_dir).parent / "repairs" / Path(bucket_dir).name


def save_repair(bucket_dir: Path, rec: dict, prompt_log_dir: Path | None) -> Path | None:
    """For a C incident that made a repair call, keep the whole verification story:
    original (pre-verification) output, the verifier's rejection, the repair call, and the final output.
    Everything comes from the record pipeline.investigate.investigate() returns, plus the stored prompt log."""
    p = rec.get("pipeline") or {}
    calls = p.get("llm_calls") or []
    if not any(c.get("kind") == "repair" for c in calls):
        return None
    d = repairs_dir(bucket_dir) / rec["incident_id"]
    usage_keys = ("kind", "ok", "model", "input_tokens", "output_tokens", "thoughts_tokens", "latency_s",
                  "http_attempts", "finish_reason", "cached", "spacing_wait_s", "error")
    meta = {k: rec.get(k) for k in ("client", "method", "incident_id", "run_id", "scenario_id", "split", "status",
                                     "commit", "timestamp")}
    first = calls[0]
    write_json(d / "1_original_output.json", {**meta, "call_index": 1,
               "call": {k: first.get(k) for k in usage_keys if k in first},
               "response_text": first.get("response_text")})
    v = p.get("verifier") or {}
    write_json(d / "2_verifier_rejection.json", {**meta, "first_pass_violations": v.get("first_pass"),
               "violations_after_repair": v.get("final"), "dropped_after_repair": v.get("dropped"),
               "repaired": v.get("repaired"), "gates_fired": v.get("gates_fired"), "penalties": v.get("penalties")})
    for i, c in enumerate(calls[1:], start=2):
        prompt = None
        if prompt_log_dir and (Path(prompt_log_dir) / rec["incident_id"] / f"C-{i}.json").is_file():
            prompt = json.loads((Path(prompt_log_dir) / rec["incident_id"] / f"C-{i}.json").read_text(encoding="utf-8"))
        write_json(d / f"3_repair_call_{i}.json", {**meta, "call_index": i, "prompt_log_record": prompt,
                   "call": {k: c.get(k) for k in usage_keys if k in c}, "response_text": c.get("response_text")})
    write_json(d / "4_final_output.json", {**meta, "diagnosis": rec.get("diagnosis"), "failure": rec.get("failure")})
    return d


def select_runs(mode: str, source: str = "benchmark", scenarios: list[str] | None = None,
                reserve: bool = False) -> list[RunRef]:
    if mode == "fixtures":
        refs = fixture_runs()
    else:
        refs = benchmark_runs(source)
        if mode == "dev":
            refs = [r for r in refs if r.split == "dev" and not r.reserve]
        elif mode == "final":
            refs = [r for r in refs if r.reserve] if reserve else [r for r in refs if not r.reserve]
    if scenarios:
        refs = [r for r in refs if r.scenario_id in scenarios]
    return refs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--dev", action="store_true", help="run the dev split")
    g.add_argument("--fixtures", action="store_true", help="plumbing run on fixtures (never in metrics)")
    g.add_argument("--final", action="store_true", help="frozen final run (dev + test, or --reserve)")
    g.add_argument("--test", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--reserve", action="store_true")
    ap.add_argument("--source", choices=["benchmark", "runs"], default="benchmark")
    ap.add_argument("--methods", default=",".join(DEFAULT_METHODS))
    ap.add_argument("--scenarios", default="")
    ap.add_argument("--client", choices=["gemini", "mock"])
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--no-report", action="store_true")
    a = ap.parse_args(argv)

    methods = [m.strip() for m in a.methods.split(",") if m.strip()]
    bad = [m for m in methods if m not in ALL_METHODS]
    if bad:
        ap.error(f"unknown methods {bad}; choose from {ALL_METHODS}")
    cfg = EvalConfig.load(client=a.client)
    if a.no_cache:
        cfg.settings.use_cache = False
    scen = [s for s in a.scenarios.split(",") if s]

    if a.test:
        log_attempt("runner", "refused: test split needs --final", config=cfg.public())
        print("REFUSED: test-split scenarios run only inside a logged --final run (docs/SCORING_SPEC.md 5).")
        return 2

    if a.final:
        from .freeze import final_guard, log_final
        if a.source != "benchmark" or scen:
            print("REFUSED: --final reads benchmark/ only and always runs the whole frozen set.")
            log_final("refused", ["--source/--scenarios not allowed with --final"], reserve=a.reserve)
            return 2
        if cfg.client != "gemini":
            log_final("refused", ["mock client"], reserve=a.reserve)
            print("REFUSED: --final needs the real client (client=gemini).")
            return 2
        problems, manifest = final_guard(cfg, methods, reserve=a.reserve)
        if problems:
            log_final("refused", problems, reserve=a.reserve)
            print("REFUSED --final:\n  - " + "\n  - ".join(problems))
            return 2
        refs = select_runs("final", reserve=a.reserve)
        bucket = RESULTS / ("final_reserve" if a.reserve else "final")
        log_final("started", [], reserve=a.reserve, manifest=manifest, n_runs=len(refs), methods=methods)
    elif a.fixtures:
        refs, bucket = select_runs("fixtures", scenarios=scen), RESULTS / "fixture"
    else:
        refs, bucket = select_runs("dev", a.source, scen), RESULTS / "dev"

    if not refs:
        msg = (f"no runs found for this mode (source={a.source}). The benchmark has no scenarios yet."
               if not a.fixtures else "no fixtures found")
        log_attempt("runner", f"refused: {msg}", config=cfg.public())
        print(msg)
        return 2

    client = make_client(cfg)
    for ref in refs:
        recs = run_incident(ref, methods, cfg, bucket, client=client)
        print(f"{ref.run_id if not a.final else ref.scenario_id}: " +
              ", ".join(f"{r['method']}={r['status']}" for r in recs))

    if a.final:
        from .freeze import log_final
        from .report import build_report
        summary = build_report(final=True, reserve=a.reserve)
        log_final("completed", [], reserve=a.reserve, n_runs=len(refs), methods=methods,
                  summary_sha256=sha256_file(summary))
        print(f"final report: {_rel(summary)}")
    elif a.dev and not a.no_report:
        from .report import build_report
        try:
            print(f"dev report: {_rel(build_report(final=False))}")
        except Exception as e:      # e.g. mock results refused
            print(f"report not built: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
