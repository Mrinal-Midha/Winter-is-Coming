"""Freeze and the --final guard (docs/SCORING_SPEC.md section 5, docs/CONVENTIONS.md).

  python -m eval.freeze                    # write eval/manifest.json (needs a clean, committed tree)
  python -m eval.freeze --commit-and-tag   # ... then commit it and tag the commit `eval-freeze`
  python -m eval.freeze --check            # compare the current files with the manifest (no run)
  python -m eval.freeze --reserve ...      # a new freeze for a later final run on scenarios/reserve/ only
                                           # (tag `eval-freeze-reserve`); old test scenarios become dev data

The manifest holds: SHA-256 of docs/SCORING_SPEC.md, of docs/RESULTS_READING_RULE.md and of the scorer code, the harness and pipeline code
hashes, model, temperature, thinking level, prompt hashes (C and A/B), topology hash, the pipeline's
analysis parameters (ranking/abstention thresholds), token and call caps, the SHA-256 of every scenario file
and every benchmark telemetry file (plus tree hashes), and the git commit.

--final refuses to run when any of these differs from the current files or config, when the tag is missing
or does not hold this manifest, or when a final run on the same scenario set was already completed (a later
final run needs NEW sealed scenarios from scenarios/reserve/). Every use is appended to eval/final_runs.log.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .common import (REPO, SCORING_SPEC, TOPOLOGY_FILE, EvalConfig, git, git_commit, git_dirty, now_iso,
                     read_json, sha256_file, sha256_text, tree_hash, write_json)

MANIFEST = REPO / "eval" / "manifest.json"
FINAL_LOG = REPO / "eval" / "final_runs.log"
RESULTS_READING_RULE = "docs/RESULTS_READING_RULE.md"   # the WHOLE doc is hashed (sections 1-8 and dated addenda)
EXCLUSIONS = "eval/exclusions.json"                      # RESULTS_READING_RULE 9.3: fixed before the final run
TAG = "eval-freeze"
TAG_RESERVE = "eval-freeze-reserve"


def _hash_glob(repo: Path, pattern: str) -> dict[str, str]:
    return {p.relative_to(repo).as_posix(): sha256_file(p) for p in sorted(repo.glob(pattern)) if p.is_file()}


def benchmark_files(repo: Path = REPO) -> dict[str, str]:
    return _hash_glob(repo, "benchmark/*/telemetry/*.jsonl")


def scenario_hashes(repo: Path = REPO) -> dict[str, str]:
    return _hash_glob(repo, "scenarios/**/*.json")


def build_manifest(cfg: EvalConfig, reserve: bool = False, repo: Path = REPO) -> dict:
    from pipeline.config import params_hash
    from pipeline.prompt import PROMPT_VERSION as C_VERSION, prompt_hash as c_prompt_hash
    from .baselines.prompts import PROMPT_VERSION as AB_VERSION, prompt_hash as ab_prompt_hash
    from .baselines.bplus import REPAIR_VERSION as BPLUS_VERSION, repair_template_hash as bplus_repair_hash
    s = cfg.settings
    bench = benchmark_files(repo)
    scen = scenario_hashes(repo)
    return {
        "manifest_version": 1,
        "final_set": "reserve" if reserve else "test",
        "git_commit": git_commit(),
        "scoring_spec_sha256": sha256_file(repo / SCORING_SPEC.relative_to(REPO)),
        "results_reading_rule_sha256": (sha256_file(repo / RESULTS_READING_RULE)
                                        if (repo / RESULTS_READING_RULE).is_file() else None),
        "exclusions_sha256": (sha256_file(repo / EXCLUSIONS) if (repo / EXCLUSIONS).is_file() else None),
        # The scorer's output validator (validate_diagnosis) lives in tests/test_contract.py, so it is hashed
        # with the scorer code (DECISIONS E37).
        "scorer_code": {**_hash_glob(repo, "eval/scoring/*.py"), **_hash_glob(repo, "tests/test_contract.py")},
        "harness_code": {**_hash_glob(repo, "eval/*.py"), **_hash_glob(repo, "eval/baselines/*.py")},
        "pipeline_code": _hash_glob(repo, "pipeline/*.py"),
        "model": s.model,
        "temperature": s.temperature,
        "thinking_level": s.thinking_level or "(model default)",
        "max_output_tokens": s.max_output_tokens,
        "prompts": {"C": {"version": C_VERSION, "sha256": c_prompt_hash()},
                    "A_B": {"version": AB_VERSION, "sha256": ab_prompt_hash()},
                    "B+_repair": {"version": BPLUS_VERSION, "sha256": bplus_repair_hash()}},
        "topology_sha256": sha256_file(repo / TOPOLOGY_FILE.relative_to(REPO)),
        "ranking_weights_and_thresholds": s.params,
        "params_sha256": params_hash(s.params),
        "token_cap_A_B": cfg.token_cap,
        "call_cap_C": s.max_calls,
        "max_http_retries": s.max_http_retries,
        "scenarios": scen,
        "scenarios_tree_sha256": tree_hash(scen),
        "benchmark_telemetry": bench,
        "benchmark_tree_sha256": tree_hash(bench),
    }


VOLATILE = {"git_commit", "created"}


def compare(manifest: dict, current: dict) -> list[str]:
    """Human-readable differences between a stored manifest and the current state."""
    problems = []
    for k in sorted(set(manifest) | set(current)):
        if k in VOLATILE:
            continue
        a, b = manifest.get(k), current.get(k)
        if a == b:
            continue
        if isinstance(a, dict) and isinstance(b, dict) and k in ("scorer_code", "harness_code", "pipeline_code",
                                                                  "scenarios", "benchmark_telemetry"):
            for f in sorted(set(a) | set(b)):
                if f not in b:
                    problems.append(f"{k}: {f} is missing now")
                elif f not in a:
                    problems.append(f"{k}: {f} is new (not in the manifest)")
                elif a[f] != b[f]:
                    problems.append(f"{k}: {f} changed")
        else:
            problems.append(f"{k}: manifest {json.dumps(a)[:80]} != current {json.dumps(b)[:80]}")
    return problems


def manifest_sha256(path: Path | None = None) -> str | None:
    path = Path(path or MANIFEST)
    return sha256_file(path) if path.is_file() else None


def read_final_log(path: Path | None = None) -> list[dict]:
    path = Path(path or FINAL_LOG)
    if not path.is_file():
        return []
    return [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]


def log_final(event: str, problems: list[str], reserve: bool = False, manifest: dict | None = None,
              path: Path | None = None, **fields):
    """Append one line per --final use (refused / started / completed). Never rewrites the log."""
    entry = {"timestamp": now_iso(), "event": event, "final_set": "reserve" if reserve else "test",
             "commit": git_commit(), "dirty": git_dirty(), "manifest_sha256": manifest_sha256(),
             "problems": problems, **fields}
    path = Path(path or FINAL_LOG)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")
    return entry


def completed_final_runs(reserve: bool = False, path: Path | None = None) -> list[dict]:
    want = "reserve" if reserve else "test"
    return [e for e in read_final_log(path) if e.get("event") == "completed" and e.get("final_set") == want]


def final_guard(cfg: EvalConfig, methods=None, reserve: bool = False, repo: Path = REPO,
                manifest_path: Path | None = None, final_log: Path | None = None) -> tuple[list[str], dict | None]:
    """Problems that forbid a --final run (empty list = allowed)."""
    problems = []
    manifest_path = Path(manifest_path or MANIFEST)
    if not Path(manifest_path).is_file():
        return [f"{Path(manifest_path).name} does not exist: run `python -m eval.freeze --commit-and-tag` first"], None
    manifest = read_json(manifest_path)
    want = "reserve" if reserve else "test"
    if manifest.get("final_set") != want:
        problems.append(f"manifest is for final_set={manifest.get('final_set')!r}, this run is {want!r}")
    if not manifest.get("benchmark_telemetry"):
        problems.append("manifest lists no benchmark telemetry")
    if not manifest.get("results_reading_rule_sha256"):
        problems.append(f"manifest has no SHA-256 of {RESULTS_READING_RULE}")
    if not (Path(repo) / RESULTS_READING_RULE).is_file():
        problems.append(f"{RESULTS_READING_RULE} is missing")
    if not manifest.get("exclusions_sha256"):
        problems.append(f"manifest has no SHA-256 of {EXCLUSIONS} (exclusions must be fixed before the final run)")
    problems += compare(manifest, build_manifest(cfg, reserve, repo))
    tag = TAG_RESERVE if reserve else TAG
    tagged = git("show", f"{tag}:eval/manifest.json", cwd=repo)
    if not tagged:
        problems.append(f"git tag {tag!r} is missing or does not contain eval/manifest.json")
    elif tagged.strip() != Path(manifest_path).read_text(encoding="utf-8").strip():
        problems.append(f"eval/manifest.json differs from the one in tag {tag!r}")
    done = [e for e in read_final_log(final_log) if e.get("event") == "completed" and e.get("final_set") == want
            and (want == "test" or e.get("manifest_sha256") == manifest_sha256(manifest_path))]
    if done:
        problems.append(f"a final run on this scenario set was already completed at {done[0]['timestamp']}; "
                        "a later final run is only allowed on NEW sealed scenarios from scenarios/reserve/ "
                        "(the old test scenarios are then development data)")
    if reserve and not any(k.startswith("scenarios/reserve/") for k in manifest.get("scenarios", {})):
        problems.append("no sealed scenarios under scenarios/reserve/")
    return problems, manifest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reserve", action="store_true")
    ap.add_argument("--commit-and-tag", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    cfg = EvalConfig.load()
    if a.check:
        problems, _ = final_guard(cfg, reserve=a.reserve)
        print("OK: current files match the manifest" if not problems else "MISMATCH:\n  - " + "\n  - ".join(problems))
        return 1 if problems else 0
    tag = TAG_RESERVE if a.reserve else TAG
    if git("tag", "--list", tag):
        print(f"REFUSED: tag {tag!r} already exists; the freeze is final. Use --reserve with new sealed scenarios.")
        return 2
    if git_dirty():
        print("REFUSED: commit all code first; the manifest records the commit it was built from.")
        return 2
    m = build_manifest(cfg, a.reserve)
    m["created"] = now_iso()
    if not m["benchmark_telemetry"] or not m["scenarios"]:
        print("REFUSED: benchmark/ or scenarios/ is empty; there is nothing to freeze yet.")
        return 2
    if not m["model"]:
        print("REFUSED: GEMINI_MODEL is not set.")
        return 2
    if not m["exclusions_sha256"]:
        print(f"REFUSED: {EXCLUSIONS} is missing; write the exclusion list (possibly []) before the freeze.")
        return 2
    if not m["results_reading_rule_sha256"]:
        print(f"REFUSED: {RESULTS_READING_RULE} is missing; merge main (where it is committed) before the freeze.")
        return 2
    write_json(MANIFEST, m)
    print(f"wrote {MANIFEST.relative_to(REPO)} ({len(m['scenarios'])} scenario files, "
          f"{len(m['benchmark_telemetry'])} telemetry files, commit {m['git_commit'][:12]})")
    if a.commit_and_tag:
        git("add", "eval/manifest.json")
        git("commit", "-m", f"Freeze evaluation ({m['final_set']}): eval/manifest.json")
        git("tag", tag)
        print(f"committed and tagged {tag!r} at {git_commit()[:12]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
