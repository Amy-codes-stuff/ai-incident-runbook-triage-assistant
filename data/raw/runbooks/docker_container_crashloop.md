# Runbook: Docker Container CrashLoop

**Alarm Trigger:** Container restarts repeatedly (`Restarting` status, non-zero exit code, or failing health probe).
**Severity:** High (P2)

## Symptoms
- `docker ps` shows `Restarting (1)` or `Exited (137)` / `Exited (127)`.
- Service becomes unreachable or flaps between healthy and unhealthy.

## Metrics & Logs to Check
- Container logs: `docker logs --tail 100 <container>` and previous crash output.
- Host metrics: `mem_used_percent`, `disk_used_percent`.

## Likely Root Causes
1. Exit code `1`: unhandled startup exception, bad syntax, or missing environment variable/secret.
2. Exit code `137`: out-of-memory kill (`OOMKilled: true`) or forced `SIGKILL`.
3. Exit code `126`/`127`: entrypoint script lacks execute permission or binary missing in image.
4. Port conflict (`address already in use`) or failing dependency connection on boot.

## Verification Steps (Read-Only)
- Check exact exit code and OOM flag: `docker inspect <container> --format '{{.State.ExitCode}} {{.State.OOMKilled}} {{.RestartCount}}'`.
- Inspect recent startup stderr logs before the restart timestamp.
- Check host port bindings (`ss -tulpn`) and disk/memory headroom (`df -h`, `free -m`).

## Safe Remediation (Human Approval Required)
- If missing env var or bad config: approve updating SSM/env config and restarting container cleanly.
- If caused by latest image: approve rolling back to the last stable image digest.
- If exit `137` OOM: approve adjusting memory limit or worker concurrency before restart.

## Escalation
Escalate to service owner if crash loop continues across two rollback/restart attempts.
