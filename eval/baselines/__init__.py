"""Every investigator the harness runs (CONTRACT 2.5). They live under a path containing `baseline` so the
static isolation check (tests/test_contract.py) scans them. C is the pipeline, called only through its public
interface (pipeline.investigate.investigate); its adapter sits here too so the same check covers it.

Investigators receive ONLY: the staged opaque folder (telemetry/*.jsonl), the opaque incident id,
docs/topology.json and permitted configuration. They never open anything else.
"""
from .registry import METHODS, run_method  # noqa: F401
