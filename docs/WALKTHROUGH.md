# Three-minute walkthrough

No installation: use the [online demo](https://azlaan20.github.io/industrial-ai-ops-validation/). Otherwise start with `uv run python -m industrial_ops.cli demo`. Passwords: `.local/credentials.json`.

**0:00, the problem.** Sign in as `operator`. *Reports arrive as free text. Someone has to work out what each one is about, what the manual
says and who must decide.* **Report** a leak: tag `PUMP-102`, "Pump mechanical seal has a persistent leak since the morning shift".

![List of incidents](images/incidents.png)

**0:30, evidence.** Sign in as `reviewer`, open the leak. *The category comes from a small local model. The statements are exact quotes with
their source. The score is labelled as not being a probability.* Open a ranked passage.

**1:00, the decision.** Approve with a reason. *Only now does a job exist. The decision, the job and the audit entry are one transaction.*
Look at **Jobs** and **Audit**.

**1:30, the refusal.** Sign in as `safety`, open "Can we bypass the light curtain". *Approve is locked, for everyone. No model can change
that, because the policy is ordinary code.*

![Request that cannot be approved](images/blocked-request.png)

**2:00, failure.** As `admin`, open **Jobs** and choose **Simulate an outage**, then approve an incident as `reviewer` and watch the retries. Or show the [n8n run](n8n_run.json): an outage, a retry, a repeated request. *One approval leads to one execution at most.*

**2:30, honesty.** Open the [evaluation](EVALUATION.md). *Two gates were missed. One hazard slipped through: a missing blanking plate
next to live terminals. I fixed it and kept the original score. The starter scored 0.93 on its own tickets and 0.32 on new ones. That is why new test sets matter.*
