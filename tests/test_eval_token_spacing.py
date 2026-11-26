"""Token-aware call spacing (eval/token_spacing.py; DECISIONS E18). Offline: fake clock, fake HTTP endpoint."""
from __future__ import annotations

import json

import httpx
import pytest

from eval_helpers import CASCADE, cfg, confident, run
from pipeline.gemini import GeminiClient
from pipeline.investigate import client_label
from pipeline.ratelimit import CallSpacer

from eval.token_spacing import (TokenAwareSpacer, TokenBudget, TokenSpacedGeminiClient, estimate_payload_tokens)


class FakeClock:
    def __init__(self):
        self.t, self.sleeps = 1000.0, []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(round(s, 3))
        self.t += s


def budget(tmp_path, clock, per_window=150_000, window=65.0):
    return TokenBudget("m", per_window, window, state_dir=tmp_path / "state", sleep=clock.sleep, clock=clock)


def test_two_100k_prompts_never_share_a_window(tmp_path):
    clk = FakeClock()
    b = budget(tmp_path, clk)
    assert b.wait_for(100_000) == 0.0
    clk.t += 10
    waited = b.wait_for(100_000)                         # must wait until the first leaves the 65 s window
    assert waited == pytest.approx(55.0, abs=0.02)
    assert clk.t - 1000.0 >= 65.0
    assert b.wait_for(20_000) == 0.0                     # small calls fit next to one big call


def test_the_budget_is_shared_through_the_state_folder(tmp_path):
    clk = FakeClock()
    one, two = budget(tmp_path, clk), budget(tmp_path, clk)  # e.g. two processes or worktrees
    one.wait_for(100_000)
    assert two.wait_for(100_000) == pytest.approx(65.0, abs=0.02)


def test_a_single_request_larger_than_the_budget_goes_alone(tmp_path):
    clk = FakeClock()
    b = budget(tmp_path, clk, per_window=50_000)
    assert b.wait_for(120_000) == 0.0                    # empty window: allowed alone
    assert b.wait_for(1_000) == pytest.approx(65.0, abs=0.02)


def test_estimate_is_conservative_against_the_measured_ratio():
    text_chars = 225_000                                 # a typical B prompt (measured: 2.25 chars per real token)
    est = estimate_payload_tokens("", [{"role": "user", "parts": [{"text": "x" * text_chars}]}], None, 2.0)
    assert est >= text_chars / 2.25


def _client(tmp_path, clk, per_window, handler):
    c = cfg("gemini", tmp=tmp_path)
    c.settings.api_key = "test-key-not-real"
    spacer = TokenAwareSpacer(CallSpacer("m", 0.0, state_dir=tmp_path / "state"), budget(tmp_path, clk, per_window))
    return c, TokenSpacedGeminiClient(c.settings, transport=httpx.MockTransport(handler), sleep=lambda s: None,
                                      spacer=spacer, chars_per_token=2.0)


def _ok(request):
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(confident())}]},
                                                     "finishReason": "STOP"}],
                                     "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5}})


def test_client_is_still_the_real_gemini_client_and_charges_each_call(tmp_path):
    clk = FakeClock()
    c, client = _client(tmp_path, clk, per_window=20_000, handler=_ok)   # B on the fixture is ~12k estimated
    assert isinstance(client, GeminiClient) and client_label(client) == "gemini"
    r1 = run(CASCADE, ["B"], tmp_path / "1", client=client, c=c)["B"]
    r2 = run(CASCADE, ["B"], tmp_path / "2", client=client, c=c)["B"]
    assert r1["client"] == r2["client"] == "gemini"
    assert clk.sleeps and clk.sleeps[0] == pytest.approx(65.0, abs=0.1)   # the second B waited for the window
    led = json.loads(client.spacer.budget.ledger.read_text(encoding="utf-8"))
    # after the wait the first call has left the window and is pruned; the second is charged at its estimate
    assert len(led) == 1 and led[0][1] == client.spacer.pending_tokens and led[0][0] >= 1000.0 + 65.0


def test_every_http_attempt_is_charged_retries_included(tmp_path):
    clk = FakeClock()
    n = {"i": 0}

    def flaky(request):
        n["i"] += 1
        return httpx.Response(503, json={"error": {"message": "busy"}}) if n["i"] == 1 else _ok(request)
    c, client = _client(tmp_path, clk, per_window=10_000_000, handler=flaky)
    rec = run(CASCADE, ["B"], tmp_path / "r", client=client, c=c)["B"]
    assert rec["status"] == "ok" and rec["usage"]["http_retries"] == 1
    assert len(json.loads(client.spacer.budget.ledger.read_text(encoding="utf-8"))) == 2


def test_cache_hits_are_not_charged(tmp_path):
    clk = FakeClock()
    c, client = _client(tmp_path, clk, per_window=10_000_000, handler=_ok)
    c.settings.use_cache = True
    run(CASCADE, ["B"], tmp_path / "1", client=client, c=c)
    run(CASCADE, ["B"], tmp_path / "2", client=client, c=c)              # served from the response cache
    assert len(json.loads(client.spacer.budget.ledger.read_text(encoding="utf-8"))) == 1


def test_make_client_uses_token_spacing_and_config_records_it(monkeypatch, tmp_path):
    from eval.baselines.llm import make_client
    monkeypatch.setenv("PIPELINE_RATE_STATE_DIR", str(tmp_path / "state"))
    c = cfg("gemini", tmp=tmp_path)
    client = make_client(c)
    assert isinstance(client, TokenSpacedGeminiClient) and isinstance(client.spacer.inner, CallSpacer)
    assert client.spacer.inner.interval >= 4.5 and client.spacer.budget.budget == 150_000
    assert c.public()["token_spacing"] == {"input_tokens_per_window": 150_000, "window_s": 65.0,
                                           "est_chars_per_token": 2.0}
