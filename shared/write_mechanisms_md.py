"""Write the audit pack's MECHANISMS.md from shared/mechanism_definitions.txt (DECISIONS E31).

  python -m shared.write_mechanisms_md --out <pack folder>/MECHANISMS.md

The header claims that every model-using method embeds the block ONLY when that is true of the system text
each method actually sends (A and B: eval.baselines.registry; B+'s repair: eval.baselines.bplus; C and C0:
pipeline.prompt.SYSTEM). Otherwise the header names the methods that embed it and those that do not.
tests/test_shared_definitions.py checks that these are the texts the methods send. The script never
overwrites a file: a pack that has been given out is never overwritten (DECISIONS E29).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .definitions import DEFINITIONS_VERSION, definitions_sha256, mechanism_definitions


def method_system_texts() -> dict[str, str]:
    """The system text each model-using method sends. C0 is C's first call, so it shares C's text."""
    from eval.baselines import bplus, registry
    from pipeline import prompt as c_prompt
    return {"A": registry.BASELINE_SYSTEM, "B": registry.BASELINE_SYSTEM, "B+": bplus.BASELINE_SYSTEM,
            "C": c_prompt.SYSTEM, "C0": c_prompt.SYSTEM}


def embedding_status(texts: dict[str, str] | None = None) -> dict[str, bool]:
    block = mechanism_definitions()
    return {m: block in t for m, t in (texts or method_system_texts()).items()}


def render(status: dict[str, bool] | None = None) -> str:
    status = status if status is not None else embedding_status()
    yes = [m for m, ok in status.items() if ok]
    no = [m for m, ok in status.items() if not ok]
    if not no:
        header = (f"Every model-using method ({', '.join(yes)}) embeds exactly this block, byte for byte, in its "
                  "prompt. R and always-abstain use no prompt.")
    else:
        header = (f"NOT every method embeds this block. Embedded byte for byte by: {', '.join(yes) or 'none'}. "
                  f"Not embedded by: {', '.join(no)} (those prompts still carry their own mechanism list). "
                  "R and always-abstain use no prompt.")
    return (f"# Mechanism definitions ({DEFINITIONS_VERSION})\n\n"
            f"{header}\n\n"
            f"Source: `shared/mechanism_definitions.txt`, SHA-256 `{definitions_sha256()}`.\n\n"
            "The block, exactly as embedded:\n\n"
            "```text\n" + mechanism_definitions() + "```\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True, help="path of the MECHANISMS.md to create (never overwritten)")
    a = ap.parse_args(argv)
    out = Path(a.out)
    if out.exists():
        print(f"REFUSED: {out} exists; a given-out pack is never overwritten (DECISIONS E29). Use a new name.")
        return 2
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(render().encode("utf-8"))
    status = embedding_status()
    print(f"wrote {out}; embedded by {[m for m, v in status.items() if v]}, "
          f"not by {[m for m, v in status.items() if not v]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
