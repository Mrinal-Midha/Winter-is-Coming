"""Token-aware call spacing (harness only; approved 2026-11-27, docs/DECISIONS.md E18).

The free tier limits both requests per minute and INPUT TOKENS per minute (250,000 for the model in use).
The pipeline's CallSpacer (pipeline/ratelimit.py) spaces requests; this module adds a rolling one-minute
budget of estimated input tokens on top of it, so two ~100k-token B prompts never land in the same minute.

- TokenAwareSpacer wraps the pipeline's CallSpacer. Its wait_turn() first waits for the request spacing, then
  for the token budget. GeminiClient calls wait_turn() before EVERY HTTP attempt (retries included), so every
  attempt is spaced and charged. Cache hits make no HTTP attempt and are never charged.
- The ledger is one small JSON file per model in the same machine-wide folder as the pipeline's state
  (PIPELINE_RATE_STATE_DIR), so all processes and worktrees share one budget.
- The estimate is deliberately high: payload characters / EVAL_TOKEN_EST_CHARS_PER_TOKEN (default 2.0; the
  measured ratio on the dev run was 2.25 to 3.6 characters per real token). Budget: EVAL_INPUT_TOKENS_PER_MIN
  (default 150,000, i.e. 60% of the 250,000 limit) over a window of EVAL_TOKEN_WINDOW_S (default 65 s).
- A single request larger than the budget still goes through, alone in its window.
- Time spent here is part of the client's spacing_wait_s: it is excluded from latency and reported separately.

TokenSpacedGeminiClient is the pipeline's GeminiClient with this spacer; it IS a GeminiClient, so results
keep the "gemini" client label and C (through investigate) uses it unchanged.
"""
from __future__ import annotations

import json
import math
import os
import re
import time
from pathlib import Path

from pipeline.gemini import GeminiClient
from pipeline.ratelimit import CallSpacer, default_state_dir


class TokenBudget:
    def __init__(self, key: str, tokens_per_window: int, window_s: float = 65.0, state_dir: Path | None = None,
                 sleep=time.sleep, clock=time.time, stale_s: float = 300.0):
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", key or "default")
        self.dir = Path(state_dir or default_state_dir())
        self.ledger = self.dir / f"{safe}.tokens.json"
        self.lock = self.dir / f"{safe}.tokens.lock"
        self.budget, self.window = int(tokens_per_window), float(window_s)
        self.sleep, self.clock, self.stale_s = sleep, clock, stale_s

    def _acquire(self) -> int:
        self.dir.mkdir(parents=True, exist_ok=True)
        while True:
            try:
                return os.open(self.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    if time.time() - self.lock.stat().st_mtime > self.stale_s:
                        self.lock.unlink(missing_ok=True)       # holder died: break the stale lock
                        continue
                except FileNotFoundError:
                    continue
                time.sleep(0.05)

    def _read(self) -> list[list[float]]:
        try:
            return [[float(t), int(n)] for t, n in json.loads(self.ledger.read_text(encoding="utf-8"))]
        except (FileNotFoundError, ValueError, TypeError):
            return []

    def wait_for(self, tokens: int) -> float:
        """Block until `tokens` more fit in the rolling window (all processes), then charge them.
        Returns the seconds waited."""
        if self.budget <= 0 or tokens <= 0:
            return 0.0
        fd = self._acquire()
        waited = 0.0
        try:
            while True:
                now = self.clock()
                entries = [e for e in self._read() if now - e[0] < self.window]
                used = sum(n for _, n in entries)
                if used + tokens <= self.budget or not entries:
                    break
                # wait until enough of the oldest entries leave the window
                need, t_free = used + tokens - self.budget, entries[0][0]
                for t, n in sorted(entries):
                    need -= n
                    t_free = t
                    if need <= 0:
                        break
                wait = max(t_free + self.window - now, 0.01)
                self.sleep(wait)
                waited += wait
            entries.append([self.clock(), int(tokens)])
            self.ledger.write_text(json.dumps(entries), encoding="utf-8")
            return waited
        finally:
            os.close(fd)
            self.lock.unlink(missing_ok=True)


class TokenAwareSpacer:
    """Request spacing (the pipeline's CallSpacer) plus the token budget, per HTTP attempt."""

    def __init__(self, inner: CallSpacer, budget: TokenBudget):
        self.inner, self.budget = inner, budget
        self.pending_tokens = 0                 # set by the client before each generate()

    def wait_turn(self) -> float:
        return self.inner.wait_turn() + self.budget.wait_for(self.pending_tokens)


def _env_num(name: str, default: float) -> float:
    from .common import _env
    return float(_env(name, default))


def estimate_payload_tokens(system: str, contents: list, schema: dict | None, chars_per_token: float) -> int:
    text = json.dumps({"system": system, "contents": contents, "response_schema": schema}, ensure_ascii=False)
    return math.ceil(len(text) / chars_per_token)


class TokenSpacedGeminiClient(GeminiClient):
    """The pipeline's GeminiClient with token-aware spacing. Same interface, same cache, same retries."""

    def __init__(self, settings, transport=None, sleep=time.sleep, spacer: TokenAwareSpacer | None = None,
                 chars_per_token: float | None = None):
        if spacer is None:
            spacer = TokenAwareSpacer(
                CallSpacer(settings.model, settings.min_call_interval_s),
                TokenBudget(settings.model, int(_env_num("EVAL_INPUT_TOKENS_PER_MIN", 150_000)),
                            _env_num("EVAL_TOKEN_WINDOW_S", 65.0)))
        super().__init__(settings, transport=transport, sleep=sleep, spacer=spacer)
        self.chars_per_token = chars_per_token or _env_num("EVAL_TOKEN_EST_CHARS_PER_TOKEN", 2.0)

    def generate(self, system: str, contents: list[dict], schema: dict | None = None):
        if isinstance(self.spacer, TokenAwareSpacer):
            self.spacer.pending_tokens = estimate_payload_tokens(system, contents, schema, self.chars_per_token)
        return super().generate(system, contents, schema)

    def spacing_config(self) -> dict:
        s = self.spacer
        if not isinstance(s, TokenAwareSpacer):
            return {"token_spacing": False}
        return {"token_spacing": True, "input_tokens_per_window": s.budget.budget, "window_s": s.budget.window,
                "est_chars_per_token": self.chars_per_token, "min_call_interval_s": s.inner.interval}
