"""Minimum interval between model requests, shared by every process on this machine.

The free tier allows 15 requests/min for the model, so requests are spaced at least `min_interval_s`
(default 4.5 s) apart. Every HTTP attempt counts, retries included. The state is one small file per model
in a shared folder (default: <system temp>/gemini-call-spacing, override with PIPELINE_RATE_STATE_DIR), so
the pipeline, the baselines and other worktrees all wait for each other if they use this module.

A lock file (created with O_EXCL, portable) makes the read-wait-write step atomic across processes. The
lock is held while waiting, which queues processes in turn. A lock older than `stale_s` is broken.
"""
from __future__ import annotations

import os
import re
import tempfile
import time
from pathlib import Path


def default_state_dir() -> Path:
    return Path(os.environ.get("PIPELINE_RATE_STATE_DIR") or Path(tempfile.gettempdir()) / "gemini-call-spacing")


class CallSpacer:
    def __init__(self, key: str, min_interval_s: float, state_dir: Path | None = None,
                 sleep=time.sleep, clock=time.time, stale_s: float = 120.0):
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", key or "default")
        self.dir = Path(state_dir or default_state_dir())
        self.stamp = self.dir / f"{safe}.last"
        self.lock = self.dir / f"{safe}.lock"
        self.interval = float(min_interval_s)
        self.sleep, self.clock, self.stale_s = sleep, clock, stale_s

    def _acquire(self) -> int:
        self.dir.mkdir(parents=True, exist_ok=True)
        while True:
            try:
                return os.open(self.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    if time.time() - self.lock.stat().st_mtime > self.stale_s:
                        self.lock.unlink(missing_ok=True)      # holder died: break the stale lock
                        continue
                except FileNotFoundError:
                    continue
                time.sleep(0.05)

    def wait_turn(self) -> float:
        """Block until at least `interval` seconds have passed since the last request (any process).
        Returns the seconds waited."""
        if self.interval <= 0:
            return 0.0
        fd = self._acquire()
        try:
            try:
                last = float(self.stamp.read_text(encoding="utf-8").strip() or 0)
            except (FileNotFoundError, ValueError):
                last = 0.0
            wait = last + self.interval - self.clock()
            if wait > 0:
                self.sleep(wait)
            self.stamp.write_text(f"{self.clock():.6f}", encoding="utf-8")
            return max(wait, 0.0)
        finally:
            os.close(fd)
            self.lock.unlink(missing_ok=True)
