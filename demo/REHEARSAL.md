# Demo rehearsal (3 to 4 minutes)

Everything below replays the local response cache. No API key is needed or used, and no model call is made.
All incidents shown are **dev incidents** (S01 to S10, the development split), not held-out evaluation.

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
- Open http://127.0.0.1:8010/demo/app in a window at least 1366 px wide (the sidebar is hidden below 900 px), and
  http://127.0.0.1:8011/demo/app in a second tab.
- Check once: on 8010 pick `S06-7 (dev)`, press **Investigate**, and confirm the badge reads **Cached model
  response**. If it reads **Failed** with "Configuration failure", the cache is missing: stop and copy it back.
- About 5 minutes before the session, on 8011 press **Generate fresh incident** in the sidebar, pick a service and a
  mechanism, and let it finish (about 2 minutes). Never generate one during the 4-minute slot.

## Script

| Time | Click | Say |
|---|---|---|
| 0:00 | On 8010, pick **S06-7 (dev)** and press **Investigate**. Point at the badge: **Cached model response**, "0 HTTP requests sent". | "An alert fired. The investigator reads the logs, metrics and spans, builds the dependency view, finds the first anomaly per service, ranks suspects by time, and asks the model for a diagnosis. This answer is replayed from a saved model response: no model call happens in this demo, and the page says so." |
| 0:20 | Point at the hero (**payments**, `process_crash`, likelihood 0.98 "not calibrated"), then the line under the timeline: "ERROR/CRITICAL log counts … gateway 54, orders 27, payments 2". | "Why payments, when gateway and orders show far more errors? Payments failed first: its first anomaly comes before orders' and gateway's, and they call it. Their errors are the knock-on effect. A most-errors rule would have blamed gateway. The likelihood is what the model reported, not a calibrated probability." |
| 0:50 | In the evidence timeline, click **L:payments:43**, then **L:orders:44**. | "Every claim links to a real record. This is line 43 of payments' log file, verbatim, with its timestamp, its level, and which part of the diagnosis cites it. 3 of 3 cited IDs resolve. The server checks that, not the model." Close the drawer. |
| 1:15 | In the dependency view, untick **Inferred root cause**, then tick it again. | "Three layers, kept apart on purpose. Grey: topology facts. Amber: what the telemetry showed, in order. Dashed red: the model's inference. That one is not a fact, and you can switch it off." |
| 1:30 | Pick **S05-7 (dev)**, press **Investigate**. | "A different service and a different mechanism: **orders**, `error_injection`, gateway affected, 5 of 5 IDs resolve. Same page, same checks." |
| 1:50 | Pick **S10-7 (dev)**, press **Investigate**. | "Here inventory sent no telemetry at all. The investigator **abstains**: the summary says what was missing and why no diagnosis is given. Under **Technical reasoning** are the two verifier gates that fired and two equally likely hypotheses. The graph has no inferred layer, because nothing is claimed. Abstaining is an answer, not an error." |
| 2:25 | Switch to the 8011 tab. In the picker choose the pre-generated `created-… (fresh)`, press **Investigate**. | "This incident was generated on this laptop minutes ago: real services, one injected fault. This tab uses the **mock client**, and the page says so everywhere: 'Simulated result. No model was called.' This checks the plumbing only. It is not AI inference. A real model run on a fresh incident needs a live call. The page asks before making one, and we haven't validated that live yet." |
| 3:00 | Point at the green chip **Read-only · nothing is executed** and the **Suggested next step (dry run)** card. | "To close. The tool never acts on your system: suggested actions are dry runs. It is efficient: about 6.5k input tokens per investigation against about 99k when the raw telemetry is sent. And on limitations: On eight diagnosable development cases, C scored 5/8, tying B, while A and B+ each scored 6/8. No accuracy superiority has been established. Demonstrated advantages are lower input-token usage, evidence traceability and correct abstention on the insufficient-evidence development case." |
| 3:40 | End. | "Every number here comes from the record. Cached, fresh, failed, abstained and simulated are each labelled differently." |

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
- **Where is the model's accuracy evidence?** The benchmark, not this page. On eight diagnosable development cases, C scored 5/8, tying B, while A and B+ each scored 6/8. No accuracy superiority has been established. Demonstrated advantages are lower input-token usage, evidence traceability and correct abstention on the insufficient-evidence development case. The
  held-out result is separate and will be reported as measured. This demo does not show it.
- **Then what is the advantage?** Three things, none of them accuracy:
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
- **What happens without a key?** Untick **Use response cache** and investigate S06. The page reads
  "Configuration failure: no API key is set. No model call was made." The telemetry layers and the ranking still show,
  because they don't need the model.
- **Is the fresh-incident result real inference?** Not in this demo. It runs on the mock client and is labelled
  "Simulated result. No model was called." throughout.
- **What if the model API is down?** The page shows "Provider error" with the error kind and the number of attempts
  from the record. That is different from a missing key, which reads "Configuration failure".
- **Could it run a fix by itself?** No. There is no route that executes anything, and suggested actions are dry runs
  only.
- **Can it see the test incidents?** No. The server serves only dev S01-S10 and fresh incidents it generated
  itself. S11-S22, the reserve IDs, fixtures and any path return 404, and tests check this.
