"""Shared helpers for the evaluation harness: paths, configuration, hashing, git info and the attempts log.

Configuration comes from the pipeline's Settings (env/.env or the process environment) so that A, B, C and
C0 (derived from C's first call) use the SAME model, temperature, thinking level, output-token limit, retry policy and price variables.
The API key is never printed, logged, hashed or written anywhere by this module.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from pipeline.config import Settings

REPO = Path(__file__).resolve().parents[1]
RESULTS = REPO / "results"
PROMPT_LOG = RESULTS / "prompt_log"
ATTEMPTS_LOG = RESULTS / "attempts.log"
BENCHMARK = REPO / "benchmark"
RUNS = REPO / "runs"
FIXTURES = REPO / "fixtures"
TOPOLOGY_FILE = REPO / "docs" / "topology.json"
SCORING_SPEC = REPO / "docs" / "SCORING_SPEC.md"
TELEMETRY_FILES = ("logs.jsonl", "metrics.jsonl", "spans.jsonl")

LLM_METHODS = ("A", "B", "B+", "C", "C0")
ALL_METHODS = ("A", "B", "B+", "C", "C0", "R", "ABSTAIN")
DEFAULT_METHODS = ("A", "B", "B+", "C", "C0", "R", "ABSTAIN")   # C0 is derived from C's record (no extra call) in every standard and final run


def _env(name: str, default):
    v = os.environ.get(name)
    if v not in (None, ""):
        return v
    env_file = REPO / "env" / ".env"
    if env_file.is_file():
        from dotenv import dotenv_values
        v = dotenv_values(env_file).get(name)
        if v not in (None, ""):
            return v
    return default


@dataclass
class EvalConfig:
    """Everything a run depends on, except the key. `public()` is safe to log and goes into results."""
    settings: Settings
    client: str = "gemini"                  # "gemini" (real) or "mock" (plumbing only, never reported)
    token_cap: int = 120_000                # prompt token cap for A and B, counted at 4 chars per token (~half the real count)
    extra: dict = field(default_factory=dict)

    @classmethod
    def load(cls, client: str | None = None, **settings_overrides) -> "EvalConfig":
        s = Settings.load(**settings_overrides)
        c = (client or _env("EVAL_CLIENT", "gemini")).strip().lower()
        if c not in ("gemini", "mock"):
            raise ValueError(f"client must be 'gemini' or 'mock', got {c!r}")
        s.client = c
        return cls(settings=s, client=c, token_cap=int(_env("EVAL_TOKEN_CAP", 120_000)))

    def public(self) -> dict:
        p = self.settings.public()          # excludes the API key by construction
        p.pop("topology_path", None)        # a local path; the topology is identified by its hash instead
        spacing = {"input_tokens_per_window": int(float(_env("EVAL_INPUT_TOKENS_PER_MIN", 150_000))),
                   "window_s": float(_env("EVAL_TOKEN_WINDOW_S", 65.0)),
                   "est_chars_per_token": float(_env("EVAL_TOKEN_EST_CHARS_PER_TOKEN", 2.0))}
        return {**p, "client": self.client, "token_cap_A_B": self.token_cap, "token_spacing": spacing,
                "call_cap_C": self.settings.max_calls, "topology_sha256": sha256_file(TOPOLOGY_FILE)}

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        s = self.settings
        return round(input_tokens / 1e6 * s.price_input_per_1m + output_tokens / 1e6 * s.price_output_per_1m, 6)


# ---------------------------------------------------------------- hashing

def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: Path) -> str:
    return sha256_bytes(Path(p).read_bytes())


def sha256_text(t: str) -> str:
    return sha256_bytes(t.encode("utf-8"))


def telemetry_hash(run_dir: Path) -> str:
    """Hash of the three telemetry files (name + bytes), the 'same input' identity for B and C."""
    h = hashlib.sha256()
    tdir = Path(run_dir) / "telemetry"
    for f in TELEMETRY_FILES:
        p = tdir / f
        h.update(f.encode() + b"\0")
        h.update(p.read_bytes() if p.is_file() else b"<missing>")
        h.update(b"\0")
    return h.hexdigest()


def tree_hash(file_hashes: dict[str, str]) -> str:
    """Order-independent hash over {relative path: sha256}."""
    blob = "\n".join(f"{k}\t{v}" for k, v in sorted(file_hashes.items()))
    return sha256_text(blob)


# ---------------------------------------------------------------- git

def git(*args: str, cwd: Path = REPO) -> str:
    try:
        return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ""


def git_commit() -> str:
    return git("rev-parse", "HEAD") or "unknown"


APPEND_ONLY_LOGS = ("results/attempts.log", "eval/final_runs.log")


def git_dirty() -> bool:
    """True if tracked files have uncommitted changes, ignoring the append-only audit logs (they change on
    every run by design)."""
    lines = git("status", "--porcelain", "--untracked-files=no").splitlines()
    return any(changed_path(line) not in APPEND_ONLY_LOGS for line in lines if line.strip())


def changed_path(porcelain_line: str) -> str:
    """Path from one `git status --porcelain` line. Robust to the leading status space having been stripped
    (git() strips its output, which used to cut the first character of the first path)."""
    parts = porcelain_line.strip().split(None, 1)
    path = parts[1] if len(parts) == 2 else parts[0]
    return path.split(" -> ")[-1].strip().strip('"')


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ---------------------------------------------------------------- attempts log (append-only)

def log_attempt(method: str, outcome: str, config: dict | None = None, log_path: Path | None = None, **fields):
    """Append ONE line per run attempt (successful or not) to results/attempts.log. Never rewrites or deletes.

    The line holds: timestamp, method, git commit, config (public, no key) and outcome, plus any extra
    bookkeeping fields (incident id, run id, error kind/status). It never holds the key or a canary.
    """
    path = Path(log_path or ATTEMPTS_LOG)
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"timestamp": now_iso(), "method": method, "commit": git_commit(), "dirty": git_dirty(),
             "outcome": outcome, **fields, "config": config or {}}
    with path.open("a", encoding="utf-8") as f:       # append mode only
        f.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")
    return entry


def write_json(path: Path, obj, sort_keys: bool = False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False, sort_keys=sort_keys) + "\n", encoding="utf-8")


def read_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))
