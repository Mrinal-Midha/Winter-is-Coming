"""Runner: for each scenario run, stage the telemetry under an opaque temp folder, run each method on it, and
write one result file per (incident, method). Every attempt (success, API error, invalid output, crash,
refusal) is appended to results/attempts.log.

  python -m eval.run --dev                         # dev split from benchmark/ (prints dev results)
  python -m eval.run --dev --source runs           # dev split from runs/ scratch space (development only)
  python -m eval.run --dev --scenarios S01,S03 --methods B,C
  python -m eval.run --fixtures --client mock      # plumbing only (split=fixture, never in metrics)
  python -m eval.run --final                       # frozen final evaluation (checks eval/manifest.json)
  python -m eval.run --final --reserve             # a later final run on sealed scenarios/reserve/ only
  python -m eval.run --final --resume              # continue an INTERRUPTED final run (eval/resume.py, E30)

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
from .resume import BEGIN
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


def _stored_outcome(bucket_dir: Path, method: str, incident_id: str) -> MethodOutcome | None:
    """A method's stored result as a MethodOutcome (the source of a derived method), or None if there is none."""
    stored = result_path(bucket_dir, method, incident_id)
    if not stored.is_file():
        return None
    r = json.loads(stored.read_text(encoding="utf-8"))
    extra = {"from_stored_result": _rel(stored)}
    if method == "C":
        extra.update({k: v for k, v in (r.get("pipeline") or {}).items() if v is not None})
    return MethodOutcome(r["diagnosis"], r["status"], failure=r["failure"], usage=r["usage"],
                         truncation=r["truncation"], raw_texts=r.get("raw_responses") or [], extra=extra)


def run_incident(ref: RunRef, methods, cfg: EvalConfig, bucket_dir: Path, prompt_log_dir: Path | None = PROMPT_LOG,
                 attempts_log: Path | None = None, client=None, keep: dict | None = None,
                 skip: set[str] | None = None, forced: dict[str, MethodOutcome] | None = None,
                 final_tag: dict | None = None) -> list[dict]:
    """Run `methods` on one run. Returns the result records (also written to bucket_dir).
    `keep`, if given, collects the full MethodOutcome per method (used by the smoke package).
    Final runs only (eval/resume.py): `final_tag` ({"final_run_id": ...}) is added to every attempts.log line and
    a "begin" line is written before each method starts; `skip` lists methods that already have a recorded attempt
    of this final run (never attempted again; their stored results feed derived methods); `forced` gives the
    outcome to record for a method without running it (an attempt cut off by an interruption)."""
    records = []
    skip, forced = set(skip or ()), dict(forced or {})
    methods = list(methods)
    if "C0" in methods and "C" not in methods:   # C0 is derived from C's record: asking for C0 runs C
        methods.insert(methods.index("C0"), "C")
    if "C0" in methods and methods.index("C0") < methods.index("C"):
        methods.remove("C0")
        methods.insert(methods.index("C") + 1, "C0")
    outcomes: dict[str, MethodOutcome] = {}
    from pipeline.investigate import opaque_incident_id
    iid = opaque_incident_id(ref.run_dir)
    if "B+" in methods and "B" not in methods:   # B+ reuses B's ORIGINAL stored result (no new first call)
        stored_b = _stored_outcome(bucket_dir, "B", iid)
        if stored_b is not None:
            outcomes["B"] = stored_b
        else:                                     # no stored B: run B first (it is then recorded as B)
            methods.insert(methods.index("B+"), "B")
    if "B+" in methods and "B" in methods and methods.index("B+") < methods.index("B"):
        methods.remove("B+")
        methods.insert(methods.index("B") + 1, "B+")
    if skip:                                      # resume: never attempt a pair twice (eval/resume.py)
        for m in skip:
            if m in DERIVED.values() and m not in outcomes:
                stored = _stored_outcome(bucket_dir, m, iid)
                if stored is not None:
                    outcomes[m] = stored
        methods = [m for m in methods if m not in skip]
        if not methods:
            return records
    client = client if client is not None else make_client(cfg)
    with staged(ref.run_dir) as inc:
        ctx = MethodContext(cfg, client, prompt_log_dir, TOPOLOGY_FILE)
        for m in methods:
            t0 = time.monotonic()
            if final_tag is not None and m not in forced:
                log_attempt(m, BEGIN, config=cfg.public(), log_path=attempts_log, incident_id=inc.incident_id,
                            run_id=ref.run_id, split=ref.split, bucket=Path(bucket_dir).name, **final_tag)
            try:
                if m in forced:
                    out = forced[m]
                elif m in DERIVED:
                    src = outcomes.get(DERIVED[m])
                    if src is None or src.status == "error" and not (src.extra or {}).get("llm_calls"):
                        cut = (src is not None and (src.failure or {}).get("kind") == "interrupted")
                        out = MethodOutcome(None, "error", failure={
                            "kind": "source_interrupted" if cut else "source_failed",
                            "message": f"{DERIVED[m]} produced no investigation record" +
                                       (" (its attempt was cut off by an interruption)" if cut else "")})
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
                        http_retries=out.usage.get("http_retries"), **(final_tag or {}))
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


def interrupted_outcome(cfg: EvalConfig) -> MethodOutcome:
    """The result recorded for an attempt that a final-run interruption cut off (begin line, no outcome line).
    A request may have been sent, so the pair is never attempted again; it counts wrong and stays in n."""
    from .baselines.registry import NO_LLM_USAGE
    return MethodOutcome(None, "error", failure={
        "kind": "interrupted",
        "message": "the final run was interrupted during this attempt; under the resume policy (DECISIONS E30) "
                   "a pair with a recorded attempt is never attempted again"},
        usage={**NO_LLM_USAGE, "model": cfg.settings.model, "usage_unknown": True})


def final_loop(refs: list[RunRef], methods: list[str], cfg: EvalConfig, bucket: Path, client, final_run_id: str,
               resume: bool = False, attempts_log: Path | None = None, prompt_log_dir: Path | None = PROMPT_LOG,
               echo=print) -> dict:
    """The body of a --final run (or of a --final --resume). With resume=True, every (incident, method) pair that
    has any recorded attempt of this final run is skipped; pairs cut off mid-attempt are closed as interrupted
    failures without a call. Returns counts for the final log."""
    from pipeline.investigate import opaque_incident_id
    from .resume import cut_off_pairs, recorded_attempts
    tag = {"final_run_id": final_run_id}
    recorded = recorded_attempts(final_run_id, attempts_log) if resume else {}
    cut = set(cut_off_pairs(recorded))
    stats = {"pairs_recorded_before": len(recorded), "pairs_cut_off": sorted([list(k) for k in cut]),
             "pairs_cut_off_result_kept": [], "pairs_closed_interrupted": 0, "pairs_skipped": 0,
             "pairs_attempted": 0}
    for ref in refs:
        iid = opaque_incident_id(ref.run_dir)
        done = {m for (i, m) in recorded if i == iid}
        forced, skip = {}, set()
        for m in done:
            if (iid, m) in cut and not result_path(bucket, m, iid).is_file():
                forced[m] = interrupted_outcome(cfg)
            else:
                skip.add(m)
                if (iid, m) in cut:      # result written before the outcome line: keep it, close the pair
                    stats["pairs_cut_off_result_kept"].append([iid, m])
                    log_attempt(m, "interrupted:result_file_kept", config=cfg.public(), log_path=attempts_log,
                                incident_id=iid, run_id=ref.run_id, split=ref.split, bucket=Path(bucket).name, **tag)
        stats["pairs_skipped"] += len(skip)
        stats["pairs_closed_interrupted"] += len(forced)
        recs = run_incident(ref, methods, cfg, bucket, prompt_log_dir=prompt_log_dir, attempts_log=attempts_log,
                            client=client, skip=skip, forced=forced, final_tag=tag)
        stats["pairs_attempted"] += sum(1 for r in recs if r["method"] not in forced)
        if recs:
            echo(f"{ref.scenario_id}: " + ", ".join(f"{r['method']}={r['status']}" for r in recs))
    return stats


def select_runs(mode: str, source: str = "benchmark", scenarios: list[str] | None = None,
                reserve: bool = False) -> list[RunRef]:
    if mode == "fixtures":
        refs = fixture_runs()
    elif mode == "dev":                 # opens only the scenarios in eval/dev_scenarios.json (DECISIONS E36)
        from .dev_split import dev_benchmark_runs
        refs = dev_benchmark_runs(source)
    else:
        refs = benchmark_runs(source)
        if mode == "final":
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
    ap.add_argument("--resume", action="store_true",
                    help="with --final: continue an interrupted final run (only pairs with no recorded attempt)")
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

    if a.resume and not a.final:
        ap.error("--resume is only valid with --final")
    final_run_id = None
    if a.final:
        from .freeze import FINAL_LOG, TAG, TAG_RESERVE, final_guard, log_final, manifest_sha256, read_final_log
        from .resume import interrupted_run, new_final_run_id, resume_problems
        from .common import git
        freeze_tag = TAG_RESERVE if a.reserve else TAG
        freeze_tag_commit = git("rev-list", "-n", "1", freeze_tag) or None
        pending = interrupted_run(read_final_log(), reserve=a.reserve)
        if a.source != "benchmark" or scen:
            print("REFUSED: --final reads benchmark/ only and always runs the whole frozen set.")
            log_final("refused", ["--source/--scenarios not allowed with --final"], reserve=a.reserve)
            return 2
        if cfg.client != "gemini":
            log_final("refused", ["mock client"], reserve=a.reserve)
            print("REFUSED: --final needs the real client (client=gemini).")
            return 2
        problems, manifest = final_guard(cfg, methods, reserve=a.reserve)
        if a.resume:
            problems += resume_problems(pending, commit=git_commit(), dirty=git_dirty(),
                                        manifest_sha256=manifest_sha256(), freeze_tag=freeze_tag,
                                        freeze_tag_commit=freeze_tag_commit, methods=methods)
        elif pending is not None:
            problems.append(f"a final run started at {pending.get('timestamp')} was interrupted (no 'completed' "
                            "event); it may only be continued with --resume, never restarted")
        if problems:
            log_final("refused", problems, reserve=a.reserve, resume=a.resume)
            print("REFUSED --final" + (" --resume" if a.resume else "") + ":\n  - " + "\n  - ".join(problems))
            return 2
        refs = select_runs("final", reserve=a.reserve)
        bucket = RESULTS / ("final_reserve" if a.reserve else "final")
        if a.resume:
            final_run_id = pending["final_run_id"]
            log_final("resumed", [], reserve=a.reserve, final_run_id=final_run_id,
                      resumes_started_at=pending.get("timestamp"), n_runs=len(refs), methods=methods,
                      freeze_tag=freeze_tag, freeze_tag_commit=freeze_tag_commit)
        else:
            final_run_id = new_final_run_id()
            log_final("started", [], reserve=a.reserve, manifest=manifest, n_runs=len(refs), methods=methods,
                      final_run_id=final_run_id, freeze_tag=freeze_tag, freeze_tag_commit=freeze_tag_commit)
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
    if a.final:
        try:
            stats = final_loop(refs, methods, cfg, bucket, client, final_run_id, resume=a.resume)
        except KeyboardInterrupt:
            log_final("interrupted", ["KeyboardInterrupt"], reserve=a.reserve, final_run_id=final_run_id)
            raise
        if a.resume:
            log_final("resume_pairs", [], reserve=a.reserve, final_run_id=final_run_id, **stats)
    else:
        for ref in refs:
            recs = run_incident(ref, methods, cfg, bucket, client=client)
            print(f"{ref.run_id}: " + ", ".join(f"{r['method']}={r['status']}" for r in recs))

    if a.final:
        from .report import build_report
        summary = build_report(final=True, reserve=a.reserve)
        log_final("completed", [], reserve=a.reserve, n_runs=len(refs), methods=methods,
                  final_run_id=final_run_id, summary_sha256=sha256_file(summary))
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
