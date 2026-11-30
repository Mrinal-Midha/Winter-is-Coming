"""One tiny real Gemini call to confirm GEMINI_MODEL works before any evaluation call.

  python -m eval.probe

Retries HTTP 429/503 and timeouts with backoff (the pipeline client's bounded retry policy); there is no
model fallback. The outcome (never the key) is appended to results/attempts.log.
"""
from __future__ import annotations

import sys

from pipeline.gemini import GeminiClient, LLMError

from .common import EvalConfig, log_attempt


def probe(cfg: EvalConfig | None = None) -> tuple[bool, str]:
    cfg = cfg or EvalConfig.load(client="gemini")
    cfg.settings.use_cache = False
    from .baselines.llm import make_client
    client = make_client(cfg)                    # same spacing (requests + input tokens) as every method
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}
    try:
        r = client.generate("Reply with JSON only.", [{"role": "user", "parts": [{"text": 'Return {"ok": true}.'}]}],
                            schema)
    except LLMError as e:
        log_attempt("probe", f"api_failure:{e.kind}", config=cfg.public(), error_status=e.status,
                    error_message=e.message[:300], http_attempts=e.attempts,
                    retry_statuses=[x.get("status") for x in e.retry_log])
        return False, f"{e.kind} (HTTP {e.status}) after {e.attempts} attempt(s): {e.message}"
    log_attempt("probe", "ok", config=cfg.public(), http_attempts=r.http_attempts, input_tokens=r.input_tokens,
                output_tokens=r.output_tokens, latency_s=r.latency_s, model_version=r.model, spacing_wait_s=r.spacing_wait_s,
                retry_statuses=[x.get("status") for x in r.retry_log])
    return True, (f"model {r.model} answered {r.text.strip()[:60]!r} in {r.latency_s:.1f}s "
                  f"({r.http_attempts} HTTP attempt(s), {r.input_tokens} in / {r.output_tokens} out tokens)")


if __name__ == "__main__":
    ok, msg = probe()
    print(("OK: " if ok else "FAILED: ") + msg)
    sys.exit(0 if ok else 1)
