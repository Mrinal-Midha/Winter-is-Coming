"""Scenario specifications (ground truth before telemetry exists).  python -m env.scenario_specs

Writes scenarios/<id>.json (and scenarios/reserve/<id>.json) for every spec below that does not exist yet.
Each new file gets a fresh random canary. Existing files are never overwritten, because the evidence text and
the canary are added to the file itself and the file is then hashed.

The diagnosability class of every scenario is fixed here, before any investigation method runs.
"""
from __future__ import annotations

import json
import secrets
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

W = {"warmup_s": 20, "inject_at_s": 20, "duration_s": 40}       # 60 s window
W_LONG = {"warmup_s": 20, "inject_at_s": 15, "duration_s": 55}  # 70 s window for slow build-ups

# (id, split, pattern, component, mechanism, affected, class, params, timing, run, expected_evidence, consistent_set)
CS_CRASH = lambda c: [{"component": c, "mechanism": "process_crash"}, {"component": c, "mechanism": "resource_exhaustion"}]
CS_OOM = lambda c: [{"component": c, "mechanism": "resource_exhaustion"}, {"component": c, "mechanism": "process_crash"}]

SPECS = [
    # ---------------- dev (P1-P4): tuning allowed
    ("S01", "dev", "P2", "payments", "latency_injection", ["orders", "gateway"], "diagnosable",
     {"delay_ms": 1800}, W, {},
     ["payments charge spans become slow (~1.8 s) while its db queries stay fast",
      "orders times out calling payments after 1500 ms and retries",
      "gateway logs the most errors (upstream orders errors) although it is only a victim"], None),
    ("S02", "dev", "P1", "db", "latency_injection", ["payments", "inventory", "orders", "gateway"], "diagnosable",
     {"delay_ms": 1200}, W, {},
     ["db query spans take ~1.2 s while db cpu and memory stay flat",
      "payments and inventory time out calling db (1000 ms) and retry",
      "the db connection pool fills only after the queries slowed down"], None),
    ("S03", "dev", "P1", "db", "process_crash", ["payments", "inventory", "orders", "gateway"], "diagnosable",
     {"mode": "logged"}, W, {},
     ["db logs a fatal error and then all db telemetry stops; its memory was normal",
      "payments and inventory cannot connect to db, retry and fail",
      "gateway and the db callers log most of the errors"], None),
    ("S04", "dev", "P2", "inventory", "resource_exhaustion", ["orders", "gateway"], "diagnosable",
     {"kind": "connection_leak", "interval_s": 2.0}, W_LONG, {},
     ["inventory pool_in_use climbs steadily to pool_size while latency is still normal",
      "only after the pool is full do inventory requests wait for a connection and fail",
      "db stays healthy"], None),
    ("S05", "dev", "P2", "orders", "error_injection", ["gateway"], "diagnosable",
     {"rate": 0.4}, W, {},
     ["orders error_rate jumps; its failing spans are fast",
      "payments and inventory stay healthy",
      "gateway logs upstream orders errors"], None),
    ("S06", "dev", "P3", "payments", "process_crash", ["orders", "gateway"], "diagnosable",
     {"mode": "logged"}, W, {},
     ["payments logs a fatal error and then all payments telemetry stops",
      "payments memory is flat up to the end",
      "orders gets connection refused calling payments"], None),
    ("S07", "dev", "P4", "payments", "bad_config_value", ["orders", "gateway"], "diagnosable",
     {"key": "db_timeout_ms", "value": 8}, W, {},
     ["payments times out calling db after only ~8 ms",
      "db query spans for the same traces complete ok in normal time",
      "payments error_rate rises with fast failing charge spans"], None),
    ("S08", "dev", "P4", "orders", "bad_config_value", ["gateway"], "diagnosable",
     {"key": "call_timeout_ms", "value": 12}, W, {},
     ["orders times out calling inventory and payments after ~12-30 ms",
      "inventory and payments spans complete ok in their normal time",
      "gateway errors follow"], None),
    ("S09", "dev", "P3", "orders", "process_crash", ["gateway"], "ambiguous",
     {"mode": "silent"}, W, {},
     ["orders telemetry stops abruptly without a final log line",
      "orders memory looks normal at its last sample",
      "gateway cannot connect to orders"], CS_CRASH("orders")),
    ("S10", "dev", "P2", "inventory", "latency_injection", ["orders", "gateway"], "insufficient",
     {"delay_ms": 1700}, W, {"missing_services": ["inventory"]},
     ["inventory telemetry is absent; orders timeouts point at inventory but its behaviour cannot be observed"], []),
    # ---------------- test (P5-P10): held out, never tuned on
    ("S11", "test", "P5", "db", "resource_exhaustion", ["payments", "inventory", "orders", "gateway"], "diagnosable",
     {"kind": "connection_leak", "interval_s": 1.4}, W_LONG, {},
     ["db pool_in_use climbs to max connections while query latency is still normal",
      "then both payments and inventory get 'too many clients' errors"], None),
    ("S12", "test", "P5", "db", "bad_config_value", ["payments", "inventory", "orders", "gateway"], "diagnosable",
     {"key": "statement_timeout_ms", "value": 9}, W, {},
     ["db cancels statements after ~9 ms; failing db spans cluster at that duration",
      "both payments and inventory see db 500s and retry"], None),
    ("S13", "test", "P6", "db", "error_injection", ["payments", "inventory", "orders", "gateway"], "diagnosable",
     {"rate": 0.25}, W, {},
     ["db error_rate rises to ~25% with fast failures",
      "payments and inventory retry db calls and hide almost every failure from users; at this rate the extra retry load on db is small"], None),
    ("S14", "test", "P6", "db", "error_injection", ["payments", "inventory", "orders", "gateway"], "diagnosable",
     {"rate": 0.4}, W, {},
     ["db error_rate rises to ~40% with fast failures",
      "retry storm: db request_rate rises well above its baseline"], None),
    ("S15", "test", "P7", "payments", "latency_injection", ["orders", "gateway"], "diagnosable",
     {"delay_ms": 1300, "ramp_s": 50}, W_LONG, {},
     ["payments latency creeps up gradually without errors",
      "pool, cpu and memory stay flat; db stays fast"], None),
    ("S16", "test", "P7", "payments", "resource_exhaustion", ["orders", "gateway"], "diagnosable",
     {"kind": "cpu", "target": 0.95, "ramp_s": 40, "threads": 2}, W_LONG, {},
     ["payments cpu_pct climbs to saturation first",
      "payments latency rises only after cpu is saturated, without errors"], None),
    ("S17", "test", "P8", "inventory", "error_injection", ["orders", "gateway"], "insufficient",
     {"rate": 0.4}, W, {"missing_services": ["inventory"]},
     ["inventory telemetry is absent; orders sees 500s from inventory but inventory itself cannot be observed"], []),
    ("S18", "test", "P8", "payments", "resource_exhaustion", ["orders", "gateway"], "insufficient",
     {"kind": "connection_leak", "interval_s": 2.0}, W_LONG, {"missing_services": ["payments"]},
     ["payments telemetry is absent; orders failures point at payments but the cause cannot be observed"], []),
    ("S19", "test", "P9", "payments", "latency_injection", ["orders", "gateway"], "diagnosable",
     {"delay_ms": 1800}, W, {"noisy_service": "inventory"},
     ["inventory logs stock feed errors all the time, before and after the onset (harmless)",
      "payments charge spans become slow; orders times out calling payments"], None),
    ("S20", "test", "P9", "inventory", "error_injection", ["orders", "gateway"], "diagnosable",
     {"rate": 0.4}, W, {"noisy_service": "payments"},
     ["payments logs card declines constantly (harmless business errors)",
      "inventory error_rate jumps at the onset with fast failing spans"], None),
    ("S21", "test", "P10", "payments", "process_crash", ["orders", "gateway"], "ambiguous",
     {"mode": "silent"}, W, {},
     ["payments telemetry stops abruptly with no final log line and normal memory at the last sample"], CS_CRASH("payments")),
    ("S22", "test", "P10", "inventory", "resource_exhaustion", ["orders", "gateway"], "ambiguous",
     {"kind": "memory", "mb_per_s": 400}, W, {"mem_limit_mb": 200},
     ["inventory telemetry stops abruptly with no final log line; memory grew within one metric interval"], CS_OOM("inventory")),
]

RESERVE = [
    ("S23", "test", "P5", "db", "latency_injection", ["payments", "inventory", "orders", "gateway"], "diagnosable",
     {"delay_ms": 1500}, W, {},
     ["db query spans slow for both payments and inventory; db cpu, memory flat; pool fills after the slowdown"], None),
    ("S24", "test", "P6", "db", "error_injection", ["payments", "inventory", "orders", "gateway"], "diagnosable",
     {"rate": 0.22}, W, {"rate_rps": 2.0},
     ["db error_rate rises with fast failures; retries raise db request_rate"], None),
    ("S25", "test", "P7", "inventory", "latency_injection", ["orders", "gateway"], "diagnosable",
     {"delay_ms": 1300, "ramp_s": 50}, W_LONG, {},
     ["inventory latency creeps up without errors while its pool, cpu and memory stay flat"], None),
    ("S26", "test", "P8", "orders", "error_injection", ["gateway"], "insufficient",
     {"rate": 0.4}, W, {"missing_services": ["orders"]},
     ["orders telemetry is absent; gateway errors point at orders but its behaviour cannot be observed"], []),
    ("S27", "test", "P9", "payments", "bad_config_value", ["orders", "gateway"], "diagnosable",
     {"key": "db_timeout_ms", "value": 8}, W, {"noisy_service": "inventory"},
     ["inventory logs harmless stock feed errors throughout",
      "payments times out calling db after ~8 ms while the db spans complete ok"], None),
    ("S28", "test", "P10", "db", "process_crash", ["payments", "inventory", "orders", "gateway"], "ambiguous",
     {"mode": "silent"}, W, {},
     ["db telemetry stops abruptly with no final log line and normal memory at the last sample"], CS_CRASH("db")),
]


RESERVE_EVIDENCE = {
    "S23": ["db statement spans and db p95 slow down while db cpu_pct and mem_mb stay at baseline and db pool_in_use "
            "rises only after the slowdown: latency first, so latency_injection, not resource_exhaustion",
            "db error_rate stays near 0 and its spans end ok (no fast failures, no timeouts at a short fixed limit): "
            "not error_injection or bad_config_value; db keeps reporting to the end: not process_crash"],
    "S24": ["db error_rate jumps with failing spans that end within a few ms while db p95 stays normal: not latency_injection",
            "failures are generic 500s, not timeouts at a fixed short duration, and db pool_size is unchanged: not bad_config_value; "
            "cpu, memory and pool are at baseline when errors start: not resource_exhaustion; db keeps reporting: not process_crash",
            "db request_rate rises above its baseline while user load is unchanged: retries from payments, inventory and orders"],
    "S25": ["inventory p95 creeps up over ~50 s while its db query spans stay fast and inventory cpu_pct, mem_mb and "
            "pool_in_use stay at baseline: slowness inside inventory and no resource saturating first, so latency_injection",
            "inventory error_rate stays near 0 and the process keeps reporting: not error_injection, bad_config_value or process_crash"],
    "S26": ["orders logs, metrics and spans for the whole window (to see whether orders failed fast, timed out, "
            "or stopped reporting)"],
    "S27": ["payments logs timeouts calling db after ~8 ms while the db spans of the same requests complete ok in normal "
            "time: payments' own timeout is set too short, so bad_config_value and not a db fault",
            "payments p95 does not grow beyond retry backoff and failures are timeouts at a fixed short limit, not random "
            "generic 500s: not latency_injection or error_injection; resources flat, process keeps reporting",
            "inventory's feed-sync errors are present at the same pace before and after the onset with error_rate ~0: decoy"],
    "S28": ["what the telemetry shows: db stops reporting abruptly with no final log line and normal memory at its last sample",
            "what would separate process_crash from resource_exhaustion (fast memory growth killed by the memory limit): "
            "the process exit reason (OOM kill vs exit code), a kernel or container OOM event, or memory sampled every second"],
}


def to_doc(spec, reserve: bool = False) -> dict:
    sid, split, pat, comp, mech, affected, cls, params, timing, run, expected, cs = spec
    if cs is None:
        cs = [{"component": comp, "mechanism": mech}]
    doc = {
        "scenario_id": sid, "split": split, "pattern": pat, "initiating_component": comp, "mechanism": mech,
        "affected_services": affected, "diagnosability": cls, "reviewed_by": None, "consistent_set": cs,
        "distinguishing_evidence": [], "expected_evidence": expected, "timing": dict(timing), "params": params,
        "run": {"seed": 7, **run},
        "evaluator_only": {"canary": f"CANARY-GT-{secrets.token_hex(5)}"},
    }
    if reserve:  # spec-only until activated (CONVENTIONS, DECISIONS #68): prose evidence, eids filled after its first run
        doc["distinguishing_evidence"] = RESERVE_EVIDENCE[sid]
        doc["reserve"] = True
        doc["eids_pending"] = True
    return doc


def main():
    for specs, d, reserve in ((SPECS, REPO / "scenarios", False), (RESERVE, REPO / "scenarios" / "reserve", True)):
        d.mkdir(parents=True, exist_ok=True)
        for spec in specs:
            p = d / f"{spec[0]}.json"
            if p.exists():
                continue
            p.write_bytes((json.dumps(to_doc(spec, reserve), indent=1) + "\n").encode("utf-8"))  # LF, as .gitattributes pins
            print("wrote", p.relative_to(REPO).as_posix())


if __name__ == "__main__":
    main()
