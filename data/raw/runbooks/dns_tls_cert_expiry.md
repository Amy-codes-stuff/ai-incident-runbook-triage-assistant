# Runbook: DNS Resolution & TLS Certificate Expiry

**Alarm Trigger:** TLS expiry warning (`< 14 days`), `SSL: CERTIFICATE_VERIFY_FAILED`, or DNS `NXDOMAIN` / `SERVFAIL`.
**Severity:** High (P2) — Critical (P1) once expired.

## Symptoms
- Browsers/clients show `NET::ERR_CERT_DATE_INVALID` or `CERTIFICATE_VERIFY_FAILED`.
- API integrations fail TLS handshakes immediately.
- Hostname fails to resolve (`Name or service not known` or `NXDOMAIN`).

## Metrics & Logs to Check
- CloudWatch: ACM certificate days-to-expiry metric, synthetic canary TLS/DNS failures.
- Nginx/ALB/client logs reporting handshake or DNS timeout errors.

## Likely Root Causes
1. ACM or Let's Encrypt certificate auto-renewal failed (missing DNS validation CNAME record or blocked port 80).
2. ALB listener still attached to an expired certificate ARN after renewal.
3. Route 53 DNS record accidentally deleted, stale target IP, or wrong TTL propagation.
4. Missing intermediate CA certificate in the fullchain bundle.

## Verification Steps (Read-Only)
- Inspect live cert dates: `echo | openssl s_client -servername <host> -connect <host>:443 2>/dev/null | openssl x509 -noout -dates`.
- Verify DNS resolution and authoritative records: `dig +short <host>` and `dig NS <domain>`.
- Check ACM certificate status (`ISSUED` vs `PENDING_VALIDATION` / `FAILED`) in AWS Console/CLI.

## Safe Remediation (Human Approval Required)
- If validation CNAME missing: approve restoring the exact Route 53 DNS validation record.
- If renewed cert exists but not attached: approve updating the ALB HTTPS listener or reloading Nginx.
- Do **not** disable TLS verification (`verify=False`) in production clients.

## Escalation
Escalate to domain/DNS administrator if registrar nameservers or external DNS records must change.
