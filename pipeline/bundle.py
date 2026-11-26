"""Stage 4b: the bounded evidence bundle that is the ONLY telemetry the LLM sees.

Contents: data coverage (missing services, orphan spans), first-anomaly time per service, the ranked
suspects, and a prioritised list of evidence items (key metric points, new log lines, error span chains,
"stayed normal" reference points). Every item carries its eid. If the bundle is over the token cap,
the lowest-priority evidence items are dropped and the truncation is reported.
"""
from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from datetime import datetime, timezone

from .collector import Telemetry, describe, fmt_ts
from .graph import DepGraph
from .onset import Analysis
from .ranking import Candidate, Gate

EID_IN_TEXT = re.compile(r"\b(?:L:[a-z][a-z0-9_-]*:\d+|M:[a-z][a-z0-9_-]*:[a-z0-9_]+:\d+|S:[A-Za-z0-9_.-]+)")


def estimate_tokens(obj) -> int:
    """Rough token estimate (~4 characters per token) of the compact JSON. Real counts come from the API."""
    text = obj if isinstance(obj, str) else json.dumps(obj, separators=(",", ":"), ensure_ascii=False)
    return math.ceil(len(text) / 4)


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, tz=timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class _Items:
    def __init__(self, tel: Telemetry):
        self.tel = tel
        self.items: dict[str, dict] = {}

    def add(self, eid: str | None, priority: int, note: str):
        if not eid or eid not in self.tel.index:
            return
        it = self.items.get(eid)
        if it is None:
            self.items[eid] = {"eid": eid, "priority": priority, "record": describe(self.tel.index[eid]), "notes": [note]}
        else:
            it["priority"] = min(it["priority"], priority)
            if note not in it["notes"]:
                it["notes"].append(note)

    def ordered(self) -> list[dict]:
        def key(it):
            return (it["priority"], self.tel.index[it["eid"]]["t"], it["eid"])
        return [{"eid": it["eid"], "record": it["record"], "note": "; ".join(it["notes"])}
                for it in sorted(self.items.values(), key=key)]


def _traces_with_anomalies(tel: Telemetry, an: Analysis, max_traces: int) -> list[list[dict]]:
    bad = {s["eid"] for s in an.anomalous_spans}
    by_trace = defaultdict(list)
    for s in tel.spans:
        by_trace[s["trace_id"]].append(s)
    chosen = [spans for spans in by_trace.values() if any(s["eid"] in bad for s in spans)]
    chosen.sort(key=lambda spans: min(s["t"] for s in spans))
    out = []
    for spans in chosen[:max_traces]:
        ids = {s["span_id"] for s in spans}
        depth = {}

        def d(s):
            if s["span_id"] in depth:
                return depth[s["span_id"]]
            p = next((x for x in spans if x["span_id"] == s.get("parent_span_id")), None)
            depth[s["span_id"]] = 0 if p is None else d(p) + 1
            return depth[s["span_id"]]

        rows = []
        for s in sorted(spans, key=lambda x: (x["t"], x["n"])):
            orphan = bool(s.get("parent_span_id")) and s["parent_span_id"] not in ids
            rows.append({"eid": s["eid"], "depth": d(s), "service": s["service"], "operation": s.get("operation"),
                         "duration_ms": s.get("duration_ms"), "status": s.get("status"),
                         **({"parent_missing": s["parent_span_id"]} if orphan else {})})
        out.append(rows)
    return out


def build_bundle(tel: Telemetry, an: Analysis, g: DepGraph, cands: list[Candidate], gate: Gate,
                 params: dict, incident_id: str, alert: dict | None = None) -> dict:
    items = _Items(tel)
    suspects = cands[: params["max_suspects"]]
    suspect_names = [c.service for c in suspects]
    anomalous = set(an.services)

    # P0: the record that marks each service's first anomaly, per signal kind.
    for so in an.services.values():
        for kind, sig in so.signals.items():
            items.add(sig["eid"], 0, f"first {kind} anomaly of {so.service}")

    # P1: metric shape for suspects: last baseline point, onset, peak. Stable series as contrast.
    by_series = defaultdict(list)
    for r in tel.metrics:
        by_series[(r["service"], r["name"])].append(r)
    mo = {(m.service, m.name): m for m in an.metric_onsets}
    for svc in suspect_names:
        for (s, name), pts in sorted(by_series.items()):
            if s != svc:
                continue
            m = mo.get((s, name))
            if m:
                items.add(m.baseline_eids[-1], 1, f"{svc} {name} baseline (mean {m.baseline_mean:g})")
                items.add(m.onset_eid, 1, f"{svc} {name} first anomalous sample")
                items.add(m.peak_eid, 1, f"{svc} {name} peak ({m.direction})")
            else:
                items.add(pts[-1]["eid"], 1, f"{svc} {name} stayed within its baseline band")

    # P1: new WARN/ERROR log templates of suspects (first + last occurrence, with count).
    for (svc, _tmpl), recs in sorted(an.novel_logs.items(), key=lambda kv: kv[1][0]["t"]):
        pri = 1 if svc in suspect_names else 3
        n_for_svc = sum(1 for (s, _), _r in an.novel_logs.items() if s == svc)
        if n_for_svc > params["max_log_templates_per_service"] and pri == 3:
            pri = 4
        items.add(recs[0]["eid"], pri, f"new {recs[0]['level']} message in {svc}, seen {len(recs)}x")
        if len(recs) > 1:
            items.add(recs[-1]["eid"], pri + 1, f"last of {len(recs)} similar {svc} lines")

    # P2: services that stayed normal (useful contradicting evidence).
    for svc in sorted(tel.services_seen() - anomalous):
        pts = [r for (s, n), rs in by_series.items() if s == svc for r in rs]
        if pts:
            pref = [r for r in pts if r["name"] == "p95_latency_ms"] or pts
            items.add(pref[-1]["eid"], 2, f"{svc} showed no anomaly in any signal")

    # P2: orphan spans (missing-data evidence).
    for o in g.orphan_spans[:6]:
        items.add(o["eid"], 2, f"parent span {o['missing_parent_span']} missing; likely parent: "
                               f"{', '.join(o['likely_parent_services'])}")

    traces = _traces_with_anomalies(tel, an, params["max_traces"])

    normal = sorted(s for s in g.services if s not in anomalous and s not in g.unobserved_services)
    bundle = {
        "incident": {"id": incident_id, "window": {"start": _iso(tel.window_start), "end": _iso(tel.window_end)},
                     "baseline_until": fmt_ts(an.baseline_end), "alert": alert or None},
        "topology": {"edges": [f"{a} -> {b}" for a, b in g.edges],
                     "direction": "A -> B means A calls B; B is DOWNSTREAM of A. Faults spread UPSTREAM to callers."},
        "data_coverage": {
            "services_with_no_telemetry": g.unobserved_services,
            "services_without_spans": g.services_without_spans,
            "silent_services": {s: f"no telemetry after {fmt_ts(t)}" for s, t in an.silent.items()},
            "orphan_spans": [{"eid": o["eid"], "service": o["service"], "likely_parent_services": o["likely_parent_services"]}
                             for o in g.orphan_spans[:6]],
            "orphan_span_count": len(g.orphan_spans),
            "metric_series_without_baseline": an.no_baseline_series,
            "deterministic_missing_data_check": gate.reason or "no critical telemetry gap found",
        },
        "first_anomaly_per_service": [
            {"service": so.service, "first_anomaly": fmt_ts(so.onset_t), "signal": so.signal, "eid": so.eid,
             "by_signal": {k: f"{v['time']} {v['eid'] or ''} {v['detail']}".replace("  ", " ") for k, v in so.signals.items()}}
            for so in sorted(an.services.values(), key=lambda x: (x.onset_t, x.service))],
        "services_without_anomaly": normal,
        "time_aware_ranking": [{"rank": c.rank, "service": c.service, "first_anomaly": fmt_ts(c.onset_t),
                                "reason": c.reason} for c in suspects],
        "onset_tolerance_s": an.tolerance_s,
        "error_span_chains": traces,
        "evidence": items.ordered(),
    }

    truncated = 0
    cap = params["bundle_token_cap"]
    while estimate_tokens(bundle) > cap and bundle["evidence"]:
        bundle["evidence"].pop()
        truncated += 1
    while estimate_tokens(bundle) > cap and bundle["error_span_chains"]:
        bundle["error_span_chains"].pop()
        truncated += 1
    bundle["truncation"] = {"items_dropped": truncated, "token_cap": cap}
    return bundle


def bundle_eids(bundle: dict, tel: Telemetry) -> set[str]:
    """Every eid that appears anywhere in the bundle and resolves in the telemetry."""
    text = json.dumps(bundle)
    return {e for e in EID_IN_TEXT.findall(text) if e in tel.index}
