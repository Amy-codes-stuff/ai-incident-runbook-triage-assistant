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

## Evaluation & Measured Results

Evaluated on a **45-item** gold set ([`eval/questions.json`](eval/questions.json)) grounded directly in exact pages from **6 AWS troubleshooting PDFs** (`72` non-empty pages → `167` chunks, `strategy=fixed`, `max=400`, `overlap=60`, `avg=311.9` tokens; `25` AWS questions, `10` error logs, `10` unanswerable items).

```powershell
python -m eval.run_eval --label vector_fixed_400 --mode vector --threshold 0.65 --notes "vector baseline"
python -m eval.run_eval --label vector_fixed_400 --mode vector --sweep-thresholds 0.55,0.60,0.65,0.70,0.75
python -m eval.run_eval --label hybrid_fixed_400 --mode hybrid --threshold 0.65 --notes "vector + bm25 RRF"
python -m eval.run_eval --label hybrid_rerank_fixed_400 --mode hybrid_rerank --threshold 0.65 --notes "RRF + MiniLM rerank"
python -m eval.run_eval --label hybrid_fixed_400_t070 --mode hybrid --threshold 0.70 --notes "RRF + tuned threshold 0.70"
```

| Label | Mode | Threshold | Hit@3 | MRR | Abstention Acc | Unans. Recall | False Abstain | Notes |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `vector_fixed_400` | `vector` | 0.65 | 1.000 | 0.924 | 0.956 | 0.800 | 0.000 | vector baseline |
| `hybrid_fixed_400` | `hybrid` | 0.65 | 1.000 | **0.957** | 0.956 | 0.800 | 0.000 | vector + bm25 RRF |
| `hybrid_rerank_fixed_400` | `hybrid_rerank` | 0.65 | 1.000 | 0.933 | 0.956 | 0.800 | 0.000 | RRF + MiniLM rerank |
| `hybrid_fixed_400_t070` | `hybrid` | **0.70** | 1.000 | **0.957** | 0.956 | **1.000** | 0.057 | RRF + tuned threshold 0.70 |

**Evidence-driven takeaways:**
- **BM25 + RRF** improved **MRR from `0.924` → `0.957` (+0.033)** across all 35 answerable items.
- **Cross-encoder reranking (`ms-marco-MiniLM-L6-v2`)** *lowered* MRR (`0.957` → `0.933`) while adding RAM/latency, so **`ENABLE_RERANKER=false`** is kept as the default.
- **Raw cosine threshold sweep (`ABSTENTION_THRESHOLD=0.70`):** Catches **100% of unanswerable queries (`10/10`)** at `0.956` overall abstention accuracy with only `2/35` (`0.057`) false abstentions — versus `0.65` (`8/10` unanswerable caught, `0/35` false abstentions) and `0.75` (`10/10` caught, `3/35` false abstentions).

Manual claim-level review template: [`eval/groundedness_spot_check.md`](eval/groundedness_spot_check.md).

### Live Runtime & Container Memory Check (CPU-only Docker, `--memory="1.5g"`)
- **Offline `pytest -v`:** **17/17 passed**
- **Live `POST /triage` (`data/sample_error_storm.log`):** `100` raw lines → **`4` unique clusters** (**96%** fewer RAG/LLM calls) in **20s**
  - Citation verifier caught 2 unretrieved `[source, page]` tags during live triage (`[ec2-ssh-troubleshooting.pdf, 5]` and `[alb-http-errors.pdf, 2]`) and surfaced them transparently.
  - LLM abstained honestly on `NoCredentialsError` (`cos=0.6701`), which is not covered by the indexed PDFs.
- **RAM usage (`docker stats`):** `76–78 MiB` idle → **`417.3 MiB / 1.5 GiB` (`27.17%`)** loaded (`BAAI/bge-small-en-v1.5` + ChromaDB + BM25), comfortably fitting AWS EC2 `t3.small` (2 GB RAM).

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

## Resume Bullet Template (Measured Numbers Only)

- Built a Python/FastAPI **AI Incident & Runbook Triage Assistant** over 72 pages of AWS troubleshooting PDFs (`167` chunks, `<= 400` tokens) using `BAAI/bge-small-en-v1.5`, ChromaDB, BM25 + Reciprocal Rank Fusion (RRF), and `google-genai` with `[source, page]` citation validation and prompt-injection delimiters.
- Improved **MRR from `0.924` → `0.957`** (with `1.000` Hit@3) via hybrid BM25 + RRF and tuned raw cosine-similarity gating (`0.65` → `0.70`) to reach **`1.000` unanswerable recall** (`0.956` abstention accuracy) across a **45-item** eval harness; rejected cross-encoder reranking after measuring an MRR drop (`0.957` → `0.933`).
- Cut redundant RAG/LLM lookups by **96%** (`100` error-storm lines → `4` clusters, 20s end-to-end) via pure-Python log normalization and fingerprint clustering; shipped with **17/17** offline `pytest` checks, GitHub Actions CI, and a CPU-only Docker container using **417 MiB RAM** (ready for AWS EC2 `t3.small` with SSM Parameter Store and CloudWatch).
