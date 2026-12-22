"""Turn a CloudWatch alarm into a runbook search query, and detect uncovered AWS services."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from app.schemas import CloudWatchAlarmPayload

if TYPE_CHECKING:
    from app.retrieval import VectorRetriever

# Metric namespaces covered by the indexed docs, with the words those docs use for them.
# Other AWS namespaces count as covered once an indexed document mentions them by name.
SERVICE_LABELS = {
    "AWS/EC2": "EC2 instance",
    "CWAgent": "EC2 host",
    "AWS/RDS": "RDS database",
    "AWS/ApplicationELB": "Application Load Balancer",
    "AWS/CertificateManager": "ACM certificate",
    "AWS/NATGateway": "NAT gateway",
    "AWS/S3": "S3 bucket",
}

# CloudWatch's generated text is nearly identical for every alarm, so it only adds noise.
_BOILERPLATE_REASON_RE = re.compile(
    r"^threshold crossed: (?:\d+ out of|\d+ datapoint|no datapoints)", re.IGNORECASE
)
_LOG_PREFIX_RE = re.compile(
    r"^(?:\S*\d{4}-\d{2}-\d{2}T\S+\s+)?(?:(?:ERROR|WARN(?:ING)?|INFO|FATAL|CRITICAL)\b[:\s]*)?"
)
_WORD_BOUNDARY_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|[_\-./]+")


def _split_words(name: str) -> str:
    """prod-ec2-highCPU -> "prod ec2 high CPU"."""
    return " ".join(_WORD_BOUNDARY_RE.sub(" ", name).split())


def build_alarm_query(payload: CloudWatchAlarmPayload, log_sample: str = "") -> str:
    """Phrase the alarm like the "Alarm Trigger:" line that opens every runbook."""
    metric = ""
    if payload.Trigger:
        namespace = payload.Trigger.Namespace or ""
        label = SERVICE_LABELS.get(namespace) or _split_words(namespace.removeprefix("AWS/"))
        metric = f"{label} {payload.Trigger.MetricName or ''}".strip()

    reason = payload.NewStateReason.strip()
    if _BOILERPLATE_REASON_RE.match(reason):
        reason = ""

    parts = [
        metric,
        _split_words(payload.AlarmName),
        payload.AlarmDescription.strip(),
        reason,
        _LOG_PREFIX_RE.sub("", log_sample.strip()),
    ]
    return "Alarm Trigger: " + " | ".join(p for p in parts if p)


def uncovered_namespace(
    payload: CloudWatchAlarmPayload, retriever: VectorRetriever
) -> str | None:
    """Return the alarm's AWS namespace if no indexed document covers that service.

    Similarity alone cannot tell "Redis is out of memory" from "EC2 is out of memory".
    Custom (non-AWS) namespaces are left to the similarity threshold.
    """
    namespace = (payload.Trigger.Namespace or "") if payload.Trigger else ""
    if not namespace.startswith("AWS/") or namespace in SERVICE_LABELS:
        return None
    return None if namespace in retriever.indexed_namespaces else namespace
