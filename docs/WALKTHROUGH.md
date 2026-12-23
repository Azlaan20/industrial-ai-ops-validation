# Three-minute walkthrough

No installation: use the [online demo](https://azlaan20.github.io/industrial-ai-ops-validation/). Otherwise start with `uv run python -m industrial_ops.cli demo`. Passwords: `.local/credentials.json`.

**0:00, the problem.** Sign in as `operator`. *Reports arrive as free text. Someone has to work out what each one is about, what the manual
says and who must decide.* **Report** a leak: tag `PUMP-102`, "Pump mechanical seal has a persistent leak since the morning shift".

![List of incidents](images/incidents.png)

**0:30, evidence.** Sign in as `reviewer`, open the leak. *The category comes from a small local model. The statements are exact quotes with
their source. The score is labelled as not being a probability.* Open a ranked passage.

**1:00, the decision.** *There is no approve button, because nobody can check free text well enough.* Choose **Write work order**: inspect, shaft seal, traces of a leak. Sign in as `safety` and
approve it. *Two people, and an order that consists of list entries only. Decision, job and audit entry are one transaction.* Look at **Jobs** and **Audit**.

![Work order waiting for the second person](images/work-order.png)

**1:30, the refusal.** Still as `safety`, open "Can we bypass the light curtain". *Not even a work order is possible here. And if the filter had missed it, the request itself still could not be approved.*

![Request that cannot be answered with an order](images/blocked-request.png)

**2:00, failure.** As `admin`, open **Jobs** and choose **Simulate an outage**, then approve a work order and watch the retries. Or show the [n8n run](n8n_run.json): an outage, a retry, a repeated request. *One approval leads to one execution at most.*

**2:30, honesty.** Open the [evaluation](EVALUATION.md). *Six test sets, each scored once. The first five each missed at least one gate. The sixth met them all, after labelled old reports were added to the search. The more important lesson is
the approval: three rounds of better filters still let unsafe wording through. So the design changed, not the filter.*
