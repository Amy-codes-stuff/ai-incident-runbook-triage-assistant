---
description: Locked stack, scope exclusions, and critical guardrails for AI Incident & Runbook Triage Assistant
trigger: always_on
---

# AI Incident & Runbook Triage Assistant — Project Guide

## Purpose
A Python-first, measured RAG & incident-triage API over AWS troubleshooting documentation (`data/raw/`), plus a single lightweight static demo webpage (`static/index.html`).

## Locked Tech Stack
- **Runtime:** Python 3.12, FastAPI, Pydantic v2
- **Document parsing:** PyMuPDF (`pymupdf`) for PDFs, plain UTF-8 for `.md` / `.txt`
- **Embeddings:** `sentence-transformers` with `BAAI/bge-small-en-v1.5` (CPU-only PyTorch installed separately via `https://download.pytorch.org/whl/cpu`; **never** list raw `torch` in `requirements.txt`)
- **Retrieval:** `chromadb` (persistent local disk) + `rank-bm25` merged with Reciprocal Rank Fusion (RRF)
- **Optional reranker:** `cross-encoder/ms-marco-MiniLM-L6-v2` behind `ENABLE_RERANKER`
- **LLM:** Official `google-genai` SDK (`from google import genai`). **Never** install or import deprecated `google-generativeai`.
  - Default model: `gemini-4-hydrogen` (fallback option: `gemini-3.5-flash-lite`), no `-latest` aliases.
  - All LLM calls isolated inside `app/generate.py` with exponential backoff on HTTP 429 / 5xx.
- **Demo UI:** Single `static/index.html` (vanilla HTML/CSS/JS, zero build step) served at `GET /`.
- **Testing & CI:** Offline `pytest` (mocked LLM) + `.github/workflows/ci.yml`.
- **Deployment:** CPU-only `Dockerfile` + `.dockerignore`, AWS EC2 `t3.small`, SSM Parameter Store (Standard), CloudWatch Logs + 1 alarm.

## Hard Scope Exclusions
- No React, Next.js, npm, Streamlit, or Gradio.
- No LangChain, LlamaIndex, Kubernetes, DynamoDB, or Slack/Discord bots.
- Terraform and Lambda are used only for the alarm forwarder in `infra/`.
- Keep all RAG, chunking, retrieval, and clustering logic in plain, transparent Python.

## Critical Guardrails
1. **No silent truncation:** `BAAI/bge-small-en-v1.5` caps at 512 tokens. Keep chunks `<= 450` tokens (verified with its tokenizer or conservative check).
2. **BGE query prefix:** Prepend `"Represent this sentence for searching relevant passages: "` to **queries only** (configurable), never to passages.
3. **Abstention score:** Compute abstention on the **raw vector cosine similarity score**, never on the fused RRF score. Configure via `ABSTENTION_THRESHOLD`.
4. **Prompt-injection & citation defense:** Wrap retrieved chunks and user logs in delimiter tags as untrusted data. Verify cited `[source, page]` tags match retrieved chunks.
5. **Secrets & honesty:** Never commit `.env`, API keys, or AWS credentials. Ignore `.env`, `.venv/`, `data/chroma/`, `data/bm25.pkl`. Never fabricate evaluation scores—only report real run outputs.
