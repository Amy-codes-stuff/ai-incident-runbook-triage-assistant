"""Least-privilege, read-only MCP server exposing SRE incident-triage tools.

Design goals:
- Read-only telemetry & RAG tools execute automatically.
- Remediation proposals ONLY enter a human-approval queue (never auto-execute).
- Every tool call is validated with Pydantic, outputs are quarantined against
  prompt injection, and calls are appended to a structured JSONL audit log.
- Works offline without the `mcp` SDK via `dispatch_tool()`, and exposes a real
  `FastMCP` server via `build_fastmcp_server()` when `mcp` is installed.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, Field

from app.aws_tools import filter_cloudwatch_logs, get_cloudwatch_metrics
from app.config import PROJECT_ROOT
from app.triage import cluster_logs

DEFAULT_AUDIT_LOG = PROJECT_ROOT / "data" / "mcp_audit.jsonl"
DEFAULT_APPROVAL_STORE = PROJECT_ROOT / "data" / "pending_approvals.jsonl"

_SECRET_REDACTION_RE = re.compile(
    r"(?i)(api[_-]?key|token|secret|password|authorization)\s*[:=]\s*['\"]?[^\s,'\"]+"
)


def _redact_secrets(value: Any) -> Any:
    """Best-effort redaction before writing arguments to the audit log."""
    if isinstance(value, str):
        return _SECRET_REDACTION_RE.sub(lambda m: f"{m.group(1)}=<REDACTED>", value)
    if isinstance(value, dict):
        return {k: ("<REDACTED>" if re.search(r"(?i)(key|secret|token|password)", str(k)) else _redact_secrets(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_secrets(item) for item in value]
    return value


def quarantine_tool_output(tag: str, text: str) -> str:
    """Escape closing delimiter tags and wrap untrusted tool text."""
    safe_tag = re.sub(r"[^a-zA-Z0-9_]", "_", tag)
    escaped = text.replace(f"</{safe_tag}>", f"<\\/{safe_tag}>")
    return f"<{safe_tag}>\n{escaped}\n</{safe_tag}>"


def append_audit_log(
    *,
    tool: str,
    access_mode: str,
    args: dict[str, Any],
    outcome: str,
    caller: str = "system",
    audit_path: Path | None = None,
) -> dict[str, Any]:
    target = audit_path or DEFAULT_AUDIT_LOG
    target.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "caller": caller,
        "tool": tool,
        "access_mode": access_mode,
        "args": _redact_secrets(args),
        "outcome": outcome,
    }
    with target.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")
    return record


# ---------- Pydantic Tool Input Schemas ----------

class SearchRunbooksArgs(BaseModel):
    query: str = Field(..., min_length=3, max_length=2000)
    top_k: int = Field(default=3, ge=1, le=10)
    retrieval_mode: str = Field(default="hybrid", pattern="^(vector|hybrid)$")


class GetMetricsArgs(BaseModel):
    namespace: str = Field(..., min_length=2, max_length=128)
    metric_name: str = Field(..., min_length=2, max_length=128)
    dimensions: dict[str, str] = Field(default_factory=dict)
    minutes: int = Field(default=30, ge=1, le=1440)
    stat: str = Field(default="Average", pattern="^(Average|Sum|Maximum|Minimum|SampleCount)$")


class FilterLogsArgs(BaseModel):
    log_group_name: str = Field(..., min_length=1, max_length=512)
    filter_pattern: str = Field(default="", max_length=512)
    minutes: int = Field(default=30, ge=1, le=1440)
    limit: int = Field(default=100, ge=1, le=200)


class ProposeRemediationArgs(BaseModel):
    alarm_name: str = Field(..., min_length=1, max_length=256)
    action: str = Field(..., min_length=3, max_length=1000)
    reason: str = Field(..., min_length=3, max_length=2000)
    severity: str = Field(default="P2", pattern="^(P1|P2|P3|P4)$")
    citations: list[str] = Field(default_factory=list)


# ---------- Human-in-the-Loop Approval Store ----------

class ApprovalStore:
    """In-memory approval queue backed by optional JSONL persistence."""

    def __init__(self, store_path: Path | None = None) -> None:
        self.store_path = store_path
        self._items: dict[str, dict[str, Any]] = {}
        if self.store_path and self.store_path.exists():
            self._load()

    def _load(self) -> None:
        assert self.store_path is not None
        for line in self.store_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
                if "approval_id" in entry:
                    self._items[entry["approval_id"]] = entry
            except json.JSONDecodeError:
                continue

    def _persist(self, entry: dict[str, Any]) -> None:
        if self.store_path is None:
            return
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        with self.store_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")

    def enqueue(
        self,
        *,
        alarm_name: str,
        action: str,
        reason: str,
        severity: str = "P2",
        citations: list[str] | None = None,
    ) -> dict[str, Any]:
        approval_id = str(uuid.uuid4())[:8]
        entry: dict[str, Any] = {
            "approval_id": approval_id,
            "alarm_name": alarm_name,
            "action": action,
            "reason": reason,
            "severity": severity,
            "citations": list(citations or []),
            "status": "PENDING_HUMAN_APPROVAL",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "decided_at": None,
            "reviewer": None,
            "note": None,
        }
        self._items[approval_id] = entry
        self._persist(entry)
        return dict(entry)

    def get(self, approval_id: str) -> dict[str, Any] | None:
        entry = self._items.get(approval_id)
        return dict(entry) if entry is not None else None

    def list_all(self, status: str | None = None) -> list[dict[str, Any]]:
        items = list(self._items.values())
        if status:
            items = [item for item in items if item["status"] == status]
        return [dict(item) for item in reversed(items)]

    def decide(
        self,
        approval_id: str,
        *,
        decision: str,
        reviewer: str,
        note: str = "",
    ) -> dict[str, Any]:
        if decision not in {"APPROVED", "REJECTED"}:
            raise ValueError("decision must be 'APPROVED' or 'REJECTED'.")
        entry = self._items.get(approval_id)
        if entry is None:
            raise KeyError(f"Approval ID '{approval_id}' not found.")
        if entry["status"] != "PENDING_HUMAN_APPROVAL":
            raise ValueError(f"Approval '{approval_id}' is already {entry['status']}.")
        entry["status"] = decision
        entry["decided_at"] = datetime.now(timezone.utc).isoformat()
        entry["reviewer"] = reviewer.strip() or "unknown"
        entry["note"] = note.strip() or None
        self._persist(entry)
        return dict(entry)


_DEFAULT_APPROVAL_STORE = ApprovalStore(DEFAULT_APPROVAL_STORE)


def get_approval_store() -> ApprovalStore:
    return _DEFAULT_APPROVAL_STORE


# ---------- Tool Specs & Execution ----------

@dataclass(frozen=True)
class ToolSpec:
    name: str
    access_mode: str  # "read_only" | "write_gate"
    description: str
    schema: type[BaseModel]


TOOL_SPECS: dict[str, ToolSpec] = {
    "search_runbooks": ToolSpec(
        name="search_runbooks",
        access_mode="read_only",
        description="Search indexed AWS docs and Markdown runbooks with citation verification.",
        schema=SearchRunbooksArgs,
    ),
    "get_cloudwatch_metrics": ToolSpec(
        name="get_cloudwatch_metrics",
        access_mode="read_only",
        description="Fetch a CloudWatch metric series using read-only GetMetricData.",
        schema=GetMetricsArgs,
    ),
    "filter_cloudwatch_logs": ToolSpec(
        name="filter_cloudwatch_logs",
        access_mode="read_only",
        description="Read matching CloudWatch log lines and cluster repeated errors.",
        schema=FilterLogsArgs,
    ),
    "propose_remediation": ToolSpec(
        name="propose_remediation",
        access_mode="write_gate",
        description="Queue a proposed remediation for human approval. Never executes automatically.",
        schema=ProposeRemediationArgs,
    ),
}


def dispatch_tool(
    tool_name: str,
    raw_args: dict[str, Any],
    *,
    caller: str = "triage-api",
    audit_path: Path | None = None,
    approval_store: ApprovalStore | None = None,
    cw_client: Any = None,
    logs_client: Any = None,
    search_fn: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Validate, execute, quarantine, and audit a registered MCP tool call."""
    spec = TOOL_SPECS.get(tool_name)
    if spec is None:
        append_audit_log(
            tool=tool_name,
            access_mode="denied",
            args=raw_args,
            outcome="ERROR: unknown tool",
            caller=caller,
            audit_path=audit_path,
        )
        raise KeyError(f"Tool '{tool_name}' is not registered.")

    parsed = spec.schema.model_validate(raw_args)
    store = approval_store or _DEFAULT_APPROVAL_STORE

    try:
        if tool_name == "search_runbooks":
            assert isinstance(parsed, SearchRunbooksArgs)
            if search_fn is None:
                from app.main import answer_query

                resp = answer_query(
                    parsed.query,
                    top_k=parsed.top_k,
                    retrieval_mode=parsed.retrieval_mode,
                )
            else:
                resp = search_fn(
                    parsed.query,
                    top_k=parsed.top_k,
                    retrieval_mode=parsed.retrieval_mode,
                )
            result = {
                "answer": resp.answer,
                "abstained": resp.abstained,
                "max_cosine_similarity": resp.max_cosine_similarity,
                "citations": [c.model_dump() for c in resp.citations],
                "verified_citation_tags": resp.verified_citation_tags,
                "invalid_citation_tags": resp.invalid_citation_tags,
            }
            outcome = f"ok abstained={resp.abstained} citations={len(resp.citations)}"

        elif tool_name == "get_cloudwatch_metrics":
            assert isinstance(parsed, GetMetricsArgs)
            series = get_cloudwatch_metrics(
                namespace=parsed.namespace,
                metric_name=parsed.metric_name,
                dimensions=parsed.dimensions,
                minutes=parsed.minutes,
                stat=parsed.stat,
                cw_client=cw_client,
            )
            result = series.summary()
            outcome = f"ok points={result['count']} latest={result['latest']}"

        elif tool_name == "filter_cloudwatch_logs":
            assert isinstance(parsed, FilterLogsArgs)
            lines = filter_cloudwatch_logs(
                log_group_name=parsed.log_group_name,
                filter_pattern=parsed.filter_pattern,
                minutes=parsed.minutes,
                limit=parsed.limit,
                logs_client=logs_client,
            )
            total, clusters = cluster_logs("\n".join(lines))
            quarantined_samples = [
                {
                    "fingerprint": c.fingerprint,
                    "count": c.count,
                    "sample_line": quarantine_tool_output("untrusted_log_line", c.sample_line),
                }
                for c in clusters
            ]
            result = {
                "total_lines": total,
                "unique_clusters": len(clusters),
                "clusters": quarantined_samples,
            }
            outcome = f"ok lines={total} clusters={len(clusters)}"

        elif tool_name == "propose_remediation":
            assert isinstance(parsed, ProposeRemediationArgs)
            entry = store.enqueue(
                alarm_name=parsed.alarm_name,
                action=parsed.action,
                reason=parsed.reason,
                severity=parsed.severity,
                citations=parsed.citations,
            )
            result = entry
            outcome = f"queued approval_id={entry['approval_id']}"

        else:  # pragma: no cover - guarded by TOOL_SPECS
            raise RuntimeError(f"Unhandled tool: {tool_name}")

        append_audit_log(
            tool=tool_name,
            access_mode=spec.access_mode,
            args=parsed.model_dump(),
            outcome=outcome,
            caller=caller,
            audit_path=audit_path,
        )
        return result

    except Exception as exc:
        append_audit_log(
            tool=tool_name,
            access_mode=spec.access_mode,
            args=parsed.model_dump(),
            outcome=f"ERROR: {type(exc).__name__}: {exc}",
            caller=caller,
            audit_path=audit_path,
        )
        raise


def build_fastmcp_server():
    """Create a live FastMCP server exposing the 4 registered SRE tools.

    Requires the optional `mcp` SDK (`pip install -r requirements-phase2.txt`).
    """
    try:
        from mcp.server.fastmcp import FastMCP  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "The `mcp` SDK is not installed. Run `pip install -r requirements-phase2.txt` "
            "to launch the standalone FastMCP server."
        ) from exc

    server = FastMCP("sre-triage-tools")

    @server.tool()
    def search_runbooks(query: str, top_k: int = 3, retrieval_mode: str = "hybrid") -> dict:
        """READ-ONLY: Search indexed AWS docs & Markdown runbooks with citation checks."""
        return dispatch_tool(
            "search_runbooks",
            {"query": query, "top_k": top_k, "retrieval_mode": retrieval_mode},
            caller="mcp-client",
        )

    @server.tool()
    def get_cloudwatch_metrics(
        namespace: str,
        metric_name: str,
        dimensions: dict[str, str] | None = None,
        minutes: int = 30,
        stat: str = "Average",
    ) -> dict:
        """READ-ONLY: Fetch CloudWatch metric summary via GetMetricData."""
        return dispatch_tool(
            "get_cloudwatch_metrics",
            {
                "namespace": namespace,
                "metric_name": metric_name,
                "dimensions": dimensions or {},
                "minutes": minutes,
                "stat": stat,
            },
            caller="mcp-client",
        )

    @server.tool()
    def filter_cloudwatch_logs(
        log_group_name: str,
        filter_pattern: str = "",
        minutes: int = 30,
        limit: int = 100,
    ) -> dict:
        """READ-ONLY: Fetch matching CloudWatch logs, cluster repeats, and quarantine output."""
        return dispatch_tool(
            "filter_cloudwatch_logs",
            {
                "log_group_name": log_group_name,
                "filter_pattern": filter_pattern,
                "minutes": minutes,
                "limit": limit,
            },
            caller="mcp-client",
        )

    @server.tool()
    def propose_remediation(
        alarm_name: str,
        action: str,
        reason: str,
        severity: str = "P2",
        citations: list[str] | None = None,
    ) -> dict:
        """WRITE-GATE: Record a proposed fix for human approval. Never executes automatically."""
        return dispatch_tool(
            "propose_remediation",
            {
                "alarm_name": alarm_name,
                "action": action,
                "reason": reason,
                "severity": severity,
                "citations": citations or [],
            },
            caller="mcp-client",
        )

    return server


if __name__ == "__main__":
    build_fastmcp_server().run()
