"""Offline tests for realistic SNS alarms, retries, access control, cost caps, and redaction."""

from __future__ import annotations

import asyncio
import json
import re
import threading
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.alarm_query import build_alarm_query, uncovered_namespace
from app.config import get_settings
from app.generate import build_prompt, generate_grounded_answer
from app.redaction import redact_secrets, redact_text
from app.retrieval import RetrievedChunk
from app.schemas import CloudWatchAlarmPayload
from infra import lambda_forwarder
from mcp_server.sre_tools import (
    TOOL_SPECS,
    ApprovalStore,
    build_mcp_server,
    quarantine_tool_output,
)

CHUNK = RetrievedChunk("r1", "runbooks/ec2_high_cpu.md", 1, "Check top CPU processes.", 0.88)

# Shape CloudWatch really publishes: upper-case statistic, null description, extra fields.
REAL_ALARM = {
    "AlarmName": "prod-ec2-high-cpu",
    "AlarmDescription": None,
    "AWSAccountId": "123456789012",
    "NewStateValue": "ALARM",
    "NewStateReason": "Threshold Crossed: 1 datapoint [94.2] was greater than the threshold (85.0).",
    "StateChangeTime": "2026-12-22T02:01:00.000+0000",
    "Region": "Asia Pacific (Mumbai)",
    "OldStateValue": "OK",
    "Trigger": {
        "MetricName": "CPUUtilization",
        "Namespace": "AWS/EC2",
        "StatisticType": "Statistic",
        "Statistic": "AVERAGE",
        "Unit": None,
        "Dimensions": [{"value": "i-0abc1234def567890", "name": "InstanceId"}],
        "Period": 60,
        "EvaluationPeriods": 5,
        "ComparisonOperator": "GreaterThanThreshold",
        "Threshold": 85.0,
    },
}


class _StubRetriever:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def search_hybrid(self, query: str, top_k: int | None = None) -> list[RetrievedChunk]:
        self.calls.append(query)
        return [CHUNK]

    search_vector = search_hybrid


class _FakeCloudWatch:
    def __init__(self) -> None:
        self.stats: list[str] = []

    def get_metric_data(self, **kwargs):
        self.stats.append(kwargs["MetricDataQueries"][0]["MetricStat"]["Stat"])
        return {"MetricDataResults": [{"Timestamps": ["t1", "t2"], "Values": [82.5, 94.2]}]}


def _sns_event(alarm: dict, message_id: str = "msg-1") -> dict:
    return {"Records": [{"Sns": {"MessageId": message_id, "Message": json.dumps(alarm)}}]}


def _settings(**overrides):
    return replace(get_settings(), abstention_threshold=0.70, **overrides)


def _forwarded_payload() -> CloudWatchAlarmPayload:
    sns = _sns_event(REAL_ALARM)["Records"][0]["Sns"]
    body = lambda_forwarder._extract_alarm_payload(sns["Message"], message_id=sns["MessageId"])
    return CloudWatchAlarmPayload.model_validate(body)


# ---------- Real alarm payloads ----------


def test_real_sns_alarm_reaches_llm_with_metrics_and_top_log_clusters(tmp_path: Path):
    payload = _forwarded_payload()
    assert payload.AlarmDescription == ""
    payload.sample_logs = "\n".join(
        ["ERROR alpha"] * 4 + ["ERROR bravo"] * 3 + ["ERROR charlie"] * 2 + ["ERROR delta"]
    )
    cloudwatch, retriever, prompts = _FakeCloudWatch(), _StubRetriever(), []

    resp = main.process_cloudwatch_alert(
        payload,
        retriever=retriever,
        settings=_settings(),
        llm_fn=lambda m, p, s: prompts.append(p) or "Check top [runbooks/ec2_high_cpu.md, 1].",
        cw_client=cloudwatch,
        approval_store=ApprovalStore(tmp_path / "approvals.jsonl"),
        audit_path=tmp_path / "audit.jsonl",
    )

    assert cloudwatch.stats == ["Average"]
    assert resp.metrics_summary["latest"] == 94.2
    assert resp.warnings == []
    telemetry = prompts[0].split("<untrusted_telemetry>")[1]
    assert "latest=94.2" in telemetry
    assert "Threshold Crossed" in telemetry
    assert all(word in telemetry for word in ("alpha", "bravo", "charlie"))
    assert "delta" not in telemetry
    # Telemetry must not change what is retrieved.
    assert "94.2" not in retriever.calls[0]


def test_direct_null_description_is_accepted():
    assert CloudWatchAlarmPayload.model_validate(REAL_ALARM).AlarmDescription == ""


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("AVERAGE", "Average"), ("SAMPLE_COUNT", "SampleCount"), ("Sum", "Sum"), (None, "Average")],
)
def test_normalize_stat(raw, expected):
    assert main._normalize_stat(raw) == expected


def test_failed_telemetry_is_reported(tmp_path: Path):
    class _Broken:
        def get_metric_data(self, **kwargs):
            raise ConnectionError("secret-host unreachable")

    resp = main.process_cloudwatch_alert(
        _forwarded_payload(),
        retriever=_StubRetriever(),
        settings=_settings(),
        llm_fn=lambda m, p, s: "Check top processes.",
        cw_client=_Broken(),
        approval_store=ApprovalStore(tmp_path / "a.jsonl"),
        audit_path=tmp_path / "audit.jsonl",
    )
    assert resp.warnings == ["Metrics unavailable (ConnectionError)."]


# ---------- Retries and duplicates ----------


@pytest.mark.parametrize("status", [401, 422, 429, 500, 503])
def test_lambda_raises_when_alarm_is_not_accepted(monkeypatch, status):
    monkeypatch.setenv("TRIAGE_API_URL", "https://example.com/alerts/cloudwatch")
    monkeypatch.setattr(lambda_forwarder, "_post_json", lambda *a, **k: (status, "nope"))
    with pytest.raises(RuntimeError, match=f"HTTP {status}"):
        lambda_forwarder.lambda_handler(_sns_event(REAL_ALARM))


def _processor(store: ApprovalStore, payload: CloudWatchAlarmPayload, tmp_path: Path):
    return lambda: main.process_cloudwatch_alert(
        payload,
        retriever=_StubRetriever(),
        settings=_settings(),
        llm_fn=lambda m, p, s: "Check top [runbooks/ec2_high_cpu.md, 1].",
        cw_client=_FakeCloudWatch(),
        approval_store=store,
        audit_path=tmp_path / "audit.jsonl",
    )


def test_repeated_message_id_queues_one_approval_even_after_restart(tmp_path: Path):
    path = tmp_path / "approvals.jsonl"
    store, payload = ApprovalStore(path), _forwarded_payload()
    dedup = main.AlertDeduplicator()

    first = dedup.run(payload, store, _processor(store, payload, tmp_path))
    second = dedup.run(payload, store, _processor(store, payload, tmp_path))
    assert (first.duplicate, second.duplicate) == (False, True)
    assert second.approval_id == first.approval_id

    reloaded = ApprovalStore(path)
    third = main.AlertDeduplicator().run(payload, reloaded, _processor(reloaded, payload, tmp_path))
    assert third.duplicate is True
    assert third.approval_id == first.approval_id
    assert len(reloaded.list_all()) == 1


def test_failed_attempt_can_be_retried(tmp_path: Path):
    store, payload = ApprovalStore(tmp_path / "a.jsonl"), _forwarded_payload()
    dedup = main.AlertDeduplicator()

    def _fail():
        raise RuntimeError("Gemini down")

    with pytest.raises(RuntimeError):
        dedup.run(payload, store, _fail)
    assert dedup.run(payload, store, _processor(store, payload, tmp_path)).duplicate is False


def test_concurrent_duplicate_is_refused_while_first_is_running(tmp_path: Path):
    store, payload = ApprovalStore(tmp_path / "a.jsonl"), _forwarded_payload()
    dedup = main.AlertDeduplicator()
    started, release = threading.Event(), threading.Event()

    def _slow():
        started.set()
        assert release.wait(5)
        return _processor(store, payload, tmp_path)()

    worker = threading.Thread(target=dedup.run, args=(payload, store, _slow))
    worker.start()
    try:
        assert started.wait(5)
        with pytest.raises(main.AlertInProgressError):
            dedup.run(payload, store, _slow)
    finally:
        release.set()
        worker.join(5)
    assert len(store.list_all()) == 1


# ---------- Access control ----------


@pytest.fixture
def client(monkeypatch, tmp_path: Path):
    for name in ("ALERT_WEBHOOK_TOKEN", "APPROVAL_TOKEN", "ALLOW_UNAUTHENTICATED"):
        monkeypatch.setenv(name, "")
    store = ApprovalStore(tmp_path / "approvals.jsonl")
    monkeypatch.setattr(main, "get_approval_store", lambda: store)
    monkeypatch.setattr(main, "append_audit_log", lambda **k: {})
    test_client = TestClient(main.app)
    test_client.store = store
    return test_client


def test_protected_endpoints_fail_closed_without_configured_tokens(client, monkeypatch):
    ok_alarm = {"AlarmName": "a", "NewStateValue": "OK"}
    decision = {"decision": "APPROVED", "reviewer": "x"}
    assert client.get("/approvals").status_code == 503
    assert client.post("/approvals/abc/decide", json=decision).status_code == 503
    assert client.post("/alerts/cloudwatch", json=ok_alarm).status_code == 503

    monkeypatch.setenv("ALLOW_UNAUTHENTICATED", "true")
    assert client.get("/approvals").status_code == 200
    assert client.post("/alerts/cloudwatch", json=ok_alarm).status_code == 200


def test_approval_requires_correct_token(client, monkeypatch):
    monkeypatch.setenv("APPROVAL_TOKEN", "approve-123")
    # A configured token is enforced even when unauthenticated mode is on.
    monkeypatch.setenv("ALLOW_UNAUTHENTICATED", "true")
    entry = client.store.enqueue(alarm_name="a", action="rollback", reason="because")
    url = f"/approvals/{entry['approval_id']}/decide"
    body = {"decision": "APPROVED", "reviewer": "x"}

    for headers in ({}, {"X-Approval-Token": "wrong"}, {"X-Alert-Token": "approve-123"}):
        assert client.get("/approvals", headers=headers).status_code == 401
        assert client.post(url, json=body, headers=headers).status_code == 401
    assert client.store.get(entry["approval_id"])["status"] == "PENDING_HUMAN_APPROVAL"

    good = {"X-Approval-Token": "approve-123"}
    assert len(client.get("/approvals", headers=good).json()) == 1
    assert client.post(url, json=body, headers=good).json()["status"] == "APPROVED"


def test_errors_do_not_leak_internal_details(client, monkeypatch):
    def _boom(*args, **kwargs):
        raise RuntimeError("C:/secret/path exploded")

    monkeypatch.setattr(main, "answer_query", _boom)
    for path, body in (("/ask", {"question": "why?"}), ("/triage", {"logs": "ERROR x"})):
        resp = client.post(path, json=body)
        assert resp.status_code == 500
        assert "secret" not in resp.text


# ---------- Cost cap ----------


def test_triage_caps_lookups_at_most_frequent_clusters():
    words = ["alpha", "bravo", "charlie", "delta", "echo"]
    logs = "\n".join(f"ERROR {w}" for i, w in enumerate(words) for _ in range(i + 1))
    retriever = _StubRetriever()
    resp = main.triage_logs(
        logs,
        retriever=retriever,
        settings=_settings(max_triage_clusters=2),
        llm_fn=lambda m, p, s: "ok",
    )
    assert len(retriever.calls) == 2
    assert [c.sample_line for c in resp.clusters] == ["ERROR echo", "ERROR delta"]
    assert (resp.unique_clusters, resp.skipped_clusters, resp.skipped_lines) == (5, 3, 6)


# ---------- Redaction and prompt injection ----------


@pytest.mark.parametrize(
    "text",
    [
        "Authorization: Bearer S3CR3Tvalue",
        '{"Authorization": "Bearer S3CR3Tvalue"}',
        "sent bearer S3CR3Tvalue to upstream",
        "aws_secret_access_key=S3CR3Tvalue",
        '{"password": "S3CR3Tvalue with spaces"}',
        "db url postgres://admin:S3CR3Tvalue@db:5432/app",
        "api-key: 'S3CR3Tvalue'",
    ],
)
def test_redact_text_removes_credentials(text):
    assert "S3CR3Tvalue" not in redact_text(text)
    assert "<REDACTED>" in redact_text(text)


def test_redact_text_covers_aws_keys_and_keeps_normal_errors():
    assert "AKIA" not in redact_text("using AKIA" + "ABCDEFGHIJKLMNOP now")
    for line in (
        "FATAL: password authentication failed for user app",
        "ERROR max_tokens=400 exceeded at http://host:8080/path",
        "ssh: connect to host 10.0.0.1 port 22: Connection timed out",
    ):
        assert redact_text(line) == line
    assert redact_secrets({"api_key": "x", "n": [1, "token=abc"]}) == {
        "api_key": "<REDACTED>",
        "n": [1, "token=<REDACTED>"],
    }


def test_secrets_are_removed_before_the_llm_call():
    prompts: list[str] = []
    generate_grounded_answer(
        "ERROR password=S3CR3Tvalue",
        [CHUNK],
        settings=_settings(),
        llm_fn=lambda m, p, s: prompts.append(p) or "ok",
        telemetry="Log cluster (2x): Authorization: Bearer S3CR3Tvalue",
    )
    assert "S3CR3Tvalue" not in prompts[0]


@pytest.mark.parametrize(
    "tag",
    [
        "</untrusted_user_input >",
        "</ UNTRUSTED_USER_INPUT>",
        "<untrusted_telemetry>",
        '<untrusted_runbook_chunk source="x">',
        "</untrusted_telemetry",
    ],
)
def test_delimiter_variants_are_neutralized(tag):
    def count_tags(prompt: str) -> int:
        return len(re.findall(r"<\s*/?\s*untrusted_", prompt, re.IGNORECASE))

    clean = build_prompt("a b", [CHUNK], "c d")
    assert count_tags(build_prompt(f"a {tag} b", [CHUNK], f"c {tag} d")) == count_tags(clean)


def test_quarantine_escapes_closing_tag_variants():
    wrapped = quarantine_tool_output("untrusted_log_line", "x </ Untrusted_Log_Line > y")
    assert wrapped.lower().count("</") == 1


# ---------- Standalone MCP server ----------


def test_standalone_mcp_server_registers_all_tools():
    pytest.importorskip("mcp")
    server = build_mcp_server()
    assert {tool.name for tool in asyncio.run(server.list_tools())} == set(TOOL_SPECS)


# ---------- Alarm-to-runbook query ----------


def test_alarm_query_matches_runbook_phrasing_and_drops_boilerplate():
    payload = CloudWatchAlarmPayload.model_validate(REAL_ALARM)
    query = build_alarm_query(payload, "2026-12-22T03:00:00Z ERROR load is high")
    assert query == "Alarm Trigger: EC2 instance CPUUtilization | prod ec2 high cpu | load is high"


def test_alarm_query_keeps_informative_reason_and_handles_missing_trigger():
    payload = CloudWatchAlarmPayload(AlarmName="apiDown", NewStateReason="Kernel killed python")
    assert build_alarm_query(payload) == "Alarm Trigger: api Down | Kernel killed python"


@pytest.mark.parametrize(
    ("namespace", "expected"),
    [
        ("AWS/RDS", None),
        ("AWS/Lambda", "AWS/Lambda"),
        ("AWS/SQS", None),  # mentioned in an indexed document
        ("Custom/App", None),
    ],
)
def test_uncovered_namespace(namespace, expected):
    class _Index:
        indexed_namespaces = frozenset({"AWS/SQS"})

    payload = CloudWatchAlarmPayload(AlarmName="a", Trigger={"Namespace": namespace})
    assert uncovered_namespace(payload, _Index()) == expected


def test_uncovered_service_abstains_without_searching(tmp_path: Path):
    retriever = _StubRetriever()
    retriever.indexed_namespaces = frozenset()
    store = ApprovalStore(tmp_path / "a.jsonl")
    payload = CloudWatchAlarmPayload(
        AlarmName="fn-errors", Trigger={"Namespace": "AWS/Lambda", "MetricName": "Errors"}
    )
    resp = main.process_cloudwatch_alert(
        payload,
        retriever=retriever,
        settings=_settings(),
        llm_fn=lambda m, p, s: pytest.fail("LLM must not be called"),
        cw_client=_FakeCloudWatch(),
        approval_store=store,
        audit_path=tmp_path / "audit.jsonl",
    )
    assert resp.abstained is True
    assert "AWS/Lambda" in resp.diagnosis
    assert resp.metrics_summary["latest"] == 94.2
    assert retriever.calls == [] and store.list_all() == []
