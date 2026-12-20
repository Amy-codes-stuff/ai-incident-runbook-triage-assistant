"""Pure-Python log normalization and fingerprint clustering for incident triage."""

from __future__ import annotations

import re
from dataclasses import dataclass

# Ordered from most specific to most general so IDs/timestamps normalize cleanly.
_NORMALIZATION_RULES: list[tuple[re.Pattern[str], str]] = [
    # ISO-8601 timestamps (e.g., 2026-12-20T14:22:01.123Z)
    (re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?\b"), "<TS>"),
    # UUIDs / request IDs
    (re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"), "<UUID>"),
    # AWS resource IDs (instance, subnet, vpc, sg, volume, ami, eni, etc.)
    (re.compile(r"\b(?:i|vol|subnet|vpc|sg|ami|eni|rtb|igw|nat|snap|arn)-[0-9a-fA-F]{6,17}\b"), "<AWS_ID>"),
    # IPv4 addresses (optionally followed by :port)
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b"), "<IP>"),
    # Long hex tokens (e.g., trace IDs, commit SHAs)
    (re.compile(r"\b0x[0-9a-fA-F]+\b|\b[0-9a-fA-F]{16,}\b"), "<HEX>"),
    # Remaining standalone integers (PIDs, latency ms, retry counts, ephemeral ports)
    # Preserves HTTP status codes in words like "HTTP 502" or "status=503" carefully below
    (re.compile(r"(?<=port )\d+\b"), "<PORT>"),
    (re.compile(r"\b\d{4,}\b"), "<NUM>"),
]

_WHITESPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class LogCluster:
    fingerprint: str
    count: int
    sample_line: str


def normalize_log_line(line: str) -> str:
    """Replace volatile timestamps, IPs, UUIDs, and resource IDs with placeholders."""
    normalized = line.strip()
    for pattern, replacement in _NORMALIZATION_RULES:
        normalized = pattern.sub(replacement, normalized)
    return _WHITESPACE_RE.sub(" ", normalized)


def cluster_logs(raw_logs: str) -> tuple[int, list[LogCluster]]:
    """Group raw multi-line logs into deduplicated clusters ordered by frequency.

    Returns:
        (total_non_empty_lines, list_of_LogCluster_sorted_desc_by_count)
    """
    lines = [line.strip() for line in raw_logs.splitlines() if line.strip()]
    buckets: dict[str, dict[str, object]] = {}

    for line in lines:
        fp = normalize_log_line(line)
        if fp not in buckets:
            buckets[fp] = {"count": 1, "sample_line": line}
        else:
            buckets[fp]["count"] = int(buckets[fp]["count"]) + 1

    clusters = [
        LogCluster(
            fingerprint=fp,
            count=int(data["count"]),
            sample_line=str(data["sample_line"]),
        )
        for fp, data in buckets.items()
    ]
    clusters.sort(key=lambda c: (-c.count, c.fingerprint))
    return len(lines), clusters
