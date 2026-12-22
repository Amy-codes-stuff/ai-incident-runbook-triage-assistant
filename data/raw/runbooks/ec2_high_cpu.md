# Runbook: EC2 High CPU Utilization

**Alarm Trigger:** `CPUUtilization > 85%` for 5 consecutive minutes.
**Severity:** High (P2)

## Symptoms
- Slow HTTP responses, increased p95/p99 API latency, or request timeouts.
- SSH commands lag or become unresponsive.
- Burstable instances (`t3.*`) drop CPU credits (`CPUCreditBalance` near 0).

## Metrics & Logs to Check
- CloudWatch: `AWS/EC2` → `CPUUtilization`, `CPUCreditBalance`, `CPUCreditUsage`.
- Application logs: look for tight retry loops, unbounded regex/JSON parsing, or sudden traffic spikes.

## Likely Root Causes
1. Runaway process or infinite loop in a recent deploy.
2. Traffic surge or bot/scraper burst without autoscaling.
3. CPU credit exhaustion on burstable `t3`/`t2` instance types.
4. Background cron job, backup compression, or log indexing colliding with live traffic.

## Verification Steps (Read-Only)
- Inspect top CPU processes: `top -b -n 1 | head -n 20` or `ps aux --sort=-%cpu | head -n 10`.
- Check recent deployment timestamps and correlation with CPU jump.
- Review `CPUCreditBalance` and ALB `RequestCount` over the last 30 minutes.

## Safe Remediation (Human Approval Required)
- If a bad deploy caused the loop: approve rollback to the previous container image or release tag.
- If legitimate traffic spike: approve scaling up instance size or adding instances behind the ALB.
- If cron job collision: reschedule the batch job off-peak.

## Escalation
Escalate to the service owner if CPU remains above 90% after rollback or scaling, or if kernel/system CPU (`%sy`) dominates user CPU (`%us`).
