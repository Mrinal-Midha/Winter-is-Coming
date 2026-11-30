"""Re-derive stored B+ results under the current B+ contract from the STORED responses (no model call).

  python -m eval.rederive_bplus --bucket dev

For every results/<bucket>/B+/*.json whose repair call returned a response, the stored first response
(raw_responses[0]) and repair response (raw_responses[1]) are judged again with judge_repair (bplus-contract-v2,
DECISIONS E27, E28). Records without a repair response are left as they are. A changed record keeps its client,
usage and raw responses. It gains "rederived", and the previous record is kept byte for byte under
results/superseded/<bucket>/B+/ (contract v1) or results/superseded/<bucket>/B+/<previous contract>/. Each re-derivation is appended to results/attempts.log.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from .baselines.bplus import CONTRACT_VERSION, judge_repair, top_answer
from .baselines.llm import to_diagnosis
from .common import RESULTS, log_attempt, now_iso, write_json
from .scoring.scorer import schema_errors


def rederive_record(rec: dict) -> dict | None:
    """The re-derived record, or None when there is nothing to re-judge (no repair response)."""
    rep = rec.get("bplus") or {}
    raw = rec.get("raw_responses") or []
    if not rep.get("attempted") or len(raw) < 2:
        return None
    try:
        orig, repaired = json.loads(raw[0]), json.loads(raw[1])
    except (json.JSONDecodeError, TypeError):
        return None                                      # unparsable repair: the stored verdict already stands
    if not isinstance(orig, dict) or not isinstance(repaired, dict):
        return None
    usage = rec["usage"]
    orig_diag, _ = to_diagnosis(raw[0], rec["incident_id"], usage)
    rep_diag, _ = to_diagnosis(raw[1], rec["incident_id"], usage)
    verdict = judge_repair(orig, repaired)
    new = json.loads(json.dumps(rec))
    b = {**rep, "contract": CONTRACT_VERSION, **{k: v for k, v in verdict.items() if k != "message"},
         "original_top": top_answer(orig_diag), "repaired_top": top_answer(rep_diag)}
    original_failure = (rep.get("original_failure") or (rec.get("failure") or {}).get("original_failure")
                        or rec.get("failure"))
    if verdict["accepted"]:
        errs = schema_errors(rep_diag)
        if errs:
            b["outcome"] = "accepted_but_still_invalid"
            new.update(status="invalid_output", diagnosis=rep_diag,
                       failure={"kind": "schema", "message": "; ".join(errs[:5]), "errors": errs})
        else:
            new.update(status="ok", diagnosis=rep_diag, failure=None)
    else:
        new.update(status="invalid_output", diagnosis=orig_diag,
                   failure={"kind": f"repair_{verdict['outcome']}", "message": verdict["message"],
                            "original_failure": original_failure})
    new["bplus"] = b
    new["rederived"] = {"contract": CONTRACT_VERSION, "timestamp": now_iso(), "model_calls": 0,
                        "from": "stored raw_responses[0] (B's first response) and raw_responses[1] (repair)",
                        "previous_outcome": rep.get("outcome"), "previous_status": rec.get("status")}
    return new


def rederive_bucket(bucket: str, results_dir: Path = RESULTS, attempts_log: Path | None = None) -> list[dict]:
    changes = []
    for f in sorted((Path(results_dir) / bucket / "B+").glob("*.json")):
        rec = json.loads(f.read_text(encoding="utf-8"))
        new = rederive_record(rec)
        if new is None:
            continue
        prev = (rec.get("bplus") or {}).get("contract")
        # contract-v1 records (no "contract" field) live flat in superseded/<bucket>/B+/; later contracts get a
        # sub-folder named after the contract, so every recorded variant is kept side by side.
        sup = Path(results_dir) / "superseded" / bucket / "B+" / (prev or "") / f.name
        sup.parent.mkdir(parents=True, exist_ok=True)
        if not sup.exists():
            shutil.copyfile(f, sup)                      # the previous record, byte for byte
        write_json(f, new)
        log_attempt("B+", f"rederived:{new['bplus']['outcome']}", config=rec.get("config"), log_path=attempts_log,
                    incident_id=rec["incident_id"], run_id=rec["run_id"], split=rec["split"], bucket=bucket,
                    calls=0, previous_outcome=new["rederived"]["previous_outcome"], contract=CONTRACT_VERSION)
        changes.append({"run_id": rec["run_id"], "previous": (rec.get("status"), new["rederived"]["previous_outcome"]),
                        "now": (new["status"], new["bplus"]["outcome"]),
                        "outside_evidence_changed": new["bplus"]["outside_evidence_changed"],
                        "eid_changes": new["bplus"]["eid_changes"], "claim_changes": new["bplus"]["claim_changes"]})
    return changes


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bucket", default="dev", choices=["dev"])
    a = ap.parse_args(argv)
    for c in rederive_bucket(a.bucket):
        print(json.dumps(c, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
