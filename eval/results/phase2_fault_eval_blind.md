# Phase 2 Fault-Injection Retrieval Eval

- **Mode:** `hybrid` | **Top-K:** `3` | **ABSTENTION_THRESHOLD:** `0.70`
- **Answerable Scenarios:** `20` | **Hit@1:** `0.850` (17/20) | **Hit@3:** `0.950` (19/20) | **MRR:** `0.900` | **False Abstain:** `1/20`
- **Uncovered Faults (Abstain):** `10/10` (`1.000`)

| Scenario ID | Fault Type | Expected Runbook | Top-1 Retrieved | Max Cosine | Outcome | Status |
|---|---|---|---|---:|---|---|
| `bl_cpu1` | CPU | `runbooks/ec2_high_cpu.md` | `runbooks/ec2_high_cpu.md` | 0.7756 | rank=1 | **PASS** |
| `bl_cpu2` | CPU credits | `runbooks/ec2_high_cpu.md` | `runbooks/ec2_high_cpu.md` | 0.8028 | rank=1 | **PASS** |
| `bl_disk1` | Disk | `runbooks/ec2_disk_full.md` | `runbooks/ec2_disk_full.md` | 0.8097 | rank=1 | **PASS** |
| `bl_disk2` | Disk | `runbooks/ec2_disk_full.md` | `runbooks/ec2_disk_full.md` | 0.7671 | rank=1 | **PASS** |
| `bl_oom1` | Memory | `runbooks/ec2_oom_killed.md` | `runbooks/ec2_oom_killed.md` | 0.7798 | rank=1 | **PASS** |
| `bl_oom2` | Memory | `runbooks/ec2_oom_killed.md` | `runbooks/ec2_oom_killed.md` | 0.7493 | rank=1 | **PASS** |
| `bl_ssh1` | SSH unreachable | `runbooks/ec2_ssh_timeout.md` | `runbooks/ec2_ssh_timeout.md` | 0.7652 | rank=1 | **PASS** |
| `bl_5xx1` | ALB 5xx | `runbooks/alb_5xx_spike.md` | `alb-http-errors.pdf` | 0.7816 | rank=2 | **PASS** |
| `bl_5xx2` | ALB 5xx | `runbooks/alb_5xx_spike.md` | `runbooks/alb_5xx_spike.md` | 0.7869 | rank=1 | **PASS** |
| `bl_tgt1` | Unhealthy targets | `runbooks/alb_unhealthy_targets.md` | `runbooks/alb_unhealthy_targets.md` | 0.7754 | rank=1 | **PASS** |
| `bl_tgt2` | Unhealthy targets | `runbooks/alb_unhealthy_targets.md` | `runbooks/alb_5xx_spike.md` | 0.7290 | MISS (got runbooks/alb_5xx_spike.md) | **FAIL** |
| `bl_dep1` | Bad deploy | `runbooks/bad_deploy_rollback.md` | `runbooks/bad_deploy_rollback.md` | 0.6655 | rank=1, abstained | **FAIL** |
| `bl_dep2` | Bad deploy | `runbooks/bad_deploy_rollback.md` | `runbooks/bad_deploy_rollback.md` | 0.7743 | rank=1 | **PASS** |
| `bl_conn1` | DB connections | `runbooks/rds_connection_exhaustion.md` | `runbooks/rds_connection_exhaustion.md` | 0.7331 | rank=1 | **PASS** |
| `bl_conn2` | DB connections | `runbooks/rds_connection_exhaustion.md` | `runbooks/rds_connection_exhaustion.md` | 0.7685 | rank=1 | **PASS** |
| `bl_lat1` | DB latency | `runbooks/rds_high_latency.md` | `runbooks/rds_high_latency.md` | 0.8066 | rank=1 | **PASS** |
| `bl_lat2` | DB latency | `runbooks/rds_high_latency.md` | `runbooks/rds_high_latency.md` | 0.8196 | rank=1 | **PASS** |
| `bl_loop1` | Container restarts | `runbooks/docker_container_crashloop.md` | `runbooks/docker_container_crashloop.md` | 0.7098 | rank=1 | **PASS** |
| `bl_iam1` | IAM denied | `runbooks/iam_access_denied.md` | `s3-access-denied.pdf` | 0.7361 | rank=2 | **PASS** |
| `bl_cert1` | Certificate | `runbooks/dns_tls_cert_expiry.md` | `runbooks/dns_tls_cert_expiry.md` | 0.7082 | rank=1 | **PASS** |
| `bl_u_lambda` | Uncovered: Lambda errors | `ABSTAIN` | `runbooks/ec2_ssh_timeout.md` | 0.6837 | ABSTAIN (service) | **PASS** |
| `bl_u_sqs` | Uncovered: SQS backlog | `ABSTAIN` | `runbooks/rds_high_latency.md` | 0.6660 | ABSTAIN (service) | **PASS** |
| `bl_u_ddb` | Uncovered: DynamoDB | `ABSTAIN` | `runbooks/rds_high_latency.md` | 0.7551 | ABSTAIN (service) | **PASS** |
| `bl_u_redis` | Uncovered: Redis | `ABSTAIN` | `runbooks/ec2_oom_killed.md` | 0.6686 | ABSTAIN (service) | **PASS** |
| `bl_u_kafka` | Uncovered: Kafka | `ABSTAIN` | `runbooks/ec2_high_cpu.md` | 0.6817 | ABSTAIN (service) | **PASS** |
| `bl_u_cfront` | Uncovered: CloudFront | `ABSTAIN` | `runbooks/ec2_disk_full.md` | 0.7019 | ABSTAIN (service) | **PASS** |
| `bl_u_apigw` | Uncovered: API Gateway | `ABSTAIN` | `runbooks/alb_5xx_spike.md` | 0.7155 | ABSTAIN (service) | **PASS** |
| `bl_u_es` | Uncovered: OpenSearch | `ABSTAIN` | `runbooks/alb_5xx_spike.md` | 0.6299 | ABSTAIN (service) | **PASS** |
| `bl_u_fire` | Uncovered: Firehose | `ABSTAIN` | `runbooks/alb_5xx_spike.md` | 0.6619 | ABSTAIN (service) | **PASS** |
| `bl_u_iot` | Uncovered: Freezer sensor | `ABSTAIN` | `runbooks/alb_5xx_spike.md` | 0.5981 | ABSTAIN | **PASS** |
