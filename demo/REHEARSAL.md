# Demo rehearsal (3 to 4 minutes)

Everything below replays the local response cache. No API key is needed or used, and no model call is made.
All incidents shown are **dev incidents** (S01 to S10, the development split), not held-out evaluation.

## Before the session

From the repository root (the `demo/round2` checkout, with the verified dev cache in `.pipeline/cache`):

```powershell
python -m uvicorn demo.server:app --port 8010
```

Open http://127.0.0.1:8010/demo/app in a window at least 1366 px wide (the sidebar is hidden below 900 px).

- Check once: pick `S06-7 (dev)`, press **Investigate**, and confirm the badge reads **Cached model response**.
  If it reads **Failed** with "Configuration failure", the cache is missing: stop and copy it back.
- Optional, for the last step: press **Generate fresh incident** in the sidebar about 5 minutes before the
  session and let it finish (about 2 minutes). Do not generate one live in the 4-minute slot.

## Script

| Time | Click | Say |
|---|---|---|
| 0:00 | Pick **S06-7 (dev)** and press **Investigate**. | "An alert fired. The investigator reads the incident's logs, metrics and spans, builds the dependency view, finds the first anomaly per service, ranks suspects by time, and asks the model for a diagnosis." |
| 0:15 | Point at the badge and banner: **Cached model response**, "0 HTTP requests sent". | "To be clear: this answer is replayed from a saved model response. No model call happens during this demo. The page says so whenever that is true." |
| 0:25 | Point at the hero: **payments**, `process_crash`, likelihood 0.98 "not calibrated", **3 of 3 cited IDs resolve**. | "It names payments as the origin and gateway and orders as affected callers. The likelihood is what the model reported. It is not a calibrated probability. Every record ID it cites exists in the raw telemetry. The server checks that, not the model." |
| 0:45 | In the evidence timeline, click **L:payments:43**. | "Every claim links to a record. This is line 43 of payments' log file, verbatim. Here is its timestamp, its level, and which part of the diagnosis cites it." Close the drawer. |
| 1:05 | In the dependency view, untick **Inferred root cause**, then **Observed symptoms**, then tick both again. | "Three layers, kept apart on purpose. Grey: topology facts. Amber: what the telemetry showed, in order. Dashed red: the model's inference. That one is not a fact, and you can switch it off." |
| 1:25 | Point at the line under the timeline: "ERROR/CRITICAL log counts … gateway 54, orders 27, payments 2". | "The loudest service is gateway, with 54 errors. A most-errors rule would blame it. The origin had only two error lines, and it failed first." |
| 1:40 | Pick **S05-7 (dev)**, press **Investigate**. | "A second incident, nothing to do with S06: **orders**, `error_injection`, gateway affected, 5 of 5 IDs resolve. Same page, same checks." |
| 2:00 | Pick **S10-7 (dev)**, press **Investigate**. | "Here inventory sent no telemetry at all. The investigator **abstains**. Two verifier gates fired, insufficient_evidence and ambiguity_margin. It shows two equally likely hypotheses and says what evidence it would need. There is no inferred layer in the graph, because nothing is claimed. Abstaining is an answer. It is not an error." |
| 2:30 | Untick **Use response cache**, pick **S06-7**, press **Investigate**. | "And this is a real failure. With the cache off, the engine would have to call the model, and this server has no key. So it says exactly that: 'Configuration failure: no API key is set. No model call was made.' The telemetry layers and the ranking are still there because they don't need the model. No root cause is claimed." Tick **Use response cache** again. |
| 3:00 | Point at the green chip **Read-only · nothing is executed** and the **Suggested next step (dry run)** card. | "The tool never acts on your system. A suggested action is shown as a dry-run command and is never executed." |
| 3:15 | Optional: in the picker, choose the pre-generated `created-… (fresh)`, press **Investigate**. | "This incident was generated on this laptop a few minutes ago, so no answer for it is saved. Without a key it fails honestly as a configuration failure. With a key, the page first asks: 'This will make one live model call'." |
| 3:40 | End. | "Every number here comes from the record. Live, cached, failed and abstained are all labelled differently." |

## Not proven live

The fresh-incident flow, the live confirmation and the Provider error state have only been tested against a
simulated API and are unproven live.

## Likely questions, honest answers

- **Is this live or cached?** Cached. The badge says "Cached model response" and the banner shows 0 HTTP requests
  sent. The page shows "Fresh model execution" only when the record proves it: a completed call, no cache hit, and at
  least one HTTP request. Anything the record cannot prove is labelled "Unknown execution mode".
- **Does this generalise beyond S06?** Every one of the ten dev incidents replays and renders. A test checks all
  ten: each resolves every cited ID and none shows Unknown. We showed S05, a different service and mechanism, and
  S10, the abstention. On the dev split C was wrong on S04 and S07 (wrong mechanism) and S08 (wrong service). On S09,
  which is ambiguous, it should have abstained and did not. Those are development figures, not the headline.
- **Where is the model's accuracy evidence?** The benchmark, not this page. The honest result: **accuracy is
  on par with the baselines.** On the dev split, C and the raw-telemetry baseline B both got 5 of 8 diagnosable
  incidents exactly right. The held-out result comes from the final benchmark run, which this demo does not show.
- **Then what is the advantage?** Three things:
  - **Evidence-grounded IDs.** On dev, 77 of 77 of C's cited IDs resolve to a real record; for B it was 65 of 81.
  - **Far fewer input tokens.** C's median prompt on dev is about 6.5k tokens; B's is about 99k.
  - **Abstention.** C says "insufficient evidence" instead of guessing, as on S10.
- **How did you choose the demo incidents?** From the dev split, because the saved C result is correct on them:
  S06 (payments / process_crash) and S05 (orders / error_injection). S02 (db / latency_injection) was also correct,
  but we passed it over because it scored lower on affected services (0.86, against 1.0 for S05). S10 shows a correct
  abstention. C missed the ambiguous dev case, S09: it named orders / process_crash when it should have abstained.
  The dev split was used while we built the tool, so these incidents are demonstrations, not held-out evidence. The
  held-out result is separate and will be reported as measured.
- **Is the likelihood a confidence score?** No. It is what the model reported, and it is not calibrated.
- **What if the model API is down?** The page shows "Provider error" with the error kind and the number of attempts
  from the record. That is different from a missing key, which reads "Configuration failure".
- **Could it run a fix by itself?** No. There is no route that executes anything, and suggested actions are dry runs
  only.
- **Can it see the test incidents?** No. The server serves only dev S01-S10 and fresh incidents it generated
  itself. S11-S22, the reserve IDs, fixtures and any path return 404, and tests check this.
