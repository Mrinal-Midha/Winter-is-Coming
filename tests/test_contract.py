"""Contract + leakage checks for run folders and scenario files (docs/CONTRACT.md).

Run all checks:      python -m pytest tests -q
Check one run ad hoc: python tests/test_contract.py <run_dir> [<scenario.json>]

Discovered automatically:
  fixtures/<run_id>/telemetry/*.jsonl + fixtures/<run_id>/scenario.json
  runs/<run_id>/telemetry/*.jsonl      (git-ignored, validated when present)
  scenarios/*.json
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]

SERVICES = {"gateway", "orders", "payments", "inventory", "db"}
MECHANISMS = {"process_crash", "latency_injection", "error_injection", "bad_config_value", "resource_exhaustion"}
METRIC_NAMES = {"request_rate", "error_rate", "p95_latency_ms", "cpu_pct", "mem_mb", "pool_in_use", "pool_size"}
SPAN_STATUS = {"ok", "error", "timeout"}
LOG_LEVELS = {"DEBUG", "INFO", "WARN", "WARNING", "ERROR", "CRITICAL"}
SPLITS = {"dev", "test"}
DEV_PATTERNS = {"P1", "P2", "P3", "P4"}
TEST_PATTERNS = {"P5", "P6", "P7", "P8", "P9"}
SUFFICIENCY = {"sufficient", "insufficient", "conflicting"}
TELEMETRY_FILES = ("logs.jsonl", "metrics.jsonl", "spans.jsonl")

# Ground-truth vocabulary that must never appear in telemetry.
FORBIDDEN_WORDS = ["inject"] + sorted(MECHANISMS)
FORBIDDEN_KEYS = ["scenario_id", "initiating_component", "root_cause", "evidence_sufficiency", "expected_evidence"]
PATTERN_ID_RE = re.compile(r"\bP[1-9]\b")

EID_RE = re.compile(
    r"^(?:L:(?P<l_svc>[a-z][a-z0-9_-]*):(?P<l_n>[1-9]\d*)"
    r"|M:(?P<m_svc>[a-z][a-z0-9_-]*):(?P<m_name>[a-z0-9_]+):(?P<m_n>[1-9]\d*)"
    r"|S:(?P<s_id>[A-Za-z0-9_.-]+))$"
)

SCENARIO_FIELDS = {
    "scenario_id": str, "split": str, "pattern": str, "initiating_component": str, "mechanism": str,
    "affected_services": list, "evidence_sufficiency": str, "expected_evidence": list,
    "timing": dict, "params": dict,
}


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


def validate_log(rec, where) -> list[str]:
    e = []
    _require(e, where, rec, ["ts", "service", "level", "msg", "trace_id", "request_id", "extra"])
    if e:
        return e
    if not _is_ts(rec["ts"]): e.append(f"{where}: bad ts {rec['ts']!r}")
    if rec["service"] not in SERVICES: e.append(f"{where}: unknown service {rec['service']!r}")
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
    if rec["service"] not in SERVICES: e.append(f"{where}: unknown service {rec['service']!r}")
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
    if rec["parent_span_id"] is not None and not isinstance(rec["parent_span_id"], str):
        e.append(f"{where}: parent_span_id must be string or null")
    if rec["service"] not in SERVICES: e.append(f"{where}: unknown service {rec['service']!r}")
    if not _is_ts(rec["start_ts"]): e.append(f"{where}: bad start_ts {rec['start_ts']!r}")
    if not _is_num(rec["duration_ms"]) or rec["duration_ms"] < 0: e.append(f"{where}: duration_ms must be a number >= 0")
    if rec["status"] not in SPAN_STATUS: e.append(f"{where}: bad status {rec['status']!r}")
    if isinstance(rec["span_id"], str) and not EID_RE.match(f"S:{rec['span_id']}"):
        e.append(f"{where}: span_id {rec['span_id']!r} cannot form a valid eid")
    return e


VALIDATORS = {"logs.jsonl": validate_log, "metrics.jsonl": validate_metric, "spans.jsonl": validate_span}


def validate_run(run_dir: Path) -> list[str]:
    """Return a list of contract violations for runs/<run_id>/ (empty = valid)."""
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


def validate_scenario(sc: dict, where: str = "scenario") -> list[str]:
    """Return a list of contract violations for a scenario (ground truth) dict."""
    e = []
    for f, typ in SCENARIO_FIELDS.items():
        if f not in sc:
            e.append(f"{where}: missing field '{f}'")
        elif not isinstance(sc[f], typ):
            e.append(f"{where}: '{f}' must be {typ.__name__}")
    if e:
        return e
    if sc["split"] not in SPLITS: e.append(f"{where}: split must be one of {sorted(SPLITS)}")
    if sc["pattern"] not in DEV_PATTERNS | TEST_PATTERNS: e.append(f"{where}: unknown pattern {sc['pattern']!r}")
    if sc["pattern"] in DEV_PATTERNS and sc["split"] != "dev": e.append(f"{where}: {sc['pattern']} is a dev pattern, split must be 'dev'")
    if sc["pattern"] in TEST_PATTERNS and sc["split"] != "test": e.append(f"{where}: {sc['pattern']} is a held-out pattern, split must be 'test'")
    if sc["initiating_component"] not in SERVICES: e.append(f"{where}: unknown initiating_component {sc['initiating_component']!r}")
    if sc["mechanism"] not in MECHANISMS: e.append(f"{where}: mechanism must be one of {sorted(MECHANISMS)}")
    if not all(s in SERVICES for s in sc["affected_services"]): e.append(f"{where}: affected_services has unknown service")
    if sc["initiating_component"] in sc["affected_services"]: e.append(f"{where}: root cause must not be listed in affected_services")
    if len(set(sc["affected_services"])) != len(sc["affected_services"]): e.append(f"{where}: duplicate affected_services")
    if sc["evidence_sufficiency"] not in SUFFICIENCY: e.append(f"{where}: evidence_sufficiency must be one of {sorted(SUFFICIENCY)}")
    if sc["pattern"] == "P8" and sc["evidence_sufficiency"] != "insufficient": e.append(f"{where}: P8 must be 'insufficient'")
    if sc["pattern"] == "P9" and sc["evidence_sufficiency"] != "conflicting": e.append(f"{where}: P9 must be 'conflicting'")
    if not sc["expected_evidence"] or not all(isinstance(x, str) for x in sc["expected_evidence"]):
        e.append(f"{where}: expected_evidence must be a non-empty list of strings")
    for k in ("warmup_s", "inject_at_s", "duration_s"):
        if not _is_num(sc["timing"].get(k)) or sc["timing"][k] < 0:
            e.append(f"{where}: timing.{k} must be a number >= 0")
    return e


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


def leakage_errors(run_dir: Path, scenario_ids: set[str]) -> list[str]:
    """Telemetry must not contain scenario ids, 'inject', mechanism names, or other ground-truth labels."""
    errors = []
    id_res = [(sid, re.compile(rf"(?<![A-Za-z0-9]){re.escape(sid)}(?![A-Za-z0-9])")) for sid in scenario_ids]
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
            if PATTERN_ID_RE.search(line):
                errors.append(f"{path}:{n}: contains a pattern id ({PATTERN_ID_RE.search(line).group()})")
            for sid, rx in id_res:
                if rx.search(line):
                    errors.append(f"{path}:{n}: contains scenario id {sid!r}")
    return errors


# ---------------------------------------------------------------- discovery

def _run_dirs() -> list[Path]:
    out = []
    for parent in (REPO / "fixtures", REPO / "runs"):
        if parent.is_dir():
            out += sorted(p for p in parent.iterdir() if (p / "telemetry").is_dir())
    return out


def _scenario_files() -> list[Path]:
    files = sorted((REPO / "scenarios").glob("*.json")) if (REPO / "scenarios").is_dir() else []
    files += sorted(p / "scenario.json" for p in (REPO / "fixtures").iterdir() if (p / "scenario.json").is_file())
    return files


def _all_scenario_ids() -> set[str]:
    ids = set()
    for f in _scenario_files():
        try:
            sid = json.loads(f.read_text(encoding="utf-8")).get("scenario_id")
        except (json.JSONDecodeError, AttributeError):
            continue
        if isinstance(sid, str) and sid:
            ids.add(sid)
    return ids


RUNS = _run_dirs()
SCENARIOS = _scenario_files()
_rel = lambda p: p.relative_to(REPO).as_posix()


# ---------------------------------------------------------------- tests

def test_fixtures_present():
    assert (REPO / "fixtures" / "fixture_cascade").is_dir()
    assert (REPO / "fixtures" / "fixture_missing").is_dir()


@pytest.mark.parametrize("run_dir", RUNS, ids=_rel)
def test_run_matches_contract(run_dir):
    errs = validate_run(run_dir)
    assert not errs, "\n".join(errs)


@pytest.mark.parametrize("path", SCENARIOS, ids=_rel)
def test_scenario_matches_contract(path):
    sc = json.loads(path.read_text(encoding="utf-8"))
    errs = validate_scenario(sc, _rel(path))
    assert not errs, "\n".join(errs)


def test_scenario_ids_unique():
    ids = [json.loads(p.read_text(encoding="utf-8")).get("scenario_id") for p in SCENARIOS]
    dupes = {i for i in ids if ids.count(i) > 1}
    assert not dupes, f"duplicate scenario ids: {dupes}"


@pytest.mark.parametrize("run_dir", RUNS, ids=_rel)
def test_no_leakage(run_dir):
    errs = leakage_errors(run_dir, _all_scenario_ids())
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


# --- the checker itself must catch violations (so a green run means something)

def test_leakage_check_catches_violations(tmp_path):
    t = tmp_path / "telemetry"; t.mkdir()
    (t / "logs.jsonl").write_text(
        '{"ts":"2026-01-01T10:00:00.000Z","service":"payments","level":"INFO","msg":"Injecting fault for S07","trace_id":"","request_id":"","extra":{}}\n'
        '{"ts":"2026-01-01T10:00:01.000Z","service":"payments","level":"INFO","msg":"mode=latency_injection","trace_id":"","request_id":"","extra":{}}\n'
        '{"ts":"2026-01-01T10:00:02.000Z","service":"payments","level":"INFO","msg":"ok","trace_id":"","request_id":"","extra":{"pattern":"P3"}}\n',
        encoding="utf-8")
    msgs = "\n".join(leakage_errors(tmp_path, {"S07"}))
    assert "'inject'" in msgs and "'S07'" in msgs and "latency_injection" in msgs and "P3" in msgs


def test_leakage_check_allows_benign_text(tmp_path):
    t = tmp_path / "telemetry"; t.mkdir()
    (t / "logs.jsonl").write_text(
        '{"ts":"2026-01-01T10:00:00.000Z","service":"payments","level":"WARN","msg":"S070 slow p95 latency, P10 queue","trace_id":"","request_id":"","extra":{}}\n',
        encoding="utf-8")
    assert leakage_errors(tmp_path, {"S07"}) == []


def test_run_validator_catches_violations(tmp_path):
    t = tmp_path / "telemetry"; t.mkdir()
    (t / "logs.jsonl").write_text('{"ts":"yesterday","service":"billing","level":"LOUD","msg":"x","trace_id":"t","request_id":"r"}\n', encoding="utf-8")
    (t / "metrics.jsonl").write_text('{"ts":"2026-01-01T10:00:00Z","service":"db","name":"qps","value":"1"}\n', encoding="utf-8")
    (t / "spans.jsonl").write_text(
        '{"trace_id":"t","span_id":"s1","parent_span_id":null,"service":"db","operation":"q","start_ts":"2026-01-01T10:00:00Z","duration_ms":1,"status":"slow"}\n'
        '{"trace_id":"t","span_id":"s1","parent_span_id":null,"service":"db","operation":"q","start_ts":"2026-01-01T10:00:00Z","duration_ms":1,"status":"ok"}\n',
        encoding="utf-8")
    msgs = "\n".join(validate_run(tmp_path))
    for needle in ("missing field 'extra'", "unknown metric name", "value must be a number", "bad status", "duplicate span_id"):
        assert needle in msgs, needle


def test_scenario_validator_catches_violations():
    bad = {"scenario_id": "S99", "split": "dev", "pattern": "P5", "initiating_component": "db",
           "mechanism": "pool_exhausted", "affected_services": ["db"], "evidence_sufficiency": "maybe",
           "expected_evidence": [], "timing": {"warmup_s": 30}, "params": {}}
    msgs = "\n".join(validate_scenario(bad))
    for needle in ("held-out pattern", "mechanism must be", "must not be listed", "evidence_sufficiency", "expected_evidence", "timing.inject_at_s"):
        assert needle in msgs, needle
    assert "missing field 'params'" in "\n".join(validate_scenario({k: v for k, v in bad.items() if k != "params"}))


# --- fixture-specific sanity: the fixtures actually encode the story they claim

def _logs(run):
    return read_jsonl(REPO / "fixtures" / run / "telemetry" / "logs.jsonl")


def test_fixture_cascade_story():
    logs = _logs("fixture_cascade")
    errs = {s: sum(1 for r in logs if r["service"] == s and r["level"] == "ERROR") for s in SERVICES}
    assert max(errs, key=errs.get) == "gateway", errs  # decoy: most error logs
    sc = json.loads((REPO / "fixtures/fixture_cascade/scenario.json").read_text(encoding="utf-8"))
    assert (sc["initiating_component"], sc["mechanism"]) == ("payments", "latency_injection")
    metrics = read_jsonl(REPO / "fixtures/fixture_cascade/telemetry/metrics.jsonl")
    first_slow = min(r["ts"] for r in metrics if r["service"] == "payments" and r["name"] == "p95_latency_ms" and r["value"] > 500)
    first_timeout = min(r["ts"] for r in logs if r["service"] == "orders" and r["level"] == "ERROR")
    assert first_slow < first_timeout


def test_fixture_missing_has_no_payments_telemetry():
    run = REPO / "fixtures" / "fixture_missing" / "telemetry"
    for fname in TELEMETRY_FILES:
        assert all(r["service"] != "payments" for r in read_jsonl(run / fname)), fname
    sc = json.loads((REPO / "fixtures/fixture_missing/scenario.json").read_text(encoding="utf-8"))
    assert sc["evidence_sufficiency"] == "insufficient" and sc["pattern"] == "P8"


# ---------------------------------------------------------------- CLI

def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    run_dir = Path(argv[0])
    errs = validate_run(run_dir)
    ids = _all_scenario_ids()
    if len(argv) > 1:
        sc = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
        errs += validate_scenario(sc, argv[1])
        if isinstance(sc.get("scenario_id"), str):
            ids.add(sc["scenario_id"])
    errs += leakage_errors(run_dir, ids)
    print("\n".join(errs) if errs else f"OK: {run_dir}")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
