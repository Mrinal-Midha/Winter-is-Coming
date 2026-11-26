"""One microservice process. Usage: python -m env.service <name>

Call graph (docs/topology.json):  gateway -> orders -> payments -> db ;  orders -> inventory -> db

Configuration comes from environment variables set by the scenario runner:
  ENV_PORT, ENV_PARTS_DIR (where telemetry part files go), ENV_ADMIN_TOKEN, ENV_SEED, ENV_NOISY ("1" = this
  service has a chatty but harmless background problem).

The private control interface lives under /__ctl/ and is guarded by ENV_ADMIN_TOKEN. Requests to it are never
recorded in telemetry: they bypass the request wrapper, and uvicorn's own access log is turned off.
"""
from __future__ import annotations

import asyncio
import math
import os
import random
import sys
import threading
import time

import httpx
import psutil
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .config import HOST, PORTS
from .telemetry import Telemetry, new_id

METRIC_INTERVAL_S = 5.0

NAME = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("ENV_SERVICE", "gateway")
PORT = int(os.environ.get("ENV_PORT", PORTS[NAME]))
TOKEN = os.environ.get("ENV_ADMIN_TOKEN", "")
NOISY = os.environ.get("ENV_NOISY") == "1"
rng = random.Random(int(os.environ.get("ENV_SEED", "1")) * 101 + sorted(PORTS).index(NAME))
tel = Telemetry(NAME, os.environ.get("ENV_PARTS_DIR", "."))

# ------------------------------------------------------------------ configuration (normal values)
CONFIG = {
    "call_timeout_ms": {"gateway": 3000, "orders": 1500}.get(NAME, 1000),   # timeout for calls to dependencies
    "db_timeout_ms": 1000,           # payments / inventory: timeout of one db query call
    "pool_size": {"db": 20}.get(NAME, 10),   # db: max connections; payments/inventory: db client pool
    "pool_wait_ms": 1000,            # how long a request waits for a free pooled connection
    "statement_timeout_ms": 2000,    # db only
}

# ------------------------------------------------------------------ live fault state (set via /__ctl/)
STATE = {"delay_ms": 0.0, "delay_ramp_s": 0.0, "delay_since": 0.0,
         "fail_rate": 0.0, "fail_status": 500,
         "cpu_target": 0.0, "cpu_ramp_s": 0.0, "cpu_since": 0.0}
_ballast: list[bytes] = []


def current_delay_ms() -> float:
    d = STATE["delay_ms"]
    if d <= 0:
        return 0.0
    if STATE["delay_ramp_s"] > 0:
        d *= min(1.0, (time.time() - STATE["delay_since"]) / STATE["delay_ramp_s"])
    return d * rng.uniform(0.85, 1.15)


# ------------------------------------------------------------------ connection pool
class Pool:
    def __init__(self, size: int):
        self.size = size
        self.in_use = 0
        self.peak = 0
        self._cond = asyncio.Condition()

    async def acquire(self, timeout_s: float) -> None:
        async with self._cond:
            await asyncio.wait_for(self._cond.wait_for(lambda: self.in_use < self.size), timeout_s)
            self.in_use += 1
            self.peak = max(self.peak, self.in_use)

    async def release(self) -> None:
        async with self._cond:
            self.in_use -= 1
            self._cond.notify_all()

    async def resize(self, size: int) -> None:
        async with self._cond:
            self.size = size
            self._cond.notify_all()

    def take_peak(self) -> int:
        p, self.peak = self.peak, self.in_use
        return p


POOL: Pool | None = None  # created on startup for payments, inventory and db


# ------------------------------------------------------------------ request statistics for metrics
class Stats:
    def __init__(self):
        self.durations: list[float] = []
        self.errors = 0
        self.inflight: dict[str, float] = {}

    def take(self):
        d, e = self.durations, self.errors
        self.durations, self.errors = [], 0
        return d, e


STATS = Stats()


class Fail(Exception):
    """A request that ends with an HTTP error. span_status is 'error' or 'timeout'."""
    def __init__(self, code: int, msg: str, span_status: str = "error"):
        super().__init__(msg)
        self.code, self.msg, self.span_status = code, msg, span_status


class Ctx:
    def __init__(self, request: Request):
        h = request.headers
        self.trace_id = h.get("x-trace-id") or new_id(8)
        self.parent = h.get("x-parent-span")
        self.request_id = h.get("x-request-id") or "req-" + new_id(6)
        self.span_id = new_id(6)

    def headers(self) -> dict:
        return {"x-trace-id": self.trace_id, "x-parent-span": self.span_id, "x-request-id": self.request_id}

    def log(self, level: str, msg: str, **extra) -> None:
        tel.log(level, msg, self.trace_id, self.request_id, **extra)


app = FastAPI()
client: httpx.AsyncClient | None = None


async def traced(request: Request, operation: str, handler):
    """Run one request: span, stats, fault effects and the generic error handler."""
    ctx = Ctx(request)
    start = time.time()
    STATS.inflight[ctx.span_id] = start
    code, status, body = 200, "ok", None
    try:
        if NAME != "db":
            d = current_delay_ms()
            if d > 0:
                await asyncio.sleep(d / 1000.0)
        natural = {"gateway": 0.0, "db": 0.0}.get(NAME, 0.004)
        if rng.random() < max(STATE["fail_rate"], natural):
            raise RuntimeError("request handler raised")
        body = await handler(ctx)
    except Fail as f:
        code, status, body = f.code, f.span_status, {"error": f.msg}
    except Exception as ex:  # generic 500 path, same for every unexpected failure
        code = STATE["fail_status"] if STATE["fail_rate"] > 0 else 500
        status, body = "error", {"error": "internal error"}
        ctx.log("ERROR", f"unhandled error while processing {operation}", status=code, exc=type(ex).__name__)
    dur_ms = (time.time() - start) * 1000.0
    STATS.inflight.pop(ctx.span_id, None)
    STATS.durations.append(dur_ms)
    if code >= 500:
        STATS.errors += 1
    tel.span(ctx.trace_id, ctx.span_id, ctx.parent, operation, start, dur_ms, status)
    if NAME == "gateway":
        level = "ERROR" if code >= 500 else ("WARN" if dur_ms > 1000 else "INFO")
        ctx.log(level, f"{request.method} {request.url.path} {code} {int(dur_ms)}ms",
                method=request.method, path=request.url.path, status=code, duration_ms=int(dur_ms))
    return JSONResponse(body if body is not None else {}, status_code=code)


async def call(ctx: Ctx, target: str, method: str, path: str, payload: dict | None = None,
               timeout_ms: float | None = None, retries: int = 0) -> dict:
    """HTTP call to a dependency with timeout and bounded retries (exponential backoff with jitter)."""
    timeout_ms = timeout_ms or CONFIG["call_timeout_ms"]
    url = f"http://{HOST}:{PORTS[target]}{path}"
    why, span_status = "", "error"
    for attempt in range(retries + 1):
        t0 = time.time()
        try:
            r = await client.request(method, url, json=payload, headers=ctx.headers(),
                                     timeout=httpx.Timeout(timeout_ms / 1000.0))
            if r.status_code < 500:
                return r.json()
            why, span_status = f"{target} returned {r.status_code}", "error"
        except httpx.ConnectError:
            why, span_status = f"connection refused by {target}", "error"
        except httpx.ConnectTimeout:
            why, span_status = f"could not connect to {target} within {int(timeout_ms)}ms", "timeout"
        except httpx.TimeoutException:
            why, span_status = f"timeout calling {target} after {int((time.time() - t0) * 1000)}ms", "timeout"
        except httpx.TransportError as ex:
            why, span_status = f"connection to {target} failed ({type(ex).__name__})", "error"
        if attempt < retries:
            ctx.log("WARN", f"retrying call to {target}: {why}", attempt=attempt + 2, max_attempts=retries + 1)
            await asyncio.sleep((0.05 * 2 ** attempt) * rng.uniform(0.8, 1.2))
    ctx.log("ERROR", f"call to {target} failed: {why}", target=target, path=path)
    raise Fail(504 if span_status == "timeout" else 502, why, span_status)


async def db_query(ctx: Ctx, stmt: str) -> dict:
    """payments / inventory: borrow a pooled db connection and run one statement (2 retries on failure)."""
    try:
        await POOL.acquire(CONFIG["pool_wait_ms"] / 1000.0)
    except asyncio.TimeoutError:
        ctx.log("ERROR", f"timed out waiting for a db connection after {CONFIG['pool_wait_ms']}ms",
                pool_size=POOL.size, in_use=POOL.in_use)
        raise Fail(503, "db pool timeout", "timeout")
    try:
        return await call(ctx, "db", "POST", "/query", {"stmt": stmt}, timeout_ms=CONFIG["db_timeout_ms"], retries=2)
    finally:
        await POOL.release()


# ------------------------------------------------------------------ routes per service
if NAME == "gateway":
    @app.post("/api/checkout")
    async def checkout(request: Request):
        async def h(ctx):
            items = [{"sku": f"sku-{rng.randint(1000, 1099)}", "qty": rng.randint(1, 3)} for _ in range(rng.randint(1, 3))]
            return await call(ctx, "orders", "POST", "/orders", {"items": items})
        return await traced(request, "POST /api/checkout", h)

    @app.get("/api/catalog")
    async def catalog(request: Request):
        async def h(ctx):
            return await call(ctx, "orders", "GET", "/orders/browse")
        return await traced(request, "GET /api/catalog", h)

elif NAME == "orders":
    @app.post("/orders")
    async def create_order(request: Request):
        payload = await request.json()

        async def h(ctx):
            await call(ctx, "inventory", "POST", "/reserve", payload, retries=1)
            total = sum(i["qty"] for i in payload.get("items", [])) * 19.99
            res = await call(ctx, "payments", "POST", "/charge", {"amount": round(total, 2)}, retries=1)
            return {"order_id": "ord-" + new_id(5), "charge": res.get("charge_id")}
        return await traced(request, "create_order", h)

    @app.get("/orders/browse")
    async def browse(request: Request):
        async def h(ctx):
            return await call(ctx, "inventory", "GET", "/stock", retries=1)
        return await traced(request, "browse", h)

elif NAME == "payments":
    @app.post("/charge")
    async def charge(request: Request):
        await request.json()

        async def h(ctx):
            if NOISY and rng.random() < 0.35:
                ctx.log("ERROR", "card verification declined by issuer (do_not_honor)", decline_code="05")
            await db_query(ctx, "INSERT charge")
            return {"charge_id": "ch-" + new_id(5)}
        return await traced(request, "charge", h)

elif NAME == "inventory":
    CACHE_HIT = 0.7

    @app.get("/stock")
    async def stock(request: Request):
        async def h(ctx):
            if rng.random() < CACHE_HIT:
                return {"skus": 100, "source": "cache"}
            if rng.random() < 0.3:
                ctx.log("INFO", "cache miss for stock listing, reading from db", cache="stock")
            await db_query(ctx, "SELECT stock")
            return {"skus": 100, "source": "db"}
        return await traced(request, "get_stock", h)

    @app.post("/reserve")
    async def reserve(request: Request):
        await request.json()

        async def h(ctx):
            await db_query(ctx, "UPDATE stock")
            return {"reserved": True}
        return await traced(request, "reserve", h)

elif NAME == "db":
    @app.post("/query")
    async def query(request: Request):
        body = await request.json()
        stmt = body.get("stmt", "SELECT 1")

        async def h(ctx):
            try:
                await POOL.acquire(CONFIG["pool_wait_ms"] / 1000.0)
            except asyncio.TimeoutError:
                ctx.log("ERROR", "too many clients: no free connection slot", max_connections=POOL.size)
                raise Fail(503, "too many connections", "error")
            try:
                work = rng.uniform(3, 15) if rng.random() > 0.012 else rng.uniform(320, 900)
                work += current_delay_ms()
                limit = CONFIG["statement_timeout_ms"]
                if work > limit:
                    await asyncio.sleep(limit / 1000.0)
                    ctx.log("ERROR", "canceling statement due to statement timeout", stmt=stmt)
                    raise Fail(500, "statement timeout", "timeout")
                await asyncio.sleep(work / 1000.0)
                if work > 300:
                    ctx.log("WARN", f"slow query: {stmt} took {int(work)}ms", stmt=stmt, duration_ms=int(work))
                return {"rows": 1}
            finally:
                await POOL.release()
        return await traced(request, stmt, h)


# ------------------------------------------------------------------ background loops
async def metrics_loop():
    proc = psutil.Process()
    proc.cpu_percent(None)
    nxt = math.floor(time.time() / METRIC_INTERVAL_S) * METRIC_INTERVAL_S
    while True:
        nxt += METRIC_INTERVAL_S
        while time.time() < nxt:
            await asyncio.sleep(max(0.01, nxt - time.time()))
        durs, errs = STATS.take()
        n = len(durs)
        if n:
            p95 = sorted(durs)[min(n - 1, int(math.ceil(0.95 * n)) - 1)]
        else:
            p95 = 0.0
        if STATS.inflight:  # requests still running count with their current age
            p95 = max(p95, (time.time() - min(STATS.inflight.values())) * 1000.0)
        tel.metric("request_rate", n / METRIC_INTERVAL_S, nxt)
        tel.metric("error_rate", (errs / n) if n else 0.0, nxt)
        tel.metric("p95_latency_ms", p95, nxt)
        tel.metric("cpu_pct", proc.cpu_percent(None), nxt)
        tel.metric("mem_mb", proc.memory_info().rss / 1048576.0, nxt)
        if POOL is not None:
            tel.metric("pool_in_use", POOL.take_peak(), nxt)
            tel.metric("pool_size", POOL.size, nxt)


async def housekeeping_loop():
    """Ordinary background chatter every real service has."""
    msgs = {
        "gateway": [("INFO", "upstream health check passed", {"upstream": "orders"})],
        "orders": [("INFO", "order outbox flushed", {"batch": 0})],
        "payments": [("INFO", "settlement batch flushed", {"batch": 0})],
        "inventory": [("INFO", "stock cache refreshed", {"entries": 100})],
        "db": [("INFO", "checkpoint complete", {"buffers_written": 0}),
               ("INFO", "automatic vacuum of table stock", {"pages_removed": 0})],
    }[NAME]
    while True:
        await asyncio.sleep(rng.uniform(12, 20))
        level, msg, extra = rng.choice(msgs)
        extra = {k: rng.randint(5, 400) for k in extra}
        tel.log(level, msg, **extra)


async def noisy_loop():
    """A chatty but harmless problem (stale feed, declines): errors that do not hurt request handling."""
    while True:
        await asyncio.sleep(rng.uniform(1.0, 2.5))
        if NAME == "inventory":
            if rng.random() < 0.7:
                tel.log("ERROR", "stock feed sync failed: supplier feed returned 503, serving cached stock levels",
                        feed="supplier-eu", http_status=503)
            else:
                tel.log("WARN", f"stock cache is stale by {rng.randint(40, 400)}s", cache="stock")
        elif NAME == "payments":
            tel.log("WARN", "fraud scoring slow, falling back to default risk score", provider="riskscore")
        else:
            tel.log("WARN", "dependency health probe flapping", probe="tcp")


async def leak_loop(interval_s: float):
    """Borrow a pooled connection every interval and never give it back."""
    while True:
        await asyncio.sleep(interval_s)
        try:
            await POOL.acquire(3600)
        except asyncio.TimeoutError:
            pass


async def memory_loop(mb_per_s: float):
    step = 0.1
    while True:
        _ballast.append(b"\x01" * int(mb_per_s * step * 1048576))
        await asyncio.sleep(step)


def cpu_thread():
    while True:
        tgt = STATE["cpu_target"]
        if tgt <= 0:
            time.sleep(0.05)
            continue
        if STATE["cpu_ramp_s"] > 0:
            tgt *= min(1.0, (time.time() - STATE["cpu_since"]) / STATE["cpu_ramp_s"])
        end = time.perf_counter() + 0.02 * tgt
        x = 0
        while time.perf_counter() < end:
            x += 1
        time.sleep(0.02 * (1 - tgt) + 0.0001)


@app.on_event("startup")
async def startup():
    global client, POOL
    client = httpx.AsyncClient(limits=httpx.Limits(max_connections=200, max_keepalive_connections=50))
    if NAME in ("payments", "inventory", "db"):
        POOL = Pool(CONFIG["pool_size"])
    asyncio.get_running_loop().create_task(metrics_loop())
    asyncio.get_running_loop().create_task(housekeeping_loop())
    if NOISY:
        asyncio.get_running_loop().create_task(noisy_loop())
    tel.log("INFO", "service started", port=PORT, version="1.8.3")


# ------------------------------------------------------------------ private control interface (never recorded)
def _authorised(request: Request) -> bool:
    return bool(TOKEN) and request.headers.get("x-ctl-token") == TOKEN


@app.get("/__ctl/ready")
async def ctl_ready(request: Request):
    return JSONResponse({"ok": _authorised(request)}, status_code=200 if _authorised(request) else 403)


@app.post("/__ctl/apply")
async def ctl_apply(request: Request):
    if not _authorised(request):
        return JSONResponse({}, status_code=403)
    body = await request.json()
    action, a = body.get("action"), body.get("args", {})
    now = time.time()
    loop = asyncio.get_running_loop()
    if action == "delay":
        STATE.update(delay_ms=float(a["delay_ms"]), delay_ramp_s=float(a.get("ramp_s", 0)), delay_since=now)
    elif action == "fail":
        STATE.update(fail_rate=float(a["rate"]), fail_status=int(a.get("status", 500)))
    elif action == "config":
        key, val = a["key"], a["value"]
        CONFIG[key] = val
        if key == "pool_size" and POOL is not None:
            await POOL.resize(int(val))
    elif action == "leak":
        loop.create_task(leak_loop(float(a.get("interval_s", 2.0))))
    elif action == "memory":
        loop.create_task(memory_loop(float(a.get("mb_per_s", 4.0))))
    elif action == "cpu":
        STATE.update(cpu_target=float(a.get("target", 0.95)), cpu_ramp_s=float(a.get("ramp_s", 0)), cpu_since=now)
        for _ in range(int(a.get("threads", 6))):  # several busy workers compete with request handling
            threading.Thread(target=cpu_thread, daemon=True).start()
    elif action == "halt":
        if a.get("mode") == "logged":
            tel.log("CRITICAL", "fatal error in request worker, process exiting",
                    exc="SystemError", detail="event loop state corrupted", exit_code=1)
        loop.call_later(0.05, os._exit, 1)
    else:
        return JSONResponse({"ok": False}, status_code=400)
    return {"ok": True}


if __name__ == "__main__":
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning", access_log=False)
