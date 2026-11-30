"""The shared mechanism definitions block (shared/mechanism_definitions.txt, DECISIONS E31).

Every method's prompt embeds this block byte for byte in place of its own mechanism list. The file is read as
bytes and decoded as UTF-8 with no newline translation, so the text a prompt embeds is exactly the file's bytes.
RECORDED_SHA256 pins the block: changing the file without updating it (and recording the change in DECISIONS)
fails tests/test_shared_definitions.py.
"""
from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path

DEFINITIONS_FILE = Path(__file__).resolve().parent / "mechanism_definitions.txt"
DEFINITIONS_VERSION = "v1.1"
RECORDED_SHA256 = "a11f1c89ececa4ff23dfae0885391a7002771affb758d2a2b985ad10bd1d88af"


def definitions_bytes(path: Path | None = None) -> bytes:
    data = Path(path or DEFINITIONS_FILE).read_bytes()
    if b"\r" in data:
        raise ValueError(f"{path or DEFINITIONS_FILE} contains CR characters; it must use LF line endings "
                         "(see .gitattributes)")
    return data


@lru_cache(maxsize=None)
def mechanism_definitions() -> str:
    """The block as text, exactly the file's bytes (UTF-8), ending with one newline."""
    return definitions_bytes().decode("utf-8")


def definitions_sha256(path: Path | None = None) -> str:
    return hashlib.sha256(definitions_bytes(path)).hexdigest()
