# Runbook: RDS High Query Latency

**Alarm Trigger:** `ReadLatency` or `WriteLatency` spike, or API DB queries exceeding SLA (e.g., p95 > 500ms).
**Severity:** High (P2)

## Symptoms
- Endpoints hitting specific tables slow down dramatically; ALB `TargetResponseTime` rises.
- Downstream timeouts (`504 Gateway Timeout`) occur even when app CPU is low.

## Metrics & Logs to Check
- CloudWatch: `AWS/RDS` → `ReadLatency`, `WriteLatency`, `ReadIOPS`, `FreeableMemory`, `CPUUtilization`, `BurstBalance`.
- Postgres slow query logs / `pg_stat_statements`.

## Likely Root Causes
1. Missing index causing full sequential table scan on a growing table.
2. Lock contention from a schema migration (`ALTER TABLE`) or batch `UPDATE`/`DELETE`.
3. EBS I/O credit/burst exhaustion (`gp2` `BurstBalance` near 0).
4. N+1 query pattern introduced in a recent API release.

## Verification Steps (Read-Only)
- Check active blocking locks via `pg_locks` joined with `pg_stat_activity`.
- Run `EXPLAIN (ANALYZE, BUFFERS)` on the slow `SELECT` query in a read replica or safe window.
- Review `BurstBalance` and `FreeableMemory` in CloudWatch.

## Safe Remediation (Human Approval Required)
- If a migration holds a blocking lock: approve cancelling the offending DDL query.
- For missing indexes: approve creating the index using `CREATE INDEX CONCURRENTLY` off-peak.
- For gp2 burst exhaustion: approve migrating storage to `gp3` with provisioned baseline IOPS.

## Escalation
Escalate to database owner before cancelling write transactions or applying production indexes.
