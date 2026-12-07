"""Real-browser render check: the page is loaded in headless Chrome (or Edge) against a running demo server, for
every dev incident S01-S10 replayed from the cache, every saved dev replay, and the Failed state. Each page must
finish rendering (body data-rendered = the key), raise no uncaught error, and never show "Unknown execution mode".
Skipped when no browser or no local dev cache is present."""
from __future__ import annotations

import os
import re
import socket
import subprocess
import threading
import time
from pathlib import Path

import httpx
import pytest

from test_demo_server import DEMO_CACHE, env  # noqa: F401  (fixture reuse)

BROWSERS = [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)/Microsoft/Edge/Application/msedge.exe", "/usr/bin/google-chrome", "/usr/bin/chromium"]
BROWSER = next((b for b in BROWSERS if os.path.isfile(b)), None)
DEV_RUNS = [f"S{i:02d}-7" for i in range(1, 11)]

pytestmark = [pytest.mark.skipif(BROWSER is None, reason="no Chrome/Edge"),
              pytest.mark.skipif(len(list(DEMO_CACHE.glob("*.json"))) < 10, reason="local dev cache not present")]


@pytest.fixture
def live_server(env):
    import uvicorn
    from demo import server

    def settings():
        s = server.demo_settings()
        s.client, s.min_call_interval_s, s.cache_dir = "gemini", 0.0, DEMO_CACHE
        return s
    with socket.socket() as sk:
        sk.bind(("127.0.0.1", 0))
        port = sk.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(server.create_demo_app(settings_factory=settings), host="127.0.0.1",
                                        port=port, log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    while not srv.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}", env
    srv.should_exit = True
    t.join(10)


def dump(base: str, key: str, profile: Path) -> str:
    out = subprocess.run([BROWSER, "--headless=new", "--disable-gpu", f"--user-data-dir={profile}",
                          "--virtual-time-budget=8000", "--dump-dom", f"{base}/demo/app#key={key}"],
                         capture_output=True, text=True, encoding="utf-8", timeout=90)
    return out.stdout


def body_attrs(dom: str) -> str:
    m = re.search(r"<body([^>]*)>", dom)
    return m.group(1) if m else ""


def test_every_page_renders_in_a_real_browser(live_server):
    base, tmp = live_server
    keys = {}
    with httpx.Client(base_url=base, timeout=60) as h:
        for run in DEV_RUNS:
            keys[f"cached {run}"] = h.post("/demo/investigate", json={"run": run, "sync": True}).json()["key"]
        for s in h.get("/demo/incidents").json()["saved"]:
            keys[f"saved {s['run']}"] = s["key"]
        keys["failed S05-7"] = h.post("/demo/investigate", json={"run": "S05-7", "sync": True, "use_cache": False}).json()["key"]
    assert len(keys) == 21
    problems = []
    for name, key in keys.items():
        dom = dump(base, key, tmp / "chrome_profile")
        attrs = body_attrs(dom)
        if f'data-rendered="{key}"' not in attrs:
            problems.append(f"{name}: did not finish rendering ({attrs.strip()[:120]})")
        if "data-error" in attrs:
            problems.append(f"{name}: uncaught error {re.search(r'data-error=\"([^\"]*)', attrs).group(1)}")
        badge = (re.search(r'<span id="badgeText">([^<]*)</span>', dom) or [None, ""])[1]
        hero = (re.search(r'<section class="card c-hero" id="hero">(.*?)</section>', dom, re.S) or [None, ""])[1]
        banner = (re.search(r'<div id="banner" class="banner"[^>]*>([^<]*)</div>', dom) or [None, ""])[1]
        want = "Failed" if name.startswith("failed") else "Saved investigation replay" if name.startswith("saved") else "Cached model response"
        if badge != want:
            problems.append(f"{name}: badge {badge!r}, expected {want!r}")
        if name.startswith("failed") and not banner.startswith("Configuration failure: no API key is set. No model call was made."):
            problems.append(f"{name}: configuration-failure wording missing ({banner[:80]!r})")
        if "S10" in name and not name.startswith("failed") and "Insufficient evidence to name a root cause" not in hero:
            problems.append(f"{name}: abstention hero missing")
        if not name.startswith("failed") and "S10" not in name and "Likely originating component" not in hero:
            problems.append(f"{name}: diagnosis hero missing")
    assert not problems, "\n".join(problems)
