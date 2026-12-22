"""Environment-driven configuration for the triage assistant."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MAX_SAFE_CHUNK_TOKENS = 450  # BAAI/bge-small-en-v1.5 caps at 512 tokens


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _resolve_path(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else (PROJECT_ROOT / path)


@dataclass(frozen=True)
class Settings:
    # LLM (Gemini)
    gemini_api_key: str
    gemini_model: str
    gemini_fallback_model: str

    # Paths
    raw_data_dir: Path
    chroma_dir: Path
    chroma_collection: str
    bm25_path: Path

    # Embedding & Chunking
    embedding_model: str
    use_bge_query_prefix: bool
    bge_query_prefix: str
    chunk_strategy: str
    chunk_max_tokens: int
    chunk_overlap_tokens: int

    # Retrieval & Abstention
    top_k: int
    abstention_threshold: float
    enable_reranker: bool
    reranker_model: str

    # Phase 2 alert intake (optional shared secret checked via X-Alert-Token)
    alert_webhook_token: str = ""
    # Shared secret checked via X-Approval-Token on the approval endpoints
    approval_token: str = ""
    # Local development only: lets protected endpoints run without a configured token
    allow_unauthenticated: bool = False
    # Upper bound on RAG/LLM lookups per POST /triage request
    max_triage_clusters: int = 10

    def __post_init__(self) -> None:
        if self.max_triage_clusters < 1:
            raise ValueError("MAX_TRIAGE_CLUSTERS must be >= 1.")
        if self.chunk_max_tokens > MAX_SAFE_CHUNK_TOKENS:
            raise ValueError(
                f"CHUNK_MAX_TOKENS={self.chunk_max_tokens} exceeds safe limit "
                f"{MAX_SAFE_CHUNK_TOKENS} for {self.embedding_model} (512 max)."
            )
        if self.chunk_overlap_tokens < 0 or self.chunk_overlap_tokens >= self.chunk_max_tokens:
            raise ValueError(
                f"CHUNK_OVERLAP_TOKENS={self.chunk_overlap_tokens} must be >= 0 and "
                f"< CHUNK_MAX_TOKENS={self.chunk_max_tokens}."
            )


def get_settings() -> Settings:
    return Settings(
        gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-4-hydrogen"),
        gemini_fallback_model=os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite"),
        raw_data_dir=_resolve_path(os.getenv("RAW_DATA_DIR", "data/raw")),
        chroma_dir=_resolve_path(os.getenv("CHROMA_DIR", "data/chroma")),
        chroma_collection=os.getenv("CHROMA_COLLECTION", "aws_runbooks"),
        bm25_path=_resolve_path(os.getenv("BM25_PATH", "data/bm25.pkl")),
        embedding_model=os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5"),
        use_bge_query_prefix=_env_bool("USE_BGE_QUERY_PREFIX", True),
        bge_query_prefix=os.getenv(
            "BGE_QUERY_PREFIX",
            "Represent this sentence for searching relevant passages: ",
        ),
        chunk_strategy=os.getenv("CHUNK_STRATEGY", "fixed").strip().lower(),
        chunk_max_tokens=int(os.getenv("CHUNK_MAX_TOKENS", "400")),
        chunk_overlap_tokens=int(os.getenv("CHUNK_OVERLAP_TOKENS", "60")),
        top_k=int(os.getenv("TOP_K", "5")),
        abstention_threshold=float(os.getenv("ABSTENTION_THRESHOLD", "0.70")),
        enable_reranker=_env_bool("ENABLE_RERANKER", False),
        reranker_model=os.getenv("RERANKER_MODEL", "cross-encoder/ms-marco-MiniLM-L6-v2"),
        alert_webhook_token=os.getenv("ALERT_WEBHOOK_TOKEN", "").strip(),
        approval_token=os.getenv("APPROVAL_TOKEN", "").strip(),
        allow_unauthenticated=_env_bool("ALLOW_UNAUTHENTICATED", False),
        max_triage_clusters=int(os.getenv("MAX_TRIAGE_CLUSTERS", "10")),
    )
