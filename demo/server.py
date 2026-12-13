"""Round 2 demo backend (adapter only; the engine in pipeline/ is used unchanged).

  set PIPELINE_CLIENT=mock      deterministic mock client, or leave unset to replay the local response cache
  python -m uvicorn demo.server:app --port 8010

Isolation (all enforced server-side):
  - pipeline.api is NOT imported or mounted: its routes accept any run folder. This app has only the routes below.
  - Runs: the dev benchmark folders S01-S10 (eval/dev_scenarios.json intersected with S01-S10) and fresh
    incidents that THIS server registered (register_created_incident). Everything else is 404: S11-S22, reserve
    ids, fixtures/, runs/, any path, traversal, unknown keys.
  - No live model calls: the real Gemini client always gets api_key=None unless DEMO_ALLOW_LIVE=1, so it can
    only replay the local response cache (.pipeline/cache); a miss fails with a config error and sends nothing.
  - No /docs, /redoc or /openapi.json.

Routes:
  GET  /demo/app                             the investigation page (demo/static/index.html)
  GET  /demo/benchmark                       one static panel with the approved held-out benchmark figures
  GET  /demo/incidents                       allowlisted runs that can be started, saved dev results, live ones
  POST /demo/investigate                     start an investigation of an allowlisted run (alert fields optional)
  GET  /demo/incidents/{key}                 one incident: execution fields + mode, diagnosis, causal layers
  GET  /demo/incidents/{key}/records/{eid}   verbatim original line n of the right jsonl + describe()
  GET  /demo/generator                       what a fresh synthetic incident can be made of (env.run_scenario)
  POST /demo/generate                        generate one fresh incident (component + mechanism), registered here
  GET  /demo/generate/{gen_id}               generation status; when done, the new run name (created-<12 hex>)
  POST /demo/incidents/{key}/review          human review of the diagnosis: confirm | correct | reject
  POST /demo/incidents/{key}/actions/{aid}/decision   approve | block the suggested dry-run step
key = "saved-<incident_id>" for a stored dev result, or a 12-hex id of an investigation started here.

Fresh incidents: env.run_scenario is run unchanged on a spec written to DEMO_STATE_DIR/created_specs (the fault is
kept there and never sent to the model); its output folder is moved out of runs/ into DEMO_STATE_DIR/created and
registered. A fresh incident is never in the response cache, so with a key its investigation is a live model call:
the server refuses it unless the request carries confirm_live=true.

Human control (review + approve/block): the same rules as pipeline/api.py (copied here, pipeline.api is not imported).
A decision is only RECORDED, in DEMO_STATE_DIR/reviews/<key>.json and appended to DEMO_STATE_DIR/decisions.jsonl.
Nothing is ever executed: an approved step stays a dry run that a person would have to run by hand.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from env.config import SERVICES as ENV_SERVICES

from pipeline.bundle import build_bundle
from pipeline.collector import describe, fmt_ts, load_run, telemetry_dir
from pipeline.config import MECHANISMS, STATE_DIR, Settings, load_topology
from pipeline.gemini import GeminiClient
from pipeline.graph import build_graph
from pipeline.investigate import investigate, opaque_incident_id
from pipeline.mock_client import MockClient
from pipeline.onset import analyze
from pipeline.ranking import error_count_ranking, missing_data_gate, rank_candidates
from pipeline.verifier import EID_RE

REPO = Path(__file__).resolve().parents[1]
BENCHMARK = REPO / "benchmark"
SAVED_DIR = REPO / "results" / "dev" / "C"
DEFAULT_MODEL = "gemini-3.5-flash-lite"         # the saved dev results' model; used only to form cache keys
DEV_RANGE = frozenset(f"S{i:02d}" for i in range(1, 11))
DEV_RUN_RE = re.compile(r"^(S(?:0[1-9]|10))-(\d+)$")
LIVE_ID_RE = re.compile(r"^[0-9a-f]{12}$")
SAVED_KEY_RE = re.compile(r"^saved-(inc-[0-9a-f]{10})$")
CREATED_PREFIX = "created-"
TELEMETRY_FILES = {"L": "logs.jsonl", "M": "metrics.jsonl", "S": "spans.jsonl"}
APPROVE_BLOCK_NOTE = "records a local review decision only; nothing is executed"
NOT_EXECUTED = "not executed: dry run only; a person must run it manually if still wanted"
HOSTED_NOTE = "Hosted copy: saved results only. Run locally for live investigation."
HOSTED_REVIEWER = "this browser"


def hosted() -> bool:
    """DEMO_HOSTED=1: public hosted copy. Saved replays only: investigate and generate are refused, no key is ever used,
    and review / approve / block are validated but NOT stored (all visitors would share the state) and carry no
    visitor-typed name or note; the page keeps them in the visitor's own browser tab only."""
    return os.environ.get("DEMO_HOSTED") == "1"
AID_RE = re.compile(r"^a[0-9]{1,3}$")
PAGE = Path(__file__).resolve().parent / "static" / "index.html"
BENCHMARK_PAGE = Path(__file__).resolve().parent / "static" / "benchmark.html"   # approved held-out figures, static


GEN_ID_RE = re.compile(r"^[0-9a-f]{12}$")
FRESH_TIMING = {"inject_at_s": 30, "duration_s": 60}     # baseline = first 25% of the 90 s window, before the fault
# Mechanisms env.run_scenario / env.injector support, each with one fixed parameter set, and the services it applies
# to (config keys exist only on some services: env/service.py CONFIG).
GENERATOR_MECHANISMS = {
    "latency_injection": {"params": {"delay_ms": 800}, "services": list(ENV_SERVICES)},
    "error_injection": {"params": {"rate": 0.5}, "services": list(ENV_SERVICES)},
    "process_crash": {"params": {"mode": "logged"}, "services": list(ENV_SERVICES)},
    "resource_exhaustion": {"params": {"kind": "memory", "mb_per_s": 8.0}, "services": list(ENV_SERVICES)},
    "bad_config_value": {"params_by_service": {"gateway": {"key": "call_timeout_ms", "value": 5},
                                                 "orders": {"key": "call_timeout_ms", "value": 5},
                                                 "payments": {"key": "db_timeout_ms", "value": 5},
                                                 "inventory": {"key": "db_timeout_ms", "value": 5},
                                                 "db": {"key": "statement_timeout_ms", "value": 1}},
                         "services": list(ENV_SERVICES)},
}


def generator_params(component: str, mechanism: str) -> dict:
    m = GENERATOR_MECHANISMS.get(mechanism)
    if not m or component not in m["services"]:
        raise HTTPException(404, "not found")
    return dict(m["params_by_service"][component] if "params_by_service" in m else m["params"])


def state_dir() -> Path:
    return Path(os.environ.get("DEMO_STATE_DIR") or STATE_DIR / "demo")


# ---------------------------------------------------------------- allowlist

def dev_ids() -> frozenset[str]:
    p = REPO / "eval" / "dev_scenarios.json"
    listed = set(json.loads(p.read_text(encoding="utf-8"))) if p.is_file() else set()
    return frozenset(listed & DEV_RANGE)


def _created_registry() -> dict[str, str]:
    p = state_dir() / "created_incidents.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def register_created_incident(folder: Path) -> str:
    """Register a fresh incident folder created by this server (it must contain telemetry/). Returns its run name
    ("created-<12 hex>"). Only registered folders are ever opened; the client never supplies a path."""
    folder = Path(folder).resolve()
    if not (folder / "telemetry").is_dir():
        raise ValueError(f"{folder} has no telemetry/ folder")
    reg = _created_registry()
    cid = uuid.uuid4().hex[:12]
    reg[cid] = str(folder)
    state_dir().mkdir(parents=True, exist_ok=True)
    (state_dir() / "created_incidents.json").write_text(json.dumps(reg, indent=1), encoding="utf-8")
    return CREATED_PREFIX + cid


def resolve_allowed(run: str) -> Path:
    """Allowlisted run name -> folder. Anything else is 404; the name is never used as a path."""
    m = DEV_RUN_RE.match(run or "")
    if m and m.group(1) in dev_ids():
        p = BENCHMARK / run
        if (p / "telemetry").is_dir():
            return p
    if (run or "").startswith(CREATED_PREFIX):
        cid = run[len(CREATED_PREFIX):]
        folder = _created_registry().get(cid) if LIVE_ID_RE.match(cid) else None
        if folder and (Path(folder) / "telemetry").is_dir():
            return Path(folder)
    raise HTTPException(404, "not found")


def allowed_runs() -> list[dict]:
    out = []
    for sid in sorted(dev_ids()):
        for p in sorted(BENCHMARK.glob(f"{sid}-*")) if BENCHMARK.is_dir() else []:
            if DEV_RUN_RE.match(p.name) and (p / "telemetry").is_dir():
                out.append({"run": p.name, "kind": "dev benchmark"})
    for cid in sorted(_created_registry()):
        try:
            resolve_allowed(CREATED_PREFIX + cid)
            out.append({"run": CREATED_PREFIX + cid, "kind": "fresh incident created by this server"})
        except HTTPException:
            pass
    return out


def incident_set(run: str | None) -> dict:
    """Which set an incident belongs to, from its run name (dev split, or a fresh incident made here)."""
    if (run or "").startswith(CREATED_PREFIX):
        return {"key": "fresh", "label": "Fresh synthetic incident (generated on this machine; not a benchmark incident)"}
    m = DEV_RUN_RE.match(run or "")
    if m and m.group(1) in DEV_RANGE:
        return {"key": "dev", "label": f"Dev incident {m.group(1)} (development split; not held-out evaluation)"}
    return {"key": "unknown", "label": "Unknown incident set"}


def injected_fault(run: str | None) -> dict | None:
    """For a fresh incident: the fault the generator injected (kept server-side; never sent to the model)."""
    if not (run or "").startswith(CREATED_PREFIX):
        return None
    for g in generations():
        if g.get("run") == run:
            return {"component": g["component"], "mechanism": g["mechanism"], "params": g["params"]}
    return None


# ---------------------------------------------------------------- fresh incident generation (env.run_scenario)

def _gen_dir() -> Path:
    return state_dir() / "generations"


def save_generation(g: dict):
    _gen_dir().mkdir(parents=True, exist_ok=True)
    (_gen_dir() / f"{g['id']}.json").write_text(json.dumps(g, indent=1), encoding="utf-8")


def get_generation(gen_id: str) -> dict:
    p = _gen_dir() / f"{gen_id}.json"
    if not GEN_ID_RE.match(gen_id or "") or not p.is_file():
        raise HTTPException(404, "not found")
    return json.loads(p.read_text(encoding="utf-8"))


def generations() -> list[dict]:
    d = _gen_dir()
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(d.glob("*.json"))] if d.is_dir() else []


def env_generator(gen_id: str, spec: dict, seed: int) -> Path:
    """Run env.run_scenario (unchanged) on a spec kept in the demo state folder; move its output folder out of
    runs/ into DEMO_STATE_DIR/created/<gen_id>. Returns the new incident folder (telemetry/ + run_meta.json)."""
    specs = state_dir() / "created_specs"
    specs.mkdir(parents=True, exist_ok=True)
    spec_path = specs / f"{gen_id}.json"
    spec_path.write_text(json.dumps(spec, indent=1), encoding="utf-8")
    runs = REPO / "runs"
    runs_existed = runs.exists()
    out = subprocess.run([sys.executable, "-m", "env.run_scenario", str(spec_path), "--seed", str(seed)], cwd=REPO,
                         capture_output=True, text=True, timeout=900)
    src = runs / f"{spec['scenario_id']}-{seed}"
    try:
        if out.returncode != 0 or not (src / "telemetry").is_dir():
            raise RuntimeError(f"env.run_scenario exited {out.returncode}: {(out.stderr or out.stdout)[-400:]}")
        dest = state_dir() / "created" / gen_id
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dest))
        return dest
    finally:
        if src.exists():
            shutil.rmtree(src, ignore_errors=True)
        if not runs_existed and runs.is_dir() and not any(runs.iterdir()):
            runs.rmdir()


# ---------------------------------------------------------------- saved dev results

@lru_cache(maxsize=64)
def _load_json(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def saved_results() -> list[dict]:
    """results/dev/C restricted to dev, non-reserve, real-client results of allowlisted runs."""
    out = []
    for f in sorted(SAVED_DIR.glob("inc-*.json")) if SAVED_DIR.is_dir() else []:
        r = _load_json(str(f))
        m = DEV_RUN_RE.match(str(r.get("run_id", "")))
        if r.get("split") != "dev" or r.get("reserve") or r.get("client") != "gemini" or not m or m.group(1) not in dev_ids():
            continue
        if r.get("run_path") != f"benchmark/{r['run_id']}":
            continue
        out.append(r)
    return out


def get_saved(incident_id: str) -> dict:
    for r in saved_results():
        if r["incident_id"] == incident_id:
            return r
    raise HTTPException(404, "not found")


# ---------------------------------------------------------------- deterministic recompute (no model)

def _analysis(tel, g, an, cands, gate) -> dict:
    """The same shape as investigate()'s record["analysis"]."""
    return {"baseline_until": fmt_ts(an.baseline_end), "onset_tolerance_s": an.tolerance_s,
            "onsets": [so.to_dict() for so in sorted(an.services.values(), key=lambda x: x.onset_t)],
            "ranking": [c.to_dict() for c in cands], "error_count_ranking": error_count_ranking(tel),
            "graph": g.summary(), "gate": gate.to_dict(), "redactions": tel.redactions,
            "parse_errors": tel.parse_errors, "missing_files": tel.missing_files}


@lru_cache(maxsize=32)
def _recompute(run_dir: str, params_json: str) -> tuple[str, str]:
    params = json.loads(params_json)
    rd = Path(run_dir)
    tel = load_run(rd)
    g = build_graph(tel, load_topology(Settings.load().topology_path))
    an = analyze(tel, params)
    cands = rank_candidates(an, g)
    gate = missing_data_gate(cands, an, g)
    bundle = build_bundle(tel, an, g, cands, gate, params, opaque_incident_id(rd), None)
    return json.dumps(_analysis(tel, g, an, cands, gate)), json.dumps(bundle)


def recompute(run_dir: Path, params: dict) -> tuple[dict, dict]:
    """Recompute analysis and bundle from telemetry with the given analysis parameters (deterministic)."""
    a, b = _recompute(str(Path(run_dir).resolve()), json.dumps(params, sort_keys=True))
    return json.loads(a), json.loads(b)


# ---------------------------------------------------------------- raw records

@lru_cache(maxsize=16)
def _telemetry(run_dir: str):
    return load_run(Path(run_dir))


def cited_locations(diagnosis: dict | None) -> dict[str, list[dict]]:
    """eid -> where the diagnosis cites it (evidence item, or a hypothesis as supporting / contradicting)."""
    out: dict[str, list[dict]] = {}
    d = diagnosis or {}
    for i, e in enumerate(d.get("evidence") or []):
        out.setdefault(e.get("eid"), []).append({"where": f"evidence[{i}]", "role": "evidence", "claim": e.get("claim")})
    for i, h in enumerate(d.get("hypotheses") or []):
        for role in ("supporting", "contradicting"):
            for eid in h.get(f"{role}_eids") or []:
                out.setdefault(eid, []).append({"where": f"hypotheses[{i}]", "role": role,
                                                "hypothesis": f"{h.get('component')} / {h.get('mechanism')}"})
    return out


def evidence_check(run_dir: Path | None, diagnosis: dict | None) -> dict | None:
    """How many of the diagnosis' cited eids resolve to a record in this incident's telemetry."""
    if run_dir is None or not diagnosis:
        return None
    cited = sorted(e for e in cited_locations(diagnosis) if e)
    index = _telemetry(str(Path(run_dir).resolve())).index
    unresolved = [e for e in cited if e not in index]
    return {"cited": len(cited), "resolve": len(cited) - len(unresolved), "unresolved": unresolved}


def raw_record(run_dir: Path, eid: str, diagnosis: dict | None = None) -> dict:
    """eid -> record via collector.load_run (index), then the VERBATIM original line n of the right jsonl file
    (the indexed record may be redacted; the raw line is read from the file) plus describe(), the log level, and
    where the diagnosis cites this eid."""
    if not EID_RE.match(eid or ""):
        raise HTTPException(404, "not found")
    tel = _telemetry(str(Path(run_dir).resolve()))
    rec = tel.index.get(eid)
    if rec is None:
        raise HTTPException(404, "not found")
    fname = TELEMETRY_FILES[eid[0]]
    raw = (telemetry_dir(run_dir) / fname).read_bytes().split(b"\n")[int(rec["n"]) - 1].rstrip(b"\r").decode("utf-8")
    parsed = json.loads(raw)
    redacted = eid.startswith("L:") and rec.get("msg") != parsed.get("msg")
    return {"eid": eid, "file": f"telemetry/{fname}", "line": int(rec["n"]), "raw_line": raw,
            "description": describe(rec), "service": rec.get("service"), "redacted_in_engine": redacted,
            "kind": {"L": "log", "M": "metric", "S": "span"}[eid[0]],
            # timestamp exactly as written in the raw line: ts for logs and metrics, start_ts for spans
            "timestamp": parsed.get("start_ts") if eid.startswith("S:") else parsed.get("ts"),
            "duration_ms": parsed.get("duration_ms") if eid.startswith("S:") else None,
            "level": parsed.get("level") if eid.startswith("L:") else None,
            "span_status": parsed.get("status") if eid.startswith("S:") else None,
            "cited_by": cited_locations(diagnosis).get(eid, [])}


def evidence_items(run_dir: Path | None, diagnosis: dict | None) -> list[dict] | None:
    """The model's cited evidence, each item enriched from telemetry (timestamp, level/status, service, kind),
    in time order. Items whose eid does not resolve are kept and marked resolves=False."""
    if run_dir is None or not diagnosis:
        return None
    out, seen = [], set()
    index = _telemetry(str(Path(run_dir).resolve())).index
    for e in diagnosis.get("evidence") or []:
        eid = e.get("eid")
        if not eid or eid in seen:
            continue
        seen.add(eid)
        if eid not in index:
            out.append({"eid": eid, "claim": e.get("claim"), "resolves": False})
            continue
        r = raw_record(run_dir, eid, diagnosis)
        out.append({"eid": eid, "claim": e.get("claim"), "resolves": True, "service": r["service"], "kind": r["kind"],
                    "timestamp": r["timestamp"], "level": r["level"], "span_status": r["span_status"],
                    "_t": index[eid]["t"]})
    out.sort(key=lambda x: x.get("_t", float("inf")))
    for x in out:
        x.pop("_t", None)
    return out


# ---------------------------------------------------------------- execution-mode fields

def call_summary(llm_calls: list[dict] | None) -> dict:
    """True call picture from the record: calls attempted, responses, cache replays, HTTP requests sent."""
    calls = llm_calls or []
    ok = [c for c in calls if c.get("ok")]
    failed = [c for c in calls if not c.get("ok")]
    sent = sum(int(c.get("http_attempts") or 0) for c in ok if not c.get("cached"))
    sent += sum(int((c.get("error") or {}).get("attempts") or 0) for c in failed)
    return {"calls_attempted": len(calls), "responses_received": len(ok),
            "cached_responses": sum(1 for c in ok if c.get("cached")), "http_requests_sent": sent,
            "failed_calls": len(failed), "failure_kinds": [(c.get("error") or {}).get("kind") for c in failed]}


def mode_of(source: str, status: str | None, client: str | None, cache_hits, calls: dict) -> dict:
    """Execution mode, established only from the record. Cached and Fresh are shown only when the record PROVES them:
      cached = completed, cache_hits >= 1, every response came from the cache and 0 HTTP requests were sent
      fresh  = completed, cache_hits == 0, at least one response, none from the cache, >= 1 HTTP request sent
    anything else that completed is "Unknown execution mode"."""
    if source == "saved":
        return {"key": "saved", "label": "Saved investigation replay",
                "detail": "stored record read from results/dev/C; no model was called this session"}
    if status == "running":
        return {"key": "running", "label": "Investigating", "detail": ""}
    if client == "mock":
        return {"key": "mock", "label": "Mock client (no model)", "detail": "canned answer; never used in metrics"}
    if status == "failed":
        return {"key": "failed", "label": "Failed", "detail": "no diagnosis was produced"}
    responses = calls.get("responses_received", 0)
    cached = calls.get("cached_responses", 0)
    sent = calls.get("http_requests_sent", 0)
    if (status == "completed" and isinstance(cache_hits, int) and cache_hits >= 1 and responses >= 1
            and cached == responses and sent == 0):
        return {"key": "cached", "label": "Cached model response",
                "detail": f"{cached} response(s) replayed from the local cache; 0 HTTP requests sent"}
    if status == "completed" and cache_hits == 0 and responses >= 1 and cached == 0 and sent >= 1:
        return {"key": "fresh", "label": "Fresh model execution", "detail": f"{sent} HTTP request(s) sent"}
    return {"key": "unknown", "label": "Unknown execution mode",
            "detail": "the record does not prove whether this answer came from a fresh call or the cache"}


def causal_layers(analysis: dict, bundle: dict, diagnosis: dict) -> dict:
    g = analysis.get("graph") or {}
    return {
        "topology": {"edges": g.get("edges", []), "observed_edges": g.get("observed_edges", {}),
                     "unobserved_services": g.get("unobserved_services", []),
                     "services_without_spans": g.get("services_without_spans", []),
                     "orphan_spans": g.get("orphan_spans", [])},
        "symptoms": {"baseline_until": analysis.get("baseline_until"),
                     "onset_tolerance_s": analysis.get("onset_tolerance_s"),
                     "onsets": analysis.get("onsets", []), "ranking": analysis.get("ranking", []),
                     "error_span_chains": bundle.get("error_span_chains", []),
                     "services_without_anomaly": bundle.get("services_without_anomaly", []),
                     "data_coverage": bundle.get("data_coverage", {}), "gate": analysis.get("gate", {}),
                     "error_count_ranking": analysis.get("error_count_ranking", [])},
        "inferred": {k: diagnosis.get(k) for k in ("abstain", "abstain_reason", "root_cause_component", "mechanism",
                                                    "affected_components", "confidence", "hypotheses",
                                                    "uncertainties", "additional_evidence_needed")},
    }


def _view(source, key, run, status, client, alert, diagnosis, cache_hits, llm_calls, failure, verifier, analysis,
          bundle, extra=None, run_dir: Path | None = None, bundle_stats=None, prompt=None) -> dict:
    calls = call_summary(llm_calls)
    if client == "mock":   # the mock client never opens a connection; its http_attempts are simulated
        calls = {**calls, "http_requests_sent": 0, "simulated": True}
    v = {"key": key, "source": source, "run": run, "status": status, "client": client, "alert": alert,
         "extra_context_used": bool(alert), "execution": {"status": status, "client": client, "cache_hits": cache_hits,
                                                         **calls},
         "mode": mode_of(source, status, client, cache_hits, calls), "failure": failure, "diagnosis": diagnosis,
         "verifier": verifier, "approve_block_note": APPROVE_BLOCK_NOTE,
         "bundle_stats": bundle_stats, "prompt": prompt, "evidence_check": evidence_check(run_dir, diagnosis),
         "evidence_items": evidence_items(run_dir, diagnosis), "incident_set": incident_set(run),
         "injected_fault": injected_fault(run)}
    if diagnosis and analysis and bundle:
        v["causal"] = causal_layers(analysis, bundle, diagnosis)
        v["evidence_records"] = {it["eid"]: it["record"] for it in bundle.get("evidence", [])}
    v.update(extra or {})
    return v


def saved_view(r: dict) -> dict:
    p = r.get("pipeline") or {}
    analysis, bundle = recompute(REPO / r["run_path"], r["config"]["params"])
    return _view("saved", "saved-" + r["incident_id"], r["run_id"], r["status"], r["client"], None, r["diagnosis"],
                 (r.get("usage") or {}).get("cache_hits"), p.get("llm_calls"), r.get("failure"), p.get("verifier"),
                 analysis, bundle,
                 {"analysis_source": "recomputed from telemetry with the saved run's analysis parameters",
                  "saved_meta": {"file": f"results/dev/C/{r['incident_id']}.json", "commit": r.get("commit"),
                                 "prompt": p.get("prompt"), "model": r["config"].get("model"),
                                 "timestamp": r.get("timestamp")}},
                 run_dir=REPO / r["run_path"], bundle_stats=p.get("bundle_stats"), prompt=p.get("prompt"))


def live_view(rec: dict) -> dict:
    try:
        run_dir = resolve_allowed(rec.get("demo_run", ""))
    except HTTPException:                          # e.g. a created incident whose folder was removed
        run_dir = None
    return _view("live", rec["id"], rec.get("demo_run"), rec.get("status"), rec.get("client"), rec.get("alert"),
                 rec.get("diagnosis"), rec.get("cache_hits"), rec.get("llm_calls"), rec.get("failure"),
                 rec.get("verifier"), rec.get("analysis"), rec.get("bundle"),
                 {"analysis_source": "computed during this investigation", "created_at": rec.get("created_at"),
                  "actions": rec.get("actions", [])},
                 run_dir=run_dir, bundle_stats=rec.get("bundle_stats"), prompt=rec.get("prompt"))


# ---------------------------------------------------------------- human control (record only; nothing is executed)

def proposed_actions(diagnosis: dict | None) -> list[dict]:
    """The suggested step, exactly as investigate() builds rec["actions"]: one dry run, only if it has a command."""
    pa = (diagnosis or {}).get("proposed_action") or {}
    if not str(pa.get("dry_run_command") or "").strip():
        return []
    return [{"aid": "a1", "description": str(pa.get("description") or ""), "dry_run_command": str(pa["dry_run_command"]),
             "requires_approval": True, "status": "proposed", "executed": False}]


class ReviewStore:
    """Human decisions per incident key: DEMO_STATE_DIR/reviews/<key>.json (+ an append-only decisions.jsonl).
    The key is validated by the caller (saved-<id> or a live 12-hex id) before it is used as a file name."""

    def __init__(self):
        self.dir = state_dir() / "reviews"
        self.lock = threading.Lock()

    def get(self, key: str) -> dict:
        p = self.dir / f"{key}.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {"human_review": None, "actions": {}, "decisions": []}

    def save(self, key: str, data: dict, entry: dict):
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / f"{key}.json").write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        with (state_dir() / "decisions.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def review_overlay(rs: ReviewStore, key: str, diagnosis: dict | None, has_diagnosis: bool) -> dict:
    """View fields for human control: the current review, the suggested step with any recorded decision, history."""
    data = rs.get(key)
    acts = []
    for a in proposed_actions(diagnosis) if has_diagnosis else []:
        acts.append({**a, **(data["actions"].get(a["aid"]) or {}), "executed": False})
    return {"human_review": data["human_review"] if has_diagnosis else None, "actions": acts,
            "decisions": data["decisions"], "reviewable": has_diagnosis}


class ReviewRequest(BaseModel):
    decision: Literal["confirm", "correct", "reject"]
    reviewer: str = Field(default="", max_length=80)     # required (checked in the route) except when hosted
    note: str = Field(default="", max_length=1000)
    correction: dict | None = None       # for "correct": {component, mechanism}


class ActionDecision(BaseModel):
    decision: Literal["approve", "block"]
    reviewer: str = Field(default="", max_length=80)     # required (checked in the route) except when hosted
    note: str = Field(default="", max_length=1000)


# ---------------------------------------------------------------- store and app

class LiveStore:
    """Investigations started through this server only (JSON files under DEMO_STATE_DIR/investigations)."""

    def __init__(self):
        self.dir = state_dir() / "investigations"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()

    def save(self, rec: dict):
        with self.lock:
            (self.dir / f"{rec['id']}.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")

    def get(self, iid: str) -> dict:
        p = self.dir / f"{iid}.json"
        if not LIVE_ID_RE.match(iid or "") or not p.is_file():
            raise HTTPException(404, "not found")
        return json.loads(p.read_text(encoding="utf-8"))

    def all(self) -> list[dict]:
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(self.dir.glob("*.json"))]


class InvestigateRequest(BaseModel):
    run: str
    alert_service: str = ""
    alert_summary: str = ""
    use_cache: bool = True
    sync: bool = False
    confirm_live: bool = False


class GenerateRequest(BaseModel):
    component: str
    mechanism: str
    sync: bool = False


def demo_settings() -> Settings:
    s = Settings.load()
    if not s.model:
        s.model = os.environ.get("DEMO_MODEL", DEFAULT_MODEL)
    if os.environ.get("DEMO_ALLOW_LIVE") != "1" or hosted():
        s.api_key = None
    return s


def demo_client(s: Settings):
    return MockClient(max_http_retries=s.max_http_retries) if s.client == "mock" else GeminiClient(s)


def live_calls_possible(s: Settings) -> bool:
    """True only when this server could send a request to the model: the real client with a key."""
    return s.client == "gemini" and bool(s.api_key) and not hosted()


def create_demo_app(settings_factory=demo_settings, client_factory=demo_client, generator=env_generator) -> FastAPI:
    app = FastAPI(title="Incident investigator demo backend", docs_url=None, redoc_url=None, openapi_url=None)
    store = LiveStore()
    reviews = ReviewStore()
    gen_lock = threading.Lock()

    def review_target(key: str) -> tuple[dict | None, bool, str | None]:
        """key -> (diagnosis, has a reviewable diagnosis, run). 404 for unknown keys; never a path."""
        m = SAVED_KEY_RE.match(key or "")
        if m:
            r = get_saved(m.group(1))
            return r.get("diagnosis"), bool(r.get("diagnosis")) and r.get("status") != "failed", r.get("run_id")
        rec = store.get(key)
        ok = rec.get("status") not in ("running", "failed") and bool(rec.get("diagnosis"))
        return rec.get("diagnosis"), ok, rec.get("demo_run")

    def with_review(key: str, v: dict) -> dict:
        diagnosis, ok, _ = review_target(key)
        s = settings_factory()
        v.update(review_overlay(reviews, key, diagnosis, ok))
        v["review_options"] = {"components": list(load_topology(s.topology_path)["services"]),
                               "mechanisms": list(MECHANISMS), "note": APPROVE_BLOCK_NOTE}
        return v

    def now() -> str:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    def gen_job(g: dict):
        try:
            folder = generator(g["id"], g["spec"], g["seed"])
            g.update(status="completed", run=register_created_incident(folder))
        except Exception as e:                        # clear failure state, never a silent crash
            g.update(status="failed", error=str(e)[:500])
        g["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        save_generation(g)
        gen_lock.release()

    def gen_public(g: dict) -> dict:
        return {k: g.get(k) for k in ("id", "status", "component", "mechanism", "params", "run", "error",
                                      "started_at", "finished_at")}

    def run_dir_for(key: str) -> Path:
        m = SAVED_KEY_RE.match(key or "")
        if m:
            return REPO / get_saved(m.group(1))["run_path"]
        return resolve_allowed(store.get(key).get("demo_run", ""))

    def job(iid: str, run: str, alert: dict | None, use_cache: bool):
        run_dir = resolve_allowed(run)
        try:
            s = settings_factory()
            s.use_cache = use_cache
            rec = investigate(run_dir, settings=s, client=client_factory(s), alert=alert,
                              run_id=run_dir.name, investigation_id=iid)
        except Exception as e:                       # clear failure state, never a silent crash
            rec = {**store.get(iid), "status": "failed", "failure": {"kind": "pipeline_error", "message": str(e)[:500]}}
        stub = store.get(iid)
        rec.update(demo_run=run, created_at=stub["created_at"], alert=alert)
        store.save(rec)

    @app.get("/demo/app")
    def page():
        """The investigation page (one static file, no external assets). "/" stays 404."""
        return FileResponse(PAGE, media_type="text/html")

    @app.get("/demo/benchmark")
    def benchmark_panel():
        """Static panel with the approved held-out result (no data is read from results/)."""
        return FileResponse(BENCHMARK_PAGE, media_type="text/html")

    @app.get("/demo/incidents")
    def incidents():
        live = []
        for rec in sorted(store.all(), key=lambda r: r.get("created_at", ""), reverse=True):
            v = live_view(rec) if rec.get("status") != "running" else None
            live.append({"key": rec["id"], "run": rec.get("demo_run"), "status": rec.get("status"),
                         "mode": v["mode"]["label"] if v else "Running", "created_at": rec.get("created_at"),
                         "extra_context_used": bool(rec.get("alert"))})
        s = settings_factory()
        h = hosted()
        return {"server": {"client": s.client, "live_calls_possible": live_calls_possible(s),
                           **({"hosted": True, "hosted_note": HOSTED_NOTE} if h else {})},
                "startable": [] if h else [{**r, "incident_set": incident_set(r["run"]),
                                            "injected_fault": injected_fault(r["run"])} for r in allowed_runs()],
                "saved": [{"key": "saved-" + r["incident_id"], "run": r["run_id"], "status": r["status"],
                           "mode": "Saved investigation replay", "timestamp": r.get("timestamp")} for r in saved_results()],
                "live": live}

    @app.post("/demo/investigate", status_code=202)
    def start(req: InvestigateRequest, bg: BackgroundTasks):
        if hosted():
            raise HTTPException(403, HOSTED_NOTE)
        resolve_allowed(req.run)                     # 404 for anything outside the allowlist
        s = settings_factory()
        # a fresh incident is never in the cache, and use_cache=false skips it: with a key either is a live call
        if live_calls_possible(s) and (req.run.startswith(CREATED_PREFIX) or not req.use_cache) and not req.confirm_live:
            raise HTTPException(409, "This will make one live model call; confirm_live is required")
        svc, summ = req.alert_service.strip(), req.alert_summary.strip()
        alert = {"service": svc, "summary": summ} if (svc or summ) else None   # empty: prompt == benchmark prompt
        iid = uuid.uuid4().hex[:12]
        store.save({"id": iid, "status": "running", "demo_run": req.run, "alert": alert,
                    "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        if req.sync:
            job(iid, req.run, alert, req.use_cache)
            return with_review(iid, live_view(store.get(iid)))
        bg.add_task(job, iid, req.run, alert, req.use_cache)
        return {"key": iid, "status": "running"}

    @app.get("/demo/generator")
    def generator_options():
        return {"topology": "the fixed five-service system of env/ (config/topology), the only one env.run_scenario runs",
                "services": list(ENV_SERVICES),
                "mechanisms": {k: {"services": v["services"],
                                   "params": v.get("params") or v["params_by_service"]} for k, v in GENERATOR_MECHANISMS.items()},
                "timing": FRESH_TIMING, "running": gen_lock.locked()}

    @app.post("/demo/generate", status_code=202)
    def generate(req: GenerateRequest, bg: BackgroundTasks):
        if hosted():
            raise HTTPException(403, HOSTED_NOTE)
        params = generator_params(req.component, req.mechanism)     # 404 for anything the generator does not offer
        if not gen_lock.acquire(blocking=False):
            raise HTTPException(409, "a fresh incident is already being generated")
        gid = uuid.uuid4().hex[:12]
        g = {"id": gid, "status": "running", "component": req.component, "mechanism": req.mechanism, "params": params,
             "seed": 1 + secrets.randbelow(9999), "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
             "spec": {"scenario_id": f"demo-{gid}", "initiating_component": req.component, "mechanism": req.mechanism,
                      "params": params, "timing": dict(FRESH_TIMING)}}
        save_generation(g)
        if req.sync:
            gen_job(g)
            return gen_public(get_generation(gid))
        bg.add_task(gen_job, g)
        return gen_public(g)

    @app.get("/demo/generate/{gen_id}")
    def generation(gen_id: str):
        return gen_public(get_generation(gen_id))

    @app.get("/demo/incidents/{key}")
    def incident(key: str):
        m = SAVED_KEY_RE.match(key or "")
        if m:
            return with_review(key, saved_view(get_saved(m.group(1))))
        rec = store.get(key)
        if rec.get("status") == "running":
            return {"key": key, "source": "live", "run": rec.get("demo_run"), "status": "running",
                    "incident_set": incident_set(rec.get("demo_run")),
                    "alert": rec.get("alert"), "extra_context_used": bool(rec.get("alert")),
                    "mode": mode_of("live", "running", None, None, {})}
        return with_review(key, live_view(rec))

    @app.post("/demo/incidents/{key}/review")
    def review(key: str, req: ReviewRequest):
        """Same rules as pipeline/api.py review(): records human_review; nothing is executed."""
        diagnosis, ok, run = review_target(key)
        if not ok:
            raise HTTPException(409, "investigation has no diagnosis to review yet")
        reviewer = HOSTED_REVIEWER if hosted() else req.reviewer.strip()
        if not reviewer:
            raise HTTPException(422, "reviewer name is required")
        if req.decision == "correct":
            c = req.correction or {}
            services = load_topology(settings_factory().topology_path)["services"]
            if c.get("component") not in services:
                raise HTTPException(422, f"correct needs correction.component in {services}")
            if c.get("mechanism") not in MECHANISMS:
                raise HTTPException(422, f"correct needs correction.mechanism in {MECHANISMS}")
        state = {"confirm": "confirmed", "correct": "corrected", "reject": "rejected"}[req.decision]
        at = now()
        hr = {"state": state, "reviewer": reviewer, "note": "" if hosted() else req.note.strip(), "at": at,
              "of": {"abstain": bool((diagnosis or {}).get("abstain")),
                     "component": (diagnosis or {}).get("root_cause_component"),
                     "mechanism": (diagnosis or {}).get("mechanism")}}
        if req.decision == "correct":
            hr["correction"] = {"component": req.correction["component"], "mechanism": req.correction["mechanism"]}
        entry = {"at": at, "incident": key, "run_id": run, "type": "review", "decision": req.decision,
                 "reviewer": reviewer, "note": hr["note"], **({"correction": hr["correction"]} if "correction" in hr else {})}
        if hosted():                          # shown in the visitor's own tab only; nothing is stored on the server
            return {"human_review": hr, "entry": entry, "executed": False, "stored": False, "note": HOSTED_NOTE}
        with reviews.lock:
            data = reviews.get(key)
            data["human_review"] = hr
            data["decisions"].append(entry)
            reviews.save(key, data, entry)
        return {"human_review": hr, "executed": False, "note": APPROVE_BLOCK_NOTE}

    @app.post("/demo/incidents/{key}/actions/{aid}/decision")
    def action_decision(key: str, aid: str, req: ActionDecision):
        """Same rules as pipeline/api.py action_decision(): approve | block, once; NEVER executed."""
        diagnosis, ok, run = review_target(key)
        act = next((a for a in proposed_actions(diagnosis) if a["aid"] == aid), None) if ok and AID_RE.match(aid or "") else None
        if act is None:
            raise HTTPException(404, "not found")
        reviewer = HOSTED_REVIEWER if hosted() else req.reviewer.strip()
        if not reviewer:
            raise HTTPException(422, "reviewer name is required")
        if hosted():                          # validated, never stored, never executed
            at = now()
            dec = {"status": "approved" if req.decision == "approve" else "blocked", "executed": False,
                   "decided_by": reviewer, "decided_at": at, "note": ""}
            if req.decision == "approve":
                dec["execution"] = NOT_EXECUTED
            entry = {"at": at, "incident": key, "run_id": run, "type": "action", "aid": aid, "decision": req.decision,
                     "reviewer": reviewer, "note": "", "dry_run_command": act["dry_run_command"], "executed": False}
            return {**act, **dec, "entry": entry, "stored": False}
        with reviews.lock:
            data = reviews.get(key)
            prev = data["actions"].get(aid)
            if prev:
                raise HTTPException(409, f"action {aid} already {prev['status']}")
            at = now()
            dec = {"status": "approved" if req.decision == "approve" else "blocked", "executed": False,
                   "decided_by": reviewer, "decided_at": at, "note": req.note.strip()}
            if req.decision == "approve":
                dec["execution"] = NOT_EXECUTED
            entry = {"at": at, "incident": key, "run_id": run, "type": "action", "aid": aid, "decision": req.decision,
                     "reviewer": reviewer, "note": dec["note"], "dry_run_command": act["dry_run_command"], "executed": False}
            data["actions"][aid] = dec
            data["decisions"].append(entry)
            reviews.save(key, data, entry)
        return {**act, **dec}

    @app.get("/demo/incidents/{key}/records/{eid}")
    def record(key: str, eid: str):
        m = SAVED_KEY_RE.match(key or "")
        diagnosis = get_saved(m.group(1))["diagnosis"] if m else store.get(key).get("diagnosis")
        return raw_record(run_dir_for(key), eid, diagnosis)

    return app


app = create_demo_app()
