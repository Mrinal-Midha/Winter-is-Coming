"""Stage 5/8: Gemini API client with bounded retries, exponential backoff, a disk cache and usage records.

- Plain REST over httpx; the key goes in the x-goog-api-key header (never in a URL, log or cache file).
- Retries on HTTP 429/500/502/503/504 and on network timeouts, honouring Retry-After / RetryInfo when given.
- A clear failure state: LLMError(kind, status, message, attempts) after the retries are used up.
- No automatic model fallback: only GEMINI_MODEL is ever called; if it keeps failing, the call fails.
- Disk cache keyed by the SHA-256 of (model, system, contents, schema, generation config). A cache hit
  returns the ORIGINAL usage (tokens, latency, retries) so re-runs from cache reproduce identical outputs.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
import time
from dataclasses import dataclass, asdict, field
from pathlib import Path

import httpx

from .config import Settings
from .ratelimit import CallSpacer

API_ROOT = "https://generativelanguage.googleapis.com/v1beta/models"
RETRYABLE = {429, 500, 502, 503, 504}


@dataclass
class LLMResult:
    text: str
    model: str
    input_tokens: int
    output_tokens: int            # candidates + thinking tokens (both are billed as output)
    thoughts_tokens: int
    latency_s: float
    http_attempts: int
    finish_reason: str | None
    cached: bool = False
    cache_key: str = ""
    retry_log: list[dict] = field(default_factory=list)
    spacing_wait_s: float = 0.0   # time spent waiting for the minimum call interval (not in latency_s)
    raw: dict | None = None       # the full API response body (kept for audit)

    def usage(self) -> dict:
        return {k: getattr(self, k) for k in ("model", "input_tokens", "output_tokens", "thoughts_tokens",
                                              "latency_s", "http_attempts", "finish_reason", "cached")}


class LLMError(Exception):
    def __init__(self, kind: str, message: str, status: int | None = None, attempts: int = 0,
                 retry_log: list | None = None):
        super().__init__(f"{kind}: {message}")
        self.kind, self.message, self.status, self.attempts = kind, message, status, attempts
        self.retry_log = retry_log or []

    def to_dict(self) -> dict:
        return {"kind": self.kind, "status": self.status, "message": self.message, "attempts": self.attempts,
                "retry_log": self.retry_log}


def _retry_delay(resp: httpx.Response) -> float | None:
    ra = resp.headers.get("retry-after")
    if ra:
        try:
            return float(ra)
        except ValueError:
            pass
    try:
        for d in resp.json().get("error", {}).get("details", []):
            m = re.fullmatch(r"([\d.]+)s", str(d.get("retryDelay", "")))
            if m:
                return float(m.group(1))
    except Exception:
        pass
    return None


def _error_message(resp: httpx.Response) -> str:
    try:
        return str(resp.json().get("error", {}).get("message", ""))[:500]
    except Exception:
        return resp.text[:500]


class GeminiClient:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None, sleep=time.sleep,
                 spacer: CallSpacer | None = None):
        self.s = settings
        self.sleep = sleep
        self.spacer = spacer or CallSpacer(settings.model, settings.min_call_interval_s)
        self._http = httpx.Client(transport=transport, timeout=settings.request_timeout_s)

    # ------------------------------------------------------------------ cache
    def _key(self, body: dict) -> str:
        blob = json.dumps({"model": self.s.model, "body": body}, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(blob.encode()).hexdigest()

    def _cache_path(self, key: str) -> Path:
        return Path(self.s.cache_dir) / f"{key}.json"

    def _cache_get(self, key: str) -> LLMResult | None:
        p = self._cache_path(key)
        if not (self.s.use_cache and p.is_file()):
            return None
        d = json.loads(p.read_text(encoding="utf-8"))
        r = LLMResult(**{k: d[k] for k in ("text", "model", "input_tokens", "output_tokens", "thoughts_tokens",
                                            "latency_s", "http_attempts", "finish_reason")})
        r.retry_log = d.get("retry_log", [])
        r.raw = d.get("raw")
        r.spacing_wait_s = d.get("spacing_wait_s", 0.0)
        r.cached, r.cache_key = True, key
        return r

    def _cache_put(self, key: str, r: LLMResult):
        if not self.s.use_cache:
            return
        p = self._cache_path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        d = asdict(r)
        d.pop("cached", None)
        d["created"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        p.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")

    # ------------------------------------------------------------------ call
    def build_body(self, system: str, contents: list[dict], schema: dict | None) -> dict:
        gen = {"temperature": self.s.temperature, "maxOutputTokens": self.s.max_output_tokens}
        if schema is not None:
            gen.update(responseMimeType="application/json", responseSchema=schema)
        if self.s.thinking_level:
            gen["thinkingConfig"] = {"thinkingLevel": self.s.thinking_level}
        return {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents, "generationConfig": gen}

    def generate(self, system: str, contents: list[dict], schema: dict | None = None) -> LLMResult:
        if not self.s.model:
            raise LLMError("config", "GEMINI_MODEL is not set")
        body = self.build_body(system, contents, schema)
        key = self._key(body)
        hit = self._cache_get(key)
        if hit:
            return hit
        if not self.s.api_key:
            raise LLMError("config", "GEMINI_API_KEY is not set")

        url = f"{API_ROOT}/{self.s.model}:generateContent"
        headers = {"x-goog-api-key": self.s.api_key, "Content-Type": "application/json"}
        retry_log: list[dict] = []
        t0 = time.monotonic()
        attempts = 0
        spaced = 0.0
        while True:
            attempts += 1
            t_wait = time.monotonic()
            self.spacer.wait_turn()                 # every attempt is a request: keep under the rate limit
            spaced += time.monotonic() - t_wait
            try:
                resp = self._http.post(url, headers=headers, json=body)
            except (httpx.TimeoutException, httpx.TransportError) as e:
                status, msg, delay_hint, err_body = None, f"{type(e).__name__}: {e}"[:500], None, None
            else:
                if resp.status_code == 200:
                    break
                status, msg, delay_hint = resp.status_code, _error_message(resp), _retry_delay(resp)
                err_body = resp.text[:8000]     # never reuse `body`: that is the request
                if status not in RETRYABLE:
                    retry_log.append({"attempt": attempts, "status": status, "message": msg, "body": err_body,
                                      "elapsed_s": round(time.monotonic() - t0, 3), "wait_s": 0})
                    raise LLMError("http", msg, status, attempts, retry_log)
            entry = {"attempt": attempts, "status": status, "message": msg, "body": err_body,
                     "elapsed_s": round(time.monotonic() - t0, 3)}
            if delay_hint is not None and delay_hint > self.s.backoff_max_s:
                # e.g. a per-day quota: the server asks for hours. Retrying sooner only burns attempts.
                retry_log.append({**entry, "wait_s": 0, "server_retry_delay_s": delay_hint})
                raise LLMError("quota_exhausted", msg, status, attempts, retry_log)
            if attempts > self.s.max_http_retries:
                retry_log.append({**entry, "wait_s": 0})
                raise LLMError("retries_exhausted", msg, status, attempts, retry_log)
            delay = delay_hint if delay_hint is not None else self.s.backoff_base_s * 2 ** (attempts - 1)
            delay = min(delay, self.s.backoff_max_s) * (1 + 0.1 * random.random())
            retry_log.append({**entry, "wait_s": round(delay, 2)})
            self.sleep(delay)

        latency = time.monotonic() - t0 - spaced
        j = resp.json()
        fb = j.get("promptFeedback", {})
        if fb.get("blockReason"):
            raise LLMError("blocked", f"prompt blocked: {fb['blockReason']}", 200, attempts, retry_log)
        cand = (j.get("candidates") or [{}])[0]
        parts = cand.get("content", {}).get("parts", []) or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        um = j.get("usageMetadata", {})
        thoughts = int(um.get("thoughtsTokenCount", 0) or 0)
        r = LLMResult(text=text, model=j.get("modelVersion") or self.s.model,
                      input_tokens=int(um.get("promptTokenCount", 0) or 0),
                      output_tokens=int(um.get("candidatesTokenCount", 0) or 0) + thoughts,
                      thoughts_tokens=thoughts, latency_s=round(latency, 3), http_attempts=attempts,
                      finish_reason=cand.get("finishReason"), cache_key=key, retry_log=retry_log,
                      spacing_wait_s=round(spaced, 3), raw=j)
        self._cache_put(key, r)
        return r
