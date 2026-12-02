"""Dev-only scenario access (DECISIONS E36). The dev run and the dev report open ONLY the scenario files listed
in eval/dev_scenarios.json (S01-S10) and never open a held-out or reserve scenario file or held-out telemetry.

The --final path does not use this module: it still loads every scenario through eval.scoring.truth, unchanged.
Exclusion ids are checked against scenario FILE NAMES (a directory listing, no file is opened), so an exclusion
list that names held-out scenarios does not force the dev report to read them.
"""
from __future__ import annotations

import json
from pathlib import Path

from .common import BENCHMARK, REPO, RUNS
from .scoring.truth import RUN_ID_RE, RunRef

DEV_SCENARIOS_FILE = REPO / "eval" / "dev_scenarios.json"


class DevSplitError(ValueError):
    pass


def dev_ids(path: Path | None = None) -> list[str]:
    ids = json.loads(Path(path or DEV_SCENARIOS_FILE).read_text(encoding="utf-8"))
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i for i in ids) \
            or len(set(ids)) != len(ids):
        raise DevSplitError("eval/dev_scenarios.json must be a non-empty list of distinct scenario ids")
    return ids


def load_dev_scenarios(repo: Path = REPO, ids: list[str] | None = None) -> dict[str, dict]:
    """scenario_id -> scenario dict, opening only scenarios/<id>.json for the listed dev ids. Refuses any listed
    file that is not a dev, non-reserve scenario (so the list can never pull a held-out scenario in)."""
    out = {}
    for sid in ids or dev_ids():
        f = Path(repo) / "scenarios" / f"{sid}.json"
        if not f.is_file():
            raise DevSplitError(f"dev scenario {sid}: {f.relative_to(repo).as_posix()} does not exist")
        sc = dict(json.loads(f.read_text(encoding="utf-8")))
        if sc.get("scenario_id") != sid or sc.get("split") != "dev" or sc.get("reserve"):
            raise DevSplitError(f"{f.relative_to(repo).as_posix()} is not the dev scenario {sid}")
        sc["_file"] = f.relative_to(repo).as_posix()
        sc["_reserve"] = False
        out[sid] = sc
    return out


def dev_benchmark_runs(source: str = "benchmark", repo: Path = REPO, ids: list[str] | None = None) -> list[RunRef]:
    """The dev runs, as eval.scoring.truth.benchmark_runs returns them for split dev, without opening any other
    scenario. Run folders of other scenarios are skipped by name; nothing inside them is read."""
    scen = load_dev_scenarios(repo, ids)
    root = {"benchmark": Path(repo) / BENCHMARK.name, "runs": Path(repo) / RUNS.name}[source]
    out = []
    if not root.is_dir():
        return out
    for p in sorted(root.iterdir()):
        m = RUN_ID_RE.match(p.name)
        if not m or m["scenario_id"] not in scen or not (p / "telemetry").is_dir():
            continue
        out.append(RunRef(p, p.name, m["scenario_id"], "dev", False, source))
    return out


def scenario_ids_by_name(repo: Path = REPO) -> set[str]:
    """Every scenario id, from file names only (no file is opened); used to validate the exclusion list."""
    d = Path(repo) / "scenarios"
    return {p.stem for p in d.rglob("*.json")} if d.is_dir() else set()
