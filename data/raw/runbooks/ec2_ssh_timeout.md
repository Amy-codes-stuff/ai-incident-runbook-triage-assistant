# Runbook: EC2 SSH Connection Timeout

**Alarm Trigger:** SSH health probe failure or `Connection timed out` on TCP port `22`.
**Severity:** Medium (P3) — High if blocking incident response.

## Symptoms
- `ssh: connect to host <ip> port 22: Connection timed out`.
- `ssh: connect to host <ip> port 22: Connection refused` (host reachable, `sshd` down).
- `Permission denied (publickey)` (network open, auth mismatch).

## Metrics & Logs to Check
- CloudWatch: `AWS/EC2` → `StatusCheckFailed_System`, `StatusCheckFailed_Instance`.
- EC2 serial console / system log for `sshd`, firewall, or boot errors.

## Likely Root Causes
1. Security Group inbound rule missing TCP `22` for the caller's current IP CIDR.
2. Network ACL or route table blocking return traffic or lacking an Internet Gateway route.
3. `sshd` service stopped, misconfigured, or host firewall (`ufw`/`iptables`) blocking port `22`.
4. Wrong username (`ubuntu` vs `ec2-user`) or wrong/unmatched SSH key permissions.

## Verification Steps (Read-Only)
- Check EC2 System and Instance status checks in AWS Console or CLI (`describe-instance-status`).
- Verify Security Group inbound rule allows TCP `22` from caller's IP (avoid `0.0.0.0/0`).
- Verify subnet route table points `0.0.0.0/0` to an Internet Gateway (`igw-*`) for public access.
- Confirm key permissions locally (`chmod 400`) and correct AMI username.

## Safe Remediation (Human Approval Required)
- Approve updating the Security Group rule to the engineer's current `/32` IP (temporary).
- Prefer AWS Systems Manager Session Manager instead of opening SSH broadly.
- If `StatusCheckFailed_Instance` persists: approve EC2 reboot via console/CLI.

## Escalation
Escalate to cloud networking owner if VPC route tables or NACLs require changes.
