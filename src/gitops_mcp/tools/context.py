"""Shared dependencies handed to every tool module."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import ParamSpec, TypeVar

from mcp.server.mcpserver.exceptions import ResourceError

from gitops_mcp.argocd.backend import ArgoCDBackend
from gitops_mcp.audit import AuditLog
from gitops_mcp.config import Config
from gitops_mcp.k8s.backend import KubernetesBackend
from gitops_mcp.policy import Policy
from gitops_mcp.prom.backend import PrometheusBackend
from gitops_mcp.tools.guard import guard

P = ParamSpec("P")
R = TypeVar("R")


@dataclass(frozen=True)
class ToolContext:
    config: Config
    policy: Policy
    # Called on first use, so the server starts even when no cluster is reachable.
    kube: Callable[[], KubernetesBackend]
    prom: Callable[[], PrometheusBackend]
    argocd: Callable[[], ArgoCDBackend]
    audit: AuditLog

    def guard(self, func: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
        """Decorator applied to every tool: audit log plus readable errors."""
        return guard(self.audit)(func)

    def guard_prompt(self, func: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
        """Audit prompt fetches as `prompt_get`.

        The SDK hides the message of any exception raised in a prompt, so prompts
        report refusals as text instead of raising.
        """
        return guard(self.audit, event="prompt_get", error_cls=ValueError)(func)

    def guard_resource(self, func: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
        """Same protection for MCP resources (audited as `resource_read`)."""
        return guard(self.audit, event="resource_read", error_cls=ResourceError)(func)
