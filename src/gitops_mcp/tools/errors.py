"""Turn expected failures into errors the AI client can read.

The MCP SDK hides the message of unexpected exceptions and shows only a generic
"Error executing tool". Policy denials and missing objects are expected and
useful to the AI ("namespace X is not allowed"), so they are re-raised as
ToolError, which carries its message to the client. Anything else stays hidden.
"""

from __future__ import annotations

import functools
from collections.abc import Awaitable, Callable
from typing import ParamSpec, TypeVar

from mcp.server.mcpserver.exceptions import ToolError

from gitops_mcp.errors import BackendError, NotFoundError
from gitops_mcp.policy import PolicyError

P = ParamSpec("P")
R = TypeVar("R")

EXPECTED_ERRORS = (PolicyError, NotFoundError, BackendError)


def surface_errors(
    func: Callable[P, Awaitable[R]], error_cls: type[Exception] = ToolError
) -> Callable[P, Awaitable[R]]:
    """Re-raise expected failures as `error_cls` (ToolError, or ResourceError for resources)."""

    @functools.wraps(func)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return await func(*args, **kwargs)
        except EXPECTED_ERRORS as exc:
            raise error_cls(str(exc)) from exc

    return wrapper
