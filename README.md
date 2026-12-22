# AI Incident & Runbook Triage Assistant

[![CI](https://github.com/Amy-codes-stuff/ai-incident-runbook-triage-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/Amy-codes-stuff/ai-incident-runbook-triage-assistant/actions/workflows/ci.yml)

When an AWS alarm fires, this service reads the related metrics and logs, finds the matching runbook, and suggests what to do next, citing its sources. If no document covers the problem, it says so instead of guessing. It never runs a fix itself: suggestions wait for a person to approve them.

**Stack:** Python 3.12, FastAPI, ChromaDB, BM25, Gemini, MCP, Docker, Terraform, AWS (CloudWatch, SNS, Lambda, SQS)

## Features

- **Ask a question:** get an answer from 6 AWS troubleshooting PDFs and 12 runbooks, with `[source, page]` citations.
- **Triage logs:** group repeated errors so each unique problem is looked up once. The 100-line sample log becomes 4 groups.
- **Handle CloudWatch alarms:** diagnose an alarm using its live metrics and logs, then queue a suggested fix for approval.
- **Read-only AWS access:** four MCP tools search runbooks, read metrics, read logs, and propose fixes. None of them can change AWS resources.
- **Safety:** alerts and approvals require tokens, secrets are redacted before text reaches the LLM, and tool calls are written to an audit log.

## How it works

```mermaid
flowchart LR
    CW[CloudWatch alarm] --> SNS --> L[Lambda] --> API[FastAPI]
    L -. failed deliveries .-> DLQ[SQS queue]
    User[Web UI] --> API
    API --> T[Read metrics and logs,<br/>group errors]
    T --> R[Search runbooks<br/>vector + BM25]
    R --> G{Good enough<br/>match?}
    G -- No --> N[I don't know]
    G -- Yes --> LLM[Gemini answer<br/>with citations]
    LLM -- alarms only --> H[Human approval]
```

## Quick start

You need Docker and a Gemini API key. Commands are for PowerShell.

1. Create your settings file, then set `GEMINI_API_KEY` in `.env`:

   ```powershell
   Copy-Item .env.example .env
   ```

2. Build the image and index the documents:

   ```powershell
   docker build -t triage-assistant .
   docker run --rm -v "${PWD}\data:/app/data" --env-file .env triage-assistant python -m app.ingest
   ```

3. Start the app:

   ```powershell
   docker run --rm --memory=1.5g -p 127.0.0.1:8000:8000 -v "${PWD}\data:/app/data" --env-file .env triage-assistant
   ```

Open http://127.0.0.1:8000 for the web UI, or http://127.0.0.1:8000/docs for the API docs.

To use alarms and approvals, also set `ALERT_WEBHOOK_TOKEN` and `APPROVAL_TOKEN` in `.env`. Those endpoints return 503 until you do. All settings are described in [`.env.example`](.env.example).

## API

| Endpoint | Purpose | Required header |
|---|---|---|
| `POST /ask` | Answer a question with citations | |
| `POST /triage` | Group log errors and diagnose each group | |
| `POST /alerts/cloudwatch` | Diagnose a CloudWatch alarm | `X-Alert-Token` |
| `GET /approvals` | List suggested fixes | `X-Approval-Token` |
| `POST /approvals/{id}/decide` | Approve or reject a fix (records the decision only) | `X-Approval-Token` |
| `GET /mcp/tools` | List the MCP tools | |
| `GET /health` | Health check | |

## Results

Measured on questions and alarms that were not used for tuning:

| Test set | Right document in top 3 | MRR | Correctly refused | Wrongly refused |
|---|---:|---:|---:|---:|
| Questions (20 answerable, 20 not) | 80% | 0.700 | 17/20 | 6/20 |
| Alarms (20 covered, 10 not) | 95% | 0.900 | 10/10 | 1/20 |

- **Alarm matching:** rewording alarms to match the runbooks' style raised correct, answered alarms from 10/20 to 18/20.
- **Search method:** on the 45 development questions, adding BM25 to vector search raised MRR from 0.924 to 0.957. A reranker lowered it to 0.933, so it is off by default.
- **Memory:** about 416 MB with the model loaded.
- **Live AWS test:** a real CloudWatch alarm, triggered with test data, went through SNS and Lambda to the app, which read the metrics and logs, matched the right runbook, and queued a fix for approval.

**Limits:** the test sets are small and self-written, and they measure search and refusal, not the quality of the written answers. The live test covered one alarm type.

Full results are in [`eval/results/`](eval/results/), including the [method comparison](eval/results/comparison.md) and the [alarm test](eval/results/phase2_fault_eval_blind.md).

## Tests

The tests run offline, with no API key or AWS account:

```powershell
pip install -r requirements.txt -r requirements-phase2.txt
pytest
```

## Deploy to AWS

- [`docs/deploy_aws.md`](docs/deploy_aws.md): run the app on an EC2 `t3.small`.
- [`infra/terraform/`](infra/terraform/): create the SNS topic, Lambda forwarder, failed-delivery queue, and read-only access policy.

## Project structure

```text
app/            API, document search, log grouping, answer generation
mcp_server/     Read-only AWS tools and the approval queue
infra/          Lambda forwarder and Terraform
data/raw/       AWS PDFs and runbooks
eval/           Test sets, evaluation scripts, results
static/         Web UI
tests/          Offline tests
docs/           Deployment guide and design notes
```
