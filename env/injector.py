"""Fault controller: turns one scenario fault (mechanism + params) into one real action on a running service.

It talks to the service's private control interface (/__ctl/apply, token-guarded). That interface is never
recorded in telemetry, so the telemetry only shows the service's own behaviour after the change.

Mechanism -> action
  latency_injection    delay      every request of the service waits delay_ms (optionally ramped up over ramp_s)
  error_injection      fail       a fraction `rate` of requests fail fast through the service's generic 500 path
  bad_config_value     config     one live configuration value is changed (db_timeout_ms, call_timeout_ms,
                                  statement_timeout_ms or pool_size)
  resource_exhaustion  leak       a pooled db connection is borrowed every interval_s and never returned
                       memory     the process allocates mb_per_s until the memory limit kills it
                       cpu        a busy thread burns CPU, ramping to `target` share of a core over ramp_s
  process_crash        halt       the process exits (mode "logged": it logs a fatal error first; "silent": it just dies)
"""
from __future__ import annotations

import httpx

from .config import HOST, PORTS


def action_for(mechanism: str, params: dict) -> tuple[str, dict]:
    p = dict(params)
    if mechanism == "latency_injection":
        return "delay", {"delay_ms": p["delay_ms"], "ramp_s": p.get("ramp_s", 0)}
    if mechanism == "error_injection":
        return "fail", {"rate": p["rate"], "status": p.get("status", 500)}
    if mechanism == "bad_config_value":
        return "config", {"key": p["key"], "value": p["value"]}
    if mechanism == "resource_exhaustion":
        kind = p["kind"]
        if kind == "connection_leak":
            return "leak", {"interval_s": p.get("interval_s", 2.0)}
        if kind == "memory":
            return "memory", {"mb_per_s": p.get("mb_per_s", 4.0)}
        if kind == "cpu":
            return "cpu", {"target": p.get("target", 0.95), "ramp_s": p.get("ramp_s", 0), "threads": p.get("threads", 2)}
        raise ValueError(f"unknown resource kind {kind!r}")
    if mechanism == "process_crash":
        return "halt", {"mode": p.get("mode", "logged")}
    raise ValueError(f"unknown mechanism {mechanism!r}")


def apply(service: str, mechanism: str, params: dict, token: str) -> None:
    action, args = action_for(mechanism, params)
    url = f"http://{HOST}:{PORTS[service]}/__ctl/apply"
    try:
        r = httpx.post(url, json={"action": action, "args": args}, headers={"x-ctl-token": token}, timeout=5.0)
        r.raise_for_status()
    except httpx.TransportError:
        if action != "halt":  # a halting process may drop the connection before answering
            raise
