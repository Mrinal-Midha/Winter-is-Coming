"""Structured telemetry writer used by every service (docs/CONTRACT.md section 2.2).

Each service process appends JSON lines to its own part files:
    <parts_dir>/<service>.logs.jsonl, <service>.metrics.jsonl, <service>.spans.jsonl
The scenario runner later merges the parts into telemetry/{logs,metrics,spans}.jsonl.
Lines are flushed immediately so a process that dies abruptly keeps everything it already wrote.
"""
from __future__ import annotations

import json
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path


def utc_ts(t: float | None = None) -> str:
    """ISO-8601 UTC timestamp with millisecond precision and a trailing Z."""
    dt = datetime.now(timezone.utc) if t is None else datetime.fromtimestamp(t, timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def new_id(nbytes: int = 8) -> str:
    """Random lowercase hex id (trace ids, span ids, request ids)."""
    return secrets.token_hex(nbytes)


class Telemetry:
    def __init__(self, service: str, parts_dir: str | Path):
        self.service = service
        d = Path(parts_dir)
        d.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._f = {kind: open(d / f"{service}.{kind}.jsonl", "a", encoding="utf-8", buffering=1)
                   for kind in ("logs", "metrics", "spans")}

    def _write(self, kind: str, rec: dict) -> None:
        line = json.dumps(rec, separators=(",", ":"))
        with self._lock:
            f = self._f[kind]
            f.write(line + "\n")
            f.flush()

    def log(self, level: str, msg: str, trace_id: str = "", request_id: str = "", **extra) -> None:
        self._write("logs", {"ts": utc_ts(), "service": self.service, "level": level, "msg": msg,
                             "trace_id": trace_id, "request_id": request_id, "extra": extra})

    def metric(self, name: str, value: float, t: float | None = None) -> None:
        self._write("metrics", {"ts": utc_ts(t), "service": self.service, "name": name,
                                "value": round(float(value), 3)})

    def span(self, trace_id: str, span_id: str, parent_span_id: str | None, operation: str,
             start: float, duration_ms: float, status: str) -> None:
        self._write("spans", {"trace_id": trace_id, "span_id": span_id, "parent_span_id": parent_span_id,
                              "service": self.service, "operation": operation, "start_ts": utc_ts(start),
                              "duration_ms": round(duration_ms, 1), "status": status})
