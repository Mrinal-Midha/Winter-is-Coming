"""Evidence ids: the index of eids that resolve in a run, and resolving one eid to its raw record (CONTRACT 2.2)."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=256)
def _records(run_dir: str) -> dict[str, dict]:
    """eid -> {file, line, text} for every record of the run."""
    tdir = Path(run_dir) / "telemetry"
    out: dict[str, dict] = {}
    for fname in ("logs.jsonl", "metrics.jsonl", "spans.jsonl"):
        p = tdir / fname
        if not p.is_file():
            continue
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), start=1):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if fname == "logs.jsonl":
                eid = f"L:{r.get('service')}:{n}"
            elif fname == "metrics.jsonl":
                eid = f"M:{r.get('service')}:{r.get('name')}:{n}"
            else:
                eid = f"S:{r.get('span_id')}"
            out[eid] = {"file": f"telemetry/{fname}", "line": n, "text": line}
    return out


def eid_index(run_dir: Path) -> set[str]:
    return set(_records(str(Path(run_dir).resolve())))


def resolve(run_dir: Path, eid: str) -> dict | None:
    return _records(str(Path(run_dir).resolve())).get(eid)


def cited_eids(d: dict | None) -> list[str]:
    """Every eid a diagnosis cites: evidence[].eid and each hypothesis' supporting and contradicting eids."""
    if not isinstance(d, dict):
        return []
    out = []
    for x in d.get("evidence") or []:
        if isinstance(x, dict) and isinstance(x.get("eid"), str):
            out.append(x["eid"])
    for h in d.get("hypotheses") or []:
        if isinstance(h, dict):
            for k in ("supporting_eids", "contradicting_eids"):
                out += [e for e in (h.get(k) or []) if isinstance(e, str)]
    return out
