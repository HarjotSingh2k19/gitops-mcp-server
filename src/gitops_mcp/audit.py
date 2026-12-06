"""Audit log: one JSON line per tool call.

Each line records who/what/when/outcome so that anything an AI did through this
server can be reviewed afterwards. Arguments and error text are passed through
redaction first, and results are recorded only by size, never by content.

Writing the log must never break a tool call, so failures are swallowed. The
`healthy` flag turns False after a failed write, which lets write tools refuse
to run when their actions could not be recorded.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from gitops_mcp.config import ConfigError
from gitops_mcp.redact import redact_text, redact_value

OK = "ok"
DENIED = "denied"  # blocked by policy or guardrails
NOT_FOUND = "not_found"
ERROR = "error"  # a backend (cluster, Prometheus, Argo CD) failed
CRASH = "crash"  # unexpected exception inside the server

Sink = Callable[[str], None]


class AuditLog:
    def __init__(
        self,
        sink: Sink,
        session_id: str | None = None,
        clock: Callable[[], datetime] | None = None,
        close: Callable[[], None] | None = None,
    ) -> None:
        self._sink = sink
        self._close = close
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = threading.Lock()
        self.session_id = session_id or uuid.uuid4().hex[:12]
        self.healthy = True

    @classmethod
    def to_destination(cls, destination: str) -> AuditLog:
        """`stderr` or a file path. Files are opened append-only with mode 0600."""
        if destination == "stderr":
            return cls(sink=_write_stderr)
        try:
            fd = os.open(destination, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            handle = os.fdopen(fd, "a", encoding="utf-8")
        except OSError as exc:
            raise ConfigError(
                f"cannot open the audit log {destination!r}: {exc.strerror}. "
                "Check GITOPS_MCP_AUDIT_LOG."
            ) from exc

        def sink(line: str) -> None:
            handle.write(line + "\n")
            handle.flush()

        return cls(sink=sink, close=handle.close)

    def record(
        self,
        tool: str,
        arguments: dict[str, Any],
        outcome: str,
        duration_ms: float,
        error: str | None = None,
        result_chars: int | None = None,
        event: str = "tool_call",
    ) -> None:
        """Record one call. `event` is tool_call, resource_read or prompt_get."""
        record: dict[str, Any] = {
            "ts": self._clock().isoformat(timespec="milliseconds"),
            "event": event,
            "session": self.session_id,
            "tool": tool,
            "arguments": redact_value(arguments),
            "outcome": outcome,
            "duration_ms": round(duration_ms, 1),
        }
        if error:
            record["error"] = redact_text(error)[:500]
        if result_chars is not None:
            record["result_chars"] = result_chars
        self._emit(json.dumps(record, ensure_ascii=False, default=str))

    def record_action(self, tool: str, details: dict[str, Any]) -> None:
        """Record a change that was actually made, separately from the tool-call line.

        The tool-call event says a write tool ran. This event says what it changed
        (for example previous and new replica counts), so a reviewer can find every
        real change with `event == "write_action"`.
        """
        event = {
            "ts": self._clock().isoformat(timespec="milliseconds"),
            "event": "write_action",
            "session": self.session_id,
            "tool": tool,
            "details": redact_value(details),
        }
        self._emit(json.dumps(event, ensure_ascii=False, default=str))

    def record_auth_failure(self, path: str, client: str | None, reason: str) -> None:
        """Record a rejected HTTP request. Never includes the credential presented."""
        event = {
            "ts": self._clock().isoformat(timespec="milliseconds"),
            "event": "auth_failure",
            "session": self.session_id,
            "path": path[:200],
            "client": client,
            "reason": reason,
        }
        self._emit(json.dumps(event, ensure_ascii=False, default=str))

    def _emit(self, line: str) -> None:
        with self._lock:
            try:
                self._sink(line)
            except Exception:  # an audit failure must not break the tool call
                self.healthy = False

    def close(self) -> None:
        if self._close:
            self._close()


def _write_stderr(line: str) -> None:
    sys.stderr.write(line + "\n")
    sys.stderr.flush()
