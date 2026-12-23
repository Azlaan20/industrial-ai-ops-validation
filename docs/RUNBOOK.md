# Operator runbook

Every command starts with `uv run python -m industrial_ops.cli`.

| Situation | What to do |
|---|---|
| Is it healthy? | Open `/health/ready`. It names the mode, versions and whether the worker runs |
| The dashboard says "Assessment model missing, reports are not turned into orders" | The model files are missing or damaged, and `/health/ready` says "blocked". Run `fetch-model`, restart. Approved jobs wait and continue by themselves |
| Start fails: "content does not match the recorded SHA-256" | A knowledge file was changed. Restore it from Git |
| A job is in dead letter | Sign in as admin, **Jobs**, fix the cause, **Redrive** with a reason. The approval is checked again before the job runs |
| A job is "Approval withdrawn" | The reason is shown with the job. The incident is back in review and needs a new decision. Expected after every update of the rules |
| Someone must lose access now | `deactivate-user NAME`. Open approvals by that person lose their effect too |
| A job stays queued | Is the worker on? See `/health/ready`. A crashed attempt is picked up again after 30 s |
| "Changed since you opened it" | Someone else decided. Reload and look again |
| Password lost | There is no reset. Move the database away and run `init` for a new one |
| Is the audit trail intact? | `verify-audit`, or **Audit** in the dashboard. If not intact: stop, keep the file, compare with a backup |

## Backup and restore

```
... backup backups/monday.sqlite3      # works while the service runs
... restore backups/monday.sqlite3 --yes   # stop the service first
... verify-audit
```

Drill on 2026-12-22: ten incidents, one of them approved and dispatched. Backup taken while running, service killed, database deleted, backup restored.
All ten incidents, the job and its single execution were back, and the audit chain was intact.

## Retention

`redact --older-than-days 90` removes the report text of closed incidents and keeps decisions and the audit trail. Backups keep the old
text, so delete them on the same schedule.
