# Demo rehearsal (3 to 4 minutes)

The dev incidents below replay the local response cache: no model call is made for them. All incidents shown are
**dev incidents** (S01 to S10, the development split), not held-out evaluation. The held-out result is on one
benchmark panel at the end.

## Before the session

From the repository root (the `demo/round2` checkout, with the verified dev cache in `.pipeline/cache`), start two
servers. They share the default state folder `.pipeline/demo`, so a fresh incident generated on one is listed on both.

```powershell
python -m uvicorn demo.server:app --port 8010
```

```powershell
$env:PIPELINE_CLIENT = "mock"; python -m uvicorn demo.server:app --port 8011
```

- Port 8010 is the real client in cache-replay-only mode, used for every dev incident.
- Port 8011 is the mock client, used only for the fresh incident.
- Open three tabs, in a window at least 1366 px wide (the sidebar is hidden below 900 px):
  - http://127.0.0.1:8010/demo/app
  - http://127.0.0.1:8011/demo/app
  - http://127.0.0.1:8010/demo/benchmark
- Check once: on 8010 pick `S06-7 (dev)`, press **Investigate**, and confirm the badge reads **Cached model
  response**. If it reads **Failed** with "Configuration failure", the cache is missing: stop and copy it back.
- The script quotes the S06 cached answer in the main checkout: likelihood 0.95, 5 of 5 cited IDs. If S06 shows
  0.98 and 3 of 3, you are running a checkout with the older cache entry. Both are real answers from the same model
  to the same prompt, from different calls. Quote whatever is on screen.
- Main's dev cache entries were rewritten on 7 Dec (the final-run window), so the demo replays those responses.
  Always read this script against what is on screen, and say what the screen says.
- About 5 minutes before the session, on 8011 press **Generate fresh incident** in the sidebar, pick a service and a
  mechanism, and let it finish (about 2 minutes). Never generate one during the 4-minute slot.

## Script

| Time | Click | Say |
|---|---|---|
| 0:00 | On 8010, pick **S06-7 (dev)** and press **Investigate**. Point at the badge (**Cached model response**, "0 HTTP requests sent"), the hero (**payments**, `process_crash`, likelihood 0.95 "not calibrated"), then the line under the timeline: "ERROR/CRITICAL log counts … gateway 54, orders 27, payments 2". | "An alert fired. The investigator reads the logs, metrics and spans, finds the first anomaly per service, ranks suspects by time, and asks the model for a diagnosis. This answer is replayed from a saved response: no model call happens here, and the page says so. Why payments, when gateway and orders show far more errors? Payments failed first, and they call it. Their errors are the knock-on effect. The likelihood is what the model reported, not a calibrated probability." |
| 0:40 | In the evidence timeline, click **L:payments:43**, then **L:orders:44**. | "Every claim links to a real record. This is line 43 of payments' log file, verbatim, with its timestamp, its level, and which part of the diagnosis cites it. 5 of 5 cited IDs resolve. The server checks that, not the model." Close the drawer. |
| 1:00 | In the dependency view, untick **Inferred root cause**, then tick it again. | "Three layers, kept apart on purpose. Grey: topology facts. Amber: what the telemetry showed, in order. Dashed red: the model's inference. That one is not a fact, and you can switch it off." |
| 1:15 | Pick **S05-7 (dev)**, press **Investigate**. | "A different service and a different mechanism: **orders**, `error_injection`, likelihood 0.90, gateway affected, 5 of 5 IDs resolve. The chip says 2 hypotheses: the alternative, orders / `bad_config_value` at 0.1, is listed under Uncertainty & alternatives. Same page, same checks." |
| 1:35 | Pick **S10-7 (dev)**, press **Investigate**. | "Here inventory sent no telemetry at all. The investigator **abstains**: the summary says what was missing and why no diagnosis is given. The model itself did not abstain: it gave one hypothesis, inventory / `process_crash` at likelihood 0.9. The verifier's `insufficient_evidence` gate fired, the only gate that fired, and that turned the answer into an abstention. Note that the model's top cause, inventory, differs from the time-aware ranking's top suspect, orders. The graph has no inferred layer, because nothing is claimed. Abstaining is an answer, not an error." |
| 2:05 | Switch to the 8011 tab. In the picker choose the pre-generated `created-… (fresh)`, press **Investigate**. | "This incident was generated on this laptop minutes ago: real services, one injected fault. This tab uses the **mock client**, and the page says so everywhere: 'Simulated result. No model was called.' It checks the plumbing only. It is not AI inference. With a key the same flow makes a real call, but only after the page asks 'This will make one live model call'. We validated that once, live." |
| 2:35 | Switch to the benchmark tab (`/demo/benchmark`). | "The held-out result. Exact match on diagnosable incidents, original n = 8: A 6/8, B+ 5/8, C 5/8, B 4/8. Audited n = 6, with S15 and S19 excluded as predeclared on 2 Dec: A 5/6, B+ 5/6, B 4/6, C 3/6. No statistically significant paired difference, and that does not establish equivalence. What C does show: input-token efficiency, 88,304 input tokens over 12 incidents against 1,161,390 for B, about 13.2× fewer. Traceable, resolvable evidence citations: 0 of 92 unresolved. A also had none, so that is not unique to C. And it abstained correctly on 2 of 2 insufficient-evidence cases, but 0 of 2 ambiguous ones." |
| 3:30 | End on the green chip **Read-only · nothing is executed**. | "The tool never acts on your system: suggested actions are dry runs. Every label on the page (cached, fresh, failed, abstained, simulated) comes from the record." |

## Live validation (7 Dec, after the final benchmark run)

Done once each, with the project's key in the demo server's process environment and the real Gemini client:

- **Fresh incident, end to end.**
  - Generated payments / latency_injection, then investigated it after confirming the dialog.
  - The page shows **Fresh model execution**: payments / latency_injection, likelihood 0.85, 5 of 5 cited IDs
    resolve. The provider answered 503 ("high demand") three times; the fourth attempt succeeded, so 4 HTTP
    requests were sent and latency was 70 s.
  - One incident is a smoke test, not accuracy evidence.
- **Confirmation.**
  - Without confirmation the server refused the call (409) and nothing was sent.
  - The dialog appeared before the live call; Cancel started nothing.
- **Provider error.**
  - A separate server process with an invalid key (the real key was never changed).
  - The page reads "Provider error (http, HTTP 400): the model API rejected the request after 1 attempt", with
    1 HTTP request sent, and no root cause is claimed.

For the demo itself, use the mock-labelled fresh incident. A live call can be slow or rejected under free-tier load.

## Honest limits

- **"A simple rule got 6/6. Why use a model at all?"**
  - R is the no-model most-errors rule. On the audited set it got the **component** right 6/6 (6/8 original),
    and its two misses were exactly S15 and S19, the two excluded incidents.
  - The exclusions were predeclared on 2 Dec and applied to every method. They were not chosen to favour anyone.
  - R predicts no mechanism, gives no evidence and never abstains, so it scores 0 on exact match.
  - On these incidents the loudest service was usually the origin. R would be confidently wrong whenever it is
    not, as in our S06 demo, where gateway has the most errors and payments is the origin. Note that S06 is a dev
    incident, not held-out evidence.
- **Verifier.** Its 2 repair calls added 14,959 input tokens. There was no exact-accuracy improvement over C0, and
  one abstention flipped via the gate. We claim no accuracy gain from it.
- **Ambiguity.** C abstained correctly on 2/2 insufficient-evidence test cases but 0/2 ambiguous ones.
- **Run disclosures:**
  - One S10/A pair was interrupted.
  - S20 was an API failure for C and C0.
  - B produced invalid outputs on 4/12 incidents and B+ on 3/12.
  - The run was resumed.
  - One repository test is known to fail (DECISIONS #91).
- **Citations.** "Traceable, resolvable evidence citations" means every cited ID points to a real record. It is
  not proof that the explanation is right. The manual support-review sample is not rated yet.
- **Demo incidents were chosen, not sampled.**
  - S06 (payments / process_crash) and S05 (orders / error_injection) come from the dev split because the saved
    C result is correct on them.
  - S02 was passed over because it scored lower.
  - C missed the ambiguous dev case, S09: it named orders / process_crash when it should have abstained.
  - The dev split was used while building, so these are demonstrations, not held-out evidence.

## Likely questions, honest answers

- **Is this live or cached?** Cached for the dev incidents. The badge says "Cached model response" and the banner
  shows 0 HTTP requests sent. "Fresh model execution" appears only when the record proves it: a completed call, no
  cache hit, and at least one HTTP request. Anything the record cannot prove is labelled "Unknown execution mode".
- **Is it more accurate than the baselines?** That has not been established. Held-out exact match, original n = 8:
  A 6/8, B+ 5/8, C 5/8, B 4/8. Audited n = 6: A 5/6, B+ 5/6, B 4/6, C 3/6. No statistically significant paired
  difference, and that does not establish equivalence either.
- **Then what does it do better?**
  - **Input-token efficiency.** Over the 12 held-out incidents C used 88,304 input tokens, against 1,161,390 for B
    (about 13.2× fewer), 1,593,398 for B+ (about 18.0×) and 291,419 for A (about 3.3×). That is input tokens only,
    not fewer calls or dollar savings.
  - **Traceable, resolvable evidence citations.** 0 of C's 92 final cited IDs are unresolved, across its 11
    successful outputs, against 24/115 for B and 21/115 for B+. A also had 0, so this is not unique to C.
  - **Abstention.** Correct on 2/2 insufficient-evidence test cases. It did not abstain on the 2 ambiguous cases.
- **Does this generalise beyond S06?** The page does: all ten dev incidents replay and render, every cited ID
  resolves, and none shows Unknown (a test checks this). Accuracy is the benchmark's question, answered above.
- **The stored S06 replay in the sidebar says 0.98 and 3 cited IDs. Why does the cached run say 0.95 and 5?**
  They are two separate calls of the same model on the same prompt. The stored replay is the dev result saved in
  results/dev/C. The cached run replays the newer answer in this machine's local cache. Both name payments /
  process_crash with gateway and orders affected, and every cited ID resolves in both. The model's wording,
  likelihood and number of citations vary between calls.
- **What is the line under the answer ("Most ERROR/CRITICAL log lines in captured incident telemetry …")?** A dev-scenario illustration, built only from the record and shown only when the component with the most ERROR/CRITICAL log lines is not the model-inferred origin. Say: "Here the component with the most error lines is not the one the model named; the line gives the named origin's first recorded anomaly time (UTC) and record ID so you can check the timing. Timing is evidence, not proof of causation, and this line is not a benchmark result."
- **Is the likelihood a confidence score?** No. It is what the model reported, and it is not calibrated.
- **What happens without a key?** It reads "Configuration failure: no API key is set. No model call was made."
  The telemetry layers and the ranking still show, because they don't need the model.
- **What if the model API fails?** "Provider error", with the error kind and the number of attempts from the
  record. This was checked live with an invalid key.
- **Is the fresh-incident result in the demo real inference?** No. It runs on the mock client and is labelled
  "Simulated result. No model was called." throughout. One live run was validated separately (see above).
- **Could it run a fix by itself?** No. There is no route that executes anything, and suggested actions are dry runs
  only.
- **Can it see the test incidents?** No. The server serves only dev S01-S10 and fresh incidents it generated
  itself. S11-S22, the reserve IDs, fixtures and any path return 404, and tests check this.
