# Code Red 2026 — Development model-record fairness audit (A, B, B+)

- **Written:** 2026-11-27T07:14:56+00:00
- **Opened after:** `codered_dev_truth_comparison_REPORT.md` had been saved; frozen blind predictions remain unchanged.
- **Model-records archive SHA-256:** `f8f6f5eba1da6f74f22eeaf75104c9bea2ff846c091d288f6ed548f82a17a052`
- **Frozen blind prediction SHA-256:** `a0099ac923d7afca4f442df2277dfd603c0dd8cf1a5b713a8cb36cbaea962575`
- **Development-only audit:** the held-out test archive has not been opened.

## A (raw-log Gemini) input fairness

All 10 `A_prompt_record.json` files were parsed. Each has identical system instructions and one user input containing the complete, original logs for its corresponding scenario. **Every log record, in the original order, matches the blind telemetry byte-for-byte once serialized with the prompt's JSON format.** Counts per scenario are below.

| Opaque case | A log records included | Matched original log records | Full metrics/spans/topology in A? |
|---|---:|---|---|
| `01f02033` | 158 | Yes | No |
| `21f63d9f` | 400 | Yes | No |
| `505394c4` | 183 | Yes | No |
| `5854a0c9` | 275 | Yes | No |
| `62635e90` | 154 | Yes | No |
| `a679efe8` | 222 | Yes | No |
| `cb4ab64b` | 215 | Yes | No |
| `d98e992a` | 189 | Yes | No |
| `de44615f` | 564 | Yes | No |
| `febadd9e` | 245 | Yes | No |

- **A is a legitimate logs-only comparator:** no separate metrics, spans or topology are supplied in any of these prompt inputs. It nonetheless receives structured log entries with embedded `trace_id`, `request_id` and `extra` fields, including operational clues such as error details, retry counts and observed timeouts. It is **not** an impoverished plain-text-only prompt; its 6/8 dev success is credible and should receive equal reporting prominence.
- **Task clarity:** all A prompts include exactly the same five mechanism definitions, explicit cause-versus-symptom directions, 1–3 ranked hypotheses, evidence EID rules and abstention guidance. The A response schema was identical to the three B+ repair-call schemas inspected. Prompt `sha256` fields check out for all ten A records.
- **No obvious label leakage:** user content contains opaque incident IDs, not S01–S10, ground-truth labels or scenario-class metadata. This verifies literal prompt fields, not every external SDK/tool side channel.

## B original and B+ — limitations of available records

This ZIP contains **three development B schema-invalid raw outputs**, two additional invalid S01 acceptance-check repeats, and the three B+ format-repair follow-ups. It does **not** include the original first-call B prompts or all raw successful B outputs for every dev case. Thus original B input fairness across all 10 cases cannot be certified from *this archive alone*.

For the three B+ cases, the saved two-call conversational prompts do contain the original first-call full telemetry and topology. I verified every log/metric/span EID and JSON payload in those first-call inputs against the blind pack, including exact topology, with zero missing records:

| Dev scenario | Case | Logs | Metrics | Spans | Topology | Matched original data |
|---|---|---:|---:|---:|---|---|
| S09 | `01f02033` | 158 | 332 | 204 | Yes | All 694 records |
| S04 | `5854a0c9` | 275 | 434 | 437 | Yes | All 1,146 records |
| S07 | `a679efe8` | 222 | 372 | 491 | Yes | All 1,085 records |

### Invalid outputs and effect of repair

| Source case | Source run | Original top diagnosis | Defect | B+ verdict |
|---|---|---|---|---|
| S09 · `01f02033` | dev | Orders / process_crash, **confident** | Missing service in `L:45`, `L:46`; one metric EID pointed to wrong service | Validated after repair, **still wrong for ambiguous class** |
| S04 · `5854a0c9` | dev | Inventory / resource_exhaustion | `L:69` missing service | Validated after repair; original **diagnosis was right** |
| S07 · `a679efe8` | dev | DB / latency_injection | `L:119`, `M:313`, `L:48`, `M:307` incomplete | Validated after repair; original **diagnosis was wrong** (truth Payments / bad_config_value) |
| S01 · `505394c4` | check1 run 2 | DB / latency_injection | `L:117`, `L:46` incomplete | No B+ follow-up in this ZIP; wrong component |
| S01 · `505394c4` | check1 run 3 | DB / resource_exhaustion | `L:117` incomplete | No B+ follow-up in this ZIP; wrong component |

**Interpretation:** All five invalid samples exhibit lost service/metric qualifiers, rather than exotic fabricated log IDs. The three dev B failures should not all be counted as incorrect diagnoses: in S04, B already had the correct component and mechanism before repair. Conversely, format repair does not correct mistaken causal reasoning (S07), or inappropriate confidence/abstention (S09). The S01 repeats are separate acceptance runs and must not be counted as extra development scenarios.

### B+ repair-policy violation detected

The B+ repair instruction says **"Correct ONLY the evidence ids"** and **"Do not change anything else"**. Nevertheless, the S09 repair changes the free-text evidence claim:

- Before: `M:orders:request_rate:163` → "Orders request rate drops to 0 at 19:52:00".
- After: `M:inventory:request_rate:163` → "Inventory request rate drops to 0 at 19:52:00".

The actual metric row #163 is Inventory request_rate = 0.0, not Orders. The new claim fits the newly referenced record, but **this is a substantive claim edit**, not merely repair of EID syntax; the B+ validator accepted it. This needs either stricter enforcement of non-EID invariance or explicit reclassification of B+ as a bounded *evidence-claim* repair method. In either case keep B and B+ separate and count B+'s extra calls.

The two other B+ repairs (S04 and S07) changed evidence IDs only in the saved JSON diffs. All three `Bplus_repair_result.json` files report `status=ok` with `outcome=accepted`, and the primary component/mechanism did not change. Valid EIDs alone do not prove the explanation is causally correct.

### Resource-accounting context

The B+ repair path repeats the complete telemetry in a second Gemini call. Its saved end-to-end totals are **123,021 input tokens (S09)**, **215,548 (S04)**, and **209,521 (S07)**, each with **2 model calls**. The recorded `spacing_wait_s` is **62.891s**, **2s**, and **62.078s**, respectively; the reported `latency_s` appears to represent model-call time, not necessarily inclusive wall-clock delay. These figures are not interchangeable and should remain clearly labeled. All `cost_usd` entries are zero (configured/free-tier reporting), so **do not infer paid cost savings**.

## Fair comparison verdict and actions

1. **A inputs: PASS** against all ten source log files, and output schema/instructions are clear. A's absent topology/metrics/spans are part of the intentionally logs-only A design; A vs C is not an information-matched comparison. The all-telemetry B or B+ comparison is the controlled one.
2. **B+ full-telemetry inputs: PASS in the three recorded repair paths**, with full topology and the same output schema as A; the first-call B prompt records for the other cases are absent, so do not extrapolate this verification to the entire benchmark without their hashes.
3. **B invalid schema failures: REAL but heterogeneous.** S04 was a *format* loss hiding a correct diagnostic prediction; S07 remains causally incorrect after repair; S09 remains confidently wrong for an ambiguous scenario after repair. Preserve both format-validity and diagnostic-correctness measures separately.
4. **B+ bounded-repair contract: one documented violation** (changed non-EID evidence claim for S09) despite acceptance. Expose and resolve it before treating B+ as strictly EID-only.
5. **No overall held-out accuracy claim is justified by this audit.** The test pack remains unopened. Claims about S01/S02 mechanism identifiability are separately documented in the saved sealed-truth comparison report.
