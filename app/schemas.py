"""Pydantic v2 request and response schemas for the API."""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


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
    retrieval_mode: str = Field(default="hybrid", pattern="^(vector|hybrid)$")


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
    retrieval_mode: str = Field(default="hybrid", pattern="^(vector|hybrid)$")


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
    # Clusters beyond MAX_TRIAGE_CLUSTERS are counted here but not looked up
    skipped_clusters: int = 0
    skipped_lines: int = 0


# ---------- Phase 2: CloudWatch Alert Intake & Human-in-the-Loop Approvals ----------

class CloudWatchTrigger(BaseModel):
    Namespace: str | None = None
    MetricName: str | None = None
    Dimensions: list[dict[str, str]] = Field(default_factory=list)
    Statistic: str | None = None
    Threshold: float | None = None


class CloudWatchAlarmPayload(BaseModel):
    AlarmName: str = Field(..., min_length=1, max_length=256)
    # SNS MessageId; repeats (e.g. Lambda retries) are not processed twice
    message_id: str | None = Field(default=None, min_length=1, max_length=128)
    AlarmDescription: str = ""
    NewStateValue: str = Field(default="ALARM", pattern="^(ALARM|OK|INSUFFICIENT_DATA)$")
    NewStateReason: str = ""
    Region: str = ""
    Trigger: CloudWatchTrigger | None = None
    # Optional fields for live log fetch or offline fault-injection testing
    log_group_name: str | None = None
    sample_logs: str | None = None
    severity: str = Field(default="P2", pattern="^(P1|P2|P3|P4)$")
    retrieval_mode: str = Field(default="hybrid", pattern="^(vector|hybrid)$")
    top_k: int | None = Field(default=3, ge=1, le=10)

    @field_validator("AlarmDescription", "NewStateReason", "Region", mode="before")
    @classmethod
    def _null_to_empty(cls, value: object) -> object:
        """CloudWatch sends null for fields the alarm owner left blank."""
        return "" if value is None else value


class CloudWatchAlertResponse(BaseModel):
    alarm_name: str
    state: str
    severity: str
    diagnosis: str
    abstained: bool
    requires_human_approval: bool = True
    approval_id: str | None = None
    max_cosine_similarity: float | None = None
    metrics_summary: dict | None = None
    total_log_lines: int = 0
    unique_log_clusters: int = 0
    citations: list[Citation] = Field(default_factory=list)
    verified_citation_tags: list[str] = Field(default_factory=list)
    invalid_citation_tags: list[str] = Field(default_factory=list)
    tools_called: list[str] = Field(default_factory=list)
    # Telemetry that could not be fetched, so a partial diagnosis is visible as such
    warnings: list[str] = Field(default_factory=list)
    duplicate: bool = False


class ApprovalRecord(BaseModel):
    approval_id: str
    alarm_name: str
    action: str
    reason: str
    severity: str
    citations: list[str] = Field(default_factory=list)
    status: str
    created_at: str
    decided_at: str | None = None
    reviewer: str | None = None
    note: str | None = None


class ApprovalDecisionRequest(BaseModel):
    decision: str = Field(..., pattern="^(APPROVED|REJECTED)$")
    reviewer: str = Field(..., min_length=1, max_length=128)
    note: str = Field(default="", max_length=1000)


class MCPToolSummary(BaseModel):
    name: str
    access_mode: str
    description: str
