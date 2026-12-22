# Runbook: AWS IAM AccessDenied / NoCredentialsError

**Alarm Trigger:** Spike in `AccessDenied`, `UnauthorizedOperation`, or `NoCredentialsError` in application logs.
**Severity:** High (P2)

## Symptoms
- `botocore.exceptions.ClientError: An error occurred (AccessDenied)` on S3, CloudWatch, SSM, or KMS calls.
- `botocore.exceptions.NoCredentialsError: Unable to locate credentials`.
- Works locally with developer profile but fails on EC2, ECS, or Lambda.

## Metrics & Logs to Check
- Application logs containing exact `Action`, `Resource`, and caller ARN.
- AWS CloudTrail event history filtered by `errorCode = AccessDenied`.

## Likely Root Causes
1. Missing IAM action or wrong resource ARN in the EC2 instance profile or Lambda execution role.
2. Explicit `Deny` in an IAM policy, Service Control Policy (SCP), or S3 bucket policy.
3. Missing instance profile / IMDSv2 hop-limit blocking credentials inside Docker containers (`HttpPutResponseHopLimit = 1` instead of `2`).
4. Cross-account KMS key policy missing decrypt permission for the caller role.

## Verification Steps (Read-Only)
- Confirm attached role ARN and metadata reachability (never dump session tokens).
- Look up the exact denied `Action` and `Resource` in CloudTrail.
- Check for explicit `Deny` statements in bucket policy, KMS policy, or permission boundary.

## Safe Remediation (Human Approval Required)
- Draft a **least-privilege** IAM policy granting only the exact denied action and resource ARN (never `Action: "*"`, `Resource: "*"`).
- For Docker on EC2 using IMDSv2: approve updating `HttpPutResponseHopLimit` to `2`.
- Wait for security/owner approval before modifying IAM policies.

## Escalation
Escalate to cloud security/admin if denied by an organization SCP or cross-account policy.
