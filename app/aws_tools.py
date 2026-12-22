"""Read-only AWS CloudWatch Metrics & Logs helpers (least-privilege).

All AWS API calls in this module are strictly read-only. Mutating AWS actions
are intentionally excluded from Phase 2; remediation suggestions only enter a
human-approval queue.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

# Exact least-privilege IAM actions required by this module.
READ_ONLY_IAM_ACTIONS: tuple[str, ...] = (
    "cloudwatch:GetMetricData",
    "logs:FilterLogEvents",
    "logs:DescribeLogGroups",
)


@dataclass(frozen=True)
class MetricSeries:
    namespace: str
    metric_name: str
    stat: str
    unit: str
    timestamps: list[str]
    values: list[float]

    def summary(self) -> dict[str, Any]:
        if not self.values:
            return {
                "namespace": self.namespace,
                "metric_name": self.metric_name,
                "stat": self.stat,
                "count": 0,
                "latest": None,
                "max": None,
                "avg": None,
            }
        return {
            "namespace": self.namespace,
            "metric_name": self.metric_name,
            "stat": self.stat,
            "unit": self.unit,
            "count": len(self.values),
            "latest": round(self.values[-1], 4),
            "max": round(max(self.values), 4),
            "avg": round(sum(self.values) / len(self.values), 4),
            "timestamps": self.timestamps[-5:],
            "values": [round(v, 4) for v in self.values[-5:]],
        }


def _import_boto3():
    try:
        import boto3  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "boto3 is not installed. Install Phase 2 dependencies with "
            "`pip install -r requirements-phase2.txt` or use mock/offline mode."
        ) from exc
    return boto3


def get_cloudwatch_metrics(
    *,
    namespace: str,
    metric_name: str,
    dimensions: dict[str, str] | None = None,
    minutes: int = 30,
    period_seconds: int = 60,
    stat: str = "Average",
    region: str | None = None,
    cw_client: Any = None,
) -> MetricSeries:
    """Fetch a single CloudWatch metric series using read-only GetMetricData."""
    if minutes < 1 or minutes > 1440:
        raise ValueError("minutes must be between 1 and 1440.")
    if period_seconds < 60 or period_seconds % 60 != 0:
        raise ValueError("period_seconds must be a positive multiple of 60.")

    end_time = datetime.now(timezone.utc)
    start_time = end_time - timedelta(minutes=minutes)

    client = cw_client
    if client is None:
        boto3 = _import_boto3()
        client = boto3.client("cloudwatch", region_name=region)

    dim_list = [{"Name": k, "Value": v} for k, v in (dimensions or {}).items()]
    response = client.get_metric_data(
        MetricDataQueries=[
            {
                "Id": "m1",
                "MetricStat": {
                    "Metric": {
                        "Namespace": namespace,
                        "MetricName": metric_name,
                        "Dimensions": dim_list,
                    },
                    "Period": period_seconds,
                    "Stat": stat,
                },
                "ReturnData": True,
            }
        ],
        StartTime=start_time,
        EndTime=end_time,
        ScanBy="TimestampAscending",
    )

    results = response.get("MetricDataResults") or []
    first = results[0] if results else {}
    timestamps = [
        ts.isoformat() if isinstance(ts, datetime) else str(ts)
        for ts in first.get("Timestamps", [])
    ]
    values = [float(v) for v in first.get("Values", [])]
    unit = str(first.get("Unit") or "None")
    return MetricSeries(
        namespace=namespace,
        metric_name=metric_name,
        stat=stat,
        unit=unit,
        timestamps=timestamps,
        values=values,
    )


def filter_cloudwatch_logs(
    *,
    log_group_name: str,
    filter_pattern: str = "",
    minutes: int = 30,
    limit: int = 100,
    max_line_chars: int = 500,
    region: str | None = None,
    logs_client: Any = None,
) -> list[str]:
    """Fetch matching CloudWatch log lines using read-only FilterLogEvents."""
    if not log_group_name.strip():
        raise ValueError("log_group_name is required.")
    if minutes < 1 or minutes > 1440:
        raise ValueError("minutes must be between 1 and 1440.")
    capped_limit = max(1, min(limit, 500))

    end_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    start_ms = end_ms - (minutes * 60 * 1000)

    client = logs_client
    if client is None:
        boto3 = _import_boto3()
        client = boto3.client("logs", region_name=region)

    kwargs: dict[str, Any] = {
        "logGroupName": log_group_name,
        "startTime": start_ms,
        "endTime": end_ms,
        "limit": capped_limit,
    }
    if filter_pattern.strip():
        kwargs["filterPattern"] = filter_pattern.strip()

    response = client.filter_log_events(**kwargs)
    events = response.get("events") or []
    lines: list[str] = []
    for event in events[:capped_limit]:
        msg = str(event.get("message", "")).replace("\r", " ").strip()
        if not msg:
            continue
        lines.append(msg[:max_line_chars])
    return lines


def describe_log_groups(
    *,
    prefix: str = "",
    limit: int = 25,
    region: str | None = None,
    logs_client: Any = None,
) -> list[str]:
    """List CloudWatch log group names using read-only DescribeLogGroups."""
    client = logs_client
    if client is None:
        boto3 = _import_boto3()
        client = boto3.client("logs", region_name=region)

    kwargs: dict[str, Any] = {"limit": max(1, min(limit, 50))}
    if prefix.strip():
        kwargs["logGroupNamePrefix"] = prefix.strip()

    response = client.describe_log_groups(**kwargs)
    return [str(g["logGroupName"]) for g in response.get("logGroups", []) if "logGroupName" in g]
