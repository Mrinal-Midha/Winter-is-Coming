"""Stage 2: anomaly onset detection per service and metric. Deterministic, no LLM.

Baseline = the first `baseline_frac` of the telemetry window. Ground-truth timing is never used.
Four kinds of signal, each giving a first-anomaly time:
  metric  value leaves the baseline band for 2 consecutive samples (or the last sample)
  span    status error/timeout, or duration far above the baseline for that service+operation,
          time-stamped when observable: span start + duration (PARAMS span_onset_time, DECISIONS C1)
  log     a WARN/ERROR/CRITICAL line whose message template never appeared in the baseline
  silence a service that stops emitting any telemetry well before the window ends
A service's onset is the earliest of its signals.
"""
from __future__ import annotations

import re
import statistics
from collections import defaultdict
from dataclasses import dataclass, field, asdict

from .collector import Telemetry, fmt_ts

ALERT_LEVELS = {"WARN", "WARNING", "ERROR", "CRITICAL"}


@dataclass
class MetricOnset:
    service: str
    name: str
    onset_t: float
    onset_eid: str
    onset_value: float
    baseline_mean: float
    baseline_eids: list[str]
    peak_value: float
    peak_eid: str
    severity: float                 # peak |deviation| / max(|baseline|, floor)
    direction: str                  # "up" | "down"


@dataclass
class ServiceOnset:
    service: str
    onset_t: float
    signal: str                     # metric | span | log | silence
    eid: str | None
    severity: float
    signals: dict = field(default_factory=dict)   # signal -> {"t", "eid", "detail"}

    def to_dict(self) -> dict:
        d = asdict(self)
        d["onset"] = fmt_ts(self.onset_t)
        return d


@dataclass
class Analysis:
    baseline_end: float
    interval_s: float
    tolerance_s: float
    metric_onsets: list[MetricOnset]
    anomalous_spans: list[dict]          # {eid, service, reason, t}
    novel_logs: dict                     # (service, template) -> [records]
    silent: dict                         # service -> last_seen_t
    no_baseline_series: list[str]        # "service:metric" with no baseline points
    services: dict[str, ServiceOnset]    # only anomalous services

    def onset_of(self, service: str) -> float | None:
        s = self.services.get(service)
        return s.onset_t if s else None


def template(msg: str) -> str:
    """Normalise a log message so repeats of the same event compare equal (numbers -> N)."""
    t = re.sub(r"\d+(\.\d+)?", "N", msg.lower())
    return re.sub(r"\s+", " ", t).strip()


def _interval(metrics: list[dict], default: float) -> float:
    by_series = defaultdict(list)
    for r in metrics:
        by_series[(r["service"], r["name"])].append(r["t"])
    gaps = []
    for ts in by_series.values():
        ts = sorted(set(ts))
        gaps += [b - a for a, b in zip(ts, ts[1:]) if b > a]
    return statistics.median(gaps) if gaps else default


def detect_metric_onsets(tel: Telemetry, baseline_end: float, p: dict) -> tuple[list[MetricOnset], list[str]]:
    series = defaultdict(list)
    for r in tel.metrics:
        series[(r["service"], r["name"])].append(r)
    onsets, no_base = [], []
    for (svc, name), pts in sorted(series.items()):
        pts.sort(key=lambda r: r["t"])
        base = [r for r in pts if r["t"] < baseline_end]
        rest = [r for r in pts if r["t"] >= baseline_end]
        if not base:
            no_base.append(f"{svc}:{name}")
            continue
        vals = [float(r["value"]) for r in base]
        mean = statistics.fmean(vals)
        std = statistics.pstdev(vals) if len(vals) > 1 else 0.0
        floor = p["metric_floor"].get(name, 0.0)
        band = max(p["metric_k_sigma"] * std, p["metric_rel"] * abs(mean), floor)
        flags = [abs(float(r["value"]) - mean) > band for r in rest]
        onset_i = None
        for i, f in enumerate(flags):
            if f and (i == len(flags) - 1 or flags[i + 1]):
                onset_i = i
                break
        if onset_i is None:
            continue
        anomalous = [r for r, f in zip(rest, flags) if f]
        peak = max(anomalous, key=lambda r: abs(float(r["value"]) - mean))
        o = rest[onset_i]
        onsets.append(MetricOnset(
            service=svc, name=name, onset_t=o["t"], onset_eid=o["eid"], onset_value=float(o["value"]),
            baseline_mean=round(mean, 4), baseline_eids=[r["eid"] for r in base],
            peak_value=float(peak["value"]), peak_eid=peak["eid"],
            severity=round(abs(float(peak["value"]) - mean) / max(abs(mean), floor, 1e-9), 3),
            direction="up" if float(peak["value"]) > mean else "down"))
    return onsets, no_base


def span_time(s: dict, p: dict) -> float:
    """When a span's anomaly is observable. "end" (default, DECISIONS C1): start + duration, because a
    slow or failed call is only known when it returns or times out. "start": the c-v1 behaviour."""
    mode = p.get("span_onset_time", "end")
    if mode == "end":
        return s["t_end"]
    if mode == "start":
        return s["t"]
    raise ValueError(f"span_onset_time must be 'end' or 'start', got {mode!r}")


def detect_span_anomalies(tel: Telemetry, baseline_end: float, p: dict) -> list[dict]:
    # A span joins the baseline only if it was observable (ended, in "end" mode) before the cutoff.
    base = defaultdict(list)
    for s in tel.spans:
        if span_time(s, p) < baseline_end and s.get("status") == "ok":
            base[(s["service"], s.get("operation"))].append(float(s.get("duration_ms", 0)))
    out = []
    for s in tel.spans:
        t = span_time(s, p)
        if t < baseline_end:
            continue
        reason = None
        if s.get("status") in ("error", "timeout"):
            reason = f"status={s['status']}"
        else:
            b = base.get((s["service"], s.get("operation")))
            if b:
                med = statistics.median(b)
                limit = max(p["span_slow_factor"] * med, med + p["span_slow_floor_ms"])
                if float(s.get("duration_ms", 0)) > limit:
                    reason = f"slow {s['duration_ms']:g}ms vs baseline median {med:g}ms"
        if reason:
            out.append({"eid": s["eid"], "service": s["service"], "t": t, "reason": reason})
    return out


def detect_novel_logs(tel: Telemetry, baseline_end: float) -> dict:
    seen = {(r["service"], template(r.get("msg", ""))) for r in tel.logs if r["t"] < baseline_end}
    novel = defaultdict(list)
    for r in tel.logs:
        if r["t"] < baseline_end or str(r.get("level", "")).upper() not in ALERT_LEVELS:
            continue
        key = (r["service"], template(r.get("msg", "")))
        if key not in seen:
            novel[key].append(r)
    return dict(novel)


def detect_silence(tel: Telemetry, interval: float, p: dict) -> dict:
    last = defaultdict(float)
    for r in tel.logs + tel.metrics + tel.spans:
        last[r["service"]] = max(last[r["service"]], r.get("t_end", r["t"]))
    limit = p["silence_factor"] * interval
    return {s: t for s, t in last.items() if tel.window_end - t > limit}


def analyze(tel: Telemetry, p: dict) -> Analysis:
    span = max(tel.window_end - tel.window_start, 0.0)
    baseline_end = tel.window_start + p["baseline_frac"] * span
    interval = _interval(tel.metrics, p["default_interval_s"])
    tol = p["onset_tolerance_s"] if p.get("onset_tolerance_s") is not None else interval

    m_onsets, no_base = detect_metric_onsets(tel, baseline_end, p)
    a_spans = detect_span_anomalies(tel, baseline_end, p)
    novel = detect_novel_logs(tel, baseline_end)
    silent = detect_silence(tel, interval, p)

    signals: dict[str, dict] = defaultdict(dict)
    severity: dict[str, float] = defaultdict(float)

    def put(svc, kind, t, eid, detail):
        cur = signals[svc].get(kind)
        if cur is None or t < cur["t"]:
            signals[svc][kind] = {"t": t, "time": fmt_ts(t), "eid": eid, "detail": detail}

    for m in m_onsets:
        put(m.service, "metric", m.onset_t, m.onset_eid, f"{m.name} {m.baseline_mean:g} -> {m.onset_value:g}")
        severity[m.service] = max(severity[m.service], m.severity)
    for s in a_spans:
        put(s["service"], "span", s["t"], s["eid"], s["reason"])
    for (svc, tmpl), recs in novel.items():
        put(svc, "log", recs[0]["t"], recs[0]["eid"], f"new {recs[0]['level']} x{len(recs)}: {recs[0]['msg']}")
    for svc, t in silent.items():
        put(svc, "silence", t, None, f"no telemetry after {fmt_ts(t)}")

    services = {}
    for svc, sig in signals.items():
        kind, first = min(sig.items(), key=lambda kv: kv[1]["t"])
        services[svc] = ServiceOnset(service=svc, onset_t=first["t"], signal=kind, eid=first["eid"],
                                     severity=round(severity[svc], 3), signals=sig)
    return Analysis(baseline_end=baseline_end, interval_s=interval, tolerance_s=tol, metric_onsets=m_onsets,
                    anomalous_spans=a_spans, novel_logs=novel, silent=silent, no_baseline_series=no_base,
                    services=services)
