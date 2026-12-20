"""Pydantic v2 request and response schemas for the API."""

from __future__ import annotations

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str = "ok"
    embedding_model: str
    gemini_model: str
    abstention_threshold: float
    reranker_enabled: bool
    index_ready: bool
    indexed_chunks: int | None = None


class Citation(BaseModel):
    source: str
    page: int
    cosine_similarity: float
    chunk_id: str
    snippet: str = ""
    rrf_score: float | None = None
    rerank_score: float | None = None


class AskRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=4000)
    top_k: int | None = Field(default=None, ge=1, le=20)
    retrieval_mode: str = Field(default="vector", pattern="^(vector|hybrid)$")


class AskResponse(BaseModel):
    question: str
    answer: str
    abstained: bool
    abstention_reason: str | None = None
    max_cosine_similarity: float
    abstention_threshold: float
    retrieval_mode: str
    model_used: str | None = None
    citations: list[Citation] = Field(default_factory=list)
    verified_citation_tags: list[str] = Field(default_factory=list)
    invalid_citation_tags: list[str] = Field(default_factory=list)


class TriageRequest(BaseModel):
    logs: str = Field(..., min_length=1, max_length=200_000)
    top_k: int | None = Field(default=None, ge=1, le=10)
    retrieval_mode: str = Field(default="vector", pattern="^(vector|hybrid)$")


class LogClusterResult(BaseModel):
    fingerprint: str
    count: int
    sample_line: str
    answer: str
    abstained: bool
    max_cosine_similarity: float
    citations: list[Citation] = Field(default_factory=list)
    verified_citation_tags: list[str] = Field(default_factory=list)
    invalid_citation_tags: list[str] = Field(default_factory=list)


class TriageResponse(BaseModel):
    total_lines: int
    unique_clusters: int
    clusters: list[LogClusterResult] = Field(default_factory=list)
