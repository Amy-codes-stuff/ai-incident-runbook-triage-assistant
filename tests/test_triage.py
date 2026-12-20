"""Offline tests for pure-Python log normalization and fingerprint clustering."""

from pathlib import Path

from app.triage import cluster_logs, normalize_log_line


def test_normalize_log_line_replaces_volatile_fields():
    a = "2026-12-20T14:01:02Z ERROR ssh: connect to host 203.0.113.10 port 22: Connection timed out"
    b = "2026-12-20T14:55:59Z ERROR ssh: connect to host 10.0.1.44 port 22: Connection timed out"
    assert normalize_log_line(a) == normalize_log_line(b)


def test_sample_error_storm_collapses_100_lines_into_4_clusters():
    sample_path = Path(__file__).resolve().parent.parent / "data" / "sample_error_storm.log"
    raw = sample_path.read_text(encoding="utf-8")
    total, clusters = cluster_logs(raw)

    assert total == 100
    assert len(clusters) == 4
    assert [c.count for c in clusters] == [55, 20, 15, 10]
