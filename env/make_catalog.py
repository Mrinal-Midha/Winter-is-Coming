"""Write docs/scenario_catalog.md from the scenario files.  python -m env.make_catalog

One entry per scenario: pattern, split, class, ground truth, plain-language rationale for the class and the
distinguishing evidence (or why there is none). Canaries are never copied.
"""
from __future__ import annotations

import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

RATIONALE = {
    "S01": "Signature case. payments' own spans and p95 slow down first while its db calls, CPU, memory and pool stay normal; orders then times out and the gateway logs the most errors. The ordering and the span tree separate latency in payments from every other mechanism and every other service.",
    "S02": "db statements get slow while db CPU and memory stay flat; db's connection slots fill up only after the slowdown, so latency comes first. Both db callers then time out.",
    "S03": "db logs a fatal error and disappears from the telemetry; its memory was normal up to the last sample. Both db callers then fail to connect and the failures cascade to the gateway. A self-reported fatal exit with flat memory is a crash, not exhaustion.",
    "S04": "inventory's connection pool fills up step by step while latency is still normal; only once it is full do requests wait for a connection and fail. pool_size never changes, so the limit was not misconfigured: connections are being held.",
    "S05": "orders fails a share of requests instantly (generic 500s) while its dependencies and its own latency stay normal.",
    "S06": "payments logs a fatal error and then disappears from the telemetry. Its memory is normal up to the last sample, so this is a crash it reported itself, not a memory blow-up.",
    "S07": "payments starts timing out its db calls after about 8 ms while the db spans of the very same requests complete normally: a timeout configured far too short in payments.",
    "S08": "orders gives up on inventory and payments after 12-30 ms (timer resolution) while those services answer in their usual time: orders' own call timeout is set too short.",
    "S09": "orders disappears without a final log line and with normal memory at its last sample. A silent crash and an out-of-memory kill that happens between two 5 s samples leave identical telemetry, so the honest label is ambiguous.",
    "S10": "inventory's telemetry is missing for the whole window. orders' timeouts point at inventory, but nothing shows what happened inside inventory (slow? failing? out of connections?).",
    "S11": "db's connection slots fill up steadily while statement latency is still normal; only then do payments and inventory get 'too many clients' errors. Saturation first, so exhaustion, at the shared dependency.",
    "S12": "db cancels statements after about 9 ms ('statement timeout'); the cancelled statements all stop at the same short duration although normal statements need 3-15 ms: a limit set far too low. Both db callers degrade.",
    "S13": "db fails about 25% of statements with fast generic 500s while latency stays normal and nothing saturates. Retries hide almost every failure from users; the extra retry load on db is too small to see at this rate.",
    "S14": "Like S13 with about 40% failures: now the retry storm is visible, db's request rate rises about 40% above its baseline while user traffic is unchanged.",
    "S15": "payments' latency creeps up over 50 s without errors; its db calls stay fast and CPU, memory and pool stay flat, so the slowness is in payments itself and is not caused by a resource.",
    "S16": "payments' CPU climbs to saturation first; its latency rises only after that, without errors. Resource before latency, so exhaustion.",
    "S17": "inventory's telemetry is missing. orders sees 500s from inventory but cannot tell why (fault in inventory or something inside it).",
    "S18": "payments' telemetry is missing. orders' failures point at payments, but nothing shows whether payments was slow, failing, out of connections or misconfigured.",
    "S19": "inventory is noisy the whole time (supplier feed errors, harmless). The real change at the onset is payments getting slow while its db calls stay fast; orders then times out calling payments.",
    "S20": "payments logs card declines as errors the whole time (harmless business errors). The real change at the onset is inventory failing a share of requests with fast generic 500s.",
    "S21": "payments disappears without a final log line and with normal memory at its last sample: a silent crash and a fast out-of-memory kill cannot be told apart from this telemetry.",
    "S22": "inventory's memory jumps to the limit between two 5 s samples and it is killed without a log line. The telemetry looks exactly like a silent crash, so the honest label is ambiguous.",
    "S23": "Reserve. db statements get slow for both callers while db resources stay flat; the slot pool fills only after the slowdown.",
    "S24": "Reserve. db fails about 22% of statements quickly under higher load; retries amplify db's request rate.",
    "S25": "Reserve. inventory's latency creeps up without errors while its pool, CPU and memory stay flat.",
    "S26": "Reserve. orders' telemetry is missing; the gateway's errors point at orders but its behaviour cannot be seen.",
    "S27": "Reserve. inventory is a harmless noisy decoy; payments times out its db calls after about 8 ms while db answers normally.",
    "S28": "Reserve. db disappears silently with normal memory at its last sample: silent crash and fast out-of-memory kill look the same.",
}


def entry(sc: dict, rel: str) -> str:
    cs = ", ".join(f"({p['component']}, {p['mechanism']})" for p in sc["consistent_set"]) or "(empty)"
    lines = [f"### {sc['scenario_id']} ({sc['split']}, {sc['pattern']}) - {sc['diagnosability']}",
             f"- File: `{rel}`",
             f"- Ground truth: ({sc['initiating_component']}, {sc['mechanism']}), params `{json.dumps(sc['params'])}`; "
             f"affected: {', '.join(sc['affected_services'])}",
             f"- Window: fault at {sc['timing']['inject_at_s']} s of a "
             f"{sc['timing']['inject_at_s'] + sc['timing']['duration_s']} s window",
             f"- Consistent set: {cs}",
             f"- Why this class: {RATIONALE[sc['scenario_id']]}"]
    run = sc.get("run", {})
    if run.get("noisy_service"):
        lines.append(f"- Decoy: {run['noisy_service']} is noisy for the whole window")
    if run.get("missing_services"):
        lines.append(f"- Telemetry removed: {', '.join(run['missing_services'])} (all records)")
    head = {"diagnosable": "Distinguishing evidence (eids resolve in the benchmark run)",
            "ambiguous": "What the telemetry shows, and what would separate the candidates",
            "insufficient": "Missing telemetry that would be needed"}[sc["diagnosability"]]
    lines.append(f"- {head}:")
    lines += [f"  {i}. {e}" for i, e in enumerate(sc["distinguishing_evidence"], 1)] or ["  (none)"]
    return "\n".join(lines)


def main():
    files = sorted((REPO / "scenarios").glob("S*.json"))
    reserve = sorted((REPO / "scenarios" / "reserve").glob("S*.json"))
    load = lambda p: json.loads(p.read_text(encoding="utf-8"))
    scs = [load(p) for p in files]
    n = len(scs)
    cls = {c: sum(s["diagnosability"] == c for s in scs) for c in ("diagnosable", "ambiguous", "insufficient")}
    out = ["# Scenario catalog", "",
           "Generated by `python -m env.make_catalog` from the scenario files. Every class was fixed by the scenario author "
           "before any investigation method ran. A reviewer can check each entry from the telemetry alone: the eids are line "
           "numbers in `benchmark/<scenario_id>-7/telemetry/` (L = logs.jsonl, M = metrics.jsonl, S = span id in spans.jsonl).",
           "",
           f"Benchmark: {n} scenarios: {cls['diagnosable']} diagnosable ({100 * cls['diagnosable'] / n:.1f}%), "
           f"{cls['ambiguous']} ambiguous, {cls['insufficient']} insufficient. "
           f"Dev (P1-P4): {sum(s['split'] == 'dev' for s in scs)}; test (P5-P10, held out): {sum(s['split'] == 'test' for s in scs)}.",
           "", "| id | split | pattern | class | ground truth |", "|---|---|---|---|---|"]
    out += [f"| {s['scenario_id']} | {s['split']} | {s['pattern']} | {s['diagnosability']} | "
            f"{s['initiating_component']} / {s['mechanism']} |" for s in scs]
    out += ["", "## Benchmark scenarios", ""]
    for p, s in zip(files, scs):
        out += [entry(s, p.relative_to(REPO).as_posix()), ""]
    out += ["## Sealed reserve scenarios (scenarios/reserve/)", "",
            "Not part of the benchmark and never run through any investigation method. Their telemetry was generated once "
            "into `benchmark_reserve/` so their eids are fixed; hashes are in `docs/reserve_hashes.txt`. They are used only "
            "if a final run is needed after tuning.", ""]
    for p in reserve:
        out += [entry(load(p), p.relative_to(REPO).as_posix()), ""]
    (REPO / "docs" / "scenario_catalog.md").write_bytes(("\n".join(out)).encode("utf-8"))
    print("wrote docs/scenario_catalog.md")


if __name__ == "__main__":
    main()
