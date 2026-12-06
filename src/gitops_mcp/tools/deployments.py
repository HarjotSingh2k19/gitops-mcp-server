"""Deployment tools: describe a deployment's rollout state."""

from __future__ import annotations

from typing import Any

import anyio
from mcp.server.mcpserver import MCPServer

from gitops_mcp.k8s.models import DeploymentDetails
from gitops_mcp.tools.context import ToolContext

# Warnings older than this are not reported as findings (they stay in recent_events).
RECENT_WARNING_SECONDS = 15 * 60


def diagnose(details: DeploymentDetails) -> list[str]:
    """Plain-language findings derived from the deployment state.

    These point the AI at the likely problem. They are hints, not a verdict.
    """
    findings: list[str] = []
    if details.desired_replicas == 0:
        findings.append("Scaled to zero replicas: no pods are expected to run.")
        return findings
    if details.ready_replicas < details.desired_replicas:
        findings.append(
            f"Only {details.ready_replicas}/{details.desired_replicas} replicas are ready."
        )
    if details.updated_replicas < details.desired_replicas:
        findings.append(
            f"Rollout in progress or stuck: {details.updated_replicas}/"
            f"{details.desired_replicas} replicas run the latest spec."
        )
    for cond in details.conditions:
        if cond.type == "Progressing" and cond.status != "True":
            findings.append(f"Progressing is {cond.status}: {cond.reason or 'unknown reason'}.")
        if cond.type == "Available" and cond.status != "True":
            findings.append(f"Not available: {cond.reason or 'unknown reason'}.")
    warnings = [
        e
        for e in details.recent_events
        if e.type == "Warning"
        and (e.age_seconds is None or e.age_seconds <= RECENT_WARNING_SECONDS)
    ]
    if warnings:
        newest = warnings[0].reason
        findings.append(
            f"{len(warnings)} warning event(s) in the last 15 minutes; newest: {newest}."
        )
    return findings


def register(server: MCPServer, ctx: ToolContext) -> None:
    @server.tool()
    @ctx.guard
    async def describe_deployment(namespace: str, name: str) -> dict[str, Any]:
        """Describe a deployment: replica counts, images, conditions and recent events.

        `findings` summarises likely problems, such as unready replicas or a stuck rollout.
        """
        ns = ctx.policy.require_namespace(namespace)
        ctx.policy.validate_name(name, "deployment")
        details = await anyio.to_thread.run_sync(ctx.kube().get_deployment, ns, name)
        return {**details.to_dict(), "findings": diagnose(details)}
