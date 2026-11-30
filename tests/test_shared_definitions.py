"""The shared mechanism definitions block (shared/, DECISIONS E31). Offline: mock client only."""
from __future__ import annotations

import json

import pytest

from eval_helpers import CASCADE, REPO, confident, run  # noqa: F401  (sets sys.path)
from eval.common import sha256_text
from pipeline.mock_client import MockClient
from shared import write_mechanisms_md as wm
from shared.definitions import (DEFINITIONS_FILE, RECORDED_SHA256, definitions_bytes, definitions_sha256,
                                mechanism_definitions)

BLOCK = mechanism_definitions()

# The ab-v3 system text before the block (ab-v1's rules minus rule 2's recognition examples, E34), and B+'s
# repair text (unchanged since v1). Changing either needs a new version, new hashes and a DECISIONS entry.
AB_RULES_SHA256 = "551d193cb0d460f3fd80f95d0a89b1c0a14b2038d585e6b8b6ace0422e895e02"
REPAIR_TEXT_SHA256 = "20ab4df488096a222e951a8f4590ce4a866584f4164322c7ee7128e4f92cb971"


class Recording:
    """MockClient that records the system text of every request, as sent."""
    def __init__(self, script=None):
        self.inner, self.systems = MockClient(script), []

    def generate(self, system, contents, schema=None):
        self.systems.append(system)
        return self.inner.generate(system, contents, schema)


# ---------------------------------------------------------------- the file and its recorded hash

def test_block_file_is_lf_utf8_with_one_trailing_newline_and_no_title():
    raw = DEFINITIONS_FILE.read_bytes()
    assert raw == definitions_bytes() and b"\r" not in raw
    assert raw.endswith(b"\n") and not raw.endswith(b"\n\n")
    assert raw.decode("utf-8") == BLOCK
    assert BLOCK.startswith("Mechanism labels identify the initiating fault action")
    assert BLOCK.endswith("not conclusive proof of the initiating mechanism.\n")


def test_block_cannot_change_without_the_recorded_hash_being_updated():
    """Fails if shared/mechanism_definitions.txt changes and RECORDED_SHA256 (and DECISIONS) is not updated."""
    assert definitions_sha256() == RECORDED_SHA256, (
        "shared/mechanism_definitions.txt changed: update RECORDED_SHA256 in shared/definitions.py and record "
        "the new hash and the old/new prompt hashes in docs/DECISIONS.md")
    assert RECORDED_SHA256 in (REPO / "docs" / "DECISIONS.md").read_text(encoding="utf-8")


def test_hash_check_detects_a_one_byte_change(tmp_path):
    p = tmp_path / "defs.txt"
    p.write_bytes(DEFINITIONS_FILE.read_bytes().replace(b"indicative", b"Indicative", 1))
    assert definitions_sha256(p) != RECORDED_SHA256
    p.write_bytes(DEFINITIONS_FILE.read_bytes().replace(b"\n", b"\r\n"))
    with pytest.raises(ValueError):
        definitions_sha256(p)


# ---------------------------------------------------------------- A, B and B+ embed it byte for byte

@pytest.mark.parametrize("method", ["A", "B"])
def test_a_and_b_send_the_block_byte_for_byte(method, tmp_path):
    client = Recording()
    run(CASCADE, [method], tmp_path, client=client)
    assert len(client.systems) == 1
    assert client.systems[0].encode("utf-8").endswith(DEFINITIONS_FILE.read_bytes())
    assert client.systems[0].count(BLOCK) == 1
    logged = json.loads(next((tmp_path / "prompt_log").glob(f"*/{method}-1.json")).read_text(encoding="utf-8"))
    assert json.loads(logged["text"])["system"] == client.systems[0]      # the prompt log holds what was sent


def test_b_plus_repair_sends_the_block_byte_for_byte(tmp_path):
    bad = {**confident(eids=("M:26",))}
    good = confident()
    client = Recording([{"output": bad}, {"output": good}])
    recs = run(CASCADE, ["B", "B+"], tmp_path, client=client)
    assert recs["B"]["status"] == "invalid_output" and recs["B+"]["bplus"]["outcome"] != "not_needed"
    assert len(client.systems) == 2                    # B's first call, then B+'s repair call
    for system in client.systems:
        assert system.encode("utf-8").endswith(DEFINITIONS_FILE.read_bytes()) and system.count(BLOCK) == 1


def test_nothing_else_in_the_a_b_and_b_plus_prompts_changed():
    from eval.baselines import bplus, prompts, registry
    assert prompts.BASELINE_SYSTEM == prompts.BASELINE_SYSTEM_RULES + BLOCK
    assert sha256_text(prompts.BASELINE_SYSTEM_RULES) == AB_RULES_SHA256          # the ab-v3 rules (E34)
    assert sha256_text(bplus.REPAIR_TEXT) == REPAIR_TEXT_SHA256                   # the repair text, untouched
    assert registry.BASELINE_SYSTEM is prompts.BASELINE_SYSTEM is bplus.BASELINE_SYSTEM
    old_list = "Mechanisms (exactly one is the origin's):"
    assert old_list not in prompts.BASELINE_SYSTEM


# ---------------------------------------------------------------- C: expected to fail until C embeds the block

@pytest.mark.xfail(strict=True, reason="C's prompt (pipeline/prompt.py, owned by the pipeline chat) does not embed "
                   "shared/mechanism_definitions.txt yet. Remove this marker when it does (strict: an "
                   "unexpected pass fails the suite).")
def test_c_sends_the_block_byte_for_byte(tmp_path):
    client = Recording()
    run(CASCADE, ["C"], tmp_path, client=client)
    assert client.systems and all(s.count(BLOCK) == 1 for s in client.systems)


# ---------------------------------------------------------------- MECHANISMS.md for the audit pack

def test_mechanisms_md_header_claims_every_method_only_when_true():
    every = wm.render({"A": True, "B": True, "B+": True, "C": True, "C0": True})
    assert "Every model-using method (A, B, B+, C, C0) embeds exactly this block" in every
    partial = wm.render({"A": True, "B": True, "B+": True, "C": False, "C0": False})
    assert "NOT every method embeds this block" in partial and "Not embedded by: C, C0" in partial
    assert "Every model-using method" not in partial
    for text in (every, partial):
        assert ("```text\n" + BLOCK + "```\n") in text and RECORDED_SHA256 in text


def test_mechanisms_md_status_reflects_the_texts_methods_send(tmp_path):
    from eval.baselines import bplus, registry
    from pipeline import prompt as c_prompt
    texts = wm.method_system_texts()
    assert texts["A"] is registry.BASELINE_SYSTEM and texts["B+"] is bplus.BASELINE_SYSTEM
    assert texts["C"] is c_prompt.SYSTEM
    status = wm.embedding_status()
    assert status["A"] and status["B"] and status["B+"]
    assert status["C"] == (BLOCK in c_prompt.SYSTEM)


def test_mechanisms_md_writer_never_overwrites(tmp_path):
    out = tmp_path / "MECHANISMS.md"
    assert wm.main(["--out", str(out)]) == 0
    first = out.read_bytes()
    assert wm.main(["--out", str(out)]) == 2 and out.read_bytes() == first


# ---------------------------------------------------------------- E34: the block is the only mechanism text in A, B, B+

REMOVED_HINTS = (                                    # removed from A/B rule 2 in ab-v3 (DECISIONS E34)
    "a pool filling up because calls got slow",
    "timeouts and errors at callers",
)
# Words that would describe how a mechanism looks; none may appear outside the shared block.
RECOGNITION_WORDS = ("pool", "slow", "timeout", "latency", "crash", "memory", "cpu", "config", "resource",
                     "saturat", "exhaust", "delay", "leak", "retr", "unavailable", "refused", "queue", "spike",
                     "process_crash", "latency_injection", "error_injection", "bad_config_value",
                     "resource_exhaustion")


def _non_block(system: str) -> str:
    assert system.count(BLOCK) == 1
    return system.replace(BLOCK, "")


def test_removed_hints_do_not_return_in_any_a_b_or_b_plus_prompt():
    from eval.baselines import bplus, prompts
    for text in (prompts.BASELINE_SYSTEM, prompts.BASELINE_SYSTEM_RULES, bplus.REPAIR_TEXT):
        low = " ".join(text.lower().split())
        for hint in REMOVED_HINTS:
            assert hint not in low, hint
    assert "   Propagated effects are evidence, not the label.\n" in prompts.BASELINE_SYSTEM_RULES


def test_no_mechanism_recognition_words_outside_the_shared_block():
    from eval.baselines import bplus, prompts
    rules = _non_block(prompts.BASELINE_SYSTEM).lower()
    assert [w for w in RECOGNITION_WORDS if w in rules] == []
    repair = bplus.REPAIR_TEXT.lower()           # "failed automatic validation" is about the schema, not a mechanism
    assert [w for w in RECOGNITION_WORDS if w in repair] == []


def test_sent_a_b_and_b_plus_requests_carry_no_removed_hint(tmp_path):
    client = Recording([{"output": confident(eids=("M:26",))}, {"output": confident()}])
    run(CASCADE, ["A"], tmp_path / "a", client=Recording())
    recs = run(CASCADE, ["B", "B+"], tmp_path / "b", client=client)
    assert recs["B"]["status"] == "invalid_output" and len(client.systems) == 2
    logs = list((tmp_path).rglob("prompt_log/*/*.json"))
    assert {p.name for p in logs} >= {"A-1.json", "B-1.json", "B+-2.json"}
    for p in logs:
        sent = json.loads(json.loads(p.read_text(encoding="utf-8"))["text"])
        everything = " ".join((sent["system"].replace(BLOCK, "") + json.dumps(sent["contents"])).lower().split())
        for hint in REMOVED_HINTS:
            assert hint not in everything, (p.name, hint)


def test_prompt_versions_and_hashes_are_the_e34_ones():
    from eval.baselines import bplus, prompts
    assert prompts.PROMPT_VERSION == "ab-v3" and bplus.REPAIR_VERSION == "bplus-repair-v3"
    assert prompts.prompt_hash() == "07e6a04e32968c9d067b6b20b6404d8f24f0704acab980d0dec9883a0c322ecb"
    assert bplus.repair_template_hash() == "70d6b8daf2c79c1a7c9990b76c7dd1c6e16cc95993c7c0dee20f03fbe1a5c213"
