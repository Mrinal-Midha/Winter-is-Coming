"""Summarise one run folder for scenario authors.  python -m env.analyze runs/S01-7 [--onset SECONDS]

Prints, per service: log level counts, the first WARN/ERROR/CRITICAL lines (with eids), every metric series
(value@eid, one column per 5 s tick) and span duration/status summaries before and after the onset.
It reads telemetry only (the onset offset, if given, is just a split point for the summary).
"""
from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

SERVICES = ["gateway", "orders", "payments", "inventory", "db"]
METRICS = ["request_rate", "error_rate", "p95_latency_ms", "cpu_pct", "mem_mb", "pool_in_use", "pool_size"]


def ts(s):
    return datetime.fromisoformat(s[:-1] + "+00:00").timestamp()


def load(p):
    return [json.loads(x) for x in Path(p).read_text(encoding="utf-8").splitlines()]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--onset", type=float, default=None)
    ap.add_argument("--first", type=int, default=4)
    a = ap.parse_args(argv)
    t = Path(a.run) / "telemetry"
    logs, metrics, spans = load(t / "logs.jsonl"), load(t / "metrics.jsonl"), load(t / "spans.jsonl")
    t0 = min(ts(r["ts"]) for r in metrics) - 2.5
    onset = None if a.onset is None else t0 + a.onset
    rel = lambda s: f"{ts(s) - t0:5.1f}s"
    print(f"window start (approx) = first metric tick - 2.5 s; records: logs {len(logs)}, metrics {len(metrics)}, spans {len(spans)}")
    for svc in SERVICES:
        lv = Counter(r["level"] for r in logs if r["service"] == svc)
        print(f"\n=== {svc}  logs {dict(lv)}")
        shown = Counter()
        for n, r in enumerate(logs, 1):
            if r["service"] == svc and r["level"] in ("WARN", "ERROR", "CRITICAL") and shown[r["msg"][:30]] < 1 and sum(shown.values()) < a.first:
                shown[r["msg"][:30]] += 1
                print(f"  L:{svc}:{n} {rel(r['ts'])} {r['level']} {r['msg']}")
        if onset:
            post = [(n, r) for n, r in enumerate(logs, 1) if r["service"] == svc and r["level"] in ("ERROR", "CRITICAL") and ts(r["ts"]) >= onset]
            if post:
                n, r = post[0]
                print(f"  first ERROR after onset: L:{svc}:{n} {rel(r['ts'])} {r['msg']}")
            last = [(n, r) for n, r in enumerate(logs, 1) if r["service"] == svc]
            if last:
                n, r = last[-1]
                print(f"  last log: L:{svc}:{n} {rel(r['ts'])} {r['level']} {r['msg'][:70]}")
        for m in METRICS:
            series = [(n, r) for n, r in enumerate(metrics, 1) if r["service"] == svc and r["name"] == m]
            if series:
                print(f"  {m:15s} " + " ".join(f"{r['value']:g}@{n}" for n, r in series))
        ss = [s for s in spans if s["service"] == svc]
        for label, part in (("pre", [s for s in ss if not onset or ts(s["start_ts"]) < onset]),
                            ("post", [s for s in ss if onset and ts(s["start_ts"]) >= onset])):
            if not part:
                continue
            st = Counter(s["status"] for s in part)
            d = [s["duration_ms"] for s in part]
            ex = defaultdict(list)
            for s in part:
                if len(ex[s["status"]]) < 2:
                    ex[s["status"]].append(f"S:{s['span_id']}({s['operation']},{s['duration_ms']:g}ms,{rel(s['start_ts'])})")
            print(f"  spans {label}: n={len(part)} {dict(st)} median={statistics.median(d):.0f}ms max={max(d):.0f}ms  " + " ".join(x for v in ex.values() for x in v))


if __name__ == "__main__":
    main()
