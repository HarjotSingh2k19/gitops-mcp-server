"""The guard wraps every tool so none can skip auditing or error handling.

For each call it:
1. records the call in the audit log (tool, redacted arguments, outcome, time),
2. turns expected failures (policy denial, not found, backend error) into
   ToolError so the AI can read the reason,
3. lets unexpected exceptions propagate (the SDK hides their text from the
   client) but still audits them as a crash.
"""

from __future__ import annotations

import functools
import inspect
import json
import time
from collections.abc import Awaitable, Callable
from typing import Any, ParamSpec, TypeVar

from mcp.server.mcpserver.exceptions import ToolError

from gitops_mcp import audit as outcomes
from gitops_mcp.audit import AuditLog
from gitops_mcp.errors import NotFoundError
from gitops_mcp.policy import PolicyError
from gitops_mcp.tools.errors import surface_errors

P = ParamSpec("P")
R = TypeVar("R")


def _outcome_for(exc: Exception) -> str:
    cause = exc.__cause__
    if isinstance(cause, PolicyError):
        return outcomes.DENIED
    if isinstance(cause, NotFoundError):
        return outcomes.NOT_FOUND
    return outcomes.ERROR


def _result_size(result: Any) -> int | None:
    try:
        return len(json.dumps(result, default=str))
    except (TypeError, ValueError):
        return None


def guard(
    audit: AuditLog,
    event: str = "tool_call",
    error_cls: type[Exception] = ToolError,
) -> Callable[[Callable[P, Awaitable[R]]], Callable[P, Awaitable[R]]]:
    """Build the decorator.

    `event` is the audit event name ("tool_call", "resource_read", "prompt_get") and
    `error_cls` is the exception type the MCP SDK shows to the client.
    """

    def decorator(func: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
        signature = inspect.signature(func)
        handled = surface_errors(func, error_cls)

        @functools.wraps(func)
        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            bound = signature.bind_partial(*args, **kwargs)
            bound.apply_defaults()
            arguments = dict(bound.arguments)
            started = time.perf_counter()

            def elapsed_ms() -> float:
                return (time.perf_counter() - started) * 1000

            try:
                result = await handled(*args, **kwargs)
            except error_cls as exc:
                audit.record(
                    func.__name__,
                    arguments,
                    _outcome_for(exc),
                    elapsed_ms(),
                    error=str(exc),
                    event=event,
                )
                raise
            except Exception as exc:
                audit.record(
                    func.__name__,
                    arguments,
                    outcomes.CRASH,
                    elapsed_ms(),
                    error=f"{type(exc).__name__}: {exc}",
                    event=event,
                )
                raise
            audit.record(
                func.__name__,
                arguments,
                outcomes.OK,
                elapsed_ms(),
                result_chars=_result_size(result),
                event=event,
            )
            return result

        return wrapper

    return decorator
