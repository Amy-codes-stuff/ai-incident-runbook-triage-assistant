# Runbook: RDS / Database Connection Exhaustion

**Alarm Trigger:** `DatabaseConnections` near `max_connections` (e.g., > 85%) or `too many clients already` / `QueuePool limit` errors.
**Severity:** Critical (P1)

## Symptoms
- API requests fail with `OperationalError: FATAL: sorry, too many clients already` or SQLAlchemy `TimeoutError: QueuePool limit of size X overflow Y reached`.
- Latency jumps as requests wait for pooled DB connections.
- New deploys fail health checks because they cannot open a DB connection.

## Metrics & Logs to Check
- CloudWatch: `AWS/RDS` → `DatabaseConnections`, `CPUUtilization`, `FreeableMemory`, `ReadLatency`, `WriteLatency`.
- App logs: `too many clients`, `QueuePool`, `connection timeout`, or `remaining connection slots are reserved`.

## Likely Root Causes
1. Connection leak in app code (sessions/connections not closed in `finally` or context managers).
2. Traffic burst or horizontal autoscaling multiplying per-worker pool sizes beyond `max_connections`.
3. Long-running queries or uncommitted transactions (`idle in transaction`) holding slots open.
4. Missing connection pooler (e.g., PgBouncer / RDS Proxy) for many short-lived Lambda/container workers.

## Verification Steps (Read-Only)
- Query active vs idle connections: `SELECT state, count(*) FROM pg_stat_activity GROUP BY state;`.
- Check oldest idle transactions: `SELECT pid, now() - xact_start AS age, query FROM pg_stat_activity WHERE state != 'idle' ORDER BY age DESC LIMIT 10;`.
- Sum configured pool sizes across all active app replicas vs DB `max_connections`.

## Safe Remediation (Human Approval Required)
- Approve terminating stuck `idle in transaction` PIDs only after confirming query safety with DB owner.
- Approve lowering per-worker pool size or restarting leaking app workers temporarily.
- Plan long-term fix: enforce context-managed sessions and place RDS Proxy / PgBouncer in front of Postgres.

## Escalation
Escalate to DBA/backend lead if connection exhaustion persists after restarting leaking workers.
