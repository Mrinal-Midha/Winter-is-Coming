"""Configuration for the investigation pipeline (method C).

Secrets and model name come from env/.env (git-ignored) or the process environment.
Analysis thresholds live in PARAMS so they can be recorded in eval/manifest.json at freeze time.
They are untuned defaults: tuning is allowed ONLY on dev-split scenarios (docs/CONVENTIONS.md).
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

REPO = Path(__file__).resolve().parents[1]
ENV_FILE = REPO / "env" / ".env"
TOPOLOGY_FILE = REPO / "docs" / "topology.json"
STATE_DIR = REPO / ".pipeline"          # git-ignored: response cache, investigations, decision log

MECHANISMS = ["process_crash", "latency_injection", "error_injection", "bad_config_value", "resource_exhaustion"]
METRIC_NAMES = ["request_rate", "error_rate", "p95_latency_ms", "cpu_pct", "mem_mb", "pool_in_use", "pool_size"]

# Deterministic analysis parameters (no LLM). Recorded in the freeze manifest.
PARAMS: dict = {
    # Baseline = the first `baseline_frac` of the telemetry window (no ground-truth timing is used).
    "baseline_frac": 0.25,
    # Metric anomaly: |value - baseline_mean| > max(k * baseline_std, rel * |baseline_mean|, floor[name]),
    # sustained for 2 consecutive samples (or the last sample of a series).
    "metric_k_sigma": 4.0,
    "metric_rel": 0.5,
    "metric_floor": {"p95_latency_ms": 50.0, "error_rate": 0.02, "request_rate": 5.0, "cpu_pct": 15.0,
                     "mem_mb": 50.0, "pool_in_use": 2.0, "pool_size": 0.5},
    # Span anomaly: status != ok, or duration > max(factor * baseline median, median + floor_ms).
    "span_slow_factor": 3.0,
    "span_slow_floor_ms": 100.0,
    # When a span anomaly counts: "end" = start + duration, i.e. when the slow/failed call became
    # observable (DECISIONS C1). Spans join the baseline only if they ended before the cutoff.
    # "start" reproduces the c-v1 behaviour (stamped at span start).
    "span_onset_time": "end",
    # A service is "silent" if its last record is more than factor * sampling interval before window end.
    "silence_factor": 2.0,
    "default_interval_s": 15.0,
    # Onset comparisons use a tolerance of one sampling interval (metric samples are coarse).
    "onset_tolerance_s": None,          # None = median metric sampling interval
    # Abstention gates.
    "ambiguity_margin": 0.2,            # top-2 hypothesis likelihood gap below this => ambiguous
    "min_confidence": 0.5,              # below this => abstain
    "abstain_confidence_cap": 0.4,      # an abstaining output never reports more confidence than this
    "verifier_penalty": 0.5,            # confidence multiplier when violations survive the repair retry
    "consistency_penalty": 0.7,         # confidence multiplier per kind of consistency violation
    # Evidence bundle bounds.
    "max_suspects": 3,
    "max_log_templates_per_service": 4,
    "max_traces": 3,
    "bundle_token_cap": 6000,
}


MIN_CALL_INTERVAL_FLOOR_S = 4.5         # free tier: 15 requests/min -> one request per 4 s, plus margin


def _env(name: str, default=None):
    v = os.environ.get(name)
    if v not in (None, ""):
        return v
    if ENV_FILE.is_file():
        v = dotenv_values(ENV_FILE).get(name)
        if v not in (None, ""):
            return v
    return default


@dataclass
class Settings:
    client: str = "gemini"              # "gemini" (real) or "mock" (deterministic, never in metrics)
    model: str = ""
    api_key: str | None = field(default=None, repr=False)   # never printed, logged or cached
    price_input_per_1m: float = 0.0
    price_output_per_1m: float = 0.0
    max_calls: int = 4                  # cap on Gemini calls per incident, including repair retries
    max_http_retries: int = 4           # bounded retries on 429 / 5xx / timeouts (per call)
    # Minimum seconds between ANY two model requests (all processes on this machine, per model; retries
    # count). 4.5 s keeps us under 15 requests/min. Values below the floor from the env are raised to it.
    min_call_interval_s: float = 4.5
    backoff_base_s: float = 2.0
    backoff_max_s: float = 60.0
    request_timeout_s: float = 300.0     # per HTTP attempt; slow thinking models need minutes
    temperature: float = 0.0
    # Gemini thinkingConfig.thinkingLevel (e.g. "minimal", "low", "medium", "high", as the model supports).
    # Empty = not sent, so the model's own default applies. Part of the cache key.
    thinking_level: str = ""
    max_output_tokens: int = 8192
    use_cache: bool = True
    cache_dir: Path = STATE_DIR / "cache"
    topology_path: Path = TOPOLOGY_FILE
    params: dict = field(default_factory=lambda: json.loads(json.dumps(PARAMS)))

    @classmethod
    def load(cls, **overrides) -> "Settings":
        s = cls(
            client=str(_env("PIPELINE_CLIENT", "gemini")).strip().lower(),
            model=_env("GEMINI_MODEL", ""),
            api_key=_env("GEMINI_API_KEY"),
            price_input_per_1m=float(_env("PRICE_INPUT_PER_1M_TOKENS", 0.0)),
            price_output_per_1m=float(_env("PRICE_OUTPUT_PER_1M_TOKENS", 0.0)),
            max_calls=int(_env("PIPELINE_MAX_CALLS", 4)),
            max_http_retries=int(_env("PIPELINE_MAX_HTTP_RETRIES", 4)),
            min_call_interval_s=max(MIN_CALL_INTERVAL_FLOOR_S, float(_env("PIPELINE_MIN_CALL_INTERVAL_S", 4.5))),
            temperature=float(_env("PIPELINE_TEMPERATURE", 0.0)),
            request_timeout_s=float(_env("PIPELINE_REQUEST_TIMEOUT_S", 300.0)),
            thinking_level=str(_env("GEMINI_THINKING_LEVEL", "")).strip(),
            use_cache=str(_env("PIPELINE_USE_CACHE", "1")) not in ("0", "false", "False"),
            topology_path=Path(_env("TOPOLOGY_PATH", str(TOPOLOGY_FILE))),
        )
        for k, v in overrides.items():
            setattr(s, k, v)
        return s

    def public(self) -> dict:
        """Everything except the key (safe to log / store in a manifest)."""
        return {"client": self.client, "model": self.model, "price_input_per_1m": self.price_input_per_1m,
                "price_output_per_1m": self.price_output_per_1m, "max_calls": self.max_calls,
                "max_http_retries": self.max_http_retries, "min_call_interval_s": self.min_call_interval_s,
                "request_timeout_s": self.request_timeout_s, "temperature": self.temperature,
                "thinking_level": self.thinking_level or "(model default)",
                "max_output_tokens": self.max_output_tokens, "topology_path": str(self.topology_path),
                "params": self.params, "params_sha256": params_hash(self.params)}


def params_hash(params: dict) -> str:
    return hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()


def load_topology(path: Path = TOPOLOGY_FILE) -> dict:
    """The shared topology file (the same one baseline B reads). Edges are [caller, dependency]."""
    topo = json.loads(Path(path).read_text(encoding="utf-8"))
    return {"services": list(topo["services"]), "edges": [tuple(e) for e in topo["edges"]]}
