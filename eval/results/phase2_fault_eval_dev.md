# Phase 2 Fault-Injection Retrieval Eval

- **Mode:** `hybrid` | **Top-K:** `3` | **ABSTENTION_THRESHOLD:** `0.70`
- **Answerable Scenarios:** `16` | **Hit@1:** `0.938` (15/16) | **Hit@3:** `1.000` (16/16) | **MRR:** `0.969` | **False Abstain:** `1/16`
- **Uncovered Faults (Abstain):** `10/10` (`1.000`)

| Scenario ID | Fault Type | Expected Runbook | Top-1 Retrieved | Max Cosine | Outcome | Status |
|---|---|---|---|---:|---|---|
| `ho_cpu` | CPU Spike | `runbooks/ec2_high_cpu.md` | `runbooks/ec2_high_cpu.md` | 0.8135 | rank=1 | **PASS** |
| `ho_disk` | Disk Full | `runbooks/ec2_disk_full.md` | `runbooks/ec2_disk_full.md` | 0.7971 | rank=1 | **PASS** |
| `ho_oom` | OOM Kill | `runbooks/ec2_oom_killed.md` | `runbooks/ec2_oom_killed.md` | 0.7808 | rank=1 | **PASS** |
| `ho_deploy` | Bad Deploy | `runbooks/bad_deploy_rollback.md` | `runbooks/bad_deploy_rollback.md` | 0.6698 | rank=1, abstained | **FAIL** |
| `ho_dbconn` | DB Connection Exhaustion | `runbooks/rds_connection_exhaustion.md` | `runbooks/rds_connection_exhaustion.md` | 0.7625 | rank=1 | **PASS** |
| `ho_dbslow` | DB Slow Queries | `runbooks/rds_high_latency.md` | `runbooks/rds_high_latency.md` | 0.8103 | rank=1 | **PASS** |
| `ho_targets` | Unhealthy Targets | `runbooks/alb_unhealthy_targets.md` | `runbooks/alb_unhealthy_targets.md` | 0.7751 | rank=1 | **PASS** |
| `ho_cert` | Certificate Expiry | `runbooks/dns_tls_cert_expiry.md` | `runbooks/dns_tls_cert_expiry.md` | 0.7951 | rank=1 | **PASS** |
| `ho_u_lambda` | Uncovered: Lambda throttling | `ABSTAIN` | `runbooks/alb_5xx_spike.md` | 0.7151 | ABSTAIN (service) | **PASS** |
| `ho_u_dynamo` | Uncovered: DynamoDB throttling | `ABSTAIN` | `runbooks/rds_high_latency.md` | 0.7276 | ABSTAIN (service) | **PASS** |
| `ho_u_kinesis` | Uncovered: Kinesis lag | `ABSTAIN` | `runbooks/ec2_high_cpu.md` | 0.6572 | ABSTAIN (service) | **PASS** |
| `ho_u_redis` | Uncovered: Redis evictions | `ABSTAIN` | `runbooks/ec2_oom_killed.md` | 0.7162 | ABSTAIN (service) | **PASS** |
| `ho_u_sqs` | Uncovered: Queue backlog | `ABSTAIN` | `runbooks/alb_5xx_spike.md` | 0.6908 | ABSTAIN (service) | **PASS** |
| `ho_u_hvac` | Uncovered: Building sensor | `ABSTAIN` | `runbooks/rds_high_latency.md` | 0.6134 | ABSTAIN | **PASS** |
| `dv_ssh` | SSH unreachable | `runbooks/ec2_ssh_timeout.md` | `runbooks/ec2_ssh_timeout.md` | 0.8163 | rank=1 | **PASS** |
| `dv_iam` | IAM denied | `runbooks/iam_access_denied.md` | `runbooks/iam_access_denied.md` | 0.7570 | rank=1 | **PASS** |
| `dv_loop` | Container restarts | `runbooks/docker_container_crashloop.md` | `runbooks/docker_container_crashloop.md` | 0.7819 | rank=1 | **PASS** |
| `dv_5xx` | ALB 5xx | `runbooks/alb_5xx_spike.md` | `runbooks/alb_5xx_spike.md` | 0.7750 | rank=1 | **PASS** |
| `dv_cpu2` | CPU | `runbooks/ec2_high_cpu.md` | `runbooks/ec2_high_cpu.md` | 0.7722 | rank=1 | **PASS** |
| `dv_disk2` | Disk | `runbooks/ec2_disk_full.md` | `runbooks/ec2_disk_full.md` | 0.7685 | rank=1 | **PASS** |
| `dv_mem2` | Memory | `runbooks/ec2_oom_killed.md` | `runbooks/ec2_oom_killed.md` | 0.7186 | rank=1 | **PASS** |
| `dv_conn2` | DB connections | `runbooks/rds_connection_exhaustion.md` | `runbooks/rds_high_latency.md` | 0.7434 | rank=2 | **PASS** |
| `dv_u_ecs` | Uncovered: SNS delivery | `ABSTAIN` | `runbooks/dns_tls_cert_expiry.md` | 0.6680 | ABSTAIN (service) | **PASS** |
| `dv_u_cf` | Uncovered: Step Functions | `ABSTAIN` | `runbooks/bad_deploy_rollback.md` | 0.6555 | ABSTAIN (service) | **PASS** |
| `dv_u_glue` | Uncovered: Glue job | `ABSTAIN` | `runbooks/dns_tls_cert_expiry.md` | 0.6822 | ABSTAIN | **PASS** |
| `dv_u_bill` | Uncovered: Billing | `ABSTAIN` | `ec2-status-checks.pdf` | 0.6171 | ABSTAIN (service) | **PASS** |
