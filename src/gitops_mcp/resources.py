"""MCP resources: read-only context the AI client can load."""

from __future__ import annotations

import json

import anyio
from mcp.server.mcpserver import MCPServer

from gitops_mcp.errors import BackendError
from gitops_mcp.health import build_health
from gitops_mcp.tools.context import ToolContext


def register(server: MCPServer, ctx: ToolContext) -> None:
    @server.resource(
        "gitops://policy",
        name="server-policy",
        description="The safety limits this server enforces: namespaces, writes, caps.",
        mime_type="application/json",
    )
    @ctx.guard_resource
    async def server_policy() -> str:
        cfg = ctx.config
        return json.dumps(
            {
                "allowed_namespaces": list(cfg.allowed_namespaces),
                "writes_enabled": cfg.writes_enabled,
                "write_tools": ["scale_deployment"] if cfg.writes_enabled else [],
                "max_replicas": cfg.max_replicas,
                "max_log_lines": cfg.max_log_lines,
                "argocd_configured": cfg.argocd_token is not None,
            },
            indent=2,
        )

    @server.resource(
        "gitops://health/{namespace}",
        name="namespace-health",
        description=(
            "Health summary of a namespace: pod states, deployments short of replicas or "
            "scaled to zero, and Argo CD applications."
        ),
        mime_type="application/json",
    )
    @ctx.guard_resource
    async def namespace_health(namespace: str) -> str:
        ns = ctx.policy.require_namespace(namespace)
        pods = await anyio.to_thread.run_sync(ctx.kube().list_pods, ns)
        deployments = await anyio.to_thread.run_sync(ctx.kube().list_deployments, ns)

        apps = None
        apps_error = None
        try:
            all_apps = await anyio.to_thread.run_sync(ctx.argocd().list_applications)
            apps = [a for a in all_apps if a.destination_namespace == ns]
        except BackendError as exc:
            apps_error = str(exc)  # Argo CD is optional: report it, keep the pod data
        return json.dumps(build_health(ns, pods, apps, apps_error, deployments), indent=2)
