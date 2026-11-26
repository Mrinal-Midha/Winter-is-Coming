"""Open-loop load generator: Poisson arrivals at the gateway (checkout and catalog browsing).

Open loop means new requests keep arriving at the configured rate even when the system is slow, as real users do,
so a slow dependency builds up concurrency instead of quietly reducing the load.
"""
from __future__ import annotations

import asyncio
import random
import threading

import httpx

from .config import HOST, PORTS


class LoadGenerator:
    def __init__(self, rate_rps: float, seed: int, checkout_share: float = 0.55):
        self.rate, self.share = rate_rps, checkout_share
        self.rng = random.Random(seed)
        self.sent = 0
        self.status: dict[int, int] = {}
        self._stop = threading.Event()
        self._thread = threading.Thread(target=lambda: asyncio.run(self._main()), daemon=True)

    def start(self):
        self._thread.start()

    def stop(self, grace_s: float = 4.0):
        self._stop.set()
        self._thread.join(grace_s + 2)

    async def _one(self, client: httpx.AsyncClient):
        base = f"http://{HOST}:{PORTS['gateway']}"
        try:
            if self.rng.random() < self.share:
                r = await client.post(base + "/api/checkout", json={"cart": self.rng.randint(1, 9999)})
            else:
                r = await client.get(base + "/api/catalog")
            self.status[r.status_code] = self.status.get(r.status_code, 0) + 1
        except httpx.HTTPError:
            self.status[0] = self.status.get(0, 0) + 1

    async def _main(self):
        async with httpx.AsyncClient(timeout=6.0, limits=httpx.Limits(max_connections=200)) as client:
            tasks = set()
            while not self._stop.is_set():
                await asyncio.sleep(self.rng.expovariate(self.rate))
                t = asyncio.create_task(self._one(client))
                tasks.add(t)
                t.add_done_callback(tasks.discard)
                self.sent += 1
            if tasks:
                await asyncio.wait(tasks, timeout=4.0)
