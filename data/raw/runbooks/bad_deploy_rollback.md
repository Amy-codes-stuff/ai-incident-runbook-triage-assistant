# Runbook: Bad Deploy / Failed Release Rollback

**Alarm Trigger:** Sudden spike in HTTP 5xx, crash-loop, or failing `/health` checks within 15 minutes of a deployment.
**Severity:** Critical (P1)

## Symptoms
- Error rate spikes immediately after a new container image tag or commit goes live.
- Missing environment variable errors (`KeyError`, `ValidationError`), import failures, or DB migration mismatches.
- Canary or newly launched instances fail readiness checks.

## Metrics & Logs to Check
- CloudWatch: `HTTPCode_Target_5XX_Count`, `UnHealthyHostCount`, deployment annotation timestamp.
- Application startup logs for `Traceback`, `ModuleNotFoundError`, `InvalidConfiguration`, or schema migration errors.

## Likely Root Causes
1. Uncaught code regression or breaking API/schema change introduced in the release.
2. Missing or renamed secret/env var in SSM Parameter Store or `.env`.
3. Incompatible database migration run before old replicas drained.
4. Broken Dockerfile dependency pin or startup command.

## Verification Steps (Read-Only)
- Compare currently running image digest/git SHA against the previous known-good tag.
- Read container logs from the most recent deploy (`docker logs --tail 100 <container>`).
- Verify all required config keys exist (names only—never print secret values).

## Safe Remediation (Human Approval Required)
- First priority is **stop the bleeding**: approve rollback to the previous known-good image tag.
- Avoid hot-patching production containers manually.
- Open a follow-up PR with a regression test covering the failure mode before re-deploying.

## Escalation
Escalate to the release owner immediately if a destructive database migration prevents clean rollback.
