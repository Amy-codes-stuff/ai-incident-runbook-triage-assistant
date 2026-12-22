# Runbook: ALB 5xx Error Spike (502 / 503 / 504)

**Alarm Trigger:** `HTTPCode_ELB_5XX_Count` or `HTTPCode_Target_5XX_Count` exceeds threshold for 3 minutes.
**Severity:** Critical (P1) / High (P2)

## Symptoms
- Clients receive HTTP `502 Bad Gateway`, `503 Service Unavailable`, or `504 Gateway Timeout`.
- Error rate chart jumps sharply while request count stays normal or rises.

## Metrics & Logs to Check
- CloudWatch: `AWS/ApplicationELB` → `HTTPCode_ELB_502_Count`, `HTTPCode_ELB_503_Count`, `HTTPCode_ELB_504_Count`, `HTTPCode_Target_5XX_Count`, `TargetResponseTime`, `UnHealthyHostCount`.
- ALB access logs and application error logs filtered by trace/request ID.

## Likely Root Causes
1. **502 Bad Gateway:** Backend crashed mid-request, reset TCP connection, or returned malformed HTTP headers.
2. **503 Service Unavailable:** Target group has zero healthy targets (`UnHealthyHostCount == HealthyHostCount` is 0) or rate-limited.
3. **504 Gateway Timeout:** Upstream app took longer than the ALB idle timeout (default 60s), often due to DB lock or slow downstream API.
4. **Target 5xx:** Unhandled exception in application code after a recent deploy.

## Verification Steps (Read-Only)
- Split ELB 5xx vs Target 5xx counts in CloudWatch to isolate load balancer vs application layer.
- Check target group health status and failure reason codes.
- Search application logs for unhandled exceptions, upstream timeouts, or connection resets.

## Safe Remediation (Human Approval Required)
- If correlated with a recent deploy: approve rolling back the latest release.
- If zero healthy targets: inspect failing `/health` check and approve service restart once fixed.
- If 504 from slow DB queries: escalate query/lock fix rather than blindly raising ALB timeout.

## Escalation
Page on-call backend lead immediately for sustained user-facing 5xx above 5%.
