# AI Incident & Runbook Triage Assistant

A Python-first, measured **RAG & event-driven incident-triage API** over AWS troubleshooting PDFs **and** 12 self-authored Markdown runbooks (`data/raw/`), with a **least-privilege, read-only MCP server**, **human-in-the-loop** remediation approval, offline CI tests, Terraform/Lambda infra, and a CPU-only Docker container ready for AWS EC2 `t3.small`.

> Built in plain, transparent Python — **no** LangChain, LlamaIndex, React/npm, or auto-remediation without human approval.

---

## What It Does

### Phase 1 — Grounded RAG & Error-Storm Triage
1. **Grounded Runbook Q&A (`POST /ask`):** Answers AWS troubleshooting questions with exact `[source, page]` citations and refuses with `"I don't know..."` when raw vector cosine similarity falls below `ABSTENTION_THRESHOLD`.
2. **Error-Storm Triage (`POST /triage`):** Normalizes volatile fields (timestamps, UUIDs, IPs, AWS resource IDs) in pure Python, clusters repeated errors (**100 log lines → 4 unique clusters** on `data/sample_error_storm.log`), and runs **one** RAG lookup per unique cluster.
3. **Lightweight Demo UI (`GET /`):** Single vanilla HTML/CSS/JS file (`static/index.html`) with **Ask Runbook** and **Triage Logs** tabs, while keeping Swagger UI at `/docs`.

### Phase 2 — Event-Driven CloudWatch Alerts + Read-Only MCP Server
4. **CloudWatch Alert Intake (`POST /alerts/cloudwatch`):** Receives SNS → Lambda CloudWatch alarm payloads (requires `X-Alert-Token`), skips `OK` state, pulls read-only metrics/logs, clusters errors, searches runbooks, and returns a cited diagnosis. Metrics and the top 3 log clusters are given to the LLM as untrusted context, and repeated SNS messages are processed once.
5. **Least-Privilege MCP Server (`mcp_server/sre_tools.py`):** Exposes 4 typed tools (`GET /mcp/tools`, plus optional standalone `MCPServer` via `requirements-phase2.txt`):
   - `search_runbooks` *(read-only)*
   - `get_cloudwatch_metrics` *(read-only: `cloudwatch:GetMetricData`)*
   - `filter_cloudwatch_logs` *(read-only: `logs:FilterLogEvents`)*
   - `propose_remediation` *(write-gate: queues pending approval only — never executes automatically)*
   - Includes Pydantic validation, closing-tag prompt-injection quarantine, and secret-redacting JSONL audit logging (`data/mcp_audit.jsonl`).
6. **Human-in-the-Loop Approval Queue (`GET /approvals`, `POST /approvals/{id}/decide`):** Requires `X-Approval-Token`. Tracks proposed remediations (`PENDING_HUMAN_APPROVAL` → `APPROVED` / `REJECTED`). Uncovered alarms abstain without queuing an approval.
7. **12 Self-Authored Markdown Runbooks (`data/raw/runbooks/`):** Covers EC2 CPU spike, disk full, OOM killed, SSH timeout, ALB 5xx spike, ALB unhealthy targets, bad deploy rollback, RDS connection exhaustion, RDS high latency, Docker crashloop, IAM `AccessDenied` / `NoCredentialsError`, and DNS/TLS cert expiry.
8. **Lambda Forwarder & Terraform (`infra/`):** Stdlib-only `lambda_forwarder.py` + Terraform defining SNS topic, Lambda + permission, least-privilege read-only IAM policy, an SQS dead-letter queue for undelivered alarms, and an optional High-CPU CloudWatch alarm.

See [`docs/phase2_blueprint.md`](docs/phase2_blueprint.md) for the full Phase 2 design blueprint.

---

## Architecture

```mermaid
flowchart LR
    CW["CloudWatch Alarm"] --> SNS["SNS Topic"]
    SNS --> Lam["Lambda Forwarder (infra/lambda_forwarder.py)"]
    Lam --> Alert["FastAPI: POST /alerts/cloudwatch"]

    subgraph Core ["FastAPI Service (EC2 t3.small / Docker CPU)"]
        UI["static/index.html (GET /)"] --> Ask["POST /ask"]
        UI --> Triage["POST /triage"]
        Alert --> MCP["Read-Only MCP Layer (mcp_server/sre_tools.py)"]
        MCP --> CWRead["boto3 Read-Only Metrics & Logs"]
        MCP --> Cluster["app/triage.py (normalize & cluster)"]
        MCP --> Ask
        Triage --> Cluster
        Cluster --> Ask
        Ask --> Ret["app/retrieval.py (ChromaDB + BM25 RRF)"]
        Ret --> Gate{"raw cosine_sim >= ABSTENTION_THRESHOLD?"}
        Gate -- No --> Ref["Abstain: I don't know (no approval queued)"]
        Gate -- Yes --> Gen["app/generate.py (delimiters + google-genai + cite check)"]
        Gen --> Propose["propose_remediation() -> GET /approvals"]
        MCP --> Audit["JSONL Audit Log (secrets redacted)"]
    end
```

---

## Quickstart

### Option A: Docker (Recommended on Windows & EC2 `t3.small`)

```powershell
docker build -t triage-assistant:v3 .

# 1. Ingest 6 AWS PDFs + 12 Markdown runbooks (84 pages -> 191 chunks)
docker run --rm --memory="1.5g" -v "${PWD}\data:/app/data" --env-file .env `
  triage-assistant:v2 python -m app.ingest --strategy fixed --max-tokens 400 --overlap-tokens 60

# 2. Run API + Demo UI
docker run --rm --memory="1.5g" -p 127.0.0.1:8000:8000 -v "${PWD}\data:/app/data" --env-file .env `
  triage-assistant:v2
```

`127.0.0.1` keeps the API reachable only from your machine. Alert and approval endpoints return
503 until `ALERT_WEBHOOK_TOKEN` and `APPROVAL_TOKEN` are set in `.env` (or `ALLOW_UNAUTHENTICATED=true`
for local use only).

- Demo UI: http://127.0.0.1:8000/
- Interactive OpenAPI docs: http://127.0.0.1:8000/docs
- Health check: http://127.0.0.1:8000/health
- Registered MCP tools: http://127.0.0.1:8000/mcp/tools
- Pending human approvals: http://127.0.0.1:8000/approvals

### Option B: Local Python 3.12

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install torch==2.16.0 --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt
# Optional for live AWS boto3 telemetry & standalone MCP server:
pip install -r requirements-phase2.txt
Copy-Item .env.example .env
# Edit .env and set GEMINI_API_KEY
```

---

## Evaluation & Measured Results

### Corpus (v2)
- **84 non-empty pages** (`6` AWS troubleshooting PDFs + `12` self-authored Markdown runbooks) → **`191` chunks** (`strategy=fixed`, `max=400`, `overlap=60`, `avg=302.8` tokens, `min=5`, `max=400`).

### 1. 45-Item Retrieval & Abstention Benchmark ([`eval/results/comparison.md`](eval/results/comparison.md))

| Label | Mode | Threshold | Hit@3 | MRR | Abstention Acc | Unans. Recall | False Abstain | Notes |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `vector_fixed_400` | `vector` | 0.65 | 1.000 | 0.924 | 0.956 | 0.800 | 0.000 | vector baseline |
| `hybrid_fixed_400` | `hybrid` | 0.65 | 1.000 | **0.957** | 0.956 | 0.800 | 0.000 | vector + bm25 RRF |
| `hybrid_rerank_fixed_400` | `hybrid_rerank` | 0.65 | 1.000 | 0.933 | 0.956 | 0.800 | 0.000 | RRF + MiniLM rerank |
| `hybrid_fixed_400_t070` | `hybrid` | 0.70 | 1.000 | 0.957 | 0.956 | 1.000 | 0.057 | RRF + tuned threshold 0.70 |
| `phase2_hybrid_t070` | `hybrid` | **0.70** | **1.000** | 0.952 | **0.978** | **1.000** | **0.029** | v2: 6 PDFs + 12 runbooks |

**Evidence-driven takeaways:**
- **BM25 + RRF** improved **MRR from `0.924` → `0.957`** over the vector baseline.
- **Cross-encoder reranking (`ms-marco-MiniLM-L6-v2`)** *lowered* MRR (`0.957` → `0.933`) while adding RAM/latency, so **`ENABLE_RERANKER=false`** stays the default.
- Adding the **12 Markdown runbooks** improved **abstention accuracy from `0.956` → `0.978`** and halved **false abstains (`0.057` → `0.029`, 1/35)** while keeping **`1.000` Hit@3** and **`1.000` unanswerable recall**.

### Unseen data check (read this before quoting the numbers above)

The 0.70 threshold was chosen on the same 45 questions scored above, and those unanswerable questions
are mostly far off topic. These sets were written before seeing any of their scores:

**Questions** ([`eval/questions_heldout.json`](eval/questions_heldout.json), 20 answerable + 20 near-domain unanswerable):

| Set | Hit@3 | MRR | Correctly refused | Wrongly refused |
|---|---:|---:|---:|---:|
| Tuned (45) | 1.000 | 0.952 | 10/10 | 1/35 |
| **Held-out (40)** | **0.800** | **0.700** | **17/20** | **6/20** |

**Alarms** ([`eval/fault_scenarios_blind.json`](eval/fault_scenarios_blind.json), 20 covered + 10 uncovered). Alarm matching
was designed on [`eval/fault_scenarios_dev.json`](eval/fault_scenarios_dev.json); the blind set was frozen first and scored once
([report](eval/results/phase2_fault_eval_blind.md)):

| Blind alarms | Hit@1 | Hit@3 | MRR | Right runbook and not refused | Uncovered refused |
|---|---:|---:|---:|---:|---:|
| Before (raw alarm text) | 0.450 | 0.700 | 0.567 | 10/20 | 8/10 |
| **After (`app/alarm_query.py`)** | **0.850** | **0.950** | **0.900** | **18/20** | **10/10** |

Alarms are now phrased like the runbooks' own "Alarm Trigger" line, without CloudWatch's boilerplate reason text, and
AWS services that no indexed document covers are refused outright. All sets here are small and self-written, so treat
them as indicative.

### 2. Phase 2 Fault-Injection Retrieval Eval ([`eval/results/phase2_fault_eval.md`](eval/results/phase2_fault_eval.md))

Run with `python -m eval.run_fault_eval` against [`eval/fault_scenarios.json`](eval/fault_scenarios.json):
- **7/7 answerable fault scenarios:** **Hit@1 `1.000`**, **Hit@3 `1.000`**, **MRR `1.000`**, **False Abstain `0/7`** *(CPU spike, disk full, OOM kill, bad deploy, DB connection exhaustion, ALB 5xx, IAM `NoCredentialsError`)*.
- **1/1 uncovered fault (`office-espresso-machine-low-beans`):** **ABSTAIN** (`cos=0.6314 < 0.70`).

### 3. Live Runtime & Container Memory Check (CPU-only Docker, `--memory="1.5g"`)
- **Offline `pytest -v`:** **68/68 passed**.
- Live results below were measured on the v2 image.
- **Live `POST /triage` (`data/sample_error_storm.log`):** `100` raw lines → **`4` unique clusters** (**96%** fewer RAG/LLM calls).
- **Live `POST /alerts/cloudwatch` (`prod-rds-max-connections`):** Clustered `3` log lines → `2` clusters, ranked `runbooks/rds_connection_exhaustion.md` #1 (`cos=0.7889`), returned a grounded Gemini diagnosis with **1 verified citation** and **0 invalid citations**, and queued `approval_id` in `GET /approvals` (`PENDING_HUMAN_APPROVAL`).
- **RAM usage (`docker stats`):** `77.8 MiB` idle → **`415.3 MiB / 1.5 GiB` (`27.03%`)** loaded, comfortably fitting AWS EC2 `t3.small` (2 GB RAM).

---

## Testing & CI

Offline test suite mocks AWS clients, retriever, and LLM (no API key, AWS creds, or GPU required):

```powershell
pytest -v
```

GitHub Actions (`.github/workflows/ci.yml`) runs `pytest -v` on Python 3.12 for every push and PR to `main`.

---

## AWS Deployment & Infra

- **Phase 1 EC2 deployment:** [`docs/deploy_aws.md`](docs/deploy_aws.md)
- **Phase 2 SNS → Lambda → FastAPI Terraform:** [`infra/terraform/`](infra/terraform/) (`main.tf`, `variables.tf`, `outputs.tf`)

---

## Resume Bullets (Measured Numbers Only)

- Built a Python/FastAPI **AI Incident & Runbook Triage Assistant** over 84 pages (`6` AWS PDFs + `12` self-authored Markdown runbooks, `191` chunks, `<= 400` tokens) using `BAAI/bge-small-en-v1.5`, ChromaDB, BM25 + RRF, and `google-genai` with prompt-injection delimiters and `[source, page]` citation validation; measured **0.800 Hit@3** and **0.700 MRR** on a 40-item held-out set (1.000 / 0.952 on the 45-item development set).
- Extended the service into an event-driven **CloudWatch → SNS → Lambda → FastAPI** alert-triage pipeline with **Terraform** (least-privilege read-only IAM) and a **read-only MCP server** (4 typed tools, human-in-the-loop approval queue, secret-redacting JSONL audit log), with idempotent alarm handling, retries, and a dead-letter queue; raised correct runbook matches on a blind 20-alarm set from **10/20 to 18/20** and refused **10/10** alarms from uncovered services.
- Cut redundant LLM calls by **96%** (`100` log lines → `4` clusters) via Python log normalization and fingerprinting; shipped with **68** offline `pytest` checks, GitHub Actions CI, and a CPU-only Docker container using **415 MiB RAM** (EC2 `t3.small`-ready).
