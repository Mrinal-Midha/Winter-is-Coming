"""Record SHA-256 hashes of the frozen dataset.  python -m env.hash_dataset [--check]

docs/dataset_hashes.txt : every benchmark scenario file (scenarios/*.json) and every benchmark telemetry file
                          (benchmark/*/telemetry/*.jsonl), plus a tree hash over those lines.
docs/reserve_hashes.txt : every sealed reserve spec (scenarios/reserve/*.json), plus a tree hash.
Format: "<sha256>  <repo-relative path>" (sha256sum style). --check verifies the current files against both lists.
A benchmark run is never regenerated after it has been hashed.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def listing(patterns) -> list[str]:
    files = sorted({p for pat in patterns for p in REPO.glob(pat) if p.is_file()})
    return [f"{sha(p)}  {p.relative_to(REPO).as_posix()}" for p in files]


def write(path: Path, title: str, lines: list[str]) -> None:
    tree = hashlib.sha256(("\n".join(lines) + "\n").encode("utf-8")).hexdigest()
    body = [f"# {title}", f"# tree sha256 (over the lines below, LF-joined): {tree}", f"# files: {len(lines)}"] + lines
    path.write_bytes(("\n".join(body) + "\n").encode("utf-8"))


SETS = {
    "docs/dataset_hashes.txt": ("Benchmark dataset: scenario files and frozen telemetry (generated once, never regenerated)",
                                ["scenarios/*.json", "benchmark/*/telemetry/*.jsonl"]),
    "docs/reserve_hashes.txt": ("Sealed reserve scenario specs (spec-only, never run through any method)",
                                ["scenarios/reserve/*.json"]),
}


def main(argv):
    bad = 0
    for out, (title, pats) in SETS.items():
        lines = listing(pats)
        if "--check" in argv:
            want = [x for x in (REPO / out).read_text(encoding="utf-8").splitlines() if x and not x.startswith("#")]
            for x in sorted(set(want) ^ set(lines)):
                print(("expected " if x in want else "found    ") + x)
                bad += 1
        else:
            write(REPO / out, title, lines)
            print(f"wrote {out} ({len(lines)} files)")
    if "--check" in argv:
        print("OK" if not bad else f"{bad} mismatching lines")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
