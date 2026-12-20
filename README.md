# AI Incident & Runbook Triage Assistant

A Python-first, measured **RAG & incident-triage API** over AWS troubleshooting documentation (`data/raw/`), packaged with a lightweight single-file demo UI (`static/index.html`), offline CI tests, and a CPU-only Docker container ready for AWS EC2 `t3.small`.

> Built in plain, transparent Python — **no** LangChain, LlamaIndex, React/npm, Kubernetes, or Terraform.

---

## What It Does
1. **Grounded Runbook Q&A (`POST /ask`):** Answers AWS troubleshooting questions with exact `[source, page]` citations and refuses with `"I don't know..."` when raw vector cosine similarity falls below `ABSTENTION_THRESHOLD`.
2. **Error-Storm Triage (`POST /triage`):** Normalizes volatile fields (timestamps, UUIDs, IPs, AWS resource IDs) in pure Python, clusters repeated errors (e.g., **100 log lines → 4 unique clusters** on `data/sample_error_storm.log`), and runs **one** RAG lookup per unique cluster.
3. **Measured Retrieval Evaluation (`eval/run_eval.py`):** Computes `Hit@3`, `MRR`, `Abstention Acc`, `Unans. Recall`, and `False Abstain`, saving real before/after tables to `eval/results/comparison.md`.
4. **Lightweight Demo UI (`GET /`):** Single vanilla HTML/CSS/JS file (`static/index.html`) with two tabs (**Ask Runbook** and **Triage Logs**), while keeping Swagger UI working at `/docs`.
5. **Security & Guardrails:**
   - Hard chunk cap (`<= 450` tokens) to prevent silent 512-token truncation in `BAAI/bge-small-en-v1.5`.
   - BGE query prefix applied to queries only (never passages).
   - Abstention computed strictly on **raw vector cosine similarity**, never on RRF or rerank scores.
   - Prompt-injection delimiters (`<untrusted_runbook_chunk>`, `<untrusted_user_input>`) with closing-tag escaping + post-generation `[source, page]` citation validation.

---

## Architecture

```mermaid
flowchart LR
    subgraph Ingest ["Offline Ingestion (app/ingest.py)"]
        Raw["data/raw/ (PDF, MD, TXT)"] --> Parse["PyMuPDF / UTF-8"]
        Parse --> Chunk["app/chunking.py (<= 450 tok)"]
        Chunk --> Embed["BAAI/bge-small-en-v1.5"]
        Embed --> Chroma[("ChromaDB (cosine)")]
        Chunk --> BM25[("BM25Okapi (bm25.pkl)")]
    end

    subgraph API ["FastAPI Service (EC2 t3.small / Docker CPU)"]
        UI["static/index.html (GET /)"] --> Ask["POST /ask"]
        UI --> Triage["POST /triage"]
        Triage --> Cluster["app/triage.py (normalize & cluster)"]
        Cluster --> Ask
        Ask --> Ret["app/retrieval.py (Vector / BM25 / RRF / optional CrossEncoder)"]
        Chroma --> Ret
        BM25 --> Ret
        Ret --> Gate{"raw cosine_sim >= ABSTENTION_THRESHOLD?"}
        Gate -- No --> Ref["Abstain: I don't know"]
        Gate -- Yes --> Gen["app/generate.py (delimiters + google-genai + backoff)"]
        Gen --> Verify["verify_citations()"]
    end

    SSM["AWS SSM Parameter Store (Standard)"] -. "GEMINI_API_KEY" .-> API
    API -. "awslogs" .-> CW["CloudWatch Logs + 1 CPU Alarm"]
```

---

## Quickstart (Local, Python 3.12)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1

# Install CPU-only PyTorch FIRST (never pulled from requirements.txt)
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt

Copy-Item .env.example .env
# Edit .env and set GEMINI_API_KEY
```

1. **Add AWS docs** (`.pdf`, `.md`, `.txt`) into `data/raw/`.
2. **Ingest & index:**
   ```powershell
   python -m app.ingest --strategy fixed --max-tokens 400 --overlap-tokens 60
   ```
3. **Run the API + Demo UI:**
   ```powershell
   uvicorn app.main:app --reload
   ```
   - Demo UI: http://127.0.0.1:8000/
   - Interactive OpenAPI docs: http://127.0.0.1:8000/docs
   - Health check: http://127.0.0.1:8000/health

---

## Evaluation & Before/After Table

Ground `eval/questions.json` in exact pages from your `data/raw/` docs (remove all `TODO_` placeholders and expand to 40–50 items), then run:

```powershell
python -m eval.run_eval --label vector_fixed_400 --mode vector --notes "baseline"
python -m eval.run_eval --label vector_fixed_400 --mode vector --sweep-thresholds 0.55,0.60,0.65,0.70,0.75,0.80
python -m eval.run_eval --label hybrid_fixed_400 --mode hybrid --notes "vector + bm25 RRF"
python -m eval.run_eval --label hybrid_rerank_fixed_400 --mode hybrid_rerank --notes "RRF + MiniLM rerank"
```

| Label | Mode | Hit@3 | MRR | Abstention Acc | Notes |
|---|---|---:|---:|---:|---|
| *pending* | `vector` | — | — | — | Run after populating `data/raw/` and `eval/questions.json` |
| *pending* | `hybrid` | — | — | — | Paste real output from `eval/results/comparison.md` |
| *pending* | `hybrid_rerank` | — | — | — | Paste real output from `eval/results/comparison.md` |

Manual claim-level review template: [`eval/groundedness_spot_check.md`](eval/groundedness_spot_check.md).

---

## Testing & CI

Offline test suite mocks the retriever and LLM (no API key or GPU needed):

```powershell
pytest -v
```

GitHub Actions (`.github/workflows/ci.yml`) runs `pytest -v` on Python 3.12 for every push and PR to `main`.

---

## Docker & AWS Deployment

See [`docs/deploy_aws.md`](docs/deploy_aws.md) for local Docker RAM checks (`--memory="1.5g"`), EC2 `t3.small` setup, SSM Parameter Store (Standard tier), CloudWatch Logs, 1 CloudWatch alarm, and teardown steps.

---

## Resume Bullet Template (Replace `[...]` Only With Real Measured Outputs)

- Built a Python/FastAPI **AI Incident & Runbook Triage Assistant** over AWS troubleshooting docs using `BAAI/bge-small-en-v1.5`, ChromaDB, BM25 + Reciprocal Rank Fusion (RRF), optional MiniLM cross-encoder reranking, and `google-genai` with exact `[source, page]` citation validation and prompt-injection delimiters.
- Improved retrieval quality from `[VECTOR_HIT3]` → `[HYBRID_HIT3]` **Hit@3** and `[VECTOR_MRR]` → `[HYBRID_MRR]` **MRR** across a `[N]`-item AWS Q&A/error-log eval harness, achieving `[ABST_ACC]%` abstention accuracy via raw cosine-similarity gating.
- Reduced redundant RAG/LLM calls by **96%** (`100` synthetic error lines → `4` unique clusters) via pure-Python log normalization and fingerprint clustering; shipped with offline `pytest` CI and a CPU-only Docker container deployed to AWS EC2 (`t3.small`) with SSM Parameter Store and CloudWatch.
