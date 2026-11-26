"""Stage 1: collector. Load a run's telemetry window, redact secrets, assign eids (CONTRACT 2.2).

Only `<run_dir>/telemetry/*.jsonl` is ever opened. Scenario / ground-truth files are never read.
Eids are 1-based FILE line numbers, so redaction and window filtering never change them:
  L:<service>:<n>   logs.jsonl line n
  M:<service>:<metric>:<n>   metrics.jsonl line n
  S:<span_id>       spans.jsonl
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

TELEMETRY_FILES = ("logs.jsonl", "metrics.jsonl", "spans.jsonl")

_SENSITIVE_KEY = re.compile(r"(?i)(pass(word|wd)?|pwd|secret|token|api[_-]?key|authorization|cookie|credential)")
REDACTIONS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 [REDACTED]"),
    (re.compile(r"(?i)\b(api[_-]?key|access[_-]?token|token|secret|password|passwd|pwd|authorization)(\s*[:=]\s*)(\"?)[^\s\",;&]+"),
     r"\1\2\3[REDACTED]"),
    (re.compile(r"AIza[0-9A-Za-z_-]{30,}"), "[REDACTED_KEY]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_KEY]"),
    (re.compile(r"\b(?:sk|pk|rk)_(?:live|test)_[0-9A-Za-z]{8,}\b"), "[REDACTED_KEY]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), "[REDACTED_JWT]"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    (re.compile(r"(?<![\d.])(?:\d[ -]?){12,18}\d(?![\d.])"), "[REDACTED_NUMBER]"),   # card-like numbers
    (re.compile(r"(?i)\b(postgres(?:ql)?|mysql|mongodb|redis|amqp)://[^\s\"]+"), r"\1://[REDACTED]"),
]


def parse_ts(ts: str) -> float:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()


def fmt_ts(t: float) -> str:
    """Compact UTC time for prompts and the UI, e.g. 10:00:33.120."""
    return datetime.fromtimestamp(t, tz=timezone.utc).strftime("%H:%M:%S.%f")[:-3]


def redact_text(s: str) -> tuple[str, int]:
    n = 0
    for rx, repl in REDACTIONS:
        s, k = rx.subn(repl, s)
        n += k
    return s, n


def _redact_value(key: str, v):
    if isinstance(v, str):
        if _SENSITIVE_KEY.search(key or ""):
            return "[REDACTED]", 1
        return redact_text(v)
    if isinstance(v, dict):
        out, n = {}, 0
        for k, x in v.items():
            out[k], m = _redact_value(k, x)
            n += m
        return out, n
    if isinstance(v, list):
        out, n = [], 0
        for x in v:
            y, m = _redact_value(key, x)
            out.append(y)
            n += m
        return out, n
    return v, 0


@dataclass
class Telemetry:
    logs: list[dict] = field(default_factory=list)       # each record gains: eid, n, t
    metrics: list[dict] = field(default_factory=list)
    spans: list[dict] = field(default_factory=list)      # each span gains: eid, n, t, t_end
    index: dict[str, dict] = field(default_factory=dict)  # every eid in the FILES (whole run) -> record
    window_start: float = 0.0
    window_end: float = 0.0
    redactions: int = 0
    missing_files: list[str] = field(default_factory=list)
    parse_errors: list[str] = field(default_factory=list)

    def services_seen(self) -> set[str]:
        return {r["service"] for r in self.logs + self.metrics + self.spans if r.get("service")}

    def in_window(self, eid: str) -> bool:
        r = self.index.get(eid)
        return r is not None and self.window_start <= r["t"] <= self.window_end


def telemetry_dir(run_dir: Path) -> Path:
    run_dir = Path(run_dir)
    return run_dir if run_dir.name == "telemetry" else run_dir / "telemetry"


def _read(path: Path, errors: list[str]) -> list[tuple[int, dict]]:
    rows = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue                      # keep counting lines: eids are file line numbers
        try:
            rows.append((n, json.loads(line)))
        except json.JSONDecodeError as e:
            errors.append(f"{path.name}:{n}: invalid JSON ({e.msg})")
    return rows


def load_run(run_dir: Path, window: tuple[float, float] | None = None) -> Telemetry:
    """Load telemetry, redact secrets, assign eids. `window` = (start, end) epoch seconds, inclusive."""
    tdir = telemetry_dir(run_dir)
    tel = Telemetry()
    data: dict[str, list[tuple[int, dict]]] = {}
    for fname in TELEMETRY_FILES:
        p = tdir / fname
        if p.is_file():
            data[fname] = _read(p, tel.parse_errors)
        else:
            data[fname] = []
            tel.missing_files.append(fname)

    for n, r in data["logs.jsonl"]:
        r = dict(r)
        r["msg"], k1 = redact_text(str(r.get("msg", "")))
        r["extra"], k2 = _redact_value("extra", r.get("extra") or {})
        tel.redactions += k1 + k2
        r.update(eid=f"L:{r['service']}:{n}", n=n, t=parse_ts(r["ts"]))
        tel.logs.append(r)
    for n, r in data["metrics.jsonl"]:
        r = dict(r)
        r.update(eid=f"M:{r['service']}:{r['name']}:{n}", n=n, t=parse_ts(r["ts"]))
        tel.metrics.append(r)
    for n, r in data["spans.jsonl"]:
        r = dict(r)
        r["operation"], k = redact_text(str(r.get("operation", "")))
        tel.redactions += k
        t = parse_ts(r["start_ts"])
        r.update(eid=f"S:{r['span_id']}", n=n, t=t, t_end=t + float(r.get("duration_ms", 0)) / 1000.0)
        tel.spans.append(r)

    for r in tel.logs + tel.metrics + tel.spans:
        tel.index[r["eid"]] = r

    all_t = [r["t"] for r in tel.index.values()]
    if window:
        tel.window_start, tel.window_end = window
    elif all_t:
        tel.window_start, tel.window_end = min(all_t), max(all_t)
    if window:
        keep = lambda r: tel.window_start <= r["t"] <= tel.window_end  # noqa: E731
        tel.logs = [r for r in tel.logs if keep(r)]
        tel.metrics = [r for r in tel.metrics if keep(r)]
        tel.spans = [r for r in tel.spans if keep(r)]
    for lst in (tel.logs, tel.metrics, tel.spans):
        lst.sort(key=lambda r: (r["t"], r["n"]))
    return tel


def describe(r: dict) -> str:
    """One-line, human-readable rendering of a telemetry record (used in the bundle and the UI)."""
    eid = r["eid"]
    if eid.startswith("L:"):
        return f"{fmt_ts(r['t'])} {r['service']} {r.get('level', '')} \"{r.get('msg', '')}\""
    if eid.startswith("M:"):
        return f"{fmt_ts(r['t'])} {r['service']} {r['name']}={r['value']:g}"
    return (f"{fmt_ts(r['t'])} {r['service']} span {r.get('operation', '')} "
            f"{r.get('duration_ms', 0):g}ms status={r.get('status')}")
