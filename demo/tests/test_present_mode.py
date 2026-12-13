"""Presenter mode (?present=1) in a real browser.

1. Default mode (no parameter, or any value other than 1): the page lays out exactly as the base commit's page did,
   for S06, S05 and S10 at 1920x1080 and 1366x768 (hero, symptom-origin panel, every card, header, nav, timeline).
2. Present mode: about 125% size; the hero answer, its explanation and the symptom-origin panel are fully inside the
   viewport at 1920x1080; at 1366x768 nothing is clipped, overflows the page width or overlaps.
Skipped when no browser or no local dev cache is present (same rules as test_browser_render)."""
from __future__ import annotations

import subprocess

import httpx
import pytest

from test_browser_render import BROWSER, Cdp, live_server  # noqa: F401  (fixture reuse)
from test_demo_server import DEMO_CACHE, env  # noqa: F401  (fixture reuse)

pytestmark = [pytest.mark.skipif(BROWSER is None, reason="no Chrome/Edge"),
              pytest.mark.skipif(len(list(DEMO_CACHE.glob("*.json"))) < 10, reason="local dev cache not present")]

BASE_REF = "1bc9cee"                  # main before presenter mode (round2-demo-final-6, with human control): the default page must lay out exactly as it did
RUNS = ("S06-7", "S05-7", "S10-7")
VIEWPORTS = [(1920, 1080), (1366, 768)]

# geometry of everything that could move: rounded rects keyed by a stable name
LAYOUT = """(() => { const out = {}, vis = e => e.offsetParent !== null || getComputedStyle(e).position === 'fixed';
  const put = (name, e) => { if (!e || !vis(e)) { out[name] = null; return; } const b = e.getBoundingClientRect();
    out[name] = [b.left, b.top, b.width, b.height].map(x => Math.round(x * 10) / 10); };
  ['header', 'nav', 'main', '#banner', '#setLine', '#hero', '#symOrigin', '#hero .origin', '#hero .meta', '#graph',
   '#timeline', '#details', '#act', '#unc', '.logo', '.picker', '#badge', '#go'].forEach(s => put(s, document.querySelector(s)));
  document.querySelectorAll('#content .card').forEach((e, i) => put('card' + i, e));
  document.querySelectorAll('#hero p.why, #timeline .ev, nav .item').forEach((e, i) => put('text' + i, e));
  out.bodyClass = document.body.className; out.muted = getComputedStyle(document.querySelector('.hint')).color;
  out.font = getComputedStyle(document.querySelector('#hero .origin')).fontSize;
  out.docW = document.documentElement.scrollWidth; out.docH = document.documentElement.scrollHeight;
  return out; })()"""

# present-mode checks: readability at the top of the page, clipping, page overflow and overlaps
PRESENT = """(() => { const vis = e => e && e.offsetParent !== null;
  const R = e => { const b = e.getBoundingClientRect(); return {top: b.top, bottom: b.bottom, left: b.left, right: b.right}; };
  const name = e => (e.id ? '#' + e.id : e.tagName.toLowerCase() + (e.className && typeof e.className === 'string' ? '.' + e.className.split(' ')[0] : ''))
    + ':' + (e.innerText || '').slice(0, 24).replace(/\\s+/g, ' ');
  const hit = (a, b) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1;
  const read = [...document.querySelectorAll('#hero .origin, #hero > p.why, #abstainSummary p.why, #symOrigin')].filter(vis)
    .map(e => ({what: name(e), ...R(e)}));
  const clipped = [...document.querySelectorAll('body *')].filter(e => vis(e) && !['SCRIPT', 'STYLE', 'OPTION'].includes(e.tagName))
    .filter(e => { const s = getComputedStyle(e); return (s.overflowX !== 'visible' && e.scrollWidth > e.clientWidth + 1)
      || (s.overflowY !== 'visible' && s.overflowY !== 'auto' && e.scrollHeight > e.clientHeight + 1); }).map(name);
  const groups = {header: [...document.querySelectorAll('header > *')], cards: [...document.querySelectorAll('#content > *, .c-side > .card')],
    hero: [...document.querySelectorAll('#hero .hero-top, #hero .origin, #hero > p.why, #hero .meta, #hero .summary, #hero details')],
    meta: [...document.querySelectorAll('#hero .meta > *')], toggles: [...document.querySelectorAll('#toggles > .tog')]};
  const overlaps = [];
  for (const [g, els] of Object.entries(groups)) { const v = els.filter(vis).filter(e => !e.classList.contains('c-side'));
    for (let i = 0; i < v.length; i++) for (let j = i + 1; j < v.length; j++)
      if (hit(R(v[i]), R(v[j]))) overlaps.push(g + ': ' + name(v[i]) + ' / ' + name(v[j])); }
  const header = document.querySelector('header'), hb = R(header), outside = [...header.children].filter(vis)
    .filter(e => { const b = R(e); return b.left < hb.left - 0.5 || b.right > hb.right + 0.5 || b.right > innerWidth + 0.5; }).map(name);
  return {present: document.body.classList.contains('present'), vw: innerWidth, vh: innerHeight,
    docW: document.documentElement.scrollWidth, read, clipped, overlaps, outside,
    hero: R(document.querySelector('#hero')), logoH: R(document.querySelector('.logo')).bottom - R(document.querySelector('.logo')).top}; })()"""


def load(cdp: Cdp, url: str, key: str, w: int, h: int, js: str) -> dict:
    cdp.viewport(w, h)
    cdp.call("Page.navigate", url="about:blank")
    cdp.call("Page.navigate", url=url)
    cdp.wait(f"document.body && document.body.dataset.rendered === '{key}'", f"{key} at {w}x{h}")
    cdp.ev("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    cdp.ev("window.scrollTo(0, 0)")
    return cdp.ev(js)


@pytest.fixture
def views(live_server):
    base, _ = live_server
    with httpx.Client(base_url=base, timeout=60) as h:
        return {run: h.post("/demo/investigate", json={"run": run, "sync": True}).json() for run in RUNS}


def test_default_mode_lays_out_exactly_like_the_base_page(live_server, views, monkeypatch):
    from demo import server
    base, tmp = live_server
    old = subprocess.run(["git", "show", f"{BASE_REF}:demo/static/index.html"], cwd=server.REPO, capture_output=True)
    if old.returncode != 0:
        pytest.skip(f"base page {BASE_REF} not available in this checkout")
    assert b"present" not in old.stdout, "the base page already has presenter mode"
    base_page = tmp / "base_index.html"
    base_page.write_bytes(old.stdout)
    cdp = Cdp(tmp / "cdp_default_profile")
    try:
        got, was = {}, {}
        for run, v in views.items():
            for w, h in VIEWPORTS:
                for q in ("", "?present=0", "?present=yes"):          # anything but present=1 is default mode
                    got[run, w, h, q] = load(cdp, f"{base}/demo/app{q}#key={v['key']}", v["key"], w, h, LAYOUT)
        monkeypatch.setattr(server, "PAGE", base_page)               # same server, same records, the base page
        for run, v in views.items():
            for w, h in VIEWPORTS:
                was[run, w, h] = load(cdp, f"{base}/demo/app#key={v['key']}", v["key"], w, h, LAYOUT)
    finally:
        cdp.close()
    problems = []
    for (run, w, h, q), m in got.items():
        b = was[run, w, h]
        if m["bodyClass"]:
            problems.append(f"{run} {w}x{h} {q or 'no parameter'}: body class {m['bodyClass']!r}")
        diff = {k: (b.get(k), m.get(k)) for k in set(b) | set(m) if b.get(k) != m.get(k)}
        if diff:
            problems.append(f"{run} {w}x{h} {q or 'no parameter'}: differs from {BASE_REF}: {diff}")
        if m["#hero"] is None or b["#hero"] is None:
            problems.append(f"{run} {w}x{h}: no hero measured")
    assert len(got) == 18 and not problems, "\n".join(problems)


def test_present_mode_is_larger_readable_and_unclipped(live_server, views):
    base, tmp = live_server
    cdp = Cdp(tmp / "cdp_present_profile")
    try:
        m, d = {}, {}
        for run, v in views.items():
            for w, h in VIEWPORTS:
                m[run, w, h] = load(cdp, f"{base}/demo/app?present=1#key={v['key']}", v["key"], w, h, PRESENT)
                d[run, w, h] = load(cdp, f"{base}/demo/app#key={v['key']}", v["key"], w, h, PRESENT)
    finally:
        cdp.close()
    problems = []
    for (run, w, h), p in m.items():
        if not p["present"] or d[run, w, h]["present"]:
            problems.append(f"{run} {w}x{h}: present class wrong ({p['present']}, default {d[run, w, h]['present']})")
        ratio = p["logoH"] / d[run, w, h]["logoH"]
        if not 1.2 <= ratio <= 1.3:
            problems.append(f"{run} {w}x{h}: size ratio {ratio:.3f}, expected about 1.25")
        whats = [r["what"].split(":")[0] for r in p["read"]]
        need = ["div.origin", "p.why"] + (["#symOrigin"] if run != "S10-7" else [])
        if any(n not in whats for n in need):
            problems.append(f"{run} {w}x{h}: missing {need} in {whats}")
        if (w, h) == (1920, 1080):
            for r in p["read"]:
                if r["top"] < 0 or r["bottom"] > h or r["left"] < 0 or r["right"] > w:
                    problems.append(f"{run} 1920x1080: not fully inside the viewport: {r}")
        if p["docW"] > p["vw"]:
            problems.append(f"{run} {w}x{h}: page wider than the viewport ({p['docW']} > {p['vw']})")
        for k in ("clipped", "overlaps", "outside"):
            if p[k]:
                problems.append(f"{run} {w}x{h}: {k}: {p[k]}")
    assert len(m) == 6 and not problems, "\n".join(problems)
