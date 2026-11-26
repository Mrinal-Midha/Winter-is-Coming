"""Stage a run's telemetry into a temporary folder with an opaque name (CONTRACT 2.7).

    with staged(run_dir) as inc:        # inc.dir = <tmp>/<random>/inc-3f9a.../  (holds telemetry/*.jsonl)
        method(inc.dir, inc.incident_id, ...)

Only the three telemetry files are copied, byte for byte. Nothing else (no scenario file, no run id, no
folder name) reaches the investigators. The incident id is the pipeline's opaque id: a hash of the telemetry
bytes, so it is the same for every method and every re-run (needed for cache replay, ACCEPTANCE check 4).
"""
from __future__ import annotations

import shutil
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from pipeline.investigate import opaque_incident_id

from .common import TELEMETRY_FILES, telemetry_hash


@dataclass
class StagedIncident:
    incident_id: str
    dir: Path                  # <tmp>/<random>/<incident_id>, contains telemetry/
    telemetry_sha256: str


@contextmanager
def staged(run_dir: Path):
    run_dir = Path(run_dir)
    src = run_dir / "telemetry"
    if not src.is_dir():
        raise FileNotFoundError(f"no telemetry/ folder in {run_dir}")
    inc_id = opaque_incident_id(run_dir)
    root = Path(tempfile.mkdtemp(prefix="eval-"))
    try:
        dst = root / inc_id / "telemetry"
        dst.mkdir(parents=True)
        for f in TELEMETRY_FILES:
            if (src / f).is_file():
                shutil.copyfile(src / f, dst / f)
        staged_dir = root / inc_id
        assert telemetry_hash(staged_dir) == telemetry_hash(run_dir), "staged telemetry differs from source"
        yield StagedIncident(inc_id, staged_dir, telemetry_hash(staged_dir))
    finally:
        shutil.rmtree(root, ignore_errors=True)
