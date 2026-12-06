"""Keep library log output from leaking what the audit log would redact.

Two leaks existed in practice: `httpx` logs every request URL at INFO (so a
PromQL query went to stderr in plain, URL-encoded form), and the MCP SDK logs
tool error messages. Both bypassed the redaction used for the audit log.
"""

from __future__ import annotations

import logging

from gitops_mcp.redact import redact_text

# Libraries that log request URLs or bodies at INFO/DEBUG.
NOISY_LOGGERS = ("httpx", "httpcore", "urllib3")


class RedactingFilter(logging.Filter):
    """Redact secret-looking text from every record that passes through a handler."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = redact_text(message)
        if redacted != message:
            record.msg = redacted
            record.args = None
        return True


def harden_logging() -> None:
    """Silence URL-logging libraries and put the redaction filter on all handlers.

    Safe to call more than once.
    """
    for name in NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    for handler in logging.getLogger().handlers:
        if not any(isinstance(f, RedactingFilter) for f in handler.filters):
            handler.addFilter(RedactingFilter())
