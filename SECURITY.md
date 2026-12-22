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
| Instructions hidden in a report or manual | Text never becomes an instruction. Suspicious text cannot be approved | `test_policy.py`, `test_knowledge.py` |
| Approving an unsafe request | Blocked by policy, checked again at approval, kept through corrections, and refused by a database trigger | `test_approval_safety.py` |
| Changed knowledge file | SHA-256 per document, checked at start | `test_knowledge.py` |
| Changed model file | Pinned revision and SHA-256 | `test_semantic.py` |
| Changed audit trail | Triggers block edits, hash chain reveals them | `test_tampering_behind_the_triggers_is_detected` |
| Duplicate or forged dispatch | Job tied to an approval, fencing token, operation ID | `test_worker.py` |
| Flooding, huge bodies | Rate limit, 16 KB body limit, login delay | `test_auth.py`, `test_api.py` |
| Model calls leaving the machine | Loopback addresses only, no redirects, size limit | `test_inference.py` |
| n8n overreach | Its account cannot decide. The workflow holds no secret values | `test_n8n_workflow.py` |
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
- Unsafe requests are recognised by word patterns and by a question rule that relies on the classifier's safety score. New wording can slip
  through both. Then the report is still only a mock dispatch after a person has approved it. With `--rules-only`, 6 of 36 known probes stay approvable.
- Jobs approved under an older policy and still queued during an upgrade are delivered. A restart of a dead job is checked again.
- Injection detection is a phrase list and can be evaded. The protection is that text has no power, not that it is recognised.

CodeQL reports one finding, "clear-text storage of sensitive information", for the session cookie in `api.py`. It is a false positive: a
session cookie has to carry its token. The token is random, expires, is not readable by scripts, and only its SHA-256 is stored.

Checked on 2026-12-22: pip-audit found no known vulnerabilities in the locked packages. Gitleaks found no secrets in the whole
history, apart from three published file hashes that `.gitleaks.toml` lists.
