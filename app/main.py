"""FastAPI service exposing GET /health and POST /ask (POST /triage added in Phase 5)."""

from __future__ import annotations

import hmac
import logging
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from app.config import PROJECT_ROOT, Settings, get_settings
from app.generate import ABSTENTION_TEXT, generate_grounded_answer
from app.retrieval import RetrievedChunk, VectorRetriever
from app.schemas import (
    ApprovalDecisionRequest,
    ApprovalRecord,
    AskRequest,
    AskResponse,
    Citation,
    CloudWatchAlarmPayload,
    CloudWatchAlertResponse,
    HealthResponse,
    LogClusterResult,
    MCPToolSummary,
    TriageRequest,
    TriageResponse,
)
from app.triage import cluster_logs
from mcp_server.sre_tools import (
    TOOL_SPECS,
    ApprovalStore,
    append_audit_log,
    dispatch_tool,
    get_approval_store,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="AI Incident & Runbook Triage Assistant",
    description="Measured RAG and incident-triage API over AWS troubleshooting docs.",
    version="1.0.0",
)

STATIC_DIR = PROJECT_ROOT / "static"
SAMPLE_LOGS_PATH = PROJECT_ROOT / "data" / "sample_error_storm.log"
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
def index():
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="Demo UI not found.")
    return FileResponse(index_file)


@app.get("/sample-logs", response_class=PlainTextResponse, include_in_schema=False)
def sample_logs() -> str:
    if not SAMPLE_LOGS_PATH.exists():
        raise HTTPException(status_code=404, detail="Sample error storm file not found.")
    return SAMPLE_LOGS_PATH.read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def get_retriever() -> VectorRetriever:
    return VectorRetriever(get_settings())


def _chunk_to_citation(chunk: RetrievedChunk) -> Citation:
    snippet = chunk.text.replace("\n", " ").strip()
    if len(snippet) > 220:
        snippet = snippet[:217] + "..."
    return Citation(
        source=chunk.source,
        page=chunk.page,
        cosine_similarity=round(chunk.cosine_similarity, 4),
        chunk_id=chunk.chunk_id,
        snippet=snippet,
        rrf_score=round(chunk.rrf_score, 4) if chunk.rrf_score is not None else None,
        rerank_score=round(chunk.rerank_score, 4) if chunk.rerank_score is not None else None,
    )


def answer_query(
    question: str,
    *,
    top_k: int | None = None,
    retrieval_mode: str = "vector",
    retriever: VectorRetriever | None = None,
    settings: Settings | None = None,
    llm_fn=None,
) -> AskResponse:
    """Shared RAG pipeline for POST /ask (and reused per cluster in Phase 5 /triage)."""
    cfg = settings or get_settings()
    active_retriever = retriever or get_retriever()
    k = top_k if top_k is not None else cfg.top_k

    # Retrieve chunks according to requested mode
    if retrieval_mode == "hybrid":
        chunks = active_retriever.search_hybrid(question, top_k=k)
        used_mode = "hybrid_rerank" if cfg.enable_reranker else "hybrid"
    else:
        chunks = active_retriever.search_vector(question, top_k=k)
        used_mode = "vector"
    citations = [_chunk_to_citation(c) for c in chunks]

    # Guardrail: abstention is ALWAYS computed on raw vector cosine similarity, never RRF.
    max_sim = max((c.cosine_similarity for c in chunks), default=0.0)
    if not chunks or max_sim < cfg.abstention_threshold:
        reason = (
            "No indexed chunks returned."
            if not chunks
            else (
                f"Top raw cosine similarity ({max_sim:.4f}) is below "
                f"ABSTENTION_THRESHOLD ({cfg.abstention_threshold:.4f})."
            )
        )
        return AskResponse(
            question=question,
            answer=ABSTENTION_TEXT,
            abstained=True,
            abstention_reason=reason,
            max_cosine_similarity=round(max_sim, 4),
            abstention_threshold=cfg.abstention_threshold,
            retrieval_mode=used_mode,
            model_used=None,
            citations=citations,
        )

    result = generate_grounded_answer(
        question,
        chunks,
        settings=cfg,
        llm_fn=llm_fn,
    )
    abstained_by_llm = result.answer.lower().startswith("i don't know")

    return AskResponse(
        question=question,
        answer=result.answer,
        abstained=abstained_by_llm,
        abstention_reason="LLM judged retrieved evidence insufficient." if abstained_by_llm else None,
        max_cosine_similarity=round(max_sim, 4),
        abstention_threshold=cfg.abstention_threshold,
        retrieval_mode=used_mode,
        model_used=result.model_used,
        citations=citations,
        verified_citation_tags=result.verified_citation_tags,
        invalid_citation_tags=result.invalid_citation_tags,
    )


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    cfg = get_settings()
    index_ready = False
    chunk_count: int | None = None
    try:
        if cfg.chroma_dir.exists():
            col = get_retriever().collection
            chunk_count = int(col.count())
            index_ready = chunk_count > 0
    except Exception:
        index_ready = False

    return HealthResponse(
        status="ok",
        embedding_model=cfg.embedding_model,
        gemini_model=cfg.gemini_model,
        abstention_threshold=cfg.abstention_threshold,
        reranker_enabled=cfg.enable_reranker,
        index_ready=index_ready,
        indexed_chunks=chunk_count,
    )


@app.post("/ask", response_model=AskResponse)
def ask(payload: AskRequest) -> AskResponse:
    try:
        return answer_query(
            payload.question,
            top_k=payload.top_k,
            retrieval_mode=payload.retrieval_mode,
        )
    except Exception as exc:
        logger.exception("Error handling /ask request")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def triage_logs(
    raw_logs: str,
    *,
    top_k: int | None = None,
    retrieval_mode: str = "vector",
    retriever: VectorRetriever | None = None,
    settings: Settings | None = None,
    llm_fn=None,
) -> TriageResponse:
    """Cluster repeated log lines first, then run ONE RAG lookup per unique cluster."""
    total_lines, clusters = cluster_logs(raw_logs)
    cluster_results: list[LogClusterResult] = []

    for cluster in clusters:
        rag = answer_query(
            cluster.sample_line,
            top_k=top_k,
            retrieval_mode=retrieval_mode,
            retriever=retriever,
            settings=settings,
            llm_fn=llm_fn,
        )
        cluster_results.append(
            LogClusterResult(
                fingerprint=cluster.fingerprint,
                count=cluster.count,
                sample_line=cluster.sample_line,
                answer=rag.answer,
                abstained=rag.abstained,
                max_cosine_similarity=rag.max_cosine_similarity,
                citations=rag.citations,
                verified_citation_tags=rag.verified_citation_tags,
                invalid_citation_tags=rag.invalid_citation_tags,
            )
        )

    return TriageResponse(
        total_lines=total_lines,
        unique_clusters=len(cluster_results),
        clusters=cluster_results,
    )


@app.post("/triage", response_model=TriageResponse)
def triage(payload: TriageRequest) -> TriageResponse:
    try:
        return triage_logs(
            payload.logs,
            top_k=payload.top_k,
            retrieval_mode=payload.retrieval_mode,
        )
    except Exception as exc:
        logger.exception("Error handling /triage request")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


# ---------- Phase 2: Event-Driven CloudWatch Alert Triage & Human Approvals ----------

def process_cloudwatch_alert(
    payload: CloudWatchAlarmPayload,
    *,
    retriever: VectorRetriever | None = None,
    settings: Settings | None = None,
    llm_fn=None,
    cw_client=None,
    logs_client=None,
    approval_store: ApprovalStore | None = None,
    audit_path: Path | None = None,
) -> CloudWatchAlertResponse:
    """Handle a CloudWatch alarm through the read-only MCP tool layer."""
    cfg = settings or get_settings()
    store = approval_store or get_approval_store()
    tools_called: list[str] = []

    if payload.NewStateValue != "ALARM":
        return CloudWatchAlertResponse(
            alarm_name=payload.AlarmName,
            state=payload.NewStateValue,
            severity=payload.severity,
            diagnosis=f"Alarm '{payload.AlarmName}' is in state {payload.NewStateValue}; no triage needed.",
            abstained=False,
            requires_human_approval=False,
            tools_called=tools_called,
        )

    metrics_summary: dict | None = None
    if payload.Trigger and payload.Trigger.Namespace and payload.Trigger.MetricName:
        dims = {
            d["name"]: d["value"]
            for d in payload.Trigger.Dimensions
            if "name" in d and "value" in d
        }
        try:
            metrics_summary = dispatch_tool(
                "get_cloudwatch_metrics",
                {
                    "namespace": payload.Trigger.Namespace,
                    "metric_name": payload.Trigger.MetricName,
                    "dimensions": dims,
                    "minutes": 30,
                    "stat": payload.Trigger.Statistic or "Average",
                },
                caller="cloudwatch-alert",
                audit_path=audit_path,
                approval_store=store,
                cw_client=cw_client,
            )
            tools_called.append("get_cloudwatch_metrics")
        except Exception as exc:
            logger.warning("CloudWatch metric fetch skipped for %s: %s", payload.AlarmName, exc)

    total_lines = 0
    unique_clusters = 0
    top_log_sample = ""
    if payload.sample_logs:
        total_lines, clusters = cluster_logs(payload.sample_logs)
        unique_clusters = len(clusters)
        if clusters:
            top_log_sample = clusters[0].sample_line
    elif payload.log_group_name:
        try:
            log_result = dispatch_tool(
                "filter_cloudwatch_logs",
                {
                    "log_group_name": payload.log_group_name,
                    "filter_pattern": "ERROR",
                    "minutes": 30,
                    "limit": 100,
                },
                caller="cloudwatch-alert",
                audit_path=audit_path,
                approval_store=store,
                logs_client=logs_client,
            )
            tools_called.append("filter_cloudwatch_logs")
            total_lines = int(log_result["total_lines"])
            unique_clusters = int(log_result["unique_clusters"])
            if log_result["clusters"]:
                raw_sample = str(log_result["clusters"][0]["sample_line"])
                top_log_sample = (
                    raw_sample.replace("<untrusted_log_line>", "")
                    .replace("</untrusted_log_line>", "")
                    .strip()
                )
        except Exception as exc:
            logger.warning("CloudWatch log fetch skipped for %s: %s", payload.AlarmName, exc)

    query_parts = [
        payload.AlarmName,
        payload.AlarmDescription,
        payload.NewStateReason,
        top_log_sample,
    ]
    rag_query = " | ".join(part.strip() for part in query_parts if part and part.strip())
    if len(rag_query) < 3:
        rag_query = f"CloudWatch alarm {payload.AlarmName}"

    rag_result = dispatch_tool(
        "search_runbooks",
        {
            "query": rag_query[:2000],
            "top_k": payload.top_k or 3,
            "retrieval_mode": payload.retrieval_mode,
        },
        caller="cloudwatch-alert",
        audit_path=audit_path,
        approval_store=store,
        search_fn=lambda q, top_k, retrieval_mode: answer_query(
            q,
            top_k=top_k,
            retrieval_mode=retrieval_mode,
            retriever=retriever,
            settings=cfg,
            llm_fn=llm_fn,
        ),
    )
    tools_called.append("search_runbooks")

    approval_id: str | None = None
    if not rag_result["abstained"]:
        proposal = dispatch_tool(
            "propose_remediation",
            {
                "alarm_name": payload.AlarmName,
                "action": f"Review and approve suggested remediation for '{payload.AlarmName}'",
                "reason": str(rag_result["answer"])[:1900],
                "severity": payload.severity,
                "citations": list(rag_result["verified_citation_tags"]),
            },
            caller="cloudwatch-alert",
            audit_path=audit_path,
            approval_store=store,
        )
        tools_called.append("propose_remediation")
        approval_id = str(proposal["approval_id"])

    return CloudWatchAlertResponse(
        alarm_name=payload.AlarmName,
        state=payload.NewStateValue,
        severity=payload.severity,
        diagnosis=str(rag_result["answer"]),
        abstained=bool(rag_result["abstained"]),
        requires_human_approval=True,
        approval_id=approval_id,
        max_cosine_similarity=rag_result["max_cosine_similarity"],
        metrics_summary=metrics_summary,
        total_log_lines=total_lines,
        unique_log_clusters=unique_clusters,
        citations=[Citation(**c) for c in rag_result["citations"]],
        verified_citation_tags=list(rag_result["verified_citation_tags"]),
        invalid_citation_tags=list(rag_result["invalid_citation_tags"]),
        tools_called=tools_called,
    )


@app.post("/alerts/cloudwatch", response_model=CloudWatchAlertResponse)
def cloudwatch_alert(
    payload: CloudWatchAlarmPayload,
    x_alert_token: str | None = Header(default=None),
) -> CloudWatchAlertResponse:
    cfg = get_settings()
    if cfg.alert_webhook_token:
        provided = (x_alert_token or "").strip()
        if not hmac.compare_digest(provided, cfg.alert_webhook_token):
            raise HTTPException(status_code=401, detail="Invalid or missing X-Alert-Token header.")
    try:
        return process_cloudwatch_alert(payload, settings=cfg)
    except Exception as exc:
        logger.exception("Error handling /alerts/cloudwatch request")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/approvals", response_model=list[ApprovalRecord])
def list_approvals(status: str | None = None) -> list[ApprovalRecord]:
    store = get_approval_store()
    return [ApprovalRecord(**item) for item in store.list_all(status=status)]


@app.post("/approvals/{approval_id}/decide", response_model=ApprovalRecord)
def decide_approval(approval_id: str, body: ApprovalDecisionRequest) -> ApprovalRecord:
    store = get_approval_store()
    try:
        updated = store.decide(
            approval_id,
            decision=body.decision,
            reviewer=body.reviewer,
            note=body.note,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    append_audit_log(
        tool="human_approval_decision",
        access_mode="write_gate",
        args={"approval_id": approval_id, "decision": body.decision},
        outcome=f"{body.decision} by {body.reviewer}",
        caller=body.reviewer,
    )
    return ApprovalRecord(**updated)


@app.get("/mcp/tools", response_model=list[MCPToolSummary])
def list_mcp_tools() -> list[MCPToolSummary]:
    return [
        MCPToolSummary(
            name=spec.name,
            access_mode=spec.access_mode,
            description=spec.description,
        )
        for spec in TOOL_SPECS.values()
    ]
