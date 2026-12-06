"""Best-effort removal of secrets from text and data.

Used in two places: the audit log (so it never stores credentials) and tool
output such as pod logs (so the AI is not handed credentials a service printed).

Every pattern uses bounded repetition, so cost grows linearly with input size
(pod logs can contain very long lines).

This is pattern based. It catches common shapes (bearer tokens, JWTs, cloud
keys, `password=...` pairs, private keys, passwords inside URLs) but cannot
recognise an arbitrary secret. Treat it as a safety net, not a guarantee.
"""

from __future__ import annotations

import re
from typing import Any

REDACTED = "[REDACTED]"

_KEY_WORDS = (
    r"password|passwd|pwd|secret|token|api[_-]?key|apikey|access[_-]?key|"
    r"authorization|credential|private[_-]?key"
)
# Dictionary keys whose values are always hidden.
SENSITIVE_KEY = re.compile(_KEY_WORDS, re.IGNORECASE)

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"-----BEGIN [A-Z ]{0,20}PRIVATE KEY-----"
            r".{0,8000}?"
            r"-----END [A-Z ]{0,20}PRIVATE KEY-----",
            re.DOTALL,
        ),
        "[REDACTED:private-key]",
    ),
    (re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE), "Bearer " + REDACTED),
    (
        re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*"),
        "[REDACTED:jwt]",
    ),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "[REDACTED:aws-key]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"), "[REDACTED:github-token]"),
    # scheme://user:password@host
    (
        re.compile(r"(?P<head>\b[a-z][a-z0-9+.-]{0,19}://[^\s/:@]{1,100}:)[^\s/@]{1,200}(?=@)"),
        r"\g<head>" + REDACTED,
    ),
    # password=abc, "token": "abc", api_key: abc
    (
        re.compile(
            rf"""(?P<key>["']?(?:[\w.-]{{0,40}}(?:{_KEY_WORDS})[\w.-]{{0,40}})["']?\s*[:=]\s*)"""
            r"""(?:"[^"]*"|'[^']*'|[^\s,;&"']+)""",
            re.IGNORECASE,
        ),
        r"\g<key>" + REDACTED,
    ),
]


def redact_text(text: str) -> str:
    """Replace secret-looking substrings in `text`."""
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def redact_value(value: Any, max_string: int = 200) -> Any:
    """Redact and shorten any JSON-like value (for audit log arguments)."""
    if isinstance(value, dict):
        return {
            str(k): REDACTED if SENSITIVE_KEY.search(str(k)) else redact_value(v, max_string)
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_value(v, max_string) for v in value]
    if isinstance(value, str):
        text = redact_text(value)
        return text if len(text) <= max_string else text[:max_string] + "...[truncated]"
    return value
