"""Command line: investigate one run and print/save the contract diagnosis.

  python -m pipeline.cli fixtures/fixture_cascade                 # diagnosis JSON to stdout
  python -m pipeline.cli fixtures/fixture_cascade --record out.json   # full investigation record
  python -m pipeline.cli <run> --no-cache --max-calls 4 --thinking-level low
  python -m pipeline.cli <run> --offline                          # stages 1-4 only (no Gemini call)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import Settings, load_topology
from .investigate import investigate


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run_dir")
    ap.add_argument("--record", help="write the full investigation record to this file")
    ap.add_argument("--out", help="write the diagnosis (contract 2.4) to this file instead of stdout")
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--max-calls", type=int)
    ap.add_argument("--thinking-level")
    ap.add_argument("--offline", action="store_true", help="run the deterministic stages and print the bundle")
    a = ap.parse_args(argv)

    s = Settings.load()
    if a.no_cache:
        s.use_cache = False
    if a.max_calls is not None:
        s.max_calls = a.max_calls
    if a.thinking_level is not None:
        s.thinking_level = a.thinking_level

    if a.offline:
        from .bundle import build_bundle, estimate_tokens
        from .collector import load_run
        from .graph import build_graph
        from .investigate import opaque_incident_id
        from .onset import analyze
        from .ranking import missing_data_gate, rank_candidates
        tel = load_run(a.run_dir)
        g = build_graph(tel, load_topology(s.topology_path))
        an = analyze(tel, s.params)
        c = rank_candidates(an, g)
        gate = missing_data_gate(c, an, g)
        b = build_bundle(tel, an, g, c, gate, s.params, opaque_incident_id(Path(a.run_dir)))
        print(json.dumps({"bundle_tokens_est": estimate_tokens(b), "gate": gate.to_dict(), "bundle": b}, indent=1))
        return 0

    rec = investigate(a.run_dir, settings=s)
    if a.record:
        Path(a.record).write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
    text = json.dumps(rec["diagnosis"], indent=1, ensure_ascii=False)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    else:
        print(text)
    return 0 if rec["status"] == "completed" else 2


if __name__ == "__main__":
    sys.exit(main())
