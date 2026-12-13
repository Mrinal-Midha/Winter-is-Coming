"""Larger-environment SCALING test (mock client only; no model call, no network, no key used).

    python tools/larger_env_test.py                 # default matrix, 3 repeats, prints a markdown table
    python tools/larger_env_test.py --repeats 5 --json out.json

What it does
  1. Writes synthetic telemetry for a larger system into a temporary folder OUTSIDE the repository (deleted after):
     a tree of N services (fan-out 3, "svc-000" is the entry point), random request paths, one injected
     error fault in a deep leaf service a third of the way into a 90 s window, errors propagating to its callers,
     the same seven metric names the real services emit every 5 s, and extra INFO "noise" log lines scaled by a
     log-volume factor. Formats match benchmark/*/telemetry/{logs,metrics,spans}.jsonl.
  2. Runs the UNCHANGED pipeline stages on it (load_run, build_graph, analyze, rank_candidates, missing_data_gate,
     build_bundle) and times each, then runs investigate() end to end with pipeline.mock_client.MockClient.
  3. Reports input size, the estimated prompt tokens of the first model call and processing time.

What it measures: how input size, prompt size and processing time GROW as services and log volume grow.
What it does NOT measure: diagnosis accuracy. The mock client returns a canned answer; its output is not looked at.
The synthetic system is simpler than a real one (one fault, a tree topology, clean JSON).

Prompt tokens are ESTIMATED with the pipeline's own estimator (pipeline.bundle.estimate_tokens rule: characters / 4)
over the exact first-call text: system prompt + user message + response schema JSON. The script also prints the
estimate for the real dev incident S06-7 next to the input-token count the Gemini API recorded for that call
(results/dev/C/inc-12fe5d25ab.json, read only) as a calibration ratio.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import shutil
import statistics
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from pipeline.bundle import build_bundle, estimate_tokens          # noqa: E402
from pipeline.collector import load_run                            # noqa: E402
from pipeline.config import Settings, load_topology                # noqa: E402
from pipeline.graph import build_graph                             # noqa: E402
from pipeline.investigate import investigate, opaque_incident_id   # noqa: E402
from pipeline.mock_client import MockClient                        # noqa: E402
from pipeline.onset import analyze                                 # noqa: E402
from pipeline.prompt import SYSTEM, initial_contents, response_schema  # noqa: E402
from pipeline.ranking import missing_data_gate, rank_candidates    # noqa: E402

WINDOW_S, INJECT_S, METRIC_EVERY_S, RPS = 90, 30, 5, 6
T0 = datetime(2026, 12, 13, 10, 0, 0, tzinfo=timezone.utc)
DEFAULT_MATRIX = [(5, 1), (10, 1), (25, 1), (50, 1), (100, 1), (200, 1), (25, 4), (25, 16), (100, 4)]


def ts(sec: float) -> str:
    return (T0 + timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def topology(n: int) -> tuple[list[str], list[tuple[str, str]]]:
    names = [f"svc-{i:03d}" for i in range(n)]
    edges = [(names[(i - 1) // 3], names[i]) for i in range(1, n)]
    return names, edges


def generate(folder: Path, n: int, volume: int, seed: int = 7) -> dict:
    """Synthetic telemetry for n services; volume = extra INFO lines per service hop. Returns counts."""
    rnd = random.Random(seed)
    names, edges = topology(n)
    children = {s: [b for a, b in edges if a == s] for s in names}
    parent = {b: a for a, b in edges}
    origin = names[-1]                                   # deepest, last leaf
    path_to_origin = [origin]
    while path_to_origin[-1] in parent:
        path_to_origin.append(parent[path_to_origin[-1]])
    logs, spans, metrics = [], [], []
    errs = {s: 0 for s in names}
    reqs = {s: 0 for s in names}
    for k in range(WINDOW_S * RPS):
        t = k / RPS + rnd.random() / RPS
        trace = f"{rnd.getrandbits(64):016x}"
        req = f"req-{rnd.getrandbits(48):012x}"
        # half the requests go to the origin's branch, the rest take a random path
        if rnd.random() < 0.5:
            path = list(reversed(path_to_origin))
        else:
            path = [names[0]]
            while children[path[-1]]:
                path.append(rnd.choice(children[path[-1]]))
        failing = path[-1] == origin and t >= INJECT_S and rnd.random() < 0.5
        parent_span = None
        hop_spans = []
        for depth, svc in enumerate(path):
            sid = f"{rnd.getrandbits(48):012x}"
            st = t + depth * 0.002
            hop_spans.append({"trace_id": trace, "span_id": sid, "parent_span_id": parent_span, "service": svc,
                              "operation": f"call {svc}", "start_ts": ts(st), "duration_ms": round(4 + rnd.random() * 8, 1),
                              "status": "ok"})
            parent_span = sid
            reqs[svc] += 1
            for _ in range(volume):
                logs.append((st, {"ts": ts(st), "service": svc, "level": "INFO", "msg": "request handled",
                                  "trace_id": trace, "request_id": req, "extra": {"latency_ms": round(rnd.random() * 9, 2)}}))
        if failing:
            for depth in range(len(path) - 1, -1, -1):           # the error travels back up to the caller chain
                svc = path[depth]
                hop_spans[depth]["status"] = "error"
                errs[svc] += 1
                st = t + depth * 0.002 + 0.001
                msg = ("unhandled error while processing request" if svc == origin
                       else f"call to {path[depth + 1]} failed: {path[depth + 1]} returned 500")
                logs.append((st, {"ts": ts(st), "service": svc, "level": "ERROR", "msg": msg, "trace_id": trace,
                                  "request_id": req, "extra": {"status": 500}}))
        spans.extend(hop_spans)
    for m in range(0, WINDOW_S, METRIC_EVERY_S):
        for i, svc in enumerate(names):
            after = m >= INJECT_S and svc in path_to_origin
            vals = {"request_rate": round(RPS * (0.5 + rnd.random()), 2),
                    "error_rate": round((0.25 if after else 0.0) + rnd.random() * 0.01, 3),
                    "p95_latency_ms": round(10 + rnd.random() * 5, 3), "cpu_pct": round(1 + rnd.random(), 2),
                    "mem_mb": round(60 + rnd.random(), 3)}
            if not children[svc]:
                vals.update(pool_in_use=float(rnd.randint(1, 3)), pool_size=20.0)
            for name, v in vals.items():
                metrics.append({"ts": ts(m + 5), "service": svc, "name": name, "value": v})
    tdir = folder / "telemetry"
    tdir.mkdir(parents=True)
    logs.sort(key=lambda x: x[0])
    spans.sort(key=lambda s: s["start_ts"])
    for fname, rows in (("logs.jsonl", [r for _, r in logs]), ("metrics.jsonl", metrics), ("spans.jsonl", spans)):
        with (tdir / fname).open("w", encoding="utf-8", newline="\n") as f:
            for r in rows:
                f.write(json.dumps(r, separators=(",", ":")) + "\n")
    (folder / "topology.json").write_text(json.dumps({"services": names, "edges": [list(e) for e in edges]}),
                                          encoding="utf-8")
    return {"log_lines": len(logs), "metric_lines": len(metrics), "span_lines": len(spans),
            "bytes": sum((tdir / f).stat().st_size for f in ("logs.jsonl", "metrics.jsonl", "spans.jsonl"))}


def settings_for(topology_path: Path, params: dict | None = None) -> Settings:
    s = Settings.load()
    s.api_key = None                 # never used: the mock client is passed in explicitly
    s.client = "mock"
    s.min_call_interval_s = 0.0
    s.topology_path = Path(topology_path)
    if params is not None:
        s.params = json.loads(json.dumps(params))
    return s


def first_call_parts_est(bundle: dict, services: list[str]) -> dict:
    """Estimated tokens (characters / 4) of each part of the first call: system prompt, user message, schema."""
    parts = {"system": SYSTEM, "user_message": initial_contents(bundle)[0]["parts"][0]["text"],
             "schema": json.dumps(response_schema(services))}
    out = {k: math.ceil(len(v) / 4) for k, v in parts.items()}
    out["total"] = math.ceil(sum(len(v) for v in parts.values()) / 4)
    return out


def first_call_tokens_est(bundle: dict, services: list[str]) -> int:
    return first_call_parts_est(bundle, services)["total"]


def measure(run_dir: Path, s: Settings) -> dict:
    t = {}
    c = time.perf_counter
    a = c(); tel = load_run(run_dir); t["load_s"] = c() - a
    a = c(); g = build_graph(tel, load_topology(s.topology_path)); t["graph_s"] = c() - a
    a = c(); an = analyze(tel, s.params); t["onsets_s"] = c() - a
    a = c(); cands = rank_candidates(an, g); gate = missing_data_gate(cands, an, g); t["rank_s"] = c() - a
    a = c(); bundle = build_bundle(tel, an, g, cands, gate, s.params, opaque_incident_id(run_dir), None); t["bundle_s"] = c() - a
    a = c(); rec = investigate(run_dir, settings=s, client=MockClient()); t["end_to_end_s"] = c() - a
    raw_chars = sum(len(p.read_text(encoding="utf-8")) for p in (run_dir / "telemetry").glob("*.jsonl"))
    parts = first_call_parts_est(bundle, list(g.services))
    biggest = sorted(((k, estimate_tokens(v)) for k, v in bundle.items()), key=lambda kv: -kv[1])[:3]
    return {**t, "bundle_tokens_est": estimate_tokens(bundle), "prompt_tokens_est": parts["total"],
            "schema_tokens_est": parts["schema"], "user_message_tokens_est": parts["user_message"],
            "truncated_items": (bundle.get("truncation") or {}).get("items_dropped"),
            "biggest_bundle_sections": ", ".join(f"{k} {v:,}" for k, v in biggest),
            "raw_telemetry_tokens_est": math.ceil(raw_chars / 4), "bundle_evidence_items": len(bundle.get("evidence", [])),
            "mock_status": rec["status"]}


def calibration() -> dict | None:
    """S06-7: estimated first-call tokens vs the input tokens the Gemini API recorded for that call (read only)."""
    rec_path = REPO / "results" / "dev" / "C" / "inc-12fe5d25ab.json"
    run = REPO / "benchmark" / "S06-7"
    if not rec_path.is_file() or not run.is_dir():
        return None
    r = json.loads(rec_path.read_text(encoding="utf-8"))
    calls = [x for x in (r.get("pipeline") or {}).get("llm_calls") or [] if x.get("ok")]
    if not calls:
        return None
    s = settings_for(REPO / "docs" / "topology.json", r["config"]["params"])
    tel = load_run(run)
    g = build_graph(tel, load_topology(s.topology_path))
    an = analyze(tel, s.params)
    cands = rank_candidates(an, g)
    bundle = build_bundle(tel, an, g, cands, missing_data_gate(cands, an, g), s.params, opaque_incident_id(run), None)
    est = first_call_tokens_est(bundle, list(g.services))
    real = int(calls[0]["input_tokens"])
    return {"incident": "S06-7 (dev)", "estimated_first_call": est, "recorded_first_call_input_tokens": real,
            "recorded_over_estimate": round(real / est, 2)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()
    rows = []
    with tempfile.TemporaryDirectory(prefix="larger_env_") as tmp:
        for n, vol in DEFAULT_MATRIX:
            folder = Path(tmp) / f"n{n}_v{vol}"
            counts = generate(folder, n, vol)
            s = settings_for(folder / "topology.json")
            runs = [measure(folder, s) for _ in range(args.repeats)]
            med = {k: statistics.median(r[k] for r in runs) for k in runs[0] if k.endswith("_s")}
            rows.append({"services": n, "log_volume": vol, **counts, **med,
                         **{k: runs[0][k] for k in ("bundle_tokens_est", "prompt_tokens_est", "raw_telemetry_tokens_est",
                                                    "bundle_evidence_items", "mock_status", "schema_tokens_est",
                                                    "user_message_tokens_est", "truncated_items",
                                                    "biggest_bundle_sections")}})
            shutil.rmtree(folder, ignore_errors=True)
    cal = calibration()
    print("| services | log vol. | log lines | metric lines | span lines | input MB | raw telemetry tokens (est.) | "
          "bundle tokens (est., compact) | first-call prompt tokens (est.) | of which schema | evidence items | "
          "items dropped by cap | load s | onsets s | bundle s | end-to-end s (mock) |")
    print("|" + "---|" * 16)
    for r in rows:
        print(f"| {r['services']} | x{r['log_volume']} | {r['log_lines']:,} | {r['metric_lines']:,} | {r['span_lines']:,} | "
              f"{r['bytes'] / 1e6:.2f} | {r['raw_telemetry_tokens_est']:,} | {r['bundle_tokens_est']:,} | "
              f"{r['prompt_tokens_est']:,} | {r['schema_tokens_est']:,} | {r['bundle_evidence_items']} | "
              f"{r['truncated_items']} | {r['load_s']:.2f} | {r['onsets_s']:.2f} | {r['bundle_s']:.2f} | "
              f"{r['end_to_end_s']:.2f} |")
    print("\nlargest bundle sections (est. tokens):")
    for r in rows:
        print(f"  {r['services']} services x{r['log_volume']}: {r['biggest_bundle_sections']}")
    print("\ncalibration:", json.dumps(cal))
    if args.json:
        args.json.write_text(json.dumps({"rows": rows, "calibration": cal, "repeats": args.repeats}, indent=1),
                             encoding="utf-8")


if __name__ == "__main__":
    main()
