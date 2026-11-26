"""Stage 9: FastAPI service.

  POST /investigate                                   start an investigation of a run
  GET  /investigations/{id}                           full record (diagnosis, evidence, verifier, usage)
  POST /investigations/{id}/review                    confirm | correct | reject   (sets human_review)
  POST /investigations/{id}/actions/{aid}/decision    approve | block

Investigation is read-only. Proposed actions are dry runs: approving one records the decision only.
NOTHING in this service executes an action. Every decision is appended to .pipeline/decisions.jsonl.

Run:  python -m uvicorn pipeline.api:app --port 8000      then open http://127.0.0.1:8000/
      set PIPELINE_CLIENT=mock to use the deterministic mock client (no API key; results labelled "mock").
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .config import MECHANISMS, REPO, STATE_DIR, Settings, load_topology
from .investigate import investigate

RUN_ROOTS = [REPO / "runs", REPO / "benchmark", REPO / "fixtures"]
RUN_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")
UI_FILE = REPO / "ui" / "index.html"


class Store:
    """In-memory records, persisted as JSON under .pipeline/ (git-ignored)."""

    def __init__(self, root: Path = STATE_DIR):
        self.root = Path(root)
        self.dir = self.root / "investigations"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.log_path = self.root / "decisions.jsonl"
        self.lock = threading.Lock()
        self.items: dict[str, dict] = {}
        for p in sorted(self.dir.glob("*.json")):
            try:
                rec = json.loads(p.read_text(encoding="utf-8"))
                self.items[rec["id"]] = rec
            except Exception:
                continue

    def save(self, rec: dict):
        with self.lock:
            self.items[rec["id"]] = rec
            (self.dir / f"{rec['id']}.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")

    def get(self, iid: str) -> dict:
        rec = self.items.get(iid)
        if rec is None:
            raise HTTPException(404, f"no investigation {iid}")
        return rec

    def log(self, entry: dict):
        with self.lock, self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def resolve_run(name: str) -> Path:
    if not RUN_NAME.match(name or ""):
        raise HTTPException(400, "run must be a run folder name (letters, digits, _ . -)")
    for root in RUN_ROOTS:
        p = root / name
        if (p / "telemetry").is_dir():
            return p
    raise HTTPException(404, f"run {name!r} not found under runs/, benchmark/ or fixtures/")


def list_runs() -> list[dict]:
    out = []
    for root in RUN_ROOTS:
        if root.is_dir():
            out += [{"run": p.name, "source": root.name} for p in sorted(root.iterdir()) if (p / "telemetry").is_dir()]
    return out


class InvestigateRequest(BaseModel):
    run: str
    alert: dict | None = Field(default=None, description="free-form alert, e.g. {service, summary}")
    window_start: str | None = None      # ISO-8601; default = whole run
    window_end: str | None = None
    use_cache: bool = True
    sync: bool = False                   # true = wait for the result in this request


class ReviewRequest(BaseModel):
    decision: Literal["confirm", "correct", "reject"]
    reviewer: str = Field(min_length=1)
    note: str = ""
    correction: dict | None = None       # for "correct": {component, mechanism}


class ActionDecision(BaseModel):
    decision: Literal["approve", "block"]
    reviewer: str = Field(min_length=1)
    note: str = ""


def _ts(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def create_app(store: Store | None = None, settings_factory=Settings.load, client_factory=None) -> FastAPI:
    app = FastAPI(title="Incident investigator (method C)")
    app.state.store = store or Store()

    def run_job(iid: str, run_dir: Path, req: InvestigateRequest):
        st = app.state.store
        try:
            s = settings_factory()
            s.use_cache = req.use_cache
            window = (_ts(req.window_start), _ts(req.window_end)) if req.window_start and req.window_end else None
            client = client_factory(s) if client_factory else None
            rec = investigate(run_dir, settings=s, client=client, alert=req.alert, window=window,
                              run_id=run_dir.name, investigation_id=iid)
            rec["created_at"] = st.items[iid]["created_at"]
        except Exception as e:      # clear failure state instead of a silent crash
            rec = {**st.items[iid], "status": "failed", "failure": {"kind": "pipeline_error", "message": str(e)[:500]}}
        st.save(rec)

    @app.get("/")
    def ui():
        if not UI_FILE.is_file():
            raise HTTPException(404, "ui/index.html missing")
        return FileResponse(UI_FILE)

    @app.get("/runs")
    def runs():
        return list_runs()

    @app.get("/investigations")
    def investigations():
        return [{"id": r["id"], "run_id": r.get("run_id"), "client": r.get("client"), "status": r["status"],
                 "created_at": r.get("created_at")}
                for r in sorted(app.state.store.items.values(), key=lambda r: r.get("created_at", ""), reverse=True)]

    @app.post("/investigate", status_code=202)
    def start(req: InvestigateRequest, bg: BackgroundTasks):
        run_dir = resolve_run(req.run)
        iid = uuid.uuid4().hex[:12]
        stub = {"id": iid, "run_id": run_dir.name, "client": None, "status": "running", "alert": req.alert,
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "decisions": [], "actions": []}
        app.state.store.save(stub)
        if req.sync:
            run_job(iid, run_dir, req)
            return app.state.store.get(iid)
        bg.add_task(run_job, iid, run_dir, req)
        return {"id": iid, "status": "running"}

    @app.get("/investigations/{iid}")
    def get(iid: str):
        return app.state.store.get(iid)

    @app.post("/investigations/{iid}/review")
    def review(iid: str, req: ReviewRequest):
        st = app.state.store
        rec = st.get(iid)
        if rec["status"] == "running" or "diagnosis" not in rec:
            raise HTTPException(409, "investigation has no diagnosis to review yet")
        if req.decision == "correct":
            c = req.correction or {}
            services = load_topology(settings_factory().topology_path)["services"]
            if c.get("component") not in services:
                raise HTTPException(422, f"correct needs correction.component in {services}")
            if c.get("mechanism") not in MECHANISMS:
                raise HTTPException(422, f"correct needs correction.mechanism in {MECHANISMS}")
        state = {"confirm": "confirmed", "correct": "corrected", "reject": "rejected"}[req.decision]
        at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        hr = {"state": state, "reviewer": req.reviewer, "note": req.note, "at": at}
        if req.decision == "correct":
            hr["correction"] = {"component": req.correction["component"], "mechanism": req.correction["mechanism"]}
        rec["diagnosis"]["human_review"] = hr
        entry = {"at": at, "investigation": iid, "run_id": rec.get("run_id"), "type": "review",
                 "decision": req.decision, "reviewer": req.reviewer, "note": req.note,
                 **({"correction": hr["correction"]} if "correction" in hr else {})}
        rec.setdefault("decisions", []).append(entry)
        st.log(entry)
        st.save(rec)
        return {"human_review": hr}

    @app.post("/investigations/{iid}/actions/{aid}/decision")
    def action_decision(iid: str, aid: str, req: ActionDecision):
        st = app.state.store
        rec = st.get(iid)
        act = next((a for a in rec.get("actions", []) if a["aid"] == aid), None)
        if act is None:
            raise HTTPException(404, f"no action {aid}")
        if act["status"] != "proposed":
            raise HTTPException(409, f"action {aid} already {act['status']}")
        at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        act["status"] = "approved" if req.decision == "approve" else "blocked"
        act["executed"] = False           # never executed by this system
        act["decided_by"], act["decided_at"], act["note"] = req.reviewer, at, req.note
        if req.decision == "approve":
            act["execution"] = "not executed: dry run only; a person must run it manually if still wanted"
        entry = {"at": at, "investigation": iid, "run_id": rec.get("run_id"), "type": "action", "aid": aid,
                 "decision": req.decision, "reviewer": req.reviewer, "note": req.note,
                 "dry_run_command": act.get("dry_run_command", "")}
        rec.setdefault("decisions", []).append(entry)
        st.log(entry)
        st.save(rec)
        return act

    return app


app = create_app()
