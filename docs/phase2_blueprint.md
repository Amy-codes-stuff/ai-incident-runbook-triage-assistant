# Phase 2 Blueprint — Event-Driven Incident Triage + Read-Only MCP Server

Extends the Phase 1 **AI Incident & Runbook Triage Assistant** (already measured at `MRR 0.957`, `1.000 Hit@3`, `1.000` unanswerable recall, `96%` fewer LLM calls) into an **event-driven CloudWatch alert-triage pipeline** backed by a **least-privilege, read-only MCP server** and **human-in-the-loop** remediation approval.

> **Design rule:** Keep Phase 1 retrieval (`VectorRetriever`: ChromaDB + BM25 + RRF + raw cosine abstention) intact. Only add `pgvector` later if you need SQL-filtered past-incident history across multiple instances.

---

## 1. Architecture

```mermaid
flowchart LR
    CW["CloudWatch Alarm"] --> SNS["SNS Topic"]
    SNS --> Lam["Lambda Forwarder (validate + forward)"]
    Lam --> API["FastAPI: POST /alerts/cloudwatch"]

    subgraph TriageCore ["Existing Phase 1 + New Phase 2 Layer"]
        API --> MCP["Read-Only MCP Server (mcp_server/sre_tools.py)"]
        MCP --> Metrics["get_cloudwatch_metrics() (read-only)"]
        MCP --> Logs["filter_cloudwatch_logs() -> cluster_logs()"]
        MCP --> RAG["search_runbooks() -> answer_query()"]
        MCP --> Propose["propose_remediation() (queue only, NO execute)"]
        MCP --> Audit["JSONL Audit Log (tool, args, caller, ts)"]
    end

    Propose --> Human["Human Approval Queue (GET /approvals)"]
```

### Reused from Phase 1 (zero rewrite)
- `app/main.py` → `answer_query(...)` (shared RAG pipeline)
- `app/triage.py` → `cluster_logs(raw_logs)` (log normalization & fingerprint clustering)
- `app/retrieval.py` → `VectorRetriever` (ChromaDB + BM25 + RRF + raw cosine score)
- `app/generate.py` → delimiter quarantine + `verify_citations()` + backoff
- `app/ingest.py` → already parses `.md` and `.txt` alongside PDFs
- `eval/run_eval.py` → baseline eval harness to extend with fault-injection scenarios

---

## 2. Minimal Read-Only MCP Server Example (`mcp_server/sre_tools.py`)

Using the official Python `mcp` SDK (`FastMCP`), your tools look almost identical to FastAPI endpoints:

```python
"""Read-only, least-privilege MCP server exposing SRE triage tools."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from app.main import answer_query
from app.triage import cluster_logs

mcp = FastMCP("sre-triage-tools")
AUDIT_LOG = Path("data/mcp_audit.jsonl")
PENDING_APPROVALS: dict[str, dict] = {}


def _audit(tool: str, args: dict, outcome: str) -> None:
    """Append every tool call to a structured JSONL audit log."""
    AUDIT_LOG.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "tool": tool,
        "args": args,
        "outcome": outcome,
    }
    with AUDIT_LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")


@mcp.tool()
def search_runbooks(query: str, top_k: int = 3) -> dict:
    """READ-ONLY: Search indexed AWS docs & Markdown runbooks with citation checks."""
    resp = answer_query(query, top_k=top_k, retrieval_mode="hybrid")
    _audit("search_runbooks", {"query": query, "top_k": top_k}, f"abstained={resp.abstained}")
    return {
        "answer": resp.answer,
        "abstained": resp.abstained,
        "citations": [c.model_dump() for c in resp.citations],
    }


@mcp.tool()
def triage_error_logs(raw_logs: str) -> dict:
    """READ-ONLY: Normalize and cluster CloudWatch log lines before RAG lookup."""
    total, clusters = cluster_logs(raw_logs)
    summary = [
        {"fingerprint": c.fingerprint, "count": c.count, "sample_line": c.sample_line}
        for c in clusters
    ]
    _audit("triage_error_logs", {"lines": total}, f"clusters={len(clusters)}")
    return {"total_lines": total, "unique_clusters": len(clusters), "clusters": summary}


@mcp.tool()
def propose_remediation(alarm_name: str, action: str, reason: str) -> dict:
    """WRITE-GATE: Record a proposed fix for human approval. Never executes automatically."""
    approval_id = str(uuid.uuid4())[:8]
    entry = {
        "approval_id": approval_id,
        "alarm_name": alarm_name,
        "action": action,
        "reason": reason,
        "status": "PENDING_HUMAN_APPROVAL",
    }
    PENDING_APPROVALS[approval_id] = entry
    _audit("propose_remediation", {"alarm_name": alarm_name, "action": action}, f"queued={approval_id}")
    return entry
```

In Step 3, we add the two read-only `boto3` tools (`get_cloudwatch_metrics`, `filter_cloudwatch_logs`) with an IAM policy restricted strictly to:
- `cloudwatch:GetMetricData`
- `logs:FilterLogEvents`
- `logs:DescribeLogGroups`

*(Zero `ec2:StopInstances`, `rds:*`, `ssm:SendCommand`, or write permissions in Phase 2.)*

---

## 3. Self-Authored Runbooks (12 Markdown Files in `data/raw/runbooks/`)

Each runbook follows a consistent structure (**Symptoms → Metrics/Logs to Check → Likely Causes → Verification Steps → Safe Remediation → Escalation**):

1. `ec2_high_cpu.md`
2. `ec2_disk_full.md`
3. `ec2_oom_killed.md`
4. `ec2_ssh_timeout.md`
5. `alb_5xx_spike.md`
6. `alb_unhealthy_targets.md`
7. `bad_deploy_rollback.md`
8. `rds_connection_exhaustion.md`
9. `rds_high_latency.md`
10. `docker_container_crashloop.md`
11. `iam_access_denied.md`
12. `dns_tls_cert_expiry.md`

Because `app/ingest.py` already handles `.md`, re-running ingestion indexes all 12 runbooks right alongside the existing 6 AWS PDFs.

---

## 4. Guardrails & Security Checklist
1. **Least-privilege IAM:** Read-only CloudWatch & Logs permissions only; no mutating AWS API calls.
2. **Human-in-the-loop gate:** `propose_remediation()` only queues a pending approval; nothing executes without explicit human approval.
3. **Prompt-injection quarantine:** Wrap CloudWatch log lines and runbook text inside `<untrusted_...>` delimiters (reusing `app/generate.py`).
4. **Input validation:** Strict Pydantic schemas for SNS/CloudWatch alarm payloads + shared secret / HMAC header verification on `POST /alerts/cloudwatch`.
5. **Audit logging:** Append every MCP tool call (timestamp, tool name, sanitized args, outcome) to `data/mcp_audit.jsonl`.
6. **Offline CI tests:** Mock `boto3` and LLM calls so `pytest -v` still passes with zero AWS credentials or API keys.

---

## 5. Fault-Injection Evaluation Plan

Simulate **4–6 repeatable fault scenarios** against a small test environment (or captured CloudWatch payloads + logs):

| Scenario | Fault Injected | Expected Runbook | Metric Measured |
|---|---|---|---|
| CPU Spike | `stress-ng --cpu` | `ec2_high_cpu.md` | Right runbook in Top-3, root-cause accuracy |
| Disk Full | `fallocate` filler file | `ec2_disk_full.md` | Right runbook in Top-3, root-cause accuracy |
| Bad Deploy | Failing `/health` / exit code 1 | `bad_deploy_rollback.md` | Right runbook in Top-3, root-cause accuracy |
| DB Conn Exhaustion | Open idle Postgres/SQLite pool | `rds_connection_exhaustion.md` | Right runbook in Top-3, root-cause accuracy |
| 5xx Spike | Force upstream 502/503 | `alb_5xx_spike.md` | Right runbook in Top-3, root-cause accuracy |
| Uncovered Fault | Unknown custom error | *(Abstain)* | Abstention accuracy (zero hallucinated fix) |

Record **only real measured outputs** in `eval/results/phase2_fault_eval.md` before updating your resume with numbers.

---

## 6. 7-Day Build Schedule

| Day | Deliverable | Done Check |
|---|---|---|
| **Day 1** | Write 12 Markdown runbooks in `data/raw/runbooks/` and re-run `app.ingest` | Chunk counts logged, no chunks `> 450` tokens |
| **Day 2** | Add `app/aws_tools.py` (read-only `boto3` metrics/logs helpers) + unit tests | Mocked `pytest` passes offline |
| **Day 3** | Add `mcp_server/sre_tools.py` (`FastMCP`) + JSONL audit log + `PENDING_APPROVALS` | Local MCP tool test + audit log verified |
| **Day 4** | Add `POST /alerts/cloudwatch` + `GET /approvals` + `POST /approvals/{id}/approve` (mock mode) | End-to-end mocked SNS payload test passes |
| **Day 5** | Add `infra/lambda_forwarder.py` + `infra/terraform/` (SNS, Lambda, IAM read-only, CW alarm) | `terraform validate` passes |
| **Day 6** | Run fault-injection scenarios & log runbook recall + diagnosis accuracy | Real results saved in `eval/results/phase2_fault_eval.md` |
| **Day 7** | Update `README.md` + resume bullet with real measured numbers, verify CI & Docker RAM | All `pytest` checks green, resume PDF regenerated |
