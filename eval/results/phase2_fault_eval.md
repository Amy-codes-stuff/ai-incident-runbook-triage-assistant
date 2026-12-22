# Phase 2 Fault-Injection Retrieval Eval

- **Mode:** `hybrid` | **Top-K:** `3` | **ABSTENTION_THRESHOLD:** `0.70`
- **Answerable Scenarios:** `7` | **Hit@1:** `1.000` (7/7) | **Hit@3:** `1.000` (7/7) | **MRR:** `1.000` | **False Abstain:** `0/7`
- **Uncovered Faults (Abstain):** `1/1` (`1.000`)

| Scenario ID | Fault Type | Expected Runbook | Top-1 Retrieved | Max Cosine | Outcome | Status |
|---|---|---|---|---:|---|---|
| `fault_cpu_spike` | CPU Spike | `runbooks/ec2_high_cpu.md` | `runbooks/ec2_high_cpu.md` | 0.8166 | rank=1 | **PASS** |
| `fault_disk_full` | Disk Full | `runbooks/ec2_disk_full.md` | `runbooks/ec2_disk_full.md` | 0.7773 | rank=1 | **PASS** |
| `fault_oom_killed` | OOM Kill | `runbooks/ec2_oom_killed.md` | `runbooks/ec2_oom_killed.md` | 0.8155 | rank=1 | **PASS** |
| `fault_bad_deploy` | Bad Deploy | `runbooks/bad_deploy_rollback.md` | `runbooks/bad_deploy_rollback.md` | 0.7922 | rank=1 | **PASS** |
| `fault_db_conn_exhaustion` | DB Connection Exhaustion | `runbooks/rds_connection_exhaustion.md` | `runbooks/rds_connection_exhaustion.md` | 0.7889 | rank=1 | **PASS** |
| `fault_alb_5xx` | ALB 5xx Spike | `runbooks/alb_5xx_spike.md` | `runbooks/alb_5xx_spike.md` | 0.8705 | rank=1 | **PASS** |
| `fault_iam_nocreds` | IAM NoCredentialsError | `runbooks/iam_access_denied.md` | `runbooks/iam_access_denied.md` | 0.8040 | rank=1 | **PASS** |
| `fault_uncovered_abstain` | Uncovered Fault (Abstain Test) | `ABSTAIN` | `runbooks/ec2_oom_killed.md` | 0.6314 | ABSTAIN | **PASS** |
