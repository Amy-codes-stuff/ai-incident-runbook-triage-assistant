# Runbook: ALB Unhealthy Targets

**Alarm Trigger:** `UnHealthyHostCount >= 1` for 3 consecutive minutes.
**Severity:** High (P2)

## Symptoms
- Target group shows targets in `unhealthy` state with `Health checks failed` or `Request timed out`.
- Partial or total outage depending on remaining healthy targets.

## Metrics & Logs to Check
- CloudWatch: `AWS/ApplicationELB` → `HealthyHostCount`, `UnHealthyHostCount`.
- Application logs for `/health` endpoint status codes and latency.

## Likely Root Causes
1. `/health` endpoint returning non-2xx (e.g., `500` or `503`) because a dependency check (DB/cache) failed.
2. Security Group on the EC2/ECS target blocking inbound health-check traffic from the ALB security group.
3. Target app listening on `127.0.0.1` instead of `0.0.0.0`, or listening on a mismatched port.
4. Health check timeout too short during high CPU or cold start.

## Verification Steps (Read-Only)
- Read target health description via `describe-target-health` (check HTTP status vs timeout code).
- Curl the health endpoint locally on the target (`curl -i http://127.0.0.1:<port>/health`).
- Verify target Security Group permits the app port from the ALB Security Group ID.

## Safe Remediation (Human Approval Required)
- If app bound to localhost or wrong port: approve config fix and container restart.
- If SG rule drifted: approve restoring the inbound rule scoped to the ALB Security Group.
- If dependency outage triggered `/health` 503: fix the underlying dependency first.

## Escalation
Escalate to P1 if `HealthyHostCount` drops to `0`.
