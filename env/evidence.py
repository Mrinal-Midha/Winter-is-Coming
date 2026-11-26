"""Draft distinguishing_evidence for a diagnosable scenario from its benchmark telemetry.

    python -m env.evidence scenarios/S01.json benchmark/S01-7            # print the draft
    python -m env.evidence scenarios/S01.json benchmark/S01-7 --write    # store it in the scenario file

Authoring aid only (env tooling, never used by an investigation method). Every sentence is built from records
found in the run, so every cited eid resolves; the author still reads each draft against the telemetry before
the scenario is hashed. Each entry rules out one competing explanation with ordinary operational signals:
which metric moves first, whether a resource saturates before or after latency, whether failures are fast,
slow or timeouts at a fixed short duration, whether the process keeps reporting.
"""
from __future__ import annotations

import argparse
import json
import statistics
from datetime import datetime
from pathlib import Path

DOWNSTREAM = {"gateway": ["orders"], "orders": ["inventory", "payments"], "payments": ["db"], "inventory": ["db"], "db": []}
UPSTREAM = {"db": ["payments", "inventory"], "payments": ["orders"], "inventory": ["orders"], "orders": ["gateway"], "gateway": []}


def _ts(s: str) -> float:
    return datetime.fromisoformat(s[:-1] + "+00:00").timestamp()


class Run:
    def __init__(self, run_dir: Path, inject_at_s: float):
        t = Path(run_dir) / "telemetry"
        load = lambda f: [json.loads(x) for x in (t / f).read_text(encoding="utf-8").splitlines()]
        self.logs, self.metrics, self.spans = load("logs.jsonl"), load("metrics.jsonl"), load("spans.jsonl")
        self.t0 = min(_ts(r["ts"]) for r in self.metrics) - 2.5
        self.onset = self.t0 + inject_at_s
        self.children = {}
        for s in self.spans:
            self.children.setdefault(s["parent_span_id"], []).append(s)

    def rel(self, ts: str) -> str:
        return f"+{_ts(ts) - self.t0:.1f}s"

    def series(self, svc, name):
        return [(n, _ts(r["ts"]), r["value"], r["ts"]) for n, r in enumerate(self.metrics, 1)
                if r["service"] == svc and r["name"] == name]

    def eid(self, svc, name, item):
        return f"M:{svc}:{name}:{item[0]}"

    def baseline(self, svc, name):
        vals = [v for _, t, v, _ in self.series(svc, name) if t < self.onset and (v > 0 or name != "p95_latency_ms")]
        return statistics.median(vals) if vals else 0.0

    def first(self, svc, name, pred, after=None):
        after = self.onset if after is None else after
        return next((x for x in self.series(svc, name) if x[1] >= after and pred(x[2])), None)

    def at(self, svc, name, t):
        """The tick of `name` emitted at the same time as t (same 5 s boundary)."""
        return next((x for x in self.series(svc, name) if abs(x[1] - t) < 0.5), None)

    def pre(self, svc, name):
        s = [x for x in self.series(svc, name) if x[1] < self.onset]
        return s[-1] if s else None

    def last_metric(self, svc):
        rows = [(n, r) for n, r in enumerate(self.metrics, 1) if r["service"] == svc]
        return rows[-1] if rows else None

    def logs_of(self, svc, level=None, after=None, contains=None):
        out = []
        for n, r in enumerate(self.logs, 1):
            if r["service"] != svc or (level and r["level"] not in level):
                continue
            if after is not None and _ts(r["ts"]) < after:
                continue
            if contains and contains not in r["msg"]:
                continue
            out.append((n, r))
        return out

    def spans_of(self, svc, after=True, status=None):
        out = [s for s in self.spans if s["service"] == svc and ((_ts(s["start_ts"]) >= self.onset) == after)]
        return [s for s in out if status is None or s["status"] == status]


def poss(x):
    return x + ("'" if x.endswith("s") else "'s")


def fmt(v):
    return f"{v:.0f}" if abs(v) >= 10 else f"{v:.2g}"


def not_crash(r: Run, x: str) -> str:
    lm = r.last_metric(x)
    ok = [s for s in r.spans_of(x, status="ok")]
    last_ok = ok[-1] if ok else None
    tail = f" and S:{last_ok['span_id']} ({r.rel(last_ok['start_ts'])}) still completes ok" if last_ok else ""
    return (f"M:{x}:{lm[1]['name']}:{lm[0]} is reported at {r.rel(lm[1]['ts'])}, the end of the window,{tail}: "
            f"{x} keeps running and reporting, so not process_crash")


def resource_flat(r: Run, x: str, tick_t: float, why: str) -> str:
    cpu, mem = r.at(x, "cpu_pct", tick_t), r.at(x, "mem_mb", tick_t)
    parts = [f"{r.eid(x, 'cpu_pct', cpu)} is {fmt(cpu[2])}% (baseline {fmt(r.baseline(x, 'cpu_pct'))}%)",
             f"{r.eid(x, 'mem_mb', mem)} is {fmt(mem[2])} MB (baseline {fmt(r.baseline(x, 'mem_mb'))} MB)"]
    pool = r.at(x, "pool_in_use", tick_t)
    if pool:
        ps = r.at(x, "pool_size", tick_t)
        parts.append(f"{r.eid(x, 'pool_in_use', pool)} is {fmt(pool[2])} of {r.eid(x, 'pool_size', ps)} = {fmt(ps[2])}")
    return "; ".join(parts) + f" at that same tick: {why}"


def latency(r: Run, x: str, sc: dict) -> list[str]:
    base = r.baseline(x, "p95_latency_ms")
    lat = r.first(x, "p95_latency_ms", lambda v: v > max(3 * base, base + 150))
    ev = [f"{r.eid(x, 'p95_latency_ms', lat)} jumps to {fmt(lat[2])} ms at {r.rel(lat[3])} (baseline ~{fmt(base)} ms). "
          + resource_flat(r, x, lat[1], "no resource saturates before or with the slowdown, so latency_injection, not resource_exhaustion")]
    slow = [s for s in r.spans_of(x, status="ok") if s["duration_ms"] > 3 * max(base, 30)]
    if DOWNSTREAM[x]:
        for s in slow:
            kids = [k for k in r.children.get(s["span_id"], []) if k["status"] == "ok"]
            if kids:
                k = kids[0]
                ev.append(f"S:{s['span_id']} ({x} {s['operation']}) takes {fmt(s['duration_ms'])} ms with status ok while its "
                          f"own downstream call S:{k['span_id']} ({k['service']} {k['operation']}) takes {fmt(k['duration_ms'])} ms: "
                          f"the time is spent inside {x}, not in its dependency")
                break
    elif slow:
        s = slow[0]
        ev.append(f"S:{s['span_id']} ({x} {s['operation']}) takes {fmt(s['duration_ms'])} ms but completes ok: {x} is slow, "
                  f"and it is the end of the call chain, so the slowness starts here")
    errs = [x_ for x_ in r.series(x, "error_rate") if x_[1] >= r.onset]
    mx = max(errs, key=lambda e: e[2])
    ps = r.at(x, "pool_size", lat[1])
    cfg = f" and {r.eid(x, 'pool_size', ps)} keeps its normal value {fmt(ps[2])}" if ps else ""
    ev.append(f"{x} error_rate stays low after the onset (highest {fmt(mx[2])} at {r.eid(x, 'error_rate', mx)}) and its spans "
              f"end ok rather than failing fast or timing out at a short fixed limit{cfg}: {x} is slow, not failing and not "
              f"misconfigured, so not error_injection or bad_config_value")
    ev.append(not_crash(r, x))
    ev += origin(r, x, lat[1], "p95_latency_ms")
    return ev


def errors(r: Run, x: str, sc: dict) -> list[str]:
    er = r.first(x, "error_rate", lambda v: v >= 0.1)
    lat = r.at(x, "p95_latency_ms", er[1])
    ev = [f"{r.eid(x, 'error_rate', er)} jumps to {fmt(er[2])} at {r.rel(er[3])} (baseline {fmt(r.baseline(x, 'error_rate'))}) "
          f"while {r.eid(x, 'p95_latency_ms', lat)} stays at {fmt(lat[2])} ms (baseline ~{fmt(r.baseline(x, 'p95_latency_ms'))} ms): "
          f"{x} fails without slowing down, so not latency_injection"]
    bad = r.spans_of(x, status="error")[:2]
    logs = r.logs_of(x, ("ERROR",), r.onset, "unhandled error")[:1]
    durs = ", ".join(f"S:{s['span_id']} {fmt(s['duration_ms'])} ms" for s in bad)
    lg = f" with the generic error {logs[0][1]['msg']!r} (L:{x}:{logs[0][0]})" if logs else ""
    ev.append(f"failing {x} spans end status error almost immediately ({durs}){lg}: they are not timeouts clustered at a short "
              f"fixed limit and not waits for a pool or a dependency, so not bad_config_value")
    ev.append(resource_flat(r, x, er[1], "the errors start with no resource saturated, so not resource_exhaustion"))
    if sc.get("pattern") == "P6" and statistics.mean(v for _, t_, v, _ in r.series(x, "request_rate") if t_ >= r.onset) >=             1.2 * statistics.mean(v for _, t_, v, _ in r.series(x, "request_rate") if t_ < r.onset):
        pre_rr = [v for _, t_, v, _ in r.series(x, "request_rate") if t_ < r.onset]
        post_rr = [e for e in r.series(x, "request_rate") if e[1] >= r.onset]
        top = max(post_rr, key=lambda e: e[2])
        g_pre = [v for _, t_, v, _ in r.series("gateway", "request_rate") if t_ < r.onset]
        g_post = [v for _, t_, v, _ in r.series("gateway", "request_rate") if t_ >= r.onset]
        ev.append(f"retry amplification: {x} request_rate averages {statistics.mean(v for *_x, v, _y in post_rr):.1f}/s after the "
                  f"onset (peak {fmt(top[2])}/s at {r.eid(x, 'request_rate', top)}) against {statistics.mean(pre_rr):.1f}/s before, "
                  f"while user traffic at the gateway stays at {statistics.mean(g_post):.1f}/s vs {statistics.mean(g_pre):.1f}/s: "
                  f"the extra load is callers retrying {poss(x)} failures, a consequence, not a cause")
    ev.append(not_crash(r, x))
    ev += origin(r, x, er[1], "error_rate")
    return ev


def bad_config(r: Run, x: str, sc: dict) -> list[str]:
    key, val = sc["params"]["key"], sc["params"]["value"]
    ev = []
    if key == "statement_timeout_ms":
        lg = r.logs_of(x, ("ERROR",), r.onset, "statement timeout")[0]
        fails = r.spans_of(x, status="timeout")[:2]
        oks = [s for s in r.spans_of(x, status="ok")][:1]
        ok_post = r.spans_of(x, status="ok")
        okd = sorted(s_["duration_ms"] for s_ in ok_post)
        ev.append(f"L:{x}:{lg[0]} ({r.rel(lg[1]['ts'])}) {lg[1]['msg']!r}: db cancels ordinary statements. The cancelled "
                  f"statements S:{fails[0]['span_id']} and S:{fails[1]['span_id']} stop after {fmt(fails[0]['duration_ms'])} and "
                  f"{fmt(fails[1]['duration_ms'])} ms, the same range as the statements that still succeed (median "
                  f"{fmt(statistics.median(okd))} ms, slowest {fmt(okd[-1])} ms): nothing is slow, yet the statement time limit is hit, so the limit "
                  f"itself is set too low - a configuration problem")
        tick = r.first(x, "error_rate", lambda v: v >= 0.1)
        lat = r.at(x, "p95_latency_ms", tick[1])
        ev.append(f"{r.eid(x, 'error_rate', tick)} rises to {fmt(tick[2])} while {r.eid(x, 'p95_latency_ms', lat)} stays at "
                  f"{fmt(lat[2])} ms: statements are cut short, not slow, so not latency_injection")
        ev.append(f"the failures are timeouts at one fixed duration (S:{fails[0]['span_id']}, S:{fails[1]['span_id']}), not random "
                  f"generic 500s: a limit is being hit, so bad_config_value rather than error_injection")
        ev.append(resource_flat(r, x, tick[1], "no resource saturation, so not resource_exhaustion"))
    else:
        dep = "db" if key == "db_timeout_ms" else None
        lg = r.logs_of(x, ("ERROR", "WARN"), r.onset, "timeout calling")[0]
        fails = [s for s in r.spans_of(x) if s["status"] == "timeout"][:2]
        # a downstream span from a timed-out request that still completed ok
        kid = None
        for s in r.spans_of(x):
            if s["status"] != "timeout":
                continue
            ks = [k for k in r.children.get(s["span_id"], []) if k["status"] == "ok"]
            if ks:
                kid, parent = ks[0], s
                break
        ev.append(f"L:{x}:{lg[0]} ({r.rel(lg[1]['ts'])}) {lg[1]['msg']!r}: {x} now gives up on its "
                  f"{'db' if dep else 'dependency'} calls after a few milliseconds, before a healthy call can even complete "
                  f"(the next entry shows one), which points at {poss(x)} own timeout setting")
        if kid:
            ev.append(f"in the same request the downstream span S:{kid['span_id']} ({kid['service']} {kid['operation']}) completes ok "
                      f"in {fmt(kid['duration_ms'])} ms while S:{parent['span_id']} ({x}) ends with status timeout: the dependency "
                      f"is healthy and {x} stops waiting too early, so the fault is {poss(x)} configuration, not its dependency")
        tick = r.first(x, "error_rate", lambda v: v >= 0.1)
        lat = r.at(x, "p95_latency_ms", tick[1])
        dmax = max(s_["duration_ms"] for s_ in r.spans_of(x) if s_["status"] == "timeout")
        ev.append(f"{r.eid(x, 'error_rate', tick)} rises to {fmt(tick[2])} while {r.eid(x, 'p95_latency_ms', lat)} is only "
                  f"{fmt(lat[2])} ms; the failing spans S:{fails[0]['span_id']} and S:{fails[1]['span_id']} are timeouts of "
                  f"{fmt(fails[0]['duration_ms'])} and {fmt(fails[1]['duration_ms'])} ms (longest {fmt(dmax)} ms, i.e. a few short "
                  f"attempts plus retry backoff): {x} is not slow itself (latency_injection would make it slower than its "
                  f"normal response, not give up early) and its failures are timeouts at a short fixed limit, not random "
                  f"generic 500s (error_injection)")
        ev.append(resource_flat(r, x, tick[1], "no resource saturation, so not resource_exhaustion"))
    ev.append(not_crash(r, x))
    return ev


def exhaustion(r: Run, x: str, sc: dict) -> list[str]:
    kind = sc["params"]["kind"]
    base = r.baseline(x, "p95_latency_ms")
    lat = r.first(x, "p95_latency_ms", lambda v: v > max(3 * base, base + 150))
    er = r.first(x, "error_rate", lambda v: v >= 0.1)
    onset_sym = min([e for e in (lat, er) if e], key=lambda e: e[1])
    ev = []
    if kind == "connection_leak":
        ps = r.at(x, "pool_size", onset_sym[1])
        sat = r.first(x, "pool_in_use", lambda v: v >= ps[2])
        ramp = [p for p in r.series(x, "pool_in_use") if r.onset <= p[1] < sat[1]]
        rising = [p for p in ramp if p[2] > r.baseline(x, "pool_in_use") + 1]
        near = ramp[-1]
        lat_near = r.at(x, "p95_latency_ms", near[1])
        err_near = r.at(x, "error_rate", near[1])
        sym = "p95_latency_ms" if onset_sym is lat else "error_rate"
        ev.append(f"{x} pool_in_use climbs steadily from {r.rel(rising[0][3])} while nothing else changes: "
                  f"{r.eid(x, 'pool_in_use', rising[0])} = {fmt(rising[0][2])}, {r.eid(x, 'pool_in_use', near)} = {fmt(near[2])} of "
                  f"{r.eid(x, 'pool_size', ps)} = {fmt(ps[2])} at {r.rel(near[3])} with {r.eid(x, 'p95_latency_ms', lat_near)} still "
                  f"{fmt(lat_near[2])} ms (baseline ~{fmt(base)} ms) and {r.eid(x, 'error_rate', err_near)} = {fmt(err_near[2])}; the pool is full at "
                  f"{r.eid(x, 'pool_in_use', sat)} ({r.rel(sat[3])}) and only then does the first symptom appear "
                  f"({r.eid(x, sym, onset_sym)} = {fmt(onset_sym[2])}): the resource saturates BEFORE the latency/error onset, "
                  f"so resource_exhaustion, not latency_injection")
        waits = r.logs_of(x, ("ERROR",), r.onset, "waiting for") or r.logs_of(x, ("ERROR",), r.onset, "too many clients")
        if waits:
            ev.append(f"the first failures are waits for a free connection (L:{x}:{waits[0][0]}, {r.rel(waits[0][1]['ts'])}) and "
                      f"only start after the pool is full: errors are a consequence of the saturation, not random failures, so "
                      f"not error_injection")
        ev.append(f"{r.eid(x, 'pool_size', ps)} keeps its normal value {fmt(ps[2])} (same as before the onset at "
                  f"{r.eid(x, 'pool_size', r.pre(x, 'pool_size'))}): the limit did not change, connections are held and not "
                  f"returned, so not bad_config_value")
    elif kind == "cpu":
        sat = r.first(x, "cpu_pct", lambda v: v >= 85)
        early = [c for c in r.series(x, "cpu_pct") if r.onset <= c[1] < sat[1]]
        lat_at_sat = r.at(x, "p95_latency_ms", sat[1])
        e1 = f"{r.eid(x, 'cpu_pct', early[0])} = {fmt(early[0][2])}%, " if early else ""
        ev.append(f"{x} cpu_pct climbs first: {e1}{r.eid(x, 'cpu_pct', sat)} = {fmt(sat[2])}% at {r.rel(sat[3])} (baseline "
                  f"{fmt(r.baseline(x, 'cpu_pct'))}%) while {r.eid(x, 'p95_latency_ms', lat_at_sat)} is still {fmt(lat_at_sat[2])} ms; "
                  f"latency rises only later at {r.eid(x, 'p95_latency_ms', lat)} = {fmt(lat[2])} ms ({r.rel(lat[3])}): CPU saturates "
                  f"BEFORE the latency onset, so resource_exhaustion, not latency_injection")
        mx = max([e for e in r.series(x, "error_rate") if e[1] >= r.onset], key=lambda e: e[2])
        ev.append(f"{x} error_rate stays low (highest {fmt(mx[2])} at {r.eid(x, 'error_rate', mx)}) and "
                  f"{r.eid(x, 'pool_size', r.at(x, 'pool_size', lat[1]))} is unchanged: no failures and no changed limits, so not "
                  f"error_injection or bad_config_value")
    ev.append(not_crash(r, x))
    ev += origin(r, x, onset_sym[1], "p95_latency_ms" if onset_sym is lat else "error_rate")
    return ev


def crash(r: Run, x: str, sc: dict) -> list[str]:
    crit = r.logs_of(x, ("CRITICAL",))[0]
    lm = r.last_metric(x)
    mem_last = [m for m in r.series(x, "mem_mb")][-1]
    ev = [f"L:{x}:{crit[0]} ({r.rel(crit[1]['ts'])}) {crit[1]['msg']!r} is the last log line of {x}; its last memory sample "
          f"{r.eid(x, 'mem_mb', mem_last)} = {fmt(mem_last[2])} MB matches the baseline ~{fmt(r.baseline(x, 'mem_mb'))} MB: the process "
          f"died after a fatal error it reported itself, not from memory growth, so process_crash, not resource_exhaustion"]
    after = [s for s in r.spans if s["service"] == x and _ts(s["start_ts"]) > _ts(crit[1]["ts"])]
    ev.append(f"after {r.rel(crit[1]['ts'])} {x} emits nothing: no spans ({len(after)} start later) and its last metric is "
              f"M:{x}:{lm[1]['name']}:{lm[0]} at {r.rel(lm[1]['ts'])}: the service is gone, not slow (latency_injection) and not "
              f"answering with errors (error_injection)")
    for up in UPSTREAM[x]:
        ref = r.logs_of(up, ("ERROR", "WARN"), _ts(crit[1]["ts"]), f"by {x}") or r.logs_of(up, ("ERROR", "WARN"), _ts(crit[1]["ts"]), f"to {x}")
        if ref:
            ev.append(f"L:{up}:{ref[0][0]} {ref[0][1]['msg']!r}: callers can no longer reach {x} at all, which a changed setting "
                      f"inside a running {x} would not cause, so not bad_config_value")
            break
    return ev


def origin(r: Run, x: str, t: float, metric: str) -> list[str]:
    """The fault starts at x: x's dependencies stay healthy and x's callers fail only after x's onset."""
    ev = []
    for d in DOWNSTREAM[x]:
        if d == "orders":
            continue
        dl = r.at(d, "p95_latency_ms", t)
        de = r.at(d, "error_rate", t)
        if dl and de:
            ev.append(f"the dependency {d} of {x} stays healthy at the onset tick: {r.eid(d, 'p95_latency_ms', dl)} = {fmt(dl[2])} ms "
                      f"(before the onset its ticks ranged {fmt(min(v for _, t_, v, _ in r.series(d, 'p95_latency_ms') if t_ < r.onset))}-"
                      f"{fmt(max(v for _, t_, v, _ in r.series(d, 'p95_latency_ms') if t_ < r.onset))} ms) and {r.eid(d, 'error_rate', de)} = {fmt(de[2])}: "
                      f"the fault is not further down the chain")
            break
    pre = [s_["duration_ms"] for s_ in r.spans_of(x, after=False)]
    lim = max(3 * statistics.median(pre), 100) if pre else 100
    bad = next((s_ for s_ in r.spans_of(x) if s_["status"] != "ok" or s_["duration_ms"] > lim), None)
    for up in UPSTREAM[x]:
        first = r.logs_of(up, ("ERROR",), r.onset)
        first = [f for f in first if x in f[1]["msg"]] or first
        if first and bad and _ts(first[0][1]["ts"]) >= _ts(bad["start_ts"]):
            ev.append(f"the first {up} error L:{up}:{first[0][0]} ({r.rel(first[0][1]['ts'])}, {first[0][1]['msg']!r}) comes after "
                      f"{x} itself misbehaves (S:{bad['span_id']} starting {r.rel(bad['start_ts'])}: {bad['status']}, "
                      f"{fmt(bad['duration_ms'])} ms): {up} is a victim, the fault starts at {x}")
            break
    return ev


def decoy(r: Run, sc: dict) -> list[str]:
    n = sc.get("run", {}).get("noisy_service")
    if not n:
        return []
    pre = [l for l in r.logs_of(n, ("ERROR", "WARN")) if _ts(l[1]["ts"]) < r.onset]
    post = [l for l in r.logs_of(n, ("ERROR", "WARN")) if _ts(l[1]["ts"]) >= r.onset]
    er = r.pre(n, "error_rate")
    mx = max([e for e in r.series(n, "error_rate") if e[1] >= r.onset], key=lambda e: e[2])
    return [f"{n} logs warnings/errors from the start of the window (L:{n}:{pre[0][0]} at {r.rel(pre[0][1]['ts'])}, "
            f"{len(pre)} before the onset, {len(post)} after), at the same pace before and after the onset, while its "
            f"request error_rate is {fmt(er[2])} at {r.eid(n, 'error_rate', er)} and at most {fmt(mx[2])} afterwards "
            f"({r.eid(n, 'error_rate', mx)}): background noise that does not hurt requests, not the cause"]


BUILDERS = {"latency_injection": latency, "error_injection": errors, "bad_config_value": bad_config,
            "resource_exhaustion": exhaustion, "process_crash": crash}


def ambiguous_vanish(r: Run, x: str, sc: dict) -> list[str]:
    """Silent crash vs memory blow-up killed between two samples: same telemetry at 5 s resolution."""
    logs = r.logs_of(x)
    last_log = logs[-1]
    mem = r.series(x, "mem_mb")
    lm = r.last_metric(x)
    spans = [s for s in r.spans if s["service"] == x]
    ev = [f"what the telemetry shows: {x} stops reporting abruptly. Its last log line L:{x}:{last_log[0]} "
          f"({r.rel(last_log[1]['ts'])}, {last_log[1]['level']} {last_log[1]['msg']!r}) is routine, there is no fatal or "
          f"error line before it, its last metric is M:{x}:{lm[1]['name']}:{lm[0]} ({r.rel(lm[1]['ts'])}) and its last "
          f"memory sample {r.eid(x, 'mem_mb', mem[-1])} = {fmt(mem[-1][2])} MB equals the baseline ~{fmt(r.baseline(x, 'mem_mb'))} MB"]
    for up in UPSTREAM[x]:
        ref = r.logs_of(up, ("ERROR", "WARN"), r.onset, f"to {x}") or r.logs_of(up, ("ERROR", "WARN"), r.onset, f"by {x}")
        if ref:
            ev.append(f"callers then cannot reach {x} at all (L:{up}:{ref[0][0]} {ref[0][1]['msg']!r}): the process is gone, "
                      f"which rules out latency_injection, error_injection and bad_config_value (all need a running {x})")
            break
    ev.append(f"why it stays ambiguous: a process that dies silently (process_crash) and a process whose memory grows "
              f"to the memory limit within one 5 s metric interval and is killed without a chance to log "
              f"(resource_exhaustion) leave identical telemetry here: no fatal log, normal memory at the last sample, then silence")
    ev.append("what would separate them (not collected): the process exit reason (OOM kill vs exit code), a kernel or "
              "container OOM event, or memory sampled every second in the last seconds before the process disappeared")
    return ev


def insufficient(r: Run, x: str, sc: dict) -> list[str]:
    ev = [f"{x} logs, metrics and spans for the whole window: none are present, so its own latency, error_rate, "
          f"cpu_pct, mem_mb, pool usage and span statuses cannot be seen"]
    for up in UPSTREAM[x]:
        ref = [l for l in r.logs_of(up, ("ERROR", "WARN"), r.onset) if x in l[1]["msg"]]
        if ref:
            ev.append(f"what remains: callers complain about {x} (L:{up}:{ref[0][0]} {ref[0][1]['msg']!r}), which points at "
                      f"{x} but cannot tell whether it was slow, failing, out of a resource, misconfigured or down")
            break
    return ev


def draft(sc: dict, run_dir: Path) -> list[str]:
    r = Run(run_dir, sc["timing"]["inject_at_s"])
    x = sc["initiating_component"]
    if sc["diagnosability"] == "ambiguous":
        return ambiguous_vanish(r, x, sc)
    if sc["diagnosability"] == "insufficient":
        return insufficient(r, x, sc)
    return BUILDERS[sc["mechanism"]](r, x, sc) + decoy(r, sc)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario")
    ap.add_argument("run")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    p = Path(a.scenario)
    sc = json.loads(p.read_text(encoding="utf-8"))
    ev = draft(sc, Path(a.run))
    print(json.dumps(ev, indent=1))
    if a.write:
        sc["distinguishing_evidence"] = ev
        p.write_bytes((json.dumps(sc, indent=1) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
