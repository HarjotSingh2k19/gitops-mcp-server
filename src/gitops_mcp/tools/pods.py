"""Pod tools: list pods and read their logs."""

from __future__ import annotations

from typing import Any

import anyio
from mcp.server.mcpserver import MCPServer

from gitops_mcp.k8s.models import PodSummary
from gitops_mcp.redact import redact_text
from gitops_mcp.tools.context import ToolContext
from gitops_mcp.tools.errors import surface_errors

# Hard cap on returned log text so one call cannot flood the AI's context.
MAX_LOG_CHARS = 20_000
# Only the newest part of a log is scanned for secrets, so a single enormous
# line cannot make the server spend long in redaction.
MAX_LOG_SCAN_CHARS = 100_000
_HEALTHY_STATUSES = {"Running", "Succeeded", "Completed"}


def is_unhealthy(pod: PodSummary) -> bool:
    if pod.status not in _HEALTHY_STATUSES:
        return True
    ready, _, total = pod.ready.partition("/")
    return pod.status == "Running" and ready != total


def truncate_tail(text: str, limit: int = MAX_LOG_CHARS) -> tuple[str, bool]:
    """Keep the end of the text (newest log lines). Returns (text, was_truncated)."""
    if len(text) <= limit:
        return text, False
    return text[-limit:], True


def register(server: MCPServer, ctx: ToolContext) -> None:
    @server.tool()
    @surface_errors
    async def list_pods(namespace: str = "default") -> dict[str, Any]:
        """List pods in a namespace with status, readiness and restart counts.

        Statuses such as CrashLoopBackOff or ImagePullBackOff are shown directly.
        The `unhealthy` field names the pods that need attention.
        """
        ns = ctx.policy.require_namespace(namespace)
        pods = await anyio.to_thread.run_sync(ctx.kube().list_pods, ns)
        return {
            "namespace": ns,
            "count": len(pods),
            "unhealthy": [p.name for p in pods if is_unhealthy(p)],
            "pods": [p.to_dict() for p in pods],
        }

    @server.tool()
    @surface_errors
    async def get_pod_logs(
        namespace: str,
        pod: str,
        container: str | None = None,
        tail_lines: int = 100,
        previous: bool = False,
    ) -> dict[str, Any]:
        """Get the most recent log lines of a pod.

        Set previous=true to read the logs of the last crashed container instance.
        Output is capped in both lines and size, and secret-looking values are redacted.
        """
        ns = ctx.policy.require_namespace(namespace)
        ctx.policy.validate_name(pod, "pod")
        if container:
            ctx.policy.validate_name(container, "container")
        lines = ctx.policy.clamp_log_lines(tail_lines)
        text = await anyio.to_thread.run_sync(
            lambda: ctx.kube().get_pod_logs(ns, pod, container, lines, previous)
        )
        text = text[-MAX_LOG_SCAN_CHARS:]
        text_before_redaction = text
        # Services sometimes print credentials. Hide them before the AI sees the logs.
        clean = redact_text(text)
        text, truncated = truncate_tail(clean)
        return {
            "namespace": ns,
            "pod": pod,
            "container": container,
            "previous": previous,
            "requested_lines": lines,
            "truncated": truncated,
            "secrets_redacted": clean != text_before_redaction,
            "logs": text,
        }
