"""Scenario runner.  python -m env.run_scenario scenarios/S01.json [--seed N] [--force]

1. starts the five services (dependencies first) on ports 8101-8105,
2. starts the load generator and lets the system settle (pre-warm, not recorded),
3. opens the telemetry window, waits timing.inject_at_s, applies the scenario's single fault,
4. keeps the load running until inject_at_s + duration_s, then stops the load and every service process,
5. merges the services' part files into runs/<scenario_id>-<seed>/telemetry/{logs,metrics,spans}.jsonl
   (window only, sorted by time; services listed in run.missing_services are left out to model a broken
   telemetry shipper).

Ground truth stays in scenarios/. The run folder gets telemetry plus run_meta.json (bookkeeping: timings and
process memory), and nothing in either names the scenario, the mechanism or the fault.
While the run is active a memory watchdog plays the role of a container memory limit: a service whose resident
memory exceeds run.mem_limit_mb is killed outright (no log line, like a cgroup OOM kill).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import httpx
import psutil

from . import injector
from .config import HOST, PORTS, SERVICES
from .loadgen import LoadGenerator

REPO = Path(__file__).resolve().parents[1]
PREWARM_S = 6.0
DEFAULT_RUN = {"seed": 7, "rate_rps": 1.5, "noisy_service": None, "missing_services": [], "mem_limit_mb": 250}


def _parse_ts(s: str) -> float:
    return datetime.fromisoformat(s[:-1] + "+00:00").timestamp()


def _port_free(port: int) -> bool:
    import socket
    with socket.socket() as s:
        return s.connect_ex((HOST, port)) != 0


class Services:
    def __init__(self, parts: Path, seed: int, noisy: str | None, mem_limit_mb: float):
        self.parts, self.seed, self.noisy, self.limit = parts, seed, noisy, mem_limit_mb
        self.token = secrets.token_hex(16)
        self.procs: dict[str, subprocess.Popen] = {}
        self.peak_mb: dict[str, float] = {s: 0.0 for s in SERVICES}
        self.killed: dict[str, float] = {}
        self._stop = threading.Event()
        self._watch = threading.Thread(target=self._watchdog, daemon=True)

    def start(self):
        for s in SERVICES:
            if not _port_free(PORTS[s]):
                raise SystemExit(f"port {PORTS[s]} is busy; stop the previous run first")
        for s in SERVICES:
            env = {**os.environ, "ENV_PORT": str(PORTS[s]), "ENV_PARTS_DIR": str(self.parts),
                   "ENV_ADMIN_TOKEN": self.token, "ENV_SEED": str(self.seed),
                   "ENV_NOISY": "1" if s == self.noisy else "0", "PYTHONUNBUFFERED": "1"}
            self.procs[s] = subprocess.Popen([sys.executable, "-m", "env.service", s], cwd=REPO, env=env,
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 40
        for s in SERVICES:
            while True:
                try:
                    r = httpx.get(f"http://{HOST}:{PORTS[s]}/__ctl/ready", headers={"x-ctl-token": self.token}, timeout=1)
                    if r.status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                if time.time() > deadline or self.procs[s].poll() is not None:
                    self.stop()
                    raise SystemExit(f"service {s} did not start")
                time.sleep(0.2)
        self._watch.start()

    def _watchdog(self):
        while not self._stop.is_set():
            for s, p in self.procs.items():
                if p.poll() is not None:
                    continue
                try:
                    mb = psutil.Process(p.pid).memory_info().rss / 1048576.0
                except psutil.Error:
                    continue
                self.peak_mb[s] = max(self.peak_mb[s], mb)
                if mb > self.limit:
                    p.kill()
                    self.killed[s] = time.time()
            time.sleep(0.2)

    def stop(self):
        self._stop.set()
        for p in self.procs.values():
            if p.poll() is None:
                p.terminate()
        for p in self.procs.values():
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()


def merge(parts: Path, out: Path, t_start: float, t_end: float, missing: set[str]) -> dict:
    counts = {}
    for kind, key in (("logs", "ts"), ("metrics", "ts"), ("spans", "start_ts")):
        rows = []
        for f in sorted(parts.glob(f"*.{kind}.jsonl")):
            svc = f.name.split(".")[0]
            if svc in missing:
                continue
            for line in f.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue  # a line cut off by a killed process
                t = _parse_ts(r[key])
                if t_start <= t < t_end:
                    rows.append((t, r))
        rows.sort(key=lambda x: x[0])
        with open(out / f"{kind}.jsonl", "w", encoding="utf-8", newline="\n") as fh:
            for _, r in rows:
                fh.write(json.dumps(r, separators=(",", ":")) + "\n")
        counts[kind] = len(rows)
    return counts


def run(scenario_path: Path, seed: int | None = None, force: bool = False) -> Path:
    sc = json.loads(Path(scenario_path).read_text(encoding="utf-8"))
    cfg = {**DEFAULT_RUN, **sc.get("run", {})}
    seed = cfg["seed"] if seed is None else seed
    timing = sc["timing"]
    run_dir = REPO / "runs" / f"{sc['scenario_id']}-{seed}"
    if run_dir.exists():
        if not force:
            raise SystemExit(f"{run_dir} exists (use --force to regenerate scratch runs)")
        shutil.rmtree(run_dir)
    tdir = run_dir / "telemetry"
    parts = tdir / ".parts"
    parts.mkdir(parents=True)

    wall0, mono0 = time.time(), time.monotonic()
    svcs = Services(parts, seed, cfg["noisy_service"], cfg["mem_limit_mb"])
    svcs.start()
    load = LoadGenerator(cfg["rate_rps"], seed)
    fault_at = None
    try:
        load.start()
        time.sleep(PREWARM_S)
        # window start sits mid-way between two metric ticks (metrics are emitted on 5 s wall-clock boundaries)
        t0 = (math.floor(time.time() / 5.0) + 1) * 5.0 + 2.5
        t_inject = t0 + timing["inject_at_s"]
        t_end = t_inject + timing["duration_s"]
        time.sleep(max(0.0, t_inject - time.time()))
        fault_at = time.time()
        injector.apply(sc["initiating_component"], sc["mechanism"], sc.get("params", {}), svcs.token)
        time.sleep(max(0.0, t_end - time.time()))
    finally:
        load.stop()
        svcs.stop()
    clock_drift = round((time.time() - wall0) - (time.monotonic() - mono0), 2)
    counts = merge(parts, tdir, t0, t_end, set(cfg.get("missing_services", [])))
    ticks = {}
    for line in (tdir / "metrics.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r["name"] == "cpu_pct":
            ticks[r["service"]] = ticks.get(r["service"], 0) + 1
    shutil.rmtree(parts)
    meta = {"seed": seed, "window_s": round(t_end - t0, 1), "records": counts,
            "runtime_s": round(time.time() - wall0, 1), "clock_drift_s": clock_drift, "metric_ticks": ticks,
            "peak_rss_mb": {s: round(v, 1) for s, v in svcs.peak_mb.items()},
            "killed_by_memory_limit": sorted(svcs.killed), "requests_sent": load.sent,
            "client_status_counts": {str(k): v for k, v in sorted(load.status.items())},
            "fault_offset_s": round(fault_at - t0, 2) if fault_at else None,
            "telemetry_bytes": sum(f.stat().st_size for f in tdir.glob("*.jsonl"))}
    (run_dir / "run_meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(f"{run_dir.relative_to(REPO).as_posix()}: {json.dumps(meta)}")
    if abs(clock_drift) > 1.0:
        print(f"WARNING {run_dir.name}: wall clock moved {clock_drift} s against the monotonic clock; regenerate this run")
    return run_dir


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario", nargs="+")
    ap.add_argument("--seed", type=int)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    for s in a.scenario:
        run(Path(s), a.seed, a.force)


if __name__ == "__main__":
    main()
