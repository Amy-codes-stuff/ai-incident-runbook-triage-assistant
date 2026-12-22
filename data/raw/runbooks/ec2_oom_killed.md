# Runbook: EC2 Out-of-Memory (OOM Killed)

**Alarm Trigger:** `mem_used_percent > 90%` or kernel `Out of memory: Killed process` log event.
**Severity:** High (P2)

## Symptoms
- Service restarts unexpectedly with exit code `137` (`SIGKILL`).
- Sudden memory climb followed by abrupt drop and brief downtime.
- Docker reports `OOMKilled: true`.

## Metrics & Logs to Check
- CloudWatch Agent: `CWAgent` → `mem_used_percent`, `swap_used_percent`.
- Kernel/systemd logs: `dmesg -T | grep -i "killed process"`, `journalctl -k --since "1 hour ago"`.

## Likely Root Causes
1. Memory leak or unbounded in-memory cache in the application process.
2. Loading oversized ML models, embedding batches, or full files into RAM at once.
3. Missing container memory limits causing one service to starve the host.
4. Undersized instance type (e.g., `t3.small` running multiple heavy workers).

## Verification Steps (Read-Only)
- Inspect container state: `docker inspect <container> --format '{{.State.OOMKilled}} {{.State.ExitCode}}'`.
- Check top memory consumers: `ps aux --sort=-%mem | head -n 10` and `free -m`.
- Correlate memory growth slope with recent deploys or large request payloads.

## Safe Remediation (Human Approval Required)
- Approve restarting the affected container with bounded worker concurrency / batch size.
- Approve rolling back if memory growth started immediately after a deploy.
- Approve adding swap temporarily or resizing the EC2 instance class for sustained workloads.

## Escalation
Escalate to backend/ML owners with heap profile or container RSS trend if OOM repeats within 30 minutes.
