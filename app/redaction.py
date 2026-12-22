"""Best-effort secret redaction for text leaving the service (LLM prompts, audit logs)."""

from __future__ import annotations

import re
from typing import Any

_REDACTED = "<REDACTED>"
_VALUE = r"""(?:"[^"]*"|'[^']*'|[^\s,'"&;]+)"""

# Order matters: whole Authorization headers first, then bare tokens, then key=value pairs.
_RULES: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(rf"(?i)\b(authorization)['\"]?\s*[:=]\s*['\"]?(?:(?:bearer|basic)\s+)?{_VALUE}"),
        rf"\1={_REDACTED}",
    ),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}"), rf"\1 {_REDACTED}"),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), _REDACTED),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{35}"), _REDACTED),
    # Credentials embedded in URLs, e.g. postgres://user:pass@host
    (re.compile(r"(://[^\s:/@]+):[^\s@/]+@"), rf"\1:{_REDACTED}@"),
    (
        re.compile(
            r"(?i)(api[_-]?key|access[_-]?key(?:[_-]?id)?|token|secret|password|passwd)"
            rf"['\"]?\s*[:=]\s*{_VALUE}"
        ),
        rf"\1={_REDACTED}",
    ),
]
_SECRET_KEY_NAME_RE = re.compile(r"(?i)(key|secret|token|password)")


def redact_text(text: str) -> str:
    for pattern, replacement in _RULES:
        text = pattern.sub(replacement, text)
    return text


def redact_secrets(value: Any) -> Any:
    """Recursively redact strings, and whole values stored under secret-looking keys."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {
            k: (_REDACTED if _SECRET_KEY_NAME_RE.search(str(k)) else redact_secrets(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact_secrets(item) for item in value]
    return value
