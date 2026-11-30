"""ACCEPTANCE check 4, as reinterpreted on 2026-11-27 (docs/DECISIONS.md E24).

- The FINAL diagnosis schema (CONTRACT 2.4) is identical for A, B and C (checked on the outputs).
- The SHARED part of the request response schema is byte-identical between B and C (and A uses B's schema
  exactly). C's request schema may add only the declared C-method-specific fields (C_SPECIFIC_FIELDS): top-level
  properties that are C's own method component (the alternatives audit, prompt c-v3) and their entries in
  "required". Anything else added, removed or changed, even by one byte, is a fairness failure.

The shared part is C's schema with exactly those fields removed (property and required entry), serialized with
the same json.dumps settings, key order preserved, and compared byte for byte with B's schema.
"""
from __future__ import annotations

import copy
import json

C_SPECIFIC_FIELDS = ("alternatives_audit",)


def _bytes(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


def shared_part(c_schema: dict) -> dict:
    s = copy.deepcopy(c_schema)
    props = s.get("properties")
    if isinstance(props, dict):
        for k in C_SPECIFIC_FIELDS:
            props.pop(k, None)
    if isinstance(s.get("required"), list):
        s["required"] = [k for k in s["required"] if k not in C_SPECIFIC_FIELDS]
    return s


def schema_fairness_errors(b_schema: dict, c_schema: dict, a_schema: dict | None = None) -> list[str]:
    """Empty list = fair. Otherwise one message per problem."""
    errors = []
    bp, cp = set((b_schema.get("properties") or {})), set((c_schema.get("properties") or {}))
    extra = sorted(cp - bp)
    undeclared = [k for k in extra if k not in C_SPECIFIC_FIELDS]
    if undeclared:
        errors.append(f"C's request schema adds undeclared fields {undeclared} (declared C-specific: "
                      f"{list(C_SPECIFIC_FIELDS)})")
    breq, creq = list(b_schema.get("required") or []), list(c_schema.get("required") or [])
    extra_req = [k for k in creq if k not in breq and k not in C_SPECIFIC_FIELDS]
    if extra_req:
        errors.append(f"C's request schema requires undeclared fields {extra_req}")
    if _bytes(shared_part(c_schema)) != _bytes(b_schema):
        errors.append("the shared part of C's request schema is not byte-identical to B's")
    if a_schema is not None and _bytes(a_schema) != _bytes(b_schema):
        errors.append("A's request schema is not byte-identical to B's")
    for name, sch in (("A", a_schema), ("B", b_schema)):
        if sch is not None and set(C_SPECIFIC_FIELDS) & set((sch.get("properties") or {})):
            errors.append(f"{name}'s request schema carries a C-only field {sorted(set(C_SPECIFIC_FIELDS) & set(sch['properties']))}")
    return errors
