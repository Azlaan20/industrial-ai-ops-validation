# Security

A local demonstration, not a production service. It listens on 127.0.0.1. Do not put it on a network without TLS, a real identity
provider and a review. To report a problem, use
[private vulnerability reporting](https://github.com/Azlaan20/industrial-ai-ops-validation/security/advisories/new).

## Threats and controls

| Threat | Control | Test |
|---|---|---|
| Calling without rights | Role matrix, deny by default | `test_auth.py` calls every endpoint with every role |
| Approving one's own report, or approving twice | Four-eyes rule, version check, one transaction | `test_state_machine.py` |
| Stolen database | scrypt for passwords, SHA-256 for tokens and sessions | `test_secrets_are_stored_only_as_hashes` |
| Cross-site requests, DNS rebinding | CSRF token, Origin check, SameSite=Strict, Host allowlist | `test_auth.py`, `test_api.py` |
| Script in a report | Text nodes only, strict Content-Security-Policy, Trusted Types without any policy | `test_api.py`, browser suite |
| Clickjacking, cross-origin reads | No framing, same-origin opener and resource policy, unused browser features switched off | `test_api.py` |
| Instructions hidden in a report or manual | Text never becomes an instruction and never becomes part of a work order | `test_policy.py`, `test_knowledge.py` |
| Approving an unsafe request | Reports in free words cannot be approved at all. Only orders from a closed list can, by a second person. Enforced in the store and by database triggers | `test_approval_safety.py`, `scripts/attack_test.py` |
| Outdated approval: changed order, new rules, blocked approver | Approval bound to order, person and rules. Checked in the transaction that hands out the job and in the one that executes it | `test_approval_validity.py` |
| Model missing, damaged or failing | Restricted mode: every report goes to the safety reviewer and none can lead to a work order | `test_approval_validity.py` |
| Changed knowledge file | SHA-256 per document, checked at start | `test_knowledge.py` |
| Changed model file | Pinned revision and SHA-256 | `test_semantic.py` |
| Changed audit trail | Triggers block edits, hash chain reveals them | `test_tampering_behind_the_triggers_is_detected` |
| Duplicate or forged dispatch | Job tied to an approval, fencing token, operation ID | `test_worker.py` |
| Flooding, huge bodies | Rate limit, 16 KB body limit, login delay | `test_auth.py`, `test_api.py` |
| Model calls leaving the machine | Loopback addresses only, no redirects, size limit | `test_inference.py` |
| n8n overreach | Its account cannot decide. The workflow holds no secret values | `test_n8n_workflow.py` |
| Lost data: failed migration, restore, retention | Migrations in one transaction, a newer or foreign database is refused, restore checks the file first, only closed reports lose their text | `test_operations.py` |
| Reading reports of others | Every signed-in role may read all reports of the one site. There are no separate customers. Writing is limited by role | `test_auth.py` |
| Vulnerable dependency, leaked secret | Hash-locked packages, pip-audit, CodeQL, gitleaks, pinned actions and images | CI |
| Manipulated build | Protected `main`: pull request and all checks required, no force push. Read-only tokens, workflows linted with zizmor | CI, repository rules |

## Online demo

The [online demo](https://azlaan20.github.io/industrial-ai-ops-validation/) is a set of static files. It has no server, login, cookie or
storage, and a content policy keeps the page from contacting any other host. Its role picker is part of the demonstration and protects
nothing. The controls above belong to the installed application.

## Known limits

- No TLS, no multi-factor login, no password reset. Users are created on the command line.
- The rate limit counts per process.
- Anyone who can read the `.local` folder has every demo credential. On Windows the folder relies on your profile's permissions.
- n8n is pinned, but its own dependencies were not audited here.
- Unsafe requests are recognised by word patterns, the classifier and a question rule. New wording can slip through. It still cannot be approved, but a careless reviewer could
  close the report with a harmless inspection order, so that nobody deals with the danger. This happened with 1 of 100 new texts.
- The closed list was written by the author. A site would have to check that each task is harmless there.
- The receiver is a mock in the same database, so "still valid" and "execute" are one transaction. A real external system cannot offer that. A short gap would remain.
- `--rules-only` exists for comparison. In that mode no report leads to a work order.
- Injection detection is a phrase list and can be evaded. The protection is that text has no power, not that it is recognised.

CodeQL reports one finding, "clear-text storage of sensitive information", for the session cookie in `api.py`. A
session cookie has to carry its token, so the finding itself is a false positive. The token is random, expires, is not readable by scripts, and only its SHA-256 is stored.
A second look on 2026-12-22 found a real weakness on the same line: behind a proxy that ends TLS, the cookie lacked `Secure`. Fixed in 1.3.0: only local addresses go without it.

Checked on 2026-12-23: pip-audit found no known vulnerabilities in the locked packages. Gitleaks found no secrets in the whole
history, apart from three published file hashes that `.gitleaks.toml` lists.
