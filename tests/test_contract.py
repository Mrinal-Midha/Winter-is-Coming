"""Contract + leakage checks for run folders, scenario files and diagnosis outputs (docs/CONTRACT.md).

Run all checks:            python -m pytest tests -q
Check one run ad hoc:      python tests/test_contract.py <run_dir> [<scenario.json>]
Check one diagnosis file:  python tests/test_contract.py diagnosis <diagnosis.json> [<run_dir>]
                           (with run_dir, every cited eid must also resolve)

Discovered automatically:
  fixtures/<run_id>/telemetry/*.jsonl + fixtures/<run_id>/scenario.json   (split "fixture")
  runs/<scenario_id>-<seed>/telemetry/*.jsonl       (git-ignored scratch, validated when present)
  benchmark/<scenario_id>-<seed>/telemetry/*.jsonl  (tracked frozen benchmark, validated exactly like runs/)
  scenarios/**/*.json                          (including scenarios/reserve/)
Services and edges come from docs/topology.json (the same file baseline B and the pipeline read).
Pipeline/eval code may import the helpers here: validate_run, validate_scenario,
validate_diagnosis, build_eid_index, diagnosis_eid_violations, consistent_pairs, EID_RE, load_topology.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
TOPOLOGY_FILE = REPO / "docs" / "topology.json"


def load_topology(path: Path = TOPOLOGY_FILE) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


TOPOLOGY = load_topology()
SERVICES = set(TOPOLOGY["services"])
EDGES = [tuple(e) for e in TOPOLOGY["edges"]]  # (caller, dependency): dependency is DOWNSTREAM
_callers = {s: {a for a, b in EDGES if b == s} for s in SERVICES}
_deps = {s: {b for a, b in EDGES if a == s} for s in SERVICES}
ENTRY_SERVICES = {s for s in SERVICES if not _callers[s]}            # gateway
LEAF_SERVICES = {s for s in SERVICES if not _deps[s]}                # db
MID_SERVICES = SERVICES - ENTRY_SERVICES - LEAF_SERVICES             # orders, payments, inventory
SHARED_DEPS = {s for s in SERVICES if len(_callers[s]) >= 2}         # db

MECHANISMS = {"process_crash", "latency_injection", "error_injection", "bad_config_value", "resource_exhaustion"}
METRIC_NAMES = {"request_rate", "error_rate", "p95_latency_ms", "cpu_pct", "mem_mb", "pool_in_use", "pool_size"}
SPAN_STATUS = {"ok", "error", "timeout"}
LOG_LEVELS = {"DEBUG", "INFO", "WARN", "WARNING", "ERROR", "CRITICAL"}
SPLITS = {"dev", "test", "fixture"}
BENCHMARK_SPLITS = {"dev", "test"}
DEV_PATTERNS = {"P1", "P2", "P3", "P4"}
TEST_PATTERNS = {"P5", "P6", "P7", "P8", "P9", "P10"}
DIAGNOSABILITY = {"diagnosable", "ambiguous", "insufficient"}
REVIEW_STATES = {"pending", "confirmed", "corrected", "rejected"}
MAX_HYPOTHESES = 3
MIN_DIAGNOSABLE_SHARE = 0.70
MIX_CHECK_MIN_SCENARIOS = 20  # the 70% rule is enforced once the benchmark is (nearly) complete
TELEMETRY_FILES = ("logs.jsonl", "metrics.jsonl", "spans.jsonl")

# Ground-truth vocabulary that must never appear in telemetry.
FORBIDDEN_WORDS = ["inject"] + sorted(MECHANISMS)
FORBIDDEN_KEYS = ["scenario_id", "initiating_component", "root_cause", "diagnosability",
                  "evidence_sufficiency", "expected_evidence", "reviewed_by", "consistent_set",
                  "distinguishing_evidence", "evaluator_only", "canary-gt", "eids_pending"]
CANARY_RE = re.compile(r"^CANARY-GT-[0-9a-f]{6,}$")
PATTERN_ID_RE = re.compile(r"(?<![A-Za-z0-9])P(?:10|[1-9])(?![A-Za-z0-9])")
RUN_ID_RE = re.compile(r"^(?P<scenario_id>[A-Za-z0-9_]+)-(?P<seed>\d+)$")

EID_RE = re.compile(
    r"^(?:L:(?P<l_svc>[a-z][a-z0-9_-]*):(?P<l_n>[1-9]\d*)"
    r"|M:(?P<m_svc>[a-z][a-z0-9_-]*):(?P<m_name>[a-z0-9_]+):(?P<m_n>[1-9]\d*)"
    r"|S:(?P<s_id>[A-Za-z0-9_.-]+))$"
)
# eids cited inline in free text (distinguishing_evidence, docs).
EID_IN_TEXT_RE = re.compile(
    r"(?<![A-Za-z0-9_:])(?:L:[a-z][a-z0-9_-]*:[1-9]\d*|M:[a-z][a-z0-9_-]*:[a-z0-9_]+:[1-9]\d*"
    r"|S:[A-Za-z0-9_.-]*[A-Za-z0-9_])(?![A-Za-z0-9_])"
)


def eids_in_text(text: str) -> list[str]:
    return EID_IN_TEXT_RE.findall(text)

SCENARIO_FIELDS = {
    "scenario_id": str, "split": str, "pattern": str, "initiating_component": str, "mechanism": str,
    "affected_services": list, "diagnosability": str, "consistent_set": list,
    "distinguishing_evidence": list, "expected_evidence": list, "timing": dict, "params": dict,
}
MAX_CONSISTENT_SET = 3
# Class each held-out pattern must have (docs/CONVENTIONS.md).
PATTERN_CLASS = {"P8": "insufficient", "P9": "diagnosable", "P10": "ambiguous"}

DIAGNOSIS_KEYS = ["run_id", "abstain", "abstain_reason", "root_cause_component", "mechanism",
                  "affected_components", "confidence", "hypotheses", "evidence", "uncertainties",
                  "additional_evidence_needed", "proposed_action", "usage", "human_review"]
HYPOTHESIS_KEYS = ["component", "mechanism", "likelihood", "supporting_eids", "contradicting_eids", "rationale"]


# ---------------------------------------------------------------- helpers

def _is_ts(v) -> bool:
    if not isinstance(v, str) or not v.endswith("Z"):
        return False
    try:
        datetime.fromisoformat(v[:-1])
        return True
    except ValueError:
        return False


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_prob(v) -> bool:
    return _is_num(v) and 0.0 <= v <= 1.0


def _str_list(v) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def read_jsonl(path: Path) -> list[dict]:
    rows = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            raise AssertionError(f"{path}:{n}: blank line breaks 1-based eid numbering")
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as e:
            raise AssertionError(f"{path}:{n}: invalid JSON ({e})") from None
    return rows


def _require(errors, where, rec, fields):
    for f in fields:
        if f not in rec:
            errors.append(f"{where}: missing field '{f}'")


# ---------------------------------------------------------------- telemetry

def validate_log(rec, where) -> list[str]:
    e = []
    _require(e, where, rec, ["ts", "service", "level", "msg", "trace_id", "request_id", "extra"])
    if e:
        return e
    if not _is_ts(rec["ts"]): e.append(f"{where}: bad ts {rec['ts']!r}")
    if rec["service"] not in SERVICES: e.append(f"{where}: service {rec['service']!r} not in docs/topology.json")
    if rec["level"] not in LOG_LEVELS: e.append(f"{where}: bad level {rec['level']!r}")
    if not isinstance(rec["msg"], str): e.append(f"{where}: msg must be a string")
    for k in ("trace_id", "request_id"):
        if not isinstance(rec[k], str): e.append(f"{where}: {k} must be a string")
    if not isinstance(rec["extra"], dict): e.append(f"{where}: extra must be an object")
    return e


def validate_metric(rec, where) -> list[str]:
    e = []
    _require(e, where, rec, ["ts", "service", "name", "value"])
    if e:
        return e
    if not _is_ts(rec["ts"]): e.append(f"{where}: bad ts {rec['ts']!r}")
    if rec["service"] not in SERVICES: e.append(f"{where}: service {rec['service']!r} not in docs/topology.json")
    if rec["name"] not in METRIC_NAMES: e.append(f"{where}: unknown metric name {rec['name']!r}")
    if not _is_num(rec["value"]): e.append(f"{where}: value must be a number")
    return e


def validate_span(rec, where) -> list[str]:
    e = []
    _require(e, where, rec, ["trace_id", "span_id", "parent_span_id", "service", "operation", "start_ts", "duration_ms", "status"])
    if e:
        return e
    for k in ("trace_id", "span_id", "operation"):
        if not isinstance(rec[k], str) or not rec[k]: e.append(f"{where}: {k} must be a non-empty string")
    # parent_span_id may reference a span that is absent (missing telemetry); only its type is checked.
    if rec["parent_span_id"] is not None and not isinstance(rec["parent_span_id"], str):
        e.append(f"{where}: parent_span_id must be string or null")
    if rec["service"] not in SERVICES: e.append(f"{where}: service {rec['service']!r} not in docs/topology.json")
    if not _is_ts(rec["start_ts"]): e.append(f"{where}: bad start_ts {rec['start_ts']!r}")
    if not _is_num(rec["duration_ms"]) or rec["duration_ms"] < 0: e.append(f"{where}: duration_ms must be a number >= 0")
    if rec["status"] not in SPAN_STATUS: e.append(f"{where}: bad status {rec['status']!r}")
    if isinstance(rec["span_id"], str) and not EID_RE.match(f"S:{rec['span_id']}"):
        e.append(f"{where}: span_id {rec['span_id']!r} cannot form a valid eid")
    return e


VALIDATORS = {"logs.jsonl": validate_log, "metrics.jsonl": validate_metric, "spans.jsonl": validate_span}


def validate_run(run_dir: Path) -> list[str]:
    """Return a list of contract violations for a run folder (empty = valid)."""
    errors = []
    tdir = Path(run_dir) / "telemetry"
    if not tdir.is_dir():
        return [f"{run_dir}: missing telemetry/ folder"]
    for fname in TELEMETRY_FILES:
        path = tdir / fname
        if not path.is_file():
            errors.append(f"{path}: missing")
            continue
        try:
            rows = read_jsonl(path)
        except AssertionError as ex:
            errors.append(str(ex))
            continue
        for n, rec in enumerate(rows, start=1):
            if not isinstance(rec, dict):
                errors.append(f"{path}:{n}: record must be a JSON object")
                continue
            errors += VALIDATORS[fname](rec, f"{path.name}:{n}")
        if fname == "spans.jsonl":
            seen = {}
            for n, rec in enumerate(rows, start=1):
                sid = rec.get("span_id") if isinstance(rec, dict) else None
                if sid in seen:
                    errors.append(f"spans.jsonl:{n}: duplicate span_id {sid!r} (first at line {seen[sid]}); S:<span_id> eids must be unique")
                seen.setdefault(sid, n)
    return errors


# ---------------------------------------------------------------- scenarios

def is_reserve_path(path: Path, root: Path = REPO) -> bool:
    """A scenario is a reserve scenario iff its file lives under scenarios/reserve/ (eval uses the same test)."""
    try:
        Path(path).resolve().relative_to((Path(root) / "scenarios" / "reserve").resolve())
        return True
    except ValueError:
        return False


def validate_scenario(sc: dict, where: str = "scenario", reserve: bool = False) -> list[str]:
    """Return a list of contract violations for a scenario (ground truth) dict.
    reserve=True for files under scenarios/reserve/: spec-only, no telemetry yet (CONVENTIONS)."""
    e = []
    if reserve:
        if sc.get("reserve") is not True:
            e.append(f"{where}: reserve scenario must carry the marker \"reserve\": true")
        if sc.get("eids_pending") is not True:
            e.append(f"{where}: reserve scenario must have \"eids_pending\": true (no telemetry exists yet)")
    else:
        if sc.get("reserve", False) is not False:
            e.append(f"{where}: \"reserve\" marker is only allowed for files under scenarios/reserve/")
        if sc.get("eids_pending", False) is not False:
            e.append(f"{where}: \"eids_pending\" is only allowed for reserve scenarios; benchmark scenarios cite real eids")
    for f, typ in SCENARIO_FIELDS.items():
        if f not in sc:
            e.append(f"{where}: missing field '{f}'")
        elif not isinstance(sc[f], typ):
            e.append(f"{where}: '{f}' must be {typ.__name__}")
    if "reviewed_by" not in sc:
        e.append(f"{where}: missing field 'reviewed_by' (null until a human reviewer fills it in)")
    elif sc["reviewed_by"] is not None and (not isinstance(sc["reviewed_by"], str) or not sc["reviewed_by"].strip()):
        e.append(f"{where}: reviewed_by must be null or a non-empty string")
    eo = sc.get("evaluator_only")
    if eo is None:
        e.append(f"{where}: missing field 'evaluator_only' (holds the scenario's canary)")
    elif not isinstance(eo, dict) or not isinstance(eo.get("canary"), str) or not CANARY_RE.match(eo["canary"]):
        e.append(f"{where}: evaluator_only.canary must match CANARY-GT-<at least 6 lowercase hex chars>")
    if e:
        return e

    split, pat, comp, mech = sc["split"], sc["pattern"], sc["initiating_component"], sc["mechanism"]
    if not RUN_ID_RE.match(f"{sc['scenario_id']}-0"): e.append(f"{where}: scenario_id must be [A-Za-z0-9_]+ so run ids parse")
    if split not in SPLITS: e.append(f"{where}: split must be one of {sorted(SPLITS)}")
    if pat not in DEV_PATTERNS | TEST_PATTERNS: e.append(f"{where}: unknown pattern {pat!r}")
    if split != "fixture":
        if pat in DEV_PATTERNS and split != "dev": e.append(f"{where}: {pat} is a dev pattern, split must be 'dev'")
        if pat in TEST_PATTERNS and split != "test": e.append(f"{where}: {pat} is a held-out pattern, split must be 'test'")
    if comp not in SERVICES: e.append(f"{where}: initiating_component {comp!r} not in docs/topology.json")
    if mech not in MECHANISMS: e.append(f"{where}: mechanism must be one of {sorted(MECHANISMS)} (exactly one injector action)")
    if not all(s in SERVICES for s in sc["affected_services"]): e.append(f"{where}: affected_services has a service not in docs/topology.json")
    if comp in sc["affected_services"]: e.append(f"{where}: root cause must not be listed in affected_services")
    if len(set(sc["affected_services"])) != len(sc["affected_services"]): e.append(f"{where}: duplicate affected_services")
    if sc["diagnosability"] not in DIAGNOSABILITY: e.append(f"{where}: diagnosability must be one of {sorted(DIAGNOSABILITY)}")
    if pat in PATTERN_CLASS and sc["diagnosability"] != PATTERN_CLASS[pat]:
        e.append(f"{where}: {pat} must be '{PATTERN_CLASS[pat]}'")
    # Structural pattern rules from docs/CONVENTIONS.md, derived from docs/topology.json.
    if pat == "P1" and comp not in LEAF_SERVICES: e.append(f"{where}: P1 fault must be at a leaf {sorted(LEAF_SERVICES)}")
    if pat == "P2" and comp not in MID_SERVICES: e.append(f"{where}: P2 fault must be at a mid-chain service {sorted(MID_SERVICES)}")
    if pat == "P3" and (mech != "process_crash" or comp in ENTRY_SERVICES): e.append(f"{where}: P3 must be process_crash of a non-gateway service")
    if pat == "P4" and (mech != "bad_config_value" or comp not in MID_SERVICES): e.append(f"{where}: P4 must be bad_config_value at a mid-chain service")
    if pat == "P5" and comp not in SHARED_DEPS: e.append(f"{where}: P5 root must be a shared dependency {sorted(SHARED_DEPS)}")
    e += _validate_consistent_set(sc, where)
    if not _str_list(sc["distinguishing_evidence"]):
        e.append(f"{where}: distinguishing_evidence must be a list of strings")
    elif reserve:
        if not [x for x in sc["distinguishing_evidence"] if x.strip()]:
            e.append(f"{where}: reserve scenario needs distinguishing_evidence as prose (eids are filled in after its first run)")
    elif sc["diagnosability"] in ("diagnosable", "ambiguous") and not sc["distinguishing_evidence"]:
        e.append(f"{where}: distinguishing_evidence must be non-empty for {sc['diagnosability']} scenarios")
    elif sc["diagnosability"] == "diagnosable" and not any(eids_in_text(x) for x in sc["distinguishing_evidence"]):
        e.append(f"{where}: diagnosable needs distinguishing_evidence that cites eids inline "
                 f"(the pattern separating its mechanism from the other four); otherwise label it ambiguous")
    if not sc["expected_evidence"] or not _str_list(sc["expected_evidence"]):
        e.append(f"{where}: expected_evidence must be a non-empty list of strings")
    for k in ("warmup_s", "inject_at_s", "duration_s"):
        if not _is_num(sc["timing"].get(k)) or sc["timing"][k] < 0:
            e.append(f"{where}: timing.{k} must be a number >= 0")
    return e


def consistent_pairs(sc: dict) -> set[tuple[str, str]]:
    """The scenario's consistent_set as {(component, mechanism)} (for the eval scorer)."""
    return {(p["component"], p["mechanism"]) for p in sc.get("consistent_set", []) if isinstance(p, dict)}


def _validate_consistent_set(sc: dict, where: str) -> list[str]:
    e, cs = [], sc["consistent_set"]
    truth = (sc["initiating_component"], sc["mechanism"])
    pairs = []
    for i, p in enumerate(cs):
        if not isinstance(p, dict) or set(p) != {"component", "mechanism"}:
            e.append(f"{where}: consistent_set[{i}] must be {{component, mechanism}}"); continue
        if p["component"] not in SERVICES: e.append(f"{where}: consistent_set[{i}].component {p['component']!r} not in docs/topology.json")
        if p["mechanism"] not in MECHANISMS: e.append(f"{where}: consistent_set[{i}].mechanism {p['mechanism']!r} not in the enum")
        pairs.append((p["component"], p["mechanism"]))
    if len(cs) > MAX_CONSISTENT_SET: e.append(f"{where}: consistent_set has {len(cs)} pairs; at most {MAX_CONSISTENT_SET} allowed")
    if len(set(pairs)) != len(pairs): e.append(f"{where}: consistent_set has duplicate pairs")
    if cs and truth not in pairs: e.append(f"{where}: consistent_set must contain the true cause {truth}")
    cls = sc["diagnosability"]
    if cls == "diagnosable" and pairs != [truth]: e.append(f"{where}: diagnosable consistent_set must be exactly the true cause")
    if cls == "ambiguous" and len(pairs) < 2: e.append(f"{where}: ambiguous consistent_set needs at least 2 pairs")
    return e


# ---------------------------------------------------------------- diagnosis output (2.4)

def validate_diagnosis(d: dict, where: str = "diagnosis") -> list[str]:
    """Schema check for a method's output (CONTRACT 2.4). Scoring rules live in eval, not here."""
    if not isinstance(d, dict):
        return [f"{where}: must be a JSON object"]
    e = []
    missing = [k for k in DIAGNOSIS_KEYS if k not in d]
    extra = [k for k in d if k not in DIAGNOSIS_KEYS]
    if missing: e.append(f"{where}: missing keys {missing}")
    if extra: e.append(f"{where}: unexpected keys {extra} (schema is exact)")
    if missing:
        return e

    if not isinstance(d["run_id"], str) or not d["run_id"]: e.append(f"{where}: run_id must be a non-empty string")
    if not isinstance(d["abstain"], bool): e.append(f"{where}: abstain must be true/false")
    if d["abstain"] is True and (not isinstance(d["abstain_reason"], str) or not d["abstain_reason"].strip()):
        e.append(f"{where}: abstain=true needs a non-empty abstain_reason")
    if d["abstain_reason"] is not None and not isinstance(d["abstain_reason"], str):
        e.append(f"{where}: abstain_reason must be string or null")

    comp, mech = d["root_cause_component"], d["mechanism"]
    if d["abstain"] is False:
        if comp not in SERVICES: e.append(f"{where}: abstain=false needs root_cause_component in docs/topology.json, got {comp!r}")
        # null mechanism is allowed (method R has none); it never counts as an exact match.
        if mech is not None and mech not in MECHANISMS: e.append(f"{where}: abstain=false needs mechanism in the enum or null, got {mech!r}")
    else:
        if comp is not None and comp not in SERVICES: e.append(f"{where}: root_cause_component must be null or a known service")
        if mech is not None and mech not in MECHANISMS: e.append(f"{where}: mechanism must be null or in the enum")

    ac = d["affected_components"]
    if not _str_list(ac) or not all(s in SERVICES for s in ac): e.append(f"{where}: affected_components must list services from docs/topology.json")
    if not _is_prob(d["confidence"]): e.append(f"{where}: confidence must be a number in [0, 1]")

    hyps = d["hypotheses"]
    if not isinstance(hyps, list):
        e.append(f"{where}: hypotheses must be a list")
        hyps = []
    if len(hyps) > MAX_HYPOTHESES: e.append(f"{where}: at most {MAX_HYPOTHESES} hypotheses allowed, got {len(hyps)}")
    for i, h in enumerate(hyps):
        hw = f"{where}: hypotheses[{i}]"
        if not isinstance(h, dict):
            e.append(f"{hw} must be an object"); continue
        hm = [k for k in HYPOTHESIS_KEYS if k not in h]
        if hm:
            e.append(f"{hw} missing keys {hm}"); continue
        if h["component"] not in SERVICES: e.append(f"{hw}: component {h['component']!r} not in docs/topology.json")
        if h["mechanism"] not in MECHANISMS: e.append(f"{hw}: mechanism {h['mechanism']!r} not in the enum")
        if not _is_prob(h["likelihood"]): e.append(f"{hw}: likelihood must be a number in [0, 1]")
        for k in ("supporting_eids", "contradicting_eids"):
            if not _str_list(h[k]): e.append(f"{hw}: {k} must be a list of strings")
            else:
                bad = [x for x in h[k] if not EID_RE.match(x)]
                if bad: e.append(f"{hw}: malformed eids in {k}: {bad}")
        if not isinstance(h["rationale"], str): e.append(f"{hw}: rationale must be a string")

    ev = d["evidence"]
    if not isinstance(ev, list): e.append(f"{where}: evidence must be a list")
    else:
        for i, item in enumerate(ev):
            if not isinstance(item, dict) or set(item) != {"eid", "claim"}:
                e.append(f"{where}: evidence[{i}] must be {{eid, claim}}"); continue
            if not isinstance(item["eid"], str) or not EID_RE.match(item["eid"]): e.append(f"{where}: evidence[{i}] malformed eid {item['eid']!r}")
            if not isinstance(item["claim"], str): e.append(f"{where}: evidence[{i}].claim must be a string")

    for k in ("uncertainties", "additional_evidence_needed"):
        if not _str_list(d[k]): e.append(f"{where}: {k} must be a list of strings")

    pa = d["proposed_action"]
    if not isinstance(pa, dict) or not {"description", "dry_run_command", "requires_approval"} <= set(pa):
        e.append(f"{where}: proposed_action needs description, dry_run_command, requires_approval")
    elif pa["requires_approval"] is not True:
        e.append(f"{where}: proposed_action.requires_approval must be true (investigation is read-only)")

    u = d["usage"]
    if not isinstance(u, dict) or not {"model", "calls", "input_tokens", "output_tokens", "latency_s"} <= set(u):
        e.append(f"{where}: usage needs model, calls, input_tokens, output_tokens, latency_s")
    else:
        if not isinstance(u["model"], str): e.append(f"{where}: usage.model must be a string")
        for k in ("calls", "input_tokens", "output_tokens"):
            if not _is_int(u[k]) or u[k] < 0: e.append(f"{where}: usage.{k} must be an integer >= 0")
        if not _is_num(u["latency_s"]) or u["latency_s"] < 0: e.append(f"{where}: usage.latency_s must be >= 0")

    hr = d["human_review"]
    if not isinstance(hr, dict) or hr.get("state") not in REVIEW_STATES:
        e.append(f"{where}: human_review.state must be one of {sorted(REVIEW_STATES)}")
    return e


def cited_eids(d: dict) -> list[str]:
    out = [x["eid"] for x in d.get("evidence", []) if isinstance(x, dict) and "eid" in x]
    for h in d.get("hypotheses", []):
        if isinstance(h, dict):
            out += list(h.get("supporting_eids", [])) + list(h.get("contradicting_eids", []))
    return out


def diagnosis_eid_violations(d: dict, run_dir: Path) -> list[str]:
    """Cited eids that do not resolve in the run's telemetry (integrity violations)."""
    index = build_eid_index(run_dir)
    return [x for x in cited_eids(d) if x not in index]


# ---------------------------------------------------------------- eids + leakage

def build_eid_index(run_dir: Path) -> set[str]:
    """All eids that resolve in a run (contract 2.2: 1-based file line numbers)."""
    tdir = Path(run_dir) / "telemetry"
    eids = set()
    for n, r in enumerate(read_jsonl(tdir / "logs.jsonl"), start=1):
        eids.add(f"L:{r['service']}:{n}")
    for n, r in enumerate(read_jsonl(tdir / "metrics.jsonl"), start=1):
        eids.add(f"M:{r['service']}:{r['name']}:{n}")
    for r in read_jsonl(tdir / "spans.jsonl"):
        eids.add(f"S:{r['span_id']}")
    return eids


def leakage_errors(run_dir: Path, forbidden_ids: set[str]) -> list[str]:
    """Telemetry must not contain the given ids (scenario/run ids), 'inject', mechanism names,
    ground-truth keys or pattern ids."""
    errors = []
    id_res = [(i, re.compile(rf"(?<![A-Za-z0-9]){re.escape(i)}(?![A-Za-z0-9])")) for i in sorted(forbidden_ids) if i]
    for fname in TELEMETRY_FILES:
        path = Path(run_dir) / "telemetry" / fname
        if not path.is_file():
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            low = line.lower()
            for w in FORBIDDEN_WORDS:
                if w in low:
                    errors.append(f"{path}:{n}: contains forbidden word {w!r}")
            for k in FORBIDDEN_KEYS:
                if k in low:
                    errors.append(f"{path}:{n}: contains ground-truth key {k!r}")
            m = PATTERN_ID_RE.search(line)
            if m:
                errors.append(f"{path}:{n}: contains a pattern id ({m.group()})")
            for i, rx in id_res:
                if rx.search(line):
                    errors.append(f"{path}:{n}: contains id {i!r}")
    return errors


# ---------------------------------------------------------------- discovery

def _fixture_dirs() -> list[Path]:
    d = REPO / "fixtures"
    return sorted(p for p in d.iterdir() if (p / "telemetry").is_dir()) if d.is_dir() else []


def _run_dirs_in(d: Path) -> list[Path]:
    return sorted(p for p in d.iterdir() if p.is_dir()) if d.is_dir() else []


def _scenario_files() -> list[Path]:
    d = REPO / "scenarios"
    files = sorted(d.rglob("*.json")) if d.is_dir() else []
    files += [p / "scenario.json" for p in _fixture_dirs() if (p / "scenario.json").is_file()]
    return files


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _scenario_splits() -> dict[str, str]:
    """scenario_id -> split, for every scenario file and fixture."""
    out = {}
    for f in _scenario_files():
        try:
            sc = _load(f)
        except json.JSONDecodeError:
            continue
        sid = sc.get("scenario_id") if isinstance(sc, dict) else None
        if isinstance(sid, str) and sid:
            out[sid] = sc.get("split")
    return out


def _all_scenario_ids() -> set[str]:
    return set(_scenario_splits())


def run_identity(run_dir: Path) -> tuple[str | None, set[str]]:
    """(own scenario id, ids that must not appear in this run's telemetry)."""
    run_dir = Path(run_dir)
    if (run_dir / "scenario.json").is_file():          # fixture
        sid = _load(run_dir / "scenario.json").get("scenario_id")
        return sid, {sid}
    m = RUN_ID_RE.match(run_dir.name)                    # runs/<scenario_id>-<seed>
    if not m:
        return None, set()
    return m["scenario_id"], {m["scenario_id"], run_dir.name}


def named_run_errors(run_dir: Path, scenario_splits: dict[str, str] | None = None) -> list[str]:
    """Every check for a run under runs/ or benchmark/: naming <scenario_id>-<seed>, a matching
    non-fixture scenario, schema (topology services, unique span ids, no blank lines) and leakage."""
    run_dir = Path(run_dir)
    splits = _scenario_splits() if scenario_splits is None else scenario_splits
    m = RUN_ID_RE.match(run_dir.name)
    if not m:
        return [f"{run_dir.name!r} must be <scenario_id>-<seed>, e.g. S01-7"]
    errs = []
    sid = m["scenario_id"]
    if sid not in splits:
        errs.append(f"{run_dir.name}: no scenario file for {sid!r}")
    elif splits[sid] == "fixture":
        errs.append(f"{run_dir.name}: {sid!r} is a fixture; fixtures never become runs or benchmark data")
    errs += validate_run(run_dir)
    _, own = run_identity(run_dir)
    errs += leakage_errors(run_dir, own | set(splits))
    return errs


FIXTURES = _fixture_dirs()
SCRATCH_RUNS = _run_dirs_in(REPO / "runs")        # git-ignored scratch space
BENCH_RUNS = _run_dirs_in(REPO / "benchmark")     # tracked, frozen benchmark runs
GEN_RUNS = SCRATCH_RUNS + BENCH_RUNS
RUNS = FIXTURES + [p for p in GEN_RUNS if (p / "telemetry").is_dir()]
SCENARIOS = _scenario_files()
_rel = lambda p: p.relative_to(REPO).as_posix()


# ---------------------------------------------------------------- tests: topology

def test_topology_is_well_formed():
    assert len(SERVICES) == len(TOPOLOGY["services"]), "duplicate services"
    for a, b in EDGES:
        assert a in SERVICES and b in SERVICES and a != b, (a, b)
    # acyclic (Kahn)
    indeg = {s: len(_callers[s]) for s in SERVICES}
    queue, seen = [s for s, n in indeg.items() if n == 0], 0
    while queue:
        s = queue.pop(); seen += 1
        for t in _deps[s]:
            indeg[t] -= 1
            if indeg[t] == 0: queue.append(t)
    assert seen == len(SERVICES), "topology has a cycle"
    assert ENTRY_SERVICES == {"gateway"} and LEAF_SERVICES == {"db"}


# ---------------------------------------------------------------- tests: runs + scenarios

def test_fixtures_present():
    assert {p.name for p in FIXTURES} >= {"fixture_cascade", "fixture_missing"}


@pytest.mark.parametrize("run_dir", RUNS, ids=_rel)
def test_run_matches_contract(run_dir):
    errs = validate_run(run_dir)
    assert not errs, "\n".join(errs)


@pytest.mark.parametrize("run_dir", SCRATCH_RUNS, ids=_rel)
def test_scratch_run_passes_all_checks(run_dir):
    errs = named_run_errors(run_dir)
    assert not errs, "\n".join(errs)


@pytest.mark.parametrize("run_dir", BENCH_RUNS, ids=_rel)
def test_benchmark_run_passes_all_checks(run_dir):
    errs = named_run_errors(run_dir)
    assert not errs, "\n".join(errs)


def test_benchmark_folder_is_tracked_and_runs_is_ignored():
    import subprocess
    def ignored(path):
        return subprocess.run(["git", "check-ignore", "-q", path], cwd=REPO).returncode == 0
    if subprocess.run(["git", "rev-parse"], cwd=REPO, capture_output=True).returncode != 0:
        pytest.skip("not a git checkout")
    assert not ignored("benchmark/S01-7/telemetry/logs.jsonl"), "benchmark/ must be tracked"
    assert ignored("runs/S01-7/telemetry/logs.jsonl"), "runs/ must stay git-ignored"


def test_bad_benchmark_run_is_caught(tmp_path):
    bench = tmp_path / "benchmark"
    splits = {"S01": "dev", "FX01": "fixture"}
    span = '{"trace_id":"t","span_id":"s1","parent_span_id":null,"service":"db","operation":"q","start_ts":"2026-01-01T10:00:00Z","duration_ms":1,"status":"ok"}\n'
    good = _telemetry(bench / "S01-7", logs=_log("ok"), spans=span)
    assert named_run_errors(good, splits) == []
    bad = _telemetry(
        bench / "S01-8",
        logs=_log("ok") + "\n" + _log("S01-8 started, injecting latency"),
        metrics='{"ts":"2026-01-01T10:00:00Z","service":"billing","name":"p95_latency_ms","value":1.0}\n',
        spans=span + span)
    msgs = "\n".join(named_run_errors(bad, splits))
    for needle in ("blank line", "'billing' not in docs/topology.json", "duplicate span_id",
                   "'inject'", "'S01-8'", "'S01'"):
        assert needle in msgs, needle
    assert "must be <scenario_id>-<seed>" in "\n".join(named_run_errors(_telemetry(bench / "latest", logs=_log("ok")), splits))
    assert "no scenario file for 'S99'" in "\n".join(named_run_errors(_telemetry(bench / "S99-1", logs=_log("ok")), splits))
    assert "is a fixture" in "\n".join(named_run_errors(_telemetry(bench / "FX01-1", logs=_log("ok")), splits))


@pytest.mark.parametrize("path", SCENARIOS, ids=_rel)
def test_scenario_matches_contract(path):
    errs = validate_scenario(_load(path), _rel(path), reserve=is_reserve_path(path))
    assert not errs, "\n".join(errs)


def test_scenario_ids_unique():
    ids = [_load(p).get("scenario_id") for p in SCENARIOS]
    dupes = {i for i in ids if ids.count(i) > 1}
    assert not dupes, f"duplicate scenario ids: {dupes}"


def test_fixtures_are_never_benchmark_data():
    for p in FIXTURES:
        assert _load(p / "scenario.json")["split"] == "fixture", p.name
    for p in (REPO / "scenarios").rglob("*.json") if (REPO / "scenarios").is_dir() else []:
        assert _load(p).get("split") != "fixture", f"{_rel(p)}: fixtures belong in fixtures/, not scenarios/"


def test_benchmark_is_at_least_70pct_diagnosable():
    bench = _benchmark_scenarios()
    if len(bench) < MIX_CHECK_MIN_SCENARIOS:
        pytest.skip(f"only {len(bench)} benchmark scenarios; mix enforced from {MIX_CHECK_MIN_SCENARIOS}")
    n_diag = sum(s.get("diagnosability") == "diagnosable" for s in bench)
    assert n_diag / len(bench) >= MIN_DIAGNOSABLE_SHARE, f"{n_diag}/{len(bench)} diagnosable (< 70%)"


@pytest.mark.parametrize("run_dir", RUNS, ids=_rel)
def test_no_leakage(run_dir):
    own_id, own_forbidden = run_identity(run_dir)
    if run_dir in GEN_RUNS:
        assert own_id, f"{run_dir.name}: cannot derive scenario id from folder name"
    errs = leakage_errors(run_dir, own_forbidden | _all_scenario_ids())
    assert not errs, "\n".join(errs)


@pytest.mark.parametrize("run_dir", RUNS, ids=_rel)
def test_every_record_yields_a_valid_resolvable_eid(run_dir):
    eids = build_eid_index(run_dir)
    bad = [e for e in eids if not EID_RE.match(e)]
    assert not bad, f"malformed eids: {bad[:5]}"


@pytest.mark.parametrize("eid,ok", [
    ("L:payments:12", True), ("M:payments:p95_latency_ms:41", True), ("S:s2", True),
    ("L:payments:0", False), ("L:payments", False), ("M:payments:41", False),
    ("S:", False), ("X:payments:1", False), ("l:payments:1", False), ("L:payments:1 ", False),
])
def test_eid_format(eid, ok):
    assert bool(EID_RE.match(eid)) is ok


def test_eids_resolve_against_fixture():
    eids = build_eid_index(REPO / "fixtures" / "fixture_cascade")
    assert "S:s1" in eids
    assert "L:gateway:1" in eids
    assert "L:payments:1" not in eids  # line 1 is a gateway log: service must match the line
    assert "M:gateway:request_rate:1" in eids


# --- the checkers themselves must catch violations (so a green run means something)

def _telemetry(tmp_path, logs="", metrics="", spans=""):
    t = tmp_path / "telemetry"; t.mkdir(parents=True)
    (t / "logs.jsonl").write_text(logs, encoding="utf-8")
    (t / "metrics.jsonl").write_text(metrics, encoding="utf-8")
    (t / "spans.jsonl").write_text(spans, encoding="utf-8")
    return tmp_path


def _log(msg, extra="{}"):
    return f'{{"ts":"2026-01-01T10:00:00.000Z","service":"payments","level":"INFO","msg":"{msg}","trace_id":"","request_id":"","extra":{extra}}}\n'


def test_leakage_check_catches_violations(tmp_path):
    run = _telemetry(tmp_path, logs=_log("Injecting fault for S07") + _log("mode=latency_injection")
                     + _log("ok", '{"pattern":"P3"}') + _log("phase P10 started") + _log("diagnosability=high")
                     + _log("ok", '{"consistent_set":[]}'))
    msgs = "\n".join(leakage_errors(run, {"S07"}))
    for needle in ("'inject'", "'S07'", "latency_injection", "(P3)", "(P10)", "'diagnosability'", "'consistent_set'"):
        assert needle in msgs, needle


def test_leakage_check_uses_run_folder_name(tmp_path):
    run = _telemetry(tmp_path / "S42-7", logs=_log("bootstrap for S42 seed 7") + _log("run S42-7 up"))
    own, forbidden = run_identity(run)
    assert own == "S42" and forbidden == {"S42", "S42-7"}
    msgs = "\n".join(leakage_errors(run, forbidden))
    assert "'S42'" in msgs and "'S42-7'" in msgs


def test_leakage_check_allows_benign_text(tmp_path):
    run = _telemetry(tmp_path, logs=_log("S070 slow p95 latency, P11 queue, sku P100"))
    assert leakage_errors(run, {"S07"}) == []


def test_run_validator_catches_violations(tmp_path):
    run = _telemetry(
        tmp_path,
        logs='{"ts":"yesterday","service":"billing","level":"LOUD","msg":"x","trace_id":"t","request_id":"r"}\n',
        metrics='{"ts":"2026-01-01T10:00:00Z","service":"billing","name":"qps","value":"1"}\n',
        spans='{"trace_id":"t","span_id":"s1","parent_span_id":null,"service":"db","operation":"q","start_ts":"2026-01-01T10:00:00Z","duration_ms":1,"status":"slow"}\n'
              '{"trace_id":"t","span_id":"s1","parent_span_id":null,"service":"db","operation":"q","start_ts":"2026-01-01T10:00:00Z","duration_ms":1,"status":"ok"}\n')
    msgs = "\n".join(validate_run(run))
    for needle in ("missing field 'extra'", "'billing' not in docs/topology.json", "unknown metric name",
                   "value must be a number", "bad status", "duplicate span_id"):
        assert needle in msgs, needle


def test_orphan_parent_span_is_allowed(tmp_path):
    run = _telemetry(tmp_path, logs=_log("ok"),
                     spans='{"trace_id":"t","span_id":"s9","parent_span_id":"gone","service":"db","operation":"q","start_ts":"2026-01-01T10:00:00Z","duration_ms":1,"status":"ok"}\n')
    assert validate_run(run) == []


def test_scenario_validator_catches_violations():
    bad = {"scenario_id": "S99", "split": "dev", "pattern": "P5", "initiating_component": "db",
           "mechanism": "pool_exhausted", "affected_services": ["db"], "diagnosability": "maybe",
           "reviewed_by": "", "consistent_set": [], "distinguishing_evidence": [],
           "expected_evidence": [], "timing": {"warmup_s": 30}, "params": {},
           "evaluator_only": {"canary": "CANARY-GT-0d0d0d"}}
    msgs = "\n".join(validate_scenario(bad))
    assert "reviewed_by must be null or a non-empty string" in msgs
    bad["reviewed_by"] = None
    msgs = "\n".join(validate_scenario(bad))
    for needle in ("held-out pattern", "mechanism must be", "must not be listed", "diagnosability must be",
                   "expected_evidence", "timing.inject_at_s"):
        assert needle in msgs, needle
    assert "missing field 'reviewed_by'" in "\n".join(validate_scenario({k: v for k, v in bad.items() if k != "reviewed_by"}))
    for f in ("consistent_set", "distinguishing_evidence"):
        assert f"missing field '{f}'" in "\n".join(validate_scenario({k: v for k, v in bad.items() if k != f}))
    assert "missing field 'evidence_sufficiency'" not in msgs  # old field is gone


def _scenario(**over):
    sc = {"scenario_id": "S60", "split": "test", "pattern": "P10", "initiating_component": "payments",
          "mechanism": "bad_config_value", "affected_services": ["orders", "gateway"], "diagnosability": "ambiguous",
          "reviewed_by": None,
          "consistent_set": [{"component": "payments", "mechanism": "bad_config_value"},
                             {"component": "payments", "mechanism": "error_injection"}],
          "distinguishing_evidence": ["payments config reload log line, or per-request error codes"],
          "expected_evidence": ["payments error_rate rises; orders sees 5xx from payments"],
          "timing": {"warmup_s": 30, "inject_at_s": 30, "duration_s": 60}, "params": {},
          "evaluator_only": {"canary": "CANARY-GT-0a0a0a"}}
    sc.update(over)
    return sc


def test_valid_ambiguous_scenario_passes():
    assert validate_scenario(_scenario()) == []
    assert consistent_pairs(_scenario()) == {("payments", "bad_config_value"), ("payments", "error_injection")}


def test_insufficient_scenario_may_have_empty_consistent_set():
    sc = _scenario(pattern="P8", diagnosability="insufficient", consistent_set=[], distinguishing_evidence=[])
    assert validate_scenario(sc) == []


PAY_CFG = {"component": "payments", "mechanism": "bad_config_value"}
PAY_ERR = {"component": "payments", "mechanism": "error_injection"}


@pytest.mark.parametrize("over,needle", [
    ({"consistent_set": [PAY_ERR, {"component": "orders", "mechanism": "error_injection"}]}, "must contain the true cause"),
    ({"consistent_set": [PAY_CFG, PAY_ERR, {"component": "orders", "mechanism": "error_injection"},
                         {"component": "db", "mechanism": "error_injection"}]}, "at most 3 allowed"),
    ({"consistent_set": [PAY_CFG, PAY_CFG]}, "duplicate pairs"),
    ({"consistent_set": [PAY_CFG]}, "ambiguous consistent_set needs at least 2"),
    ({"consistent_set": []}, "ambiguous consistent_set needs at least 2"),
    ({"consistent_set": [PAY_CFG, {"component": "billing", "mechanism": "error_injection"}]}, "not in docs/topology.json"),
    ({"consistent_set": [PAY_CFG, {"component": "payments", "mechanism": "pool_exhausted"}]}, "not in the enum"),
    ({"consistent_set": [PAY_CFG, ["payments", "error_injection"]]}, "must be {component, mechanism}"),
    ({"distinguishing_evidence": []}, "distinguishing_evidence must be non-empty"),
    ({"distinguishing_evidence": "logs"}, "'distinguishing_evidence' must be list"),
    ({"pattern": "P2", "split": "dev", "diagnosability": "diagnosable"}, "diagnosable consistent_set must be exactly the true cause"),
    ({"pattern": "P8", "diagnosability": "insufficient", "consistent_set": [PAY_ERR]}, "must contain the true cause"),
])
def test_consistent_set_rules(over, needle):
    msgs = "\n".join(validate_scenario(_scenario(**over)))
    assert needle in msgs, msgs


@pytest.mark.parametrize("pattern,comp,mech,cls,needle", [
    ("P1", "payments", "latency_injection", "diagnosable", "P1 fault must be at a leaf"),
    ("P2", "db", "latency_injection", "diagnosable", "P2 fault must be at a mid-chain"),
    ("P3", "gateway", "process_crash", "diagnosable", "P3 must be process_crash"),
    ("P4", "payments", "error_injection", "diagnosable", "P4 must be bad_config_value"),
    ("P5", "payments", "latency_injection", "diagnosable", "P5 root must be a shared dependency"),
    ("P8", "payments", "latency_injection", "diagnosable", "P8 must be 'insufficient'"),
    ("P9", "orders", "latency_injection", "ambiguous", "P9 must be 'diagnosable'"),
    ("P10", "orders", "bad_config_value", "diagnosable", "P10 must be 'ambiguous'"),
])
def test_pattern_rules(pattern, comp, mech, cls, needle):
    sc = {"scenario_id": "S50", "split": "dev" if pattern in DEV_PATTERNS else "test", "pattern": pattern,
          "initiating_component": comp, "mechanism": mech, "affected_services": [], "diagnosability": cls,
          "reviewed_by": None, "consistent_set": [], "distinguishing_evidence": ["x"], "expected_evidence": ["x"], "timing": {"warmup_s": 1, "inject_at_s": 1, "duration_s": 1},
          "params": {}, "evaluator_only": {"canary": "CANARY-GT-0c0c0c"}}
    assert needle in "\n".join(validate_scenario(sc))


# ---------------------------------------------------------------- tests: diagnosis output

def _diag(**over):
    d = {
        "run_id": "inc-3f9a",
        "abstain": False,
        "abstain_reason": None,
        "root_cause_component": "payments",
        "mechanism": "latency_injection",
        "affected_components": ["orders", "gateway"],
        "confidence": 0.8,
        "hypotheses": [
            {"component": "payments", "mechanism": "latency_injection", "likelihood": 0.8,
             "supporting_eids": ["M:payments:p95_latency_ms:26", "L:payments:8", "S:s17"],
             "contradicting_eids": [], "rationale": "payments p95 jumps at 10:00:30, before the first orders timeout"},
        ],
        "evidence": [{"eid": "L:orders:10", "claim": "orders timed out calling payments"}],
        "uncertainties": [],
        "additional_evidence_needed": [],
        "proposed_action": {"description": "roll back payments", "dry_run_command": "echo rollback payments", "requires_approval": True},
        "usage": {"model": "gemini", "calls": 3, "input_tokens": 1200, "output_tokens": 300, "latency_s": 4.2},
        "human_review": {"state": "pending"},
    }
    d.update(over)
    return d


def test_valid_diagnosis_passes_and_eids_resolve():
    d = _diag()
    assert validate_diagnosis(d) == []
    assert diagnosis_eid_violations(d, REPO / "fixtures" / "fixture_cascade") == []


def test_valid_abstain_diagnosis_passes():
    d = _diag(abstain=True, abstain_reason="no telemetry from the service orders times out on",
              root_cause_component=None, mechanism=None, confidence=0.2,
              hypotheses=[{"component": "payments", "mechanism": "latency_injection", "likelihood": 0.5,
                           "supporting_eids": ["L:orders:8"], "contradicting_eids": [], "rationale": "orders times out calling it"}],
              evidence=[{"eid": "L:orders:8", "claim": "orders timed out calling payments"}],
              additional_evidence_needed=["payments latency metrics and spans for 10:00:30-10:01:30"])
    assert validate_diagnosis(d) == []
    assert diagnosis_eid_violations(d, REPO / "fixtures" / "fixture_missing") == []


def test_invented_eid_is_flagged():
    d = _diag(evidence=[{"eid": "L:payments:999", "claim": "made up"}])
    assert diagnosis_eid_violations(d, REPO / "fixtures" / "fixture_cascade") == ["L:payments:999"]
    # wrong service for a real line number is also a violation
    assert diagnosis_eid_violations(_diag(evidence=[{"eid": "L:payments:10", "claim": "x"}]),
                                    REPO / "fixtures" / "fixture_cascade") == ["L:payments:10"]


def test_diagnosis_validator_catches_violations():
    h = _diag()["hypotheses"][0]
    msgs = "\n".join(validate_diagnosis(_diag(hypotheses=[h] * 4)))
    assert "at most 3 hypotheses" in msgs
    no_aen = _diag(); del no_aen["additional_evidence_needed"]
    assert "additional_evidence_needed" in "\n".join(validate_diagnosis(no_aen))
    cases = [
        (_diag(extra_field=1), "unexpected keys"),
        (_diag(abstain="no"), "abstain must be true/false"),
        (_diag(abstain=True), "needs a non-empty abstain_reason"),
        (_diag(root_cause_component=None), "abstain=false needs root_cause_component"),
        (_diag(mechanism="pool_exhausted"), "abstain=false needs mechanism"),
        (_diag(confidence=1.5), "confidence must be"),
        (_diag(affected_components=["billing"]), "affected_components"),
        (_diag(hypotheses=[{**h, "supporting_eids": ["payments:41"]}]), "malformed eids"),
        (_diag(evidence=[{"eid": "L:orders:0", "claim": "x"}]), "malformed eid"),
        (_diag(additional_evidence_needed="more logs"), "additional_evidence_needed must be a list"),
        (_diag(proposed_action={"description": "x", "dry_run_command": "y", "requires_approval": False}), "requires_approval must be true"),
        (_diag(usage={"model": "m", "calls": -1, "input_tokens": 0, "output_tokens": 0, "latency_s": 0}), "usage.calls"),
        (_diag(human_review={"state": "approved"}), "human_review.state"),
    ]
    for d, needle in cases:
        assert needle in "\n".join(validate_diagnosis(d)), needle


# --- fixture-specific sanity: the fixtures actually encode the story they claim

def _logs(run):
    return read_jsonl(REPO / "fixtures" / run / "telemetry" / "logs.jsonl")


def test_fixture_cascade_story():
    logs = _logs("fixture_cascade")
    errs = {s: sum(1 for r in logs if r["service"] == s and r["level"] == "ERROR") for s in SERVICES}
    sc = _load(REPO / "fixtures/fixture_cascade/scenario.json")
    assert (sc["initiating_component"], sc["mechanism"], sc["pattern"]) == ("payments", "latency_injection", "P2")
    assert sc["diagnosability"] == "diagnosable"
    assert consistent_pairs(sc) == {("payments", "latency_injection")}
    assert errs["gateway"] > errs[sc["initiating_component"]], errs  # ACCEPTANCE check-1 precondition shape
    assert max(errs, key=errs.get) == "gateway", errs
    metrics = read_jsonl(REPO / "fixtures/fixture_cascade/telemetry/metrics.jsonl")
    first_slow = min(r["ts"] for r in metrics if r["service"] == "payments" and r["name"] == "p95_latency_ms" and r["value"] > 500)
    first_timeout = min(r["ts"] for r in logs if r["service"] == "orders" and r["level"] == "ERROR")
    assert first_slow < first_timeout


def test_fixture_missing_has_no_payments_telemetry():
    run = REPO / "fixtures" / "fixture_missing" / "telemetry"
    for fname in TELEMETRY_FILES:
        assert all(r["service"] != "payments" for r in read_jsonl(run / fname)), fname
    sc = _load(REPO / "fixtures/fixture_missing/scenario.json")
    assert sc["diagnosability"] == "insufficient" and sc["pattern"] == "P8"
    assert sc["consistent_set"] == [] and sc["distinguishing_evidence"]


def test_fixture_cascade_pool_saturates_after_latency_onset():
    """CONVENTIONS: saturation rising only AFTER latency onset supports latency_injection."""
    metrics = read_jsonl(REPO / "fixtures/fixture_cascade/telemetry/metrics.jsonl")
    series = lambda name: [(r["ts"], r["value"]) for r in metrics if r["service"] == "payments" and r["name"] == name]
    lat, pool = series("p95_latency_ms"), series("pool_in_use")
    lat_onset = next(ts for ts, v in lat if v > 2 * lat[0][1])
    pool_onset = next(ts for ts, v in pool if v > pool[0][1])
    assert pool_onset > lat_onset, (lat_onset, pool_onset)


def test_null_mechanism_is_valid_for_method_r():
    d = _diag(mechanism=None, hypotheses=[], confidence=0.0)
    assert validate_diagnosis(d) == []


# ---------------------------------------------------------------- tests: diagnosable needs distinguishing eids

def _diagnosable_cases() -> list[tuple[Path, list[Path]]]:
    """(scenario file, telemetry runs whose eids it must resolve in). Fixtures use their own
    telemetry; benchmark scenarios use every benchmark/<scenario_id>-<seed> run."""
    out = []
    for f in SCENARIOS:
        sc = _load(f)
        if sc.get("diagnosability") != "diagnosable" or is_reserve_path(f):
            continue
        if f.name == "scenario.json" and f.parent in FIXTURES:
            runs = [f.parent]
        else:
            runs = [r for r in BENCH_RUNS if (m := RUN_ID_RE.match(r.name)) and m["scenario_id"] == sc.get("scenario_id")]
        out.append((f, runs))
    return out


def pytest_generate_tests(metafunc):
    """Builds the cases of test_diagnosable_distinguishing_evidence_resolves at pytest collection time only (same
    cases and ids as the former module-level parametrize), so importing this module, as the scorer does for
    validate_diagnosis, reads no scenario file (DECISIONS E36)."""
    if metafunc.function.__name__ == "test_diagnosable_distinguishing_evidence_resolves":
        metafunc.parametrize("path,runs", _diagnosable_cases(), ids=lambda x: _rel(x) if isinstance(x, Path) else "")


def test_diagnosable_distinguishing_evidence_resolves(path, runs):
    sc = _load(path)
    cited = [x for entry in sc.get("distinguishing_evidence", []) for x in eids_in_text(entry)]
    assert cited, f"{_rel(path)}: diagnosable needs distinguishing_evidence citing eids"
    if not runs:
        pytest.skip(f"{_rel(path)}: no benchmark run yet to resolve eids against")
    for run in runs:
        index = build_eid_index(run)
        missing = [x for x in cited if x not in index]
        assert not missing, f"{_rel(path)}: eids not in {_rel(run)}: {missing}"


def test_diagnosable_without_eids_is_rejected():
    sc = {"scenario_id": "S70", "split": "dev", "pattern": "P2", "initiating_component": "payments",
          "mechanism": "latency_injection", "affected_services": ["orders"], "diagnosability": "diagnosable",
          "reviewed_by": None, "consistent_set": [{"component": "payments", "mechanism": "latency_injection"}],
          "distinguishing_evidence": ["payments gets slow first"], "expected_evidence": ["x"],
          "timing": {"warmup_s": 1, "inject_at_s": 1, "duration_s": 1}, "params": {},
          "evaluator_only": {"canary": "CANARY-GT-0b0b0b"}}
    assert "cites eids inline" in "\n".join(validate_scenario(sc))
    sc["distinguishing_evidence"] = ["M:payments:p95_latency_ms:26 rises before M:payments:pool_in_use:37: latency first"]
    assert validate_scenario(sc) == []


def test_eids_in_text_extraction():
    text = "M:payments:p95_latency_ms:26 jumps (3 of M:payments:pool_size:10); S:s17 and L:payments:8, at 10:00:30."
    assert eids_in_text(text) == ["M:payments:p95_latency_ms:26", "M:payments:pool_size:10", "S:s17", "L:payments:8"]


def test_contract_example_eids_resolve_against_fixture_cascade():
    contract = (REPO / "docs" / "CONTRACT.md").read_text(encoding="utf-8")
    cited = sorted(set(eids_in_text(contract)))
    assert cited, "CONTRACT examples cite no eids"
    index = build_eid_index(REPO / "fixtures" / "fixture_cascade")
    assert [x for x in cited if x not in index] == []


# ---------------------------------------------------------------- tests: stored prompt audit (CONTRACT 2.7)

PROMPT_LOG = REPO / "results" / "prompt_log"
PROMPT_RECORD_KEYS = {"incident_id", "method", "call_index", "sha256", "text"}
# root_cause is NOT listed: the output schema shown to models contains root_cause_component.
PROMPT_FORBIDDEN_LITERALS = ["scenario.json", "scenarios/", "scenarios\\", "scenario_id", "initiating_component",
                             "diagnosability", "consistent_set", "distinguishing_evidence", "expected_evidence",
                             "reviewed_by", "evidence_sufficiency", "evaluator_only", "canary-gt", "eids_pending"]
MIN_COPIED_TEXT = 20  # shorter scenario strings are too generic to attribute to copying


def prompt_forbidden(scenarios: list[dict], run_names: set[str]) -> tuple[set[str], set[str]]:
    """(whole-token ids, case-insensitive substrings) that must never appear in a stored prompt."""
    tokens = {s["scenario_id"] for s in scenarios if isinstance(s.get("scenario_id"), str)} | set(run_names)
    subs = {x.lower() for x in PROMPT_FORBIDDEN_LITERALS}
    for s in scenarios:
        for key in ("distinguishing_evidence", "expected_evidence"):
            subs |= {x.lower() for x in s.get(key, []) if isinstance(x, str) and len(x) >= MIN_COPIED_TEXT}
        cs = s.get("consistent_set") or []
        if cs:
            for sep in ((",", ":"), (", ", ": ")):
                subs.add(json.dumps(cs, separators=sep).lower())
                subs |= {json.dumps(p, separators=sep).lower() for p in cs}
    return tokens, subs


def prompt_leakage_errors(prompt_dir: Path, scenarios: list[dict], run_names: set[str]) -> list[str]:
    tokens, subs = prompt_forbidden(scenarios, run_names)
    token_res = [(t, re.compile(rf"(?<![A-Za-z0-9]){re.escape(t)}(?![A-Za-z0-9])")) for t in sorted(tokens) if t]
    errors = []
    for f in sorted(p for p in Path(prompt_dir).rglob("*") if p.is_file()):
        where = f.relative_to(prompt_dir).as_posix()
        for t, rx in token_res:  # folder and file names must be opaque too
            if rx.search(where):
                errors.append(f"{where}: path contains {t!r}")
        if f.suffix != ".json":
            errors.append(f"{where}: prompt records must be .json files (CONTRACT 2.7)")
            continue
        try:
            rec = _load(f)
        except (json.JSONDecodeError, UnicodeDecodeError):
            errors.append(f"{where}: not valid JSON"); continue
        if not isinstance(rec, dict) or set(rec) != PROMPT_RECORD_KEYS or not isinstance(rec.get("text"), str):
            errors.append(f"{where}: record must have exactly {sorted(PROMPT_RECORD_KEYS)} with text a string"); continue
        if hashlib.sha256(rec["text"].encode("utf-8")).hexdigest() != rec["sha256"]:
            errors.append(f"{where}: sha256 does not match text")
        blob = "\n".join(str(rec[k]) for k in ("incident_id", "method", "text"))  # raw text, not JSON-escaped
        low = blob.lower()
        for t, rx in token_res:
            if rx.search(blob):
                errors.append(f"{where}: contains id {t!r}")
        for s in sorted(subs):
            if s in low:
                errors.append(f"{where}: contains forbidden text {s[:60]!r}")
    return errors


def _all_run_names() -> set[str]:
    return {p.name for p in FIXTURES + GEN_RUNS}


def test_stored_prompts_do_not_leak():
    if not PROMPT_LOG.is_dir() or not any(p.is_file() for p in PROMPT_LOG.rglob("*")):
        pytest.skip("results/prompt_log/ has no stored prompts yet")
    errs = prompt_leakage_errors(PROMPT_LOG, [_load(f) for f in SCENARIOS], _all_run_names())
    assert not errs, "\n".join(errs[:50])


def _prompt_record(text, incident="inc-3f9a", method="C", call=0):
    return {"incident_id": incident, "method": method, "call_index": call,
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(), "text": text}


def test_prompt_audit_allows_schema_enum_and_catches_leaks(tmp_path):
    log = tmp_path / "prompt_log"
    sc = _load(REPO / "fixtures/fixture_cascade/scenario.json")
    runs = {"fixture_cascade", "S01-7"}
    ok_text = ('Diagnose incident inc-3f9a. Telemetry lines: {"service":"payments","name":"p95_latency_ms"}. '
               'mechanism must be one of process_crash, latency_injection, error_injection, bad_config_value, '
               'resource_exhaustion. Output root_cause_component and hypotheses [{"component":...,"mechanism":...}].')
    (log / "inc-3f9a").mkdir(parents=True)
    (log / "inc-3f9a" / "C-0.json").write_text(json.dumps(_prompt_record(ok_text)), encoding="utf-8")
    assert prompt_leakage_errors(log, [sc], runs) == []

    bad = {
        "C-1.json": _prompt_record("incident FX01 from /tmp/fixture_cascade/telemetry"),
        "C-2.json": _prompt_record("read runs/S01-7/telemetry/logs.jsonl and scenarios/S01.json"),
        "C-3.json": _prompt_record("hint: " + sc["distinguishing_evidence"][0]),
        "C-4.json": _prompt_record("candidates " + json.dumps(sc["consistent_set"])),
        "C-5.json": _prompt_record("diagnosability: diagnosable"),
        "C-6.json": {**_prompt_record("fine"), "sha256": "0" * 64},
    }
    for name, rec in bad.items():
        (log / "inc-3f9a" / name).write_text(json.dumps(rec), encoding="utf-8")
    (log / "inc-3f9a" / "notes.txt").write_text("x", encoding="utf-8")
    (log / "S01-7").mkdir()
    (log / "S01-7" / "B-0.json").write_text(json.dumps(_prompt_record("ok", incident="inc-1")), encoding="utf-8")
    msgs = "\n".join(prompt_leakage_errors(log, [sc], runs))
    for needle in ("C-1.json: contains id 'FX01'", "C-1.json: contains id 'fixture_cascade'",
                   "C-2.json: contains id 'S01-7'", "C-2.json: contains forbidden text 'scenarios/'",
                   "C-3.json: contains forbidden text", "C-4.json: contains forbidden text",
                   "C-5.json: contains forbidden text 'diagnosability'", "C-6.json: sha256 does not match",
                   "notes.txt: prompt records must be .json", "S01-7/B-0.json: path contains 'S01-7'"):
        assert needle in msgs, needle


# ---------------------------------------------------------------- tests: canary + file-level isolation (CONTRACT 2.7)

SCAN_PRUNE_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache"}
SCENARIO_REF_RE = re.compile(r"""scenarios[/\\]|["']scenarios["']|scenario\.json""")
TEXT_SUFFIXES = {".py", ".js", ".ts", ".html", ".json", ".jsonl", ".toml", ".yaml", ".yml", ".cfg", ".ini",
                 ".txt", ".md", ".ps1", ".sh", ".sql"}


def scenario_canaries() -> dict[str, str]:
    """canary -> scenario file (relative path), for every scenario and fixture scenario file."""
    out = {}
    for f in SCENARIOS:
        eo = _load(f).get("evaluator_only")
        if isinstance(eo, dict) and isinstance(eo.get("canary"), str):
            out[eo["canary"]] = _rel(f)
    return out


def _canary_allowed(rel: str) -> bool:
    parts = rel.split("/")
    return (parts[0] == "scenarios"
            or (parts[0] == "fixtures" and len(parts) == 3 and parts[2] == "scenario.json")
            or rel.startswith("eval/audit/"))


def _walk_files(root: Path):
    import os
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SCAN_PRUNE_DIRS]
        for name in filenames:
            yield Path(dirpath) / name


def canary_leaks(root: Path, canaries: dict[str, str]) -> list[str]:
    """Every file under root (git-ignored ones too) except scenario files and eval/audit/ must be canary-free."""
    needles = [(c.encode("utf-8"), src) for c, src in canaries.items()]
    errors = []
    for f in _walk_files(root):
        rel = f.relative_to(root).as_posix()
        if _canary_allowed(rel):
            continue
        try:
            data = f.read_bytes()
        except OSError as ex:
            errors.append(f"{rel}: unreadable ({ex})"); continue
        for c, src in needles:
            if c in data:
                errors.append(f"{rel}: contains the canary of {src}")
    return errors


def scenario_reference_errors(root: Path) -> list[str]:
    """pipeline/ and baseline code must never reference scenarios/ or scenario files."""
    errors = []
    for f in _walk_files(root):
        rel = f.relative_to(root).as_posix()
        top = rel.split("/")[0]
        if top in ("tests", "docs", "scenarios", "fixtures", "benchmark", "runs", "results"):
            continue
        in_scope = top == "pipeline" or any("baseline" in part.lower() for part in rel.split("/"))
        if not in_scope or f.suffix.lower() not in TEXT_SUFFIXES:
            continue
        for n, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
            m = SCENARIO_REF_RE.search(line)
            if m:
                errors.append(f"{rel}:{n}: references {m.group()!r} (only the scorer may read scenario files)")
    return errors


def result_client_errors(results_dir: Path) -> list[str]:
    """Every runner result file (a JSON object holding a 'diagnosis') records which client produced it."""
    errors = []
    if not results_dir.is_dir():
        return errors
    for f in sorted(results_dir.rglob("*.json")):
        rel = f.relative_to(results_dir).as_posix()
        if rel.startswith("prompt_log/"):
            continue
        try:
            rec = _load(f)
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if isinstance(rec, dict) and "diagnosis" in rec and rec.get("client") not in ("gemini", "mock"):
            errors.append(f"results/{rel}: result file must record \"client\": \"gemini\" or \"mock\"")
    return errors


def test_every_scenario_has_a_unique_canary():
    found = [(_load(f).get("evaluator_only") or {}).get("canary") for f in SCENARIOS]
    assert all(isinstance(c, str) and CANARY_RE.match(c) for c in found), found
    assert len(set(found)) == len(found), "canaries must be unique per scenario file"


def test_no_canary_outside_scenario_files():
    canaries = scenario_canaries()
    assert canaries, "no canaries found in scenario files"
    errs = canary_leaks(REPO, canaries)
    assert not errs, "\n".join(errs[:50])


def test_pipeline_and_baselines_never_reference_scenarios():
    errs = scenario_reference_errors(REPO)
    assert not errs, "\n".join(errs)


def test_result_files_record_client():
    errs = result_client_errors(REPO / "results")
    assert not errs, "\n".join(errs)


def test_canary_scan_catches_leaks(tmp_path):
    c = "CANARY-GT-abc123"
    files = {
        "scenarios/S01.json": '{"evaluator_only":{"canary":"%s"}}' % c,          # allowed
        "fixtures/fx/scenario.json": c,                                           # allowed
        "eval/audit/canary_check.txt": c,                                         # allowed
        "results/prompt_log/inc-1/C-0.json": "...%s..." % c,                      # stored prompt
        "results/outputs/inc-1.json": c,                                          # model output
        ".pipeline/cache/ab12.json": c,                                           # response cache
        "logs/run.log": c,                                                        # log
        "results/metrics.json": "clean",
    }
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    msgs = canary_leaks(tmp_path, {c: "scenarios/S01.json"})
    leaked = sorted(m.split(":")[0] for m in msgs)
    assert leaked == [".pipeline/cache/ab12.json", "logs/run.log", "results/outputs/inc-1.json",
                      "results/prompt_log/inc-1/C-0.json"], msgs


def test_telemetry_with_canary_is_caught(tmp_path):
    run = _telemetry(tmp_path, logs=_log("debug CANARY-GT-abc123"))
    assert "'canary-gt'" in "\n".join(leakage_errors(run, set()))


def test_scenario_validator_requires_canary():
    sc = _scenario()
    del sc["evaluator_only"]
    assert "missing field 'evaluator_only'" in "\n".join(validate_scenario(sc))
    assert "evaluator_only.canary must match" in "\n".join(validate_scenario(_scenario(evaluator_only={"canary": "secret"})))


def test_static_scan_catches_scenario_references(tmp_path):
    files = {
        "pipeline/ok.py": 'TOPOLOGY = "docs/topology.json"\n',
        "pipeline/bad1.py": 'p = REPO / "scenarios" / "S01.json"\n',
        "pipeline/sub/bad2.py": 'open("fixtures/x/scenario.json")\n',
        "eval/baselines/b.py": 'glob("scenarios/*.json")\n',
        "eval/scorer.py": 'glob("scenarios/*.json")\n',          # the scorer may read them
        "tests/t.py": 'open("scenarios/S01.json")\n',            # tests are out of scope
    }
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    hits = sorted(m.split(":")[0] for m in scenario_reference_errors(tmp_path))
    assert hits == ["eval/baselines/b.py", "pipeline/bad1.py", "pipeline/sub/bad2.py"], hits


def test_result_client_check_catches_missing_client(tmp_path):
    (tmp_path / "prompt_log").mkdir()
    (tmp_path / "prompt_log" / "x.json").write_text('{"diagnosis": {}}', encoding="utf-8")   # prompt log: ignored
    (tmp_path / "ok.json").write_text('{"client": "gemini", "diagnosis": {}}', encoding="utf-8")
    (tmp_path / "mock.json").write_text('{"client": "mock", "diagnosis": {}}', encoding="utf-8")
    (tmp_path / "bad.json").write_text('{"diagnosis": {}}', encoding="utf-8")
    (tmp_path / "bad2.json").write_text('{"client": "real", "diagnosis": {}}', encoding="utf-8")
    msgs = "\n".join(result_client_errors(tmp_path))
    assert "results/bad.json" in msgs and "results/bad2.json" in msgs
    assert "ok.json" not in msgs and "mock.json" not in msgs and "prompt_log" not in msgs


# ---------------------------------------------------------------- tests: one seed, resource metrics, doc consistency

RESOURCE_METRICS = ("cpu_pct", "mem_mb")


def duplicate_seed_errors(run_dirs: list[Path]) -> list[str]:
    """benchmark/ holds exactly one seed per scenario (CONTRACT 2.1, CONVENTIONS)."""
    seen: dict[str, str] = {}
    errors = []
    for r in run_dirs:
        m = RUN_ID_RE.match(r.name)
        if not m:
            continue
        sid = m["scenario_id"]
        if sid in seen:
            errors.append(f"{r.name}: scenario {sid!r} already has benchmark run {seen[sid]!r}; one seed per scenario")
        else:
            seen[sid] = r.name
    return errors


def resource_metric_errors(run_dir: Path) -> list[str]:
    """Every service that emits any telemetry in the run also emits cpu_pct and mem_mb."""
    tdir = Path(run_dir) / "telemetry"
    present = set()
    for fname in TELEMETRY_FILES:
        if (tdir / fname).is_file():
            present |= {r.get("service") for r in read_jsonl(tdir / fname)}
    have = {(r.get("service"), r.get("name")) for r in read_jsonl(tdir / "metrics.jsonl")} if (tdir / "metrics.jsonl").is_file() else set()
    return [f"{Path(run_dir).name}: service {s!r} has no {m} metric"
            for s in sorted(x for x in present if x) for m in RESOURCE_METRICS if (s, m) not in have]


def test_benchmark_has_one_seed_per_scenario():
    errs = duplicate_seed_errors(BENCH_RUNS)
    assert not errs, "\n".join(errs)


@pytest.mark.parametrize("run_dir", BENCH_RUNS, ids=_rel)
def test_benchmark_run_emits_cpu_and_memory_per_service(run_dir):
    errs = resource_metric_errors(run_dir)
    assert not errs, "\n".join(errs)


def test_one_seed_and_resource_checks_catch_violations(tmp_path):
    assert duplicate_seed_errors([tmp_path / "S01-7", tmp_path / "S02-7"]) == []
    assert "one seed per scenario" in "\n".join(duplicate_seed_errors([tmp_path / "S01-7", tmp_path / "S01-8"]))
    m = lambda svc, name: f'{{"ts":"2026-01-01T10:00:00Z","service":"{svc}","name":"{name}","value":1.0}}\n'
    good = _telemetry(tmp_path / "S01-7", logs=_log("ok"), metrics=m("payments", "cpu_pct") + m("payments", "mem_mb"))
    assert resource_metric_errors(good) == []
    bad = _telemetry(tmp_path / "S02-7", logs=_log("ok"), metrics=m("payments", "cpu_pct") + m("db", "p95_latency_ms"))
    msgs = "\n".join(resource_metric_errors(bad))
    assert "'payments' has no mem_mb" in msgs and "'db' has no cpu_pct" in msgs and "'db' has no mem_mb" in msgs


def test_ambiguous_hypothesis_rule_is_consistent_across_docs():
    rule = "2 to 3 distinct hypotheses, all inside the scenario's consistent_set"
    for doc in ("CONVENTIONS.md", "ACCEPTANCE.md"):
        text = (REPO / "docs" / doc).read_text(encoding="utf-8")
        assert rule in text, doc
        assert "at most 3 ranked hypotheses" not in text, doc
    assert "at least 2 and at most 3 hypotheses" in (REPO / "docs" / "SCORING_SPEC.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------- tests: split composition (CONVENTIONS)

SPLIT_MINIMUMS = {"dev": {"diagnosable": 1, "insufficient": 1, "ambiguous": 1},
                  "test": {"insufficient": 2, "ambiguous": 2}}
_GROUND_TRUTH_KEYS = ("pattern", "initiating_component", "mechanism", "affected_services", "params", "timing")


def _benchmark_scenarios(root: Path = REPO) -> list[dict]:
    """Benchmark scenarios: scenarios/*.json with split dev/test. scenarios/reserve/ is excluded
    (spec-only), so reserve scenarios never count in the composition checks or the 70% rule."""
    d = Path(root) / "scenarios"
    found = [_load(p) for p in sorted(d.glob("*.json")) if not is_reserve_path(p, root)] if d.is_dir() else []
    return [s for s in found if s.get("split") in BENCHMARK_SPLITS]


def split_composition_errors(scenarios: list[dict], split: str) -> list[str]:
    counts: dict[str, int] = {}
    for s in scenarios:
        if s.get("split") == split:
            counts[s.get("diagnosability")] = counts.get(s.get("diagnosability"), 0) + 1
    return [f"{split} split has {counts.get(cls, 0)} {cls} scenario(s); needs at least {n}"
            for cls, n in SPLIT_MINIMUMS[split].items() if counts.get(cls, 0) < n]


def cross_split_duplicates(scenarios: list[dict]) -> list[str]:
    """No scenario may be in both splits: a dev and a test scenario must not share the same ground truth."""
    key = lambda s: json.dumps({k: s.get(k) for k in _GROUND_TRUTH_KEYS}, sort_keys=True)
    dev = {key(s): s.get("scenario_id") for s in scenarios if s.get("split") == "dev"}
    return [f"{s.get('scenario_id')} (test) duplicates {dev[key(s)]} (dev)"
            for s in scenarios if s.get("split") == "test" and key(s) in dev]


def _gate_split_minimums():
    n = len(_benchmark_scenarios())
    if n < MIX_CHECK_MIN_SCENARIOS:
        pytest.skip(f"only {n} benchmark scenarios; split minimums are enforced from {MIX_CHECK_MIN_SCENARIOS} "
                    f"so scenarios can be added incrementally")


def test_dev_split_has_insufficient_and_ambiguous():
    _gate_split_minimums()
    errs = split_composition_errors(_benchmark_scenarios(), "dev")
    assert not errs, "\n".join(errs)


def test_test_split_has_its_own_insufficient_and_ambiguous():
    _gate_split_minimums()
    errs = split_composition_errors(_benchmark_scenarios(), "test")
    assert not errs, "\n".join(errs)


def test_no_scenario_in_both_splits():
    errs = cross_split_duplicates(_benchmark_scenarios())
    assert not errs, "\n".join(errs)


def test_split_composition_checks_catch_violations():
    sc = lambda sid, split, cls, comp="payments", mech="latency_injection": {
        "scenario_id": sid, "split": split, "diagnosability": cls, "pattern": "P2" if split == "dev" else "P8",
        "initiating_component": comp, "mechanism": mech, "affected_services": [], "params": {}, "timing": {}}
    only_diag = [sc("S01", "dev", "diagnosable"), sc("S02", "test", "diagnosable")]
    dev_msgs = "\n".join(split_composition_errors(only_diag, "dev"))
    assert "0 insufficient" in dev_msgs and "0 ambiguous" in dev_msgs
    test_msgs = "\n".join(split_composition_errors(only_diag + [sc("S03", "test", "insufficient")], "test"))
    assert "1 insufficient" in test_msgs and "needs at least 2" in test_msgs
    full = [sc("S01", "dev", "diagnosable"), sc("S02", "dev", "insufficient"), sc("S03", "dev", "ambiguous"),
            sc("S04", "test", "insufficient"), sc("S05", "test", "insufficient"),
            sc("S06", "test", "ambiguous"), sc("S07", "test", "ambiguous")]
    assert split_composition_errors(full, "dev") == [] and split_composition_errors(full, "test") == []
    copy = {**sc("S01", "dev", "diagnosable"), "pattern": "P2"}
    dupe = [sc("S01", "dev", "diagnosable"), {**copy, "scenario_id": "S99", "split": "test"}]
    assert cross_split_duplicates(dupe) == ["S99 (test) duplicates S01 (dev)"]
    assert cross_split_duplicates(full) == []


# ---------------------------------------------------------------- tests: reserve scenarios (spec-only)

def reserve_ids(root: Path = REPO) -> set[str]:
    d = Path(root) / "scenarios" / "reserve"
    return {_load(p).get("scenario_id") for p in sorted(d.rglob("*.json"))} if d.is_dir() else set()


def reserve_run_errors(ids: set[str], run_dirs: list[Path]) -> list[str]:
    """A reserve scenario has no telemetry yet: no runs/ folder and no benchmark/ entry for its id."""
    errors = []
    for r in run_dirs:
        m = RUN_ID_RE.match(r.name)
        if m and m["scenario_id"] in ids:
            errors.append(f"{r.parent.name}/{r.name}: reserve scenario {m['scenario_id']!r} must have no telemetry, "
                          f"run folder or benchmark entry before it is activated")
    return errors


def test_reserve_scenarios_have_no_telemetry():
    errs = reserve_run_errors(reserve_ids(), GEN_RUNS)
    assert not errs, "\n".join(errs)


def _reserve_doc(**over):
    # A purely synthetic reserve-shaped document for the reserve-rule tests (DECISIONS E39). Its values are made up
    # for this test only and do not come from any scenario file.
    sc = {"scenario_id": "SYN90", "split": "test", "pattern": "P9", "initiating_component": "orders",
          "mechanism": "bad_config_value", "affected_services": ["gateway"],
          "diagnosability": "diagnosable", "reviewed_by": None,
          "consistent_set": [{"component": "orders", "mechanism": "bad_config_value"}],
          "distinguishing_evidence": ["synthetic test text: placeholder distinguishing evidence"],
          "expected_evidence": ["synthetic test text: placeholder expected evidence"],
          "timing": {"warmup_s": 7, "inject_at_s": 11, "duration_s": 13}, "params": {"synthetic_value": 42},
          "evaluator_only": {"canary": "CANARY-GT-abcdef"}, "reserve": True, "eids_pending": True}
    sc.update(over)
    return sc


def test_reserve_scenario_rules():
    # spec-only: prose distinguishing_evidence without eids passes (a normal diagnosable scenario would fail)
    assert validate_scenario(_reserve_doc(), reserve=True) == []
    assert "cites eids inline" in "\n".join(validate_scenario(_reserve_doc(reserve=False, eids_pending=False)))
    cases = [
        ({"reserve": False}, "marker \"reserve\": true"),
        ({"eids_pending": False}, "\"eids_pending\": true"),
        ({"distinguishing_evidence": []}, "needs distinguishing_evidence as prose"),
        ({"distinguishing_evidence": ["  "]}, "needs distinguishing_evidence as prose"),
        ({"evaluator_only": {}}, "evaluator_only.canary must match"),
    ]
    for over, needle in cases:
        msgs = "\n".join(validate_scenario(_reserve_doc(**over), reserve=True))
        assert needle in msgs, (over, msgs)
    doc = _reserve_doc(); del doc["reserve"]; del doc["eids_pending"]
    assert "marker" in "\n".join(validate_scenario(doc, reserve=True))
    # the reserve flags are not allowed outside scenarios/reserve/
    msgs = "\n".join(validate_scenario(_reserve_doc(distinguishing_evidence=["M:orders:error_rate:5 changes first (synthetic)"])))
    assert "only allowed for files under scenarios/reserve/" in msgs and "only allowed for reserve scenarios" in msgs


def test_reserve_location_runs_and_exclusion(tmp_path):
    (tmp_path / "scenarios" / "reserve").mkdir(parents=True)
    (tmp_path / "scenarios" / "S01.json").write_text(json.dumps({"scenario_id": "S01", "split": "dev"}), encoding="utf-8")
    (tmp_path / "scenarios" / "reserve" / "SYN90.json").write_text(json.dumps(_reserve_doc()), encoding="utf-8")
    assert is_reserve_path(tmp_path / "scenarios" / "reserve" / "SYN90.json", tmp_path)
    assert not is_reserve_path(tmp_path / "scenarios" / "S01.json", tmp_path)
    # excluded from the dev/test composition checks and the 70% rule (both use _benchmark_scenarios)
    assert [s["scenario_id"] for s in _benchmark_scenarios(tmp_path)] == ["S01"]
    ids = reserve_ids(tmp_path)
    assert ids == {"SYN90"}
    runs = [tmp_path / "runs" / "S01-7", tmp_path / "runs" / "SYN90-7", tmp_path / "benchmark" / "SYN90-7"]
    msgs = reserve_run_errors(ids, runs)
    assert len(msgs) == 2 and msgs[0].startswith("runs/SYN90-7") and msgs[1].startswith("benchmark/SYN90-7")


# ---------------------------------------------------------------- CLI

def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    if argv[0] == "diagnosis":
        if len(argv) < 2:
            print(__doc__); return 2
        d = _load(Path(argv[1]))
        errs = validate_diagnosis(d, argv[1])
        if len(argv) > 2 and not errs:
            errs += [f"unresolved eid: {x}" for x in diagnosis_eid_violations(d, Path(argv[2]))]
        print("\n".join(errs) if errs else f"OK: {argv[1]}")
        return 1 if errs else 0
    run_dir = Path(argv[0])
    errs = validate_run(run_dir)
    _, forbidden = run_identity(run_dir)
    forbidden |= _all_scenario_ids()
    if len(argv) > 1:
        sc = _load(Path(argv[1]))
        errs += validate_scenario(sc, argv[1])
        if isinstance(sc.get("scenario_id"), str):
            forbidden.add(sc["scenario_id"])
    errs += leakage_errors(run_dir, forbidden)
    print("\n".join(errs) if errs else f"OK: {run_dir}")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))


def test_results_reading_rule_is_dated_and_referenced():
    rule = (REPO / "docs" / "RESULTS_READING_RULE.md").read_text(encoding="utf-8")
    assert re.search(r"Fixed on \d{4}-\d{2}-\d{2}", rule), "the reading rule must be dated"
    for needle in ("McNemar", "superiority was not established on this small benchmark", "(only-C − only-B) / n"):
        assert needle in rule, needle
    assert "docs/RESULTS_READING_RULE.md" in (REPO / "docs" / "CONVENTIONS.md").read_text(encoding="utf-8")


# Independent reviewer's frozen dev blind audit, stored byte-for-byte as received (DECISIONS #79). Never edited:
# comparison to truth and adjudication go in a NEW, separately saved report.
FROZEN_AUDIT_SHA256 = {
    "docs/audit/dev_blind_predictions_FROZEN.json": "a0099ac923d7afca4f442df2277dfd603c0dd8cf1a5b713a8cb36cbaea962575",
    "docs/audit/dev_blind_audit_REPORT.md": "d8ee0be842659f5e189d5210078b31083513c00b6c313c99c4c9d6117eed6c64",
    # The reviewer's later dev reports (DECISIONS #80): truth comparison and model fairness.
    "docs/audit/codered_dev_truth_comparison_REPORT.md": "a51c2cd3e8dfd6fe042d5fa8b88cd470ba31a54f68fe37c67c967bd0068724c7",
    "docs/audit/codered_dev_model_fairness_REPORT.md": "b517302b457819f326860861aa8c3aaee3f3d3d8eb548db4ef0faec40f9704d8",
}


def test_every_audit_file_is_pinned():
    present = {p.relative_to(REPO).as_posix() for p in (REPO / "docs" / "audit").rglob("*") if p.is_file()}
    assert present == set(FROZEN_AUDIT_SHA256), \
        f"docs/audit/ must hold exactly the pinned files; unpinned: {sorted(present - set(FROZEN_AUDIT_SHA256))}, " \
        f"missing: {sorted(set(FROZEN_AUDIT_SHA256) - present)}"


def test_frozen_dev_blind_audit_is_unchanged():
    for rel, want in FROZEN_AUDIT_SHA256.items():
        got = hashlib.sha256((REPO / rel).read_bytes()).hexdigest()
        assert got == want, f"{rel} changed (sha256 {got}); frozen audit records must never be edited"
    rec = json.loads((REPO / "docs/audit/dev_blind_predictions_FROZEN.json").read_bytes())
    assert rec["frozen_at_utc"] == "2026-11-27T06:56:33+00:00"
    assert rec["source_archive_sha256"] == "35c14bab140ecea4bec3357c1b11ddca2df83a7823d35d6620bc7d6c6e7e32a8"
    assert rec["audit_status"].startswith("FROZEN")


# SHA-256 of the reading rule as fixed in ae02818 (sections 1-8). Later additions are appended as dated sections.
RULE_SECTIONS_1_8_SHA256 = "3770f4e90a15b81fa885c4e298866f62a563a65f97e3a5bdb04149dc57965d7d"


def test_results_reading_rule_original_text_unchanged_and_addendum_present():
    raw = (REPO / "docs" / "RESULTS_READING_RULE.md").read_bytes()
    marker = b"\n## 9. Addendum"
    assert marker in raw, "the 2026-11-27 addendum (section 9) is missing"
    prefix = raw[: raw.index(marker)]
    assert hashlib.sha256(prefix).hexdigest() == RULE_SECTIONS_1_8_SHA256, \
        "sections 1-8 of the reading rule changed; they are fixed (ae02818) and may only be extended by dated sections"
    addendum = raw[raw.index(marker):].decode("utf-8")
    assert "2026-11-27" in addendum and "pre-freeze" in addendum
    for needle in ("B+", "headline comparison remains B vs C", "equal prominence", "strongest baseline",
                   "original denominator", "audited denominator", "before the test audit pack is opened",
                   "A valid but difficult scenario stays", "never from method outputs",
                   "never adjusted to preserve significance", "only scenario ids and defect categories".capitalize()):
        assert needle in addendum, needle
