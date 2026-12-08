"""Real-browser render check: the page is loaded in headless Chrome (or Edge) against a running demo server, for
every dev incident S01-S10 replayed from the cache, every saved dev replay, and the Failed state. Each page must
finish rendering (body data-rendered = the key), raise no uncaught error, and never show "Unknown execution mode".
Skipped when no browser or no local dev cache is present."""
from __future__ import annotations

import json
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


def _serve(client: str):
    import uvicorn
    from demo import server

    def settings():
        s = server.demo_settings()
        s.client, s.min_call_interval_s, s.cache_dir = client, 0.0, DEMO_CACHE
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
    return f"http://127.0.0.1:{port}", srv, t


@pytest.fixture
def live_server(env):
    base, srv, t = _serve("gemini")
    yield base, env
    srv.should_exit = True
    t.join(10)


@pytest.fixture
def mock_server(env):
    base, srv, t = _serve("mock")
    yield base, env
    srv.should_exit = True
    t.join(10)


def section(dom: str, pattern: str) -> str:
    m = re.search(pattern, dom, re.S)
    return m.group(1) if m else ""


def hero_of(dom: str) -> str:
    return section(dom, r'<section class="card c-hero" id="hero">(.*?)</section>')


def graph_of(dom: str) -> str:
    return section(dom, r'<section class="card c-graph">(.*?)</section>')


def unc_of(dom: str) -> str:
    return section(dom, r'<div id="unc">(.*?)</div>\s*</section>')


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
        # real (non-mock) records keep the real labels
        if not name.startswith("failed") and "S10" not in name:
            g = graph_of(dom)
            for want_txt, where in (("Model-reported likelihood", hero), ("Inferred root cause", g), ("INFERRED ORIGIN (model)", g),
                                    ("Model diagnosis, checked by the verifier", g)):
                if want_txt not in where:
                    problems.append(f"{name}: real label {want_txt!r} missing")
            if "imulated" in hero + g:
                problems.append(f"{name}: real record shows a simulated label")
        if "S10" in name and not name.startswith("failed"):
            if not re.search(r'<div class="summary" id="abstainSummary"><p class="why"[^>]*>No telemetry was received from inventory', hero):
                problems.append(f"{name}: plain abstention summary missing")
            if not re.search(r'<details class="tech" id="techReasoning"><summary>Technical reasoning</summary>.*insufficient_evidence.*inventory / process_crash', hero, re.S):
                problems.append(f"{name}: technical reasoning details missing")
            if re.search(r'<details[^>]*id="techReasoning"[^>]*\sopen', hero):
                problems.append(f"{name}: technical reasoning is not collapsed by default")
    assert not problems, "\n".join(problems)


def test_mock_records_never_look_like_real_inference(mock_server):
    base, tmp = mock_server
    with httpx.Client(base_url=base, timeout=60) as h:
        keys = {run: h.post("/demo/investigate", json={"run": run, "sync": True}).json()["key"] for run in ("S06-7", "S10-7")}
    problems = []
    for run, key in keys.items():
        dom = dump(base, key, tmp / "chrome_profile")
        hero, g, unc = hero_of(dom), graph_of(dom), unc_of(dom)
        badge = (re.search(r'<span id="badgeText">([^<]*)</span>', dom) or [None, ""])[1]
        banner = (re.search(r'<div id="banner" class="banner"[^>]*>([^<]*)</div>', dom) or [None, ""])[1]
        if f'data-rendered="{key}"' not in body_attrs(dom) or "data-error" in body_attrs(dom):
            problems.append(f"{run}: render problem {body_attrs(dom)[:120]}")
        if badge != "Mock client (no model)":
            problems.append(f"{run}: badge {badge!r}")
        if banner != "Mock client: this verifies the plumbing only. It is not AI inference.":
            problems.append(f"{run}: banner {banner!r}")
        visible = re.sub(r"<script.*?</script>", "", dom, flags=re.S)
        if "Model-inferred" in visible or not re.search(r'<section class="card c-so" id="symOrigin"[^>]*\shidden[^>]*>'
                                                        r'<p class="so-line" id="soLine"></p></section>', dom):
            problems.append(f"{run}: symptom-origin panel shown on a mock record")
        for bad in ("Model-reported likelihood", "Inferred root cause", "model diagnosis", "INFERRED ORIGIN"):
            if bad.lower() in (hero + g).lower():
                problems.append(f"{run}: hero/graph contains {bad!r}")
        if "Simulated result. No model was called." not in hero:
            problems.append(f"{run}: simulated eyebrow missing")
        if "Simulated origin (plumbing test)" not in g:
            problems.append(f"{run}: simulated layer label missing")
        if "Simulated: not a real verifier evaluation" not in unc or "First pass" in unc:
            problems.append(f"{run}: uncertainty/verifier block not marked simulated")
        if "<small>Model</small><b>Mock client</b>" not in dom:
            problems.append(f"{run}: run details do not say Mock client")
        if run == "S06-7":
            for want_txt in ("Simulated likelihood (canned, not a model output)", "Affected upstream callers (simulated)"):
                if want_txt not in hero:
                    problems.append(f"{run}: {want_txt!r} missing")
            if "SIMULATED ORIGIN (plumbing test)" not in g:
                problems.append(f"{run}: simulated origin tag missing in the graph")
            if "Input / output tokens (simulated, not real)" not in dom or "Latency (simulated, not real)" not in dom:
                problems.append(f"{run}: tokens/latency not marked simulated")
    assert not problems, "\n".join(problems)


# ---------------------------------------------------------------- symptom vs origin panel: geometry in a real browser

BASELINE_REF = "188c3eb"            # main before the panel: the hero must sit exactly where it did there
SO_VIEWPORTS = [(1920, 1080), (1920, 950), (1536, 730), (1440, 900), (1366, 768), (1366, 650)]
SO_MEASURE = """(() => { const r = s => { const e = document.querySelector(s); if (!e) return null; const b = e.getBoundingClientRect();
  return {top: b.top, bottom: b.bottom, left: b.left, right: b.right, width: b.width, height: b.height, shown: e.offsetParent !== null}; };
  const p = document.querySelector('#soLine'), shown = !!(p && p.offsetParent !== null);
  const read = [...document.querySelectorAll('#hero .origin, #hero > p.why, #abstainSummary p.why, #hero .mono.ok, #hero .lik b')]
    .filter(e => e.offsetParent !== null).map(e => { const b = e.getBoundingClientRect();
      return {what: e.className + ':' + e.innerText.slice(0, 30), top: b.top, bottom: b.bottom, right: b.right,
              clipped: e.scrollWidth > e.clientWidth + 1}; });
  return {hero: r('#hero'), panel: r('#symOrigin'), text: p ? p.textContent : null, read, vh: innerHeight,
          lines: shown ? Math.round(p.getBoundingClientRect().height / parseFloat(getComputedStyle(p).lineHeight)) : null,
          next: (document.querySelector('#hero').nextElementSibling || {}).id || null}; })()"""


class Cdp:
    """Minimal DevTools-protocol driver for one headless browser tab (browser cache off)."""

    def __init__(self, profile: Path):
        websocket = pytest.importorskip("websocket")
        self.proc = subprocess.Popen([BROWSER, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                                      f"--user-data-dir={profile}", "--remote-debugging-port=0", "about:blank"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        port_file, t0 = profile / "DevToolsActivePort", time.time()
        while not port_file.exists() or len(port_file.read_text().split()) < 2:
            assert time.time() - t0 < 30, "browser did not start"
            time.sleep(0.1)
        port = port_file.read_text().split()[0]
        while True:
            try:
                page = next(t for t in httpx.get(f"http://127.0.0.1:{port}/json").json() if t["type"] == "page")
                break
            except Exception:
                assert time.time() - t0 < 30, "no page target"
                time.sleep(0.1)
        self.ws, self.n = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=60), 0
        self.call("Page.enable")
        self.call("Network.enable")
        self.call("Network.setCacheDisabled", cacheDisabled=True)   # the baseline page has the same URL

    def call(self, method, **params):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            r = json.loads(self.ws.recv())
            if r.get("id") == self.n:
                return r.get("result", {})

    def ev(self, js):
        return (self.call("Runtime.evaluate", expression=js, awaitPromise=True, returnByValue=True).get("result") or {}).get("value")

    def wait(self, js, what, timeout=30):
        t0 = time.time()
        while not self.ev(js):
            assert time.time() - t0 < timeout, f"timed out: {what}"
            time.sleep(0.05)

    def viewport(self, w: int, h: int):
        self.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=False)

    def measure(self, url: str, key: str, w: int, h: int) -> dict:
        self.viewport(w, h)
        self.call("Page.navigate", url="about:blank")
        self.call("Page.navigate", url=url)
        self.wait(f"document.body && document.body.dataset.rendered === '{key}'", f"{key} at {w}x{h}")
        time.sleep(0.3)
        self.ev("window.scrollTo(0, 0)")
        return self.ev(SO_MEASURE)

    def close(self):
        self.ws.close()
        self.proc.terminate()
        self.proc.wait(10)


def expected_panel(view: dict) -> str | None:
    """What the panel must say for this record, computed independently of the page."""
    d = view.get("diagnosis") or {}
    if view.get("status") not in ("completed", "ok") or d.get("abstain") or (view.get("mode") or {}).get("key") == "mock":
        return None
    sym = (view.get("causal") or {}).get("symptoms") or {}
    rank = sym.get("error_count_ranking") or []
    if not rank:
        return None
    top = max(c for _, c in rank)
    tops = [s for s, c in rank if c == top]
    origin = d.get("root_cause_component")
    on = next((o for o in sym.get("onsets") or [] if o["service"] == origin), None)
    if len(tops) != 1 or origin == tops[0] or not on or not on.get("eid"):
        return None
    oc = dict(rank).get(origin, 0)
    ln = lambda n: f"{n} line" if n == 1 else f"{n} lines"
    text = (f"Most ERROR/CRITICAL log lines in captured incident telemetry: {tops[0]} ({ln(top)}). Model-inferred origin: "
            f"{origin} ({ln(oc)}). First recorded {origin} anomaly: {on['onset']} UTC ({on['eid']}). Timing is evidence, not "
            f"proof of causation.")
    if oc == 0:
        text += (" 0 means no matching ERROR/CRITICAL log lines in the captured telemetry under this counting definition; "
                 "it does not mean the component was healthy.")
    return text


def test_symptom_origin_panel_geometry_and_readability(live_server, monkeypatch):
    from demo import server
    base, tmp = live_server
    old = subprocess.run(["git", "show", f"{BASELINE_REF}:demo/static/index.html"], cwd=server.REPO, capture_output=True)
    if old.returncode != 0:
        pytest.skip(f"baseline page {BASELINE_REF} not available in this checkout")
    baseline_page = tmp / "baseline_index.html"
    baseline_page.write_bytes(old.stdout)
    with httpx.Client(base_url=base, timeout=60) as h:
        views = {run: h.post("/demo/investigate", json={"run": run, "sync": True}).json() for run in ("S06-7", "S05-7", "S10-7")}
    cdp = Cdp(tmp / "cdp_profile")
    try:
        got, was = {}, {}
        for run, v in views.items():
            for w, hgt in SO_VIEWPORTS:
                got[run, w, hgt] = cdp.measure(f"{base}/demo/app#key={v['key']}", v["key"], w, hgt)
        monkeypatch.setattr(server, "PAGE", baseline_page)          # same server, same records, the page before the panel
        for run, v in views.items():
            for w, hgt in SO_VIEWPORTS:
                was[run, w, hgt] = cdp.measure(f"{base}/demo/app#key={v['key']}", v["key"], w, hgt)
    finally:
        cdp.close()
    problems = []
    for (run, w, hgt), m in got.items():
        b = was[run, w, hgt]
        if b["panel"] is not None:
            problems.append(f"baseline page for {run} already has the panel")
        if any(abs(m["hero"][k] - b["hero"][k]) > 0.5 for k in ("top", "left", "width", "height")):
            problems.append(f"{run} {w}x{hgt}: hero moved or resized: {b['hero']} -> {m['hero']}")
        if m["next"] != "symOrigin":
            problems.append(f"{run}: the panel is not the hero's next sibling")
        # readability: answer, explanation and evidence fully inside the viewport and the hero, nothing clipped
        if not m["read"]:
            problems.append(f"{run} {w}x{hgt}: no hero text found")
        for e in m["read"]:
            if e["top"] < 0 or e["bottom"] > hgt or e["right"] > m["hero"]["right"] + 0.5 or e["clipped"]:
                problems.append(f"{run} {w}x{hgt}: not fully readable: {e}")
        p, want = m["panel"], expected_panel(views[run])
        if want is None:
            if p["shown"] or p["height"] != 0 or run != "S10-7":
                problems.append(f"{run} {w}x{hgt}: panel state wrong (expected hidden)")
            continue
        if m["text"] != want:
            problems.append(f"{run}: panel text {m['text']!r} != {want!r}")
        if not p["shown"] or p["top"] < m["hero"]["bottom"]:
            problems.append(f"{run} {w}x{hgt}: panel not shown below the hero ({p})")
        if (w, hgt) == (1920, 950) and not (0 <= p["top"] and p["bottom"] <= hgt):
            problems.append(f"{run} 1920x950: panel not fully visible ({p['top']:.0f}-{p['bottom']:.0f})")
        if (w, hgt) == (1366, 650) and not (0 <= p["top"] < hgt):
            problems.append(f"{run} 1366x650: panel top {p['top']:.0f} outside the viewport")
        if m["lines"] > 2:
            problems.append(f"{run} {w}x{hgt}: panel wraps to {m['lines']} lines")
    assert not problems, "\n".join(problems)


def test_symptom_origin_follows_incident_switches_and_reloads(live_server):
    """The real switching path (incident picker + Investigate), then a full page reload after each switch: the panel
    always matches the incident on screen, with no stale callout from the previous one."""
    base, tmp = live_server
    cdp = Cdp(tmp / "cdp_switch_profile")
    problems = []
    try:
        cdp.viewport(1920, 1080)
        cdp.call("Page.navigate", url=f"{base}/demo/app")
        cdp.wait("document.querySelector('#run') && document.querySelector('#run').options.length > 0", "picker")
        for run in ("S06-7", "S10-7", "S06-7", "S05-7"):
            old = cdp.ev("document.body.dataset.rendered || ''")
            cdp.ev(f"const s = document.querySelector('#run'); s.value = '{run}'; s.dispatchEvent(new Event('change'));"
                   " document.querySelector('#go').click(); 1")
            cdp.wait(f"document.body.dataset.rendered && document.body.dataset.rendered !== '{old}'", f"switch to {run}", 60)
            key = cdp.ev("document.body.dataset.rendered")
            view = httpx.get(f"{base}/demo/incidents/{key}").json()
            want = expected_panel(view)
            for when in ("after switch", "after reload"):
                if when == "after reload":
                    if f"#key={key}" not in cdp.ev("location.hash"):
                        problems.append(f"{run}: URL hash does not carry the current key")
                    cdp.call("Page.reload", ignoreCache=True)
                    cdp.wait(f"document.body && document.body.dataset.rendered === '{key}'", f"reload {run}")
                time.sleep(0.3)
                st = cdp.ev("""(() => { const c = document.querySelectorAll('#symOrigin'), p = document.querySelector('#soLine');
                  return {n: c.length, shown: c.length === 1 && c[0].offsetParent !== null, text: p.textContent,
                          picker: document.querySelector('#run').value, hero: document.querySelector('#hero').innerText}; })()""")
                if st["n"] != 1:
                    problems.append(f"{run} {when}: {st['n']} panels")
                if want is None and (st["shown"] or st["text"]):
                    problems.append(f"{run} {when}: stale or unexpected panel {st['text']!r}")
                if want is not None and (not st["shown"] or st["text"] != want):
                    problems.append(f"{run} {when}: panel {st['text']!r}, expected {want!r}")
                if view["run"] != run:
                    problems.append(f"{run} {when}: page shows {view['run']}")
        if not problems and expected_panel(httpx.get(f"{base}/demo/incidents/{key}").json()) is None:
            problems.append("the last incident (S05) should show the panel")
    finally:
        cdp.close()
    assert not problems, "\n".join(problems)
