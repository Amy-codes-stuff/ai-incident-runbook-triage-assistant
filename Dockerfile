# CPU-only container ready for AWS EC2 t3.small (2 vCPU, 2 GB RAM)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Install CPU-only PyTorch FIRST so CUDA wheels are never pulled
RUN pip install --upgrade pip && \
    pip install torch==2.16.0 --index-url https://download.pytorch.org/whl/cpu

COPY requirements.txt requirements-phase2.txt ./
RUN pip install -r requirements.txt -r requirements-phase2.txt

COPY app/ ./app/
COPY mcp_server/ ./mcp_server/
COPY eval/ ./eval/
COPY static/ ./static/
COPY data/sample_error_storm.log ./data/sample_error_storm.log

# Mount persistent Chroma/BM25 indexes at /app/data/chroma and /app/data/bm25.pkl
RUN mkdir -p /app/data/raw /app/data/chroma

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
