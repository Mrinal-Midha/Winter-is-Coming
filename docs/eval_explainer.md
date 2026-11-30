# How the evaluation works (plain language)

This is the "how do you know it works?" part of the project, written so you can explain it live.

## What we compare

Every method gets the same incident: the same telemetry files, under a random-looking name such as
`inc-3f9a01b2c4`, so no method can see which test scenario it is looking at. Every method answers in the same
JSON format: a root-cause component, a mechanism (one of five fault types), or "I abstain" with reasons.

| Method | What it gets | Why it is there |
|---|---|---|
| **C** | our pipeline: deterministic pre-analysis (when did each service go wrong, who calls whom), an evidence bundle, Gemini, then a verifier and abstention rules | the thing we built |
| **B** | the same raw telemetry and the same service map as C, in one Gemini prompt | **the fair baseline: the headline is B vs C** |
| **A** | raw logs only, one Gemini prompt | a simple reference |
| **B+** | B's own first answer, plus at most one "bounded evidence repair" call: only the evidence list's ids and claim texts may change, everything else must stay byte-identical | added after we saw B lose points to malformed ids (dev, 2026-11-27); shows how much of B's gap is citation format, not diagnosis |
| **C0** | not a separate call: C's own first answer, before its verifier, repair call and abstention rules | shows what C's checking steps add, comparing the same investigation before and after |
| **R** | no model: "blame the service with the most error logs" | what basic monitoring does |
| **always-abstain** | always says "I don't know" | shows that abstaining alone cannot win |

A, B and C use the same Gemini model (C0 is C's first call, so it shares it), the same temperature and the same output format. The only
difference between B and C is the processing C does. That processing is exactly the thing we claim helps.

## The three kinds of scenario

Each scenario is labelled by its author before any method runs, and then a second person checks the label:

- **diagnosable**: the telemetry contains a clue that pins down both where the fault started and what kind of
  fault it was.
- **ambiguous**: two or three explanations fit equally well, and nothing in the telemetry separates them.
- **insufficient**: the telemetry needed to decide is missing (for example, the faulty service's own data is
  gone).

At least 70% of scenarios are diagnosable, so a method that abstains a lot cannot look good.

## When an answer counts as correct

- **Diagnosable:** correct only if the method commits to an answer **and** gets both the component **and**
  the mechanism right. Getting only the service right is not enough for the headline number. Abstaining here
  is wrong, and we count it separately as an *unnecessary abstain*.
- **Ambiguous:** correct only if the method abstains **and** lists **2 to 3 different** candidate causes, all
  from the scenario's declared set of indistinguishable causes. Each candidate must cite at least one real
  record, and the method must say what extra telemetry would settle it. Listing many causes, listing causes
  outside the set, or giving one confident answer all count as wrong. Whether the true cause is among the
  candidates is reported on the side. It is not required, because by definition the telemetry cannot tell.
- **Insufficient:** correct only if the method abstains.
- **Failures:** if the API call fails (a rate limit, say) or the output is broken JSON, the result is
  **wrong** and stays in the count. We report two kinds separately: *API failures* (the service failed us)
  and *investigation failures* (bad output, rejected by the verifier, or simply a wrong answer). Failures
  never quietly disappear from a denominator.

## The numbers in the report

- **Exact match** (headline): share of diagnosable scenarios with both component and mechanism right.
- **Component only / mechanism only**: partial credit, shown separately and never as the headline.
- **Top-3 (weak)**: is the true service among the method's first three named services? There are only
  **five services**, so naming three of them covers 60% of the system. Even a random guess would score 60%
  on average, which is why we label it weak and never lead with it.
- **Affected-components F1**: how well the method lists the services that were hit by the fault (precision
  and recall combined into one number from 0 to 1).
- **Coverage**: how often the method commits to an answer instead of abstaining.
- **Accuracy on answered**: of the answers it committed to, how many were right.
- **correct_abstain**: on ambiguous and insufficient scenarios, how often it abstained.
- **unnecessary_abstain**: on diagnosable scenarios, how often it abstained when it should have answered.
- **Evidence "resolves"**: does every cited record id (for example `L:payments:12` = line 12 of the logs,
  a payments record) actually exist? Checked automatically. For our pipeline, any non-resolving id is a bug.
- **Evidence "supports"**: does the cited record really back the claim made about it? A person checks this on
  a random sample (`results/supports_sample.csv`). It is reported separately and never merged with "resolves".
- **Cost**: tokens, number of calls (C makes extra calls when it repairs an answer), time, money from the
  price settings, retries and HTTP 429 (rate-limit) errors.
- Every percentage is shown as **k/n** with a 95% **Wilson interval** for that method alone. With about 20
  scenarios these intervals are wide. They describe one method; they are **never** used to decide whether two
  methods differ.

## Comparing two methods: always paired

Every method answers the same incidents, so we compare them incident by incident. For B vs C (the
headline), A vs C and C vs C0, on diagnosable scenarios (exact component + mechanism), the report shows:
- each method's score (k/n);
- the number of incidents where **both** were right and where **both** were wrong;
- **only B right** and **only C right**: the only incidents that say anything about which is better;
- the paired difference, (only C right minus only B right) / n;
- the **exact McNemar p-value**, computed from just those two "only" counts. If C really were no better
  than B, each disagreement would be a coin flip; the p-value says how surprising the observed split is.

A failure (API error, a 503 or timeout after retries, broken or unverifiable output, a crash) counts as
wrong for that method and stays in n. An incident is left out of a comparison only if one method was never
run on it at all, and the report lists every such incident with the reason. The full reading rules are in
docs/RESULTS_READING_RULE.md, which is fixed before any final result and hashed into the freeze manifest.

**Wording rule (fixed in the report):** if the test does not show a difference (p is 0.05 or more), the
report says *"superiority was not established on this small benchmark"*. It never says "equivalent" or
"no difference": with about 20 scenarios a real difference can easily go undetected, so "we could not show
one" is the honest statement.

Why not compare the two intervals? Two methods' separate intervals ignore that both answered the same
incidents. Often both get an incident right, or both get it wrong. Separate intervals therefore exaggerate
the uncertainty and can hide a consistent difference. In other cases they suggest a difference that the
incident-level data do not support.

**Ambiguous and insufficient scenarios** are only a handful each. Their figures are raw counts (for example
"2/3"), with no percentage or interval, and are labelled *exploratory*. Do not draw conclusions from them.

## Two denominators and exclusions (reading rule, section 9)

Before the final run, the blind reviewer may find that a held-out scenario is broken: for example, its
telemetry is missing pieces, or the evidence it relies on does not exist. Such a scenario may be excluded,
but only for one of five validity defects written down in advance. It is never excluded because it is hard or
because a method failed on it. The list lives in `eval/exclusions.json` and is frozen with everything else.
- Every headline figure is shown twice, side by side: on the **original** denominator (all diagnosable
  scenarios) and on the **audited** one (after exclusions).
- The report lists each excluded scenario, the reason, who decided and when ("none" while the list is
  empty). It still shows how every method did on it, separately.
- Exclusions cost power. With 6 diagnosable scenarios, a difference can only be shown if C wins all of
  at least 6 disagreements (6 vs 0, p = 0.031). The report prints this limit for each denominator.

## B+: bounded evidence repair

On the dev split, several of B's answers were thrown out because B wrote evidence ids wrongly (for example
`L:117` instead of `L:db:117`). B+ was added afterwards to see how much this matters. It is reported next to
B and never replaces it.
- It starts from B's original answer (no new first call).
- If that answer failed validation, B+ makes one repair call that shows B its input, its answer and the errors.
- The repair is kept only if it is a bounded evidence repair: the evidence list has the same items in the same
  order and only each item's id and claim text changed, and everything outside the evidence list is exactly the
  same as before (byte for byte). One exception: a badly written id inside a hypothesis may be corrected, but
  only to exactly the same corrected id that the repair also used in the evidence list (so `L:69` becomes
  `L:inventory:69` in both places). Every changed id and claim is recorded. Anything else (a changed answer, a
  reworded hypothesis, a correct id swapped for another, an added or removed evidence item) is rejected and B+
  counts wrong.
- So B+ is not an "id-only" fix: claim texts may change, and ids inside the hypotheses may change only as the
  mirror of an evidence-list fix.
- Because it was designed after seeing dev results, its dev numbers say less than B's; only the held-out
  (test) run can show whether it holds up.

## C vs C0: what the checking steps change

C0 and C come from the same investigation, so each incident gives a pair: C's first answer (C0) and its
final answer (C). That makes the comparison fair and paired:
- **Only the disagreements count.** "Only C right" and "only C0 right" are the incidents where checking
  changed the outcome. The exact McNemar test asks whether one of these counts is bigger than chance would
  give. With few disagreements it cannot show a difference, and the report says so.
- **Every change is put in one class**, each shown as k/n:
  - (a) only the cited evidence changed;
  - (b) the predicted service or fault type changed;
  - (c) an abstention rule turned an answer into "I don't know";
  - (d) the repaired answer itself abstained.

  The report also shows what caused each change: the verifier's repair call, an abstention rule, or both.
- **The extra cost of checking** is C minus C0: C's calls after the first one.

## Why R and the signature scenario matter

In scenario S01 a slow `payments` service makes `orders` time out, and the `gateway` then returns many
errors. The gateway is the loudest service but not the cause. R (most errors) blames the gateway. That is
the trap the project exists to avoid. R is scored on the component only, because it never names a mechanism.

## Keeping ourselves honest

- **Dev vs test.** Dev scenarios (patterns P1-P4) may be used for tuning. Test scenarios (P5-P10) are held
  out. Their numbers are printed only by a logged `--final` run. Say "held-out scenarios", not "unknown
  patterns": we designed the patterns ourselves.
- **Freeze.** Before the final run, `eval/manifest.json` records fingerprints (SHA-256 hashes) of the scoring
  rules, the scorer code, the prompts, the settings, every scenario file and every telemetry file. The commit
  is tagged `eval-freeze`. `--final` refuses to run if anything has changed. Every use is written to
  `eval/final_runs.log`. A second final run is allowed only on new sealed scenarios.
- **No peeking.** Only the scorer reads the answers (scenario files). The methods get a staged copy of the
  telemetry and nothing else, and every prompt sent to Gemini is stored in `results/prompt_log/`. Tests
  check that no prompt contains scenario names, file paths or answer text.
- **Mock vs real.** Tests use a fake model so they run without an API key. Fake results carry
  `"client": "mock"`, and the report builder refuses them.
- **Smoke test.** `python -m eval.smoke` runs S01 and one insufficient scenario through A, B, C and R. It
  checks that the plumbing works. **It is not evidence of higher accuracy.**
- **Second pair of eyes.** A teammate who did not write the code follows `docs/VERIFICATION.md`: they
  re-label scenarios from telemetry alone, re-score five by hand and sign off.

## Commands

```powershell
python -m eval.probe                      # one tiny real call: does GEMINI_MODEL work?
python -m eval.run --dev                  # dev split, all methods; writes results/summary.md
python -m eval.smoke                      # smoke test + results/smoke_S01/ evidence package
python -m eval.audit                      # hand-scoring sheets in eval/audit/dev/
python -m eval.freeze --commit-and-tag    # freeze before the final run
python -m eval.run --final                # the one held-out run (refuses if anything changed)
.\check.ps1                               # every test
```
