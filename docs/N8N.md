# n8n workflow

`n8n/incident_workflow.json`, for n8n **2.49.9** (`n8n/VERSION`). It takes a report, waits for a person's decision in the dashboard
and follows the mock dispatch to its end. It cannot decide anything: its account has no such right.

## Verified run

`n8n/run_local.py` starts a real n8n and the real service, both on 127.0.0.1, and checks twelve scenarios. All passed on 2026-12-23 on
a GitHub runner with Ubuntu 24.04 and Node 24. CI repeats them for every pull request. The record with execution IDs and audit events is [n8n_run.json](n8n_run.json). It holds no credentials,
the script checks that.

| Scenario | Outcome |
|---|---|
| Webhook without the secret | 403 |
| Malformed report | 400 with reasons, nothing reaches the API |
| Report, work order by one person, approval by a second, dispatch | The report itself cannot be approved, the writer cannot approve the order, then `mock_dispatched` |
| Same `request_id` again | The same incident, no second one |
| Request to bypass a light curtain | Safety queue, rejected |
| One failed delivery | Retried, delivered on attempt 2 |
| Used `request_id` with other content | 409 |
| n8n killed while it waits for a person | The incident stays open. Two people order and approve while n8n is down, nothing is dispatched. n8n comes back and marks its run as `crashed`. The caller sends the same report again and a new run delivers the order, once |
| Service restarted while the workflow waits | The workflow goes on. The caller sends the report a second time: same incident, one delivery |
| Five copies of one report at once | Five runs, one incident, one delivery |
| Service down | 502 after three tries, with advice for the caller |
| Manual trigger | Example report runs to `mock_dispatched` |

**Both sides compared at the end:** 19 runs in n8n (17 success, 1 error for the refused reuse of an ID, 1 crashed) and 13 records in the service, 6 of them delivered once, none twice, none left open.

**An interrupted run does not continue by itself.** n8n loses it, the service does not lose the incident. The report has to be sent again with the same `request_id`,
or the app's own worker delivers the approved order (it is switched off in this test).

Repeat it with Node 24 on Linux or macOS:

```
npm install --prefix ~/n8n n8n@2.49.9
uv run python n8n/run_local.py --n8n ~/n8n/node_modules/.bin/n8n
```

## Node by node

| Node | What it does |
|---|---|
| Report webhook | `POST /webhook/industrial-incident`, needs the header `X-Webhook-Secret` |
| Run by hand, Example report | Starts the same flow from the editor |
| Validate report, Report valid? | Checks the fields and builds the idempotency key. Invalid input gets **Answer 400** |
| Submit incident | Calls the API with the service token. Three tries with the same key, so a retry cannot create a second incident |
| Answer 202 | Tells the caller the incident ID and the review type. The workflow goes on |
| Route by review type | Routine, escalated or safety queue. Each names who has to decide |
| Trace: waiting for a person | Writes the n8n execution ID into the incident's audit trail |
| Wait, Read incident, Choose next step | Reads the status every 3 seconds for up to about 30 minutes |
| Next step | Waits, dispatches or finishes. After the time limit: **Trace: overdue**, **Review overdue** |
| Run mock worker | Asks the backend to process one approved work order. It cannot choose the job |
| Trace: result, Result | Ends as dispatched, rejected or **Dead letter**, which marks the execution as failed |
| Describe submit failure, Answer failure, Submit failed | Error path. Passes on a status code and a plain message, never the raw error |
| API lost | Ends the execution when the API stays silent. The incident keeps its state |

## Use it in your own n8n

1. `python -m industrial_ops.cli init` writes `.local/n8n_credentials.json`.
2. `n8n import:credentials --input=.local/n8n_credentials.json`
3. `n8n import:workflow --input=n8n/incident_workflow.json`
4. `n8n publish:workflow --id=p01IncidentFlow1`, then restart n8n.

Send a report. The secret is `n8n_webhook_secret` in `.local/credentials.json`:

```
curl -X POST http://127.0.0.1:5678/webhook/industrial-incident -H "X-Webhook-Secret: $SECRET" \
  -H "Content-Type: application/json" -d '{"asset":"PUMP-101","summary":"Bearing vibration is increasing","request_id":"my-report-1"}'
```

With Compose, all of this happens on its own. n8n shares the network namespace of the app, so `http://127.0.0.1:8000` is right in both
setups and no other container can reach either service.

## Limits

- Polling, not an event. A decision is noticed within about 3 seconds.
- An n8n restart during a wait can end that execution. The incident is safe in the database, and the app's own worker still delivers.
- n8n 2.x warns that running outside a container is deprecated. For lasting use take the container.
