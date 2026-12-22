"""AWS Lambda forwarder: SNS CloudWatch Alarm -> FastAPI POST /alerts/cloudwatch.

Uses Python standard library only (zero extra packaging dependencies).
Reads required configuration from environment variables:
  - TRIAGE_API_URL: e.g., https://<host>/alerts/cloudwatch
  - ALERT_WEBHOOK_TOKEN: optional shared secret sent as X-Alert-Token
  - DEFAULT_LOG_GROUP: optional CloudWatch log group hint
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any


def _extract_alarm_payload(
    sns_message_raw: str, default_log_group: str = "", message_id: str = ""
) -> dict[str, Any]:
    message = json.loads(sns_message_raw)
    if not isinstance(message, dict) or "AlarmName" not in message:
        raise ValueError("SNS message does not look like a CloudWatch Alarm payload.")

    payload: dict[str, Any] = {
        "AlarmName": str(message["AlarmName"]),
        "AlarmDescription": str(message.get("AlarmDescription") or ""),
        "NewStateValue": str(message.get("NewStateValue", "ALARM")),
        "NewStateReason": str(message.get("NewStateReason") or ""),
        "Region": str(message.get("Region") or ""),
        "Trigger": message.get("Trigger"),
        "severity": "P2",
        "retrieval_mode": "hybrid",
        "top_k": 3,
    }
    if message_id:
        payload["message_id"] = message_id
    if default_log_group:
        payload["log_group_name"] = default_log_group
    return payload


def _post_json(url: str, body: dict[str, Any], token: str = "", timeout: int = 15) -> tuple[int, str]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Alert-Token"] = token
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(resp.status), resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read().decode("utf-8", errors="replace")


def lambda_handler(event: dict[str, Any], context: Any = None) -> dict[str, Any]:
    """Forward CloudWatch alarm records from SNS to the FastAPI triage endpoint.

    Raises if any alarm was not accepted, so Lambda retries the event and then
    moves it to the dead-letter queue. The API ignores repeated message IDs.
    """
    api_url = os.environ.get("TRIAGE_API_URL", "").strip()
    if not api_url:
        raise RuntimeError("TRIAGE_API_URL environment variable is required.")

    token = os.environ.get("ALERT_WEBHOOK_TOKEN", "").strip()
    default_log_group = os.environ.get("DEFAULT_LOG_GROUP", "").strip()
    records = event.get("Records") or []
    results: list[dict[str, Any]] = []
    failures: list[str] = []

    for record in records:
        sns = record.get("Sns") or {}
        raw_msg = str(sns.get("Message", ""))
        payload = _extract_alarm_payload(
            raw_msg,
            default_log_group=default_log_group,
            message_id=str(sns.get("MessageId") or ""),
        )
        status, resp_body = _post_json(api_url, payload, token=token)
        results.append(
            {
                "alarm_name": payload["AlarmName"],
                "state": payload["NewStateValue"],
                "http_status": status,
                "response_preview": resp_body[:300],
            }
        )

        if not 200 <= status < 300:
            failures.append(f"{payload['AlarmName']}: HTTP {status}")

    if failures:
        raise RuntimeError(f"Triage API did not accept: {'; '.join(failures)}")
    return {"forwarded": len(results), "results": results}
