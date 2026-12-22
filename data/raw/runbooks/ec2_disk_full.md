# Runbook: EC2 Disk Full (No Space Left on Device)

**Alarm Trigger:** `disk_used_percent > 85%` (or `OSError: [Errno 28] No space left on device`).
**Severity:** High (P2)

## Symptoms
- Application writes fail with `No space left on device` (`ENOSPC`).
- Docker builds/pulls fail, or databases/loggers stop flushing to disk.
- Systemd services crash or refuse to restart.

## Metrics & Logs to Check
- CloudWatch Agent: `CWAgent` → `disk_used_percent`, `disk_inodes_free`.
- Logs: `ENOSPC`, `write failed`, `failed to register layer`, or log rotation errors.

## Likely Root Causes
1. Unrotated application or Nginx/Docker JSON logs consuming the root volume.
2. Dangling Docker images, stopped containers, and build cache accumulation.
3. Large temp files, core dumps, or runaway cache in `/tmp` or `/var/lib`.
4. Inode exhaustion from millions of tiny files even when byte usage looks normal.

## Verification Steps (Read-Only)
- Check filesystem usage and inodes: `df -h` and `df -i`.
- Find largest top-level directories: `du -xh --max-depth=1 / | sort -h`.
- Inspect Docker disk footprint: `docker system df`.
- Check for deleted files still held open by processes: `lsof +L1 | head -n 20`.

## Safe Remediation (Human Approval Required)
- Approve pruning unused Docker cache (`docker system prune`) after verifying no active jobs need it.
- Approve compressing/archiving or truncating oversized rotated logs and enforcing logrotate limits.
- If data growth is legitimate: approve expanding the EBS volume and growing the filesystem (`growpart`, `resize2fs`).

## Escalation
Escalate immediately if `/` reaches 98%+ or a stateful database volume is full.
