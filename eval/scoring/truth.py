"""Ground truth access. Only the scorer (and the runner's bookkeeping, through `benchmark_runs`, which returns
ids and splits but no labels) may call this module. Investigators never import it.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from ..common import BENCHMARK, FIXTURES, REPO, RUNS

SCENARIO_DIR = REPO / "scenarios"
RESERVE_DIR = SCENARIO_DIR / "reserve"
RUN_ID_RE = re.compile(r"^(?P<scenario_id>[A-Za-z0-9_]+)-(?P<seed>\d+)$")


def scenario_files(repo: Path = REPO) -> list[Path]:
    d = repo / "scenarios"
    files = sorted(d.rglob("*.json")) if d.is_dir() else []
    fx = repo / "fixtures"
    if fx.is_dir():
        files += sorted(p / "scenario.json" for p in fx.iterdir() if (p / "scenario.json").is_file())
    return files


def is_reserve(path: Path, repo: Path = REPO) -> bool:
    try:
        return Path(path).resolve().relative_to((repo / "scenarios" / "reserve").resolve()) is not None
    except ValueError:
        return False


def load_scenarios(repo: Path = REPO) -> dict[str, dict]:
    """scenario_id -> scenario dict (with the file's relative path under '_file' and '_reserve')."""
    out = {}
    for f in scenario_files(repo):
        sc = json.loads(f.read_text(encoding="utf-8"))
        sc = dict(sc)
        sc["_file"] = f.relative_to(repo).as_posix()
        sc["_reserve"] = is_reserve(f, repo)
        out[sc["scenario_id"]] = sc
    return out


def public_truth(sc: dict) -> dict:
    """The scenario without evaluator_only (the canary) and without bookkeeping fields: safe for results/."""
    return {k: v for k, v in sc.items() if k != "evaluator_only" and not k.startswith("_")}


@dataclass
class RunRef:
    run_dir: Path
    run_id: str
    scenario_id: str
    split: str             # dev | test | fixture
    reserve: bool
    source: str            # benchmark | runs | fixtures


def benchmark_runs(source: str = "benchmark", repo: Path = REPO) -> list[RunRef]:
    """Runs to evaluate, with their split. Returns ids and splits only, never labels."""
    scen = load_scenarios(repo)
    root = {"benchmark": repo / BENCHMARK.name, "runs": repo / RUNS.name}[source]
    out = []
    if not root.is_dir():
        return out
    for p in sorted(root.iterdir()):
        m = RUN_ID_RE.match(p.name)
        if not (p / "telemetry").is_dir() or not m:
            continue
        sc = scen.get(m["scenario_id"])
        if sc is None or sc.get("split") == "fixture":
            continue
        out.append(RunRef(p, p.name, m["scenario_id"], sc["split"], sc["_reserve"], source))
    return out


def fixture_runs(repo: Path = REPO) -> list[RunRef]:
    out = []
    d = repo / FIXTURES.name
    for p in sorted(d.iterdir()) if d.is_dir() else []:
        if (p / "scenario.json").is_file() and (p / "telemetry").is_dir():
            sc = json.loads((p / "scenario.json").read_text(encoding="utf-8"))
            out.append(RunRef(p, p.name, sc["scenario_id"], "fixture", False, "fixtures"))
    return out


def find_run(scenario_id: str, repo: Path = REPO) -> RunRef | None:
    for ref in benchmark_runs("benchmark", repo) + benchmark_runs("runs", repo) + fixture_runs(repo):
        if ref.scenario_id == scenario_id:
            return ref
    return None
