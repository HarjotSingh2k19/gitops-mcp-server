"""Argo CD tools: application sync and health."""

from __future__ import annotations

from typing import Any

import anyio
from mcp.server.mcpserver import MCPServer

from gitops_mcp.argocd.models import ApplicationInfo
from gitops_mcp.errors import NotFoundError
from gitops_mcp.tools.context import ToolContext
from gitops_mcp.tools.errors import surface_errors


def needs_attention(app: ApplicationInfo) -> bool:
    return app.sync_status != "Synced" or app.health_status != "Healthy"


def diagnose_application(app: ApplicationInfo) -> list[str]:
    """Plain-language findings for an application. Hints, not a verdict."""
    findings: list[str] = []
    if app.sync_status == "OutOfSync":
        findings.append(
            "OutOfSync: the live cluster differs from Git. If auto-sync is off, it needs a sync."
        )
    elif app.sync_status == "Unknown":
        findings.append("Sync status is Unknown: Argo CD cannot compare Git with the cluster.")
    if app.health_status == "Degraded":
        findings.append("Degraded: at least one resource is failing. See resource_issues.")
    elif app.health_status == "Progressing":
        findings.append("Progressing: a rollout is still in flight or stuck waiting.")
    elif app.health_status == "Missing":
        findings.append("Missing: the resources do not exist in the cluster.")
    if app.last_operation_phase in {"Failed", "Error"}:
        findings.append(
            f"The last sync {app.last_operation_phase.lower()}: {app.last_operation_message}"
        )
    findings.extend(f"Condition {c}" for c in app.conditions)
    if app.resource_issues:
        names = ", ".join(f"{i.kind}/{i.name}" for i in app.resource_issues[:5])
        findings.append(f"{len(app.resource_issues)} resource(s) not healthy or synced: {names}.")
    return findings


def register(server: MCPServer, ctx: ToolContext) -> None:
    @server.tool()
    @surface_errors
    async def list_applications() -> dict[str, Any]:
        """List Argo CD applications with sync and health status.

        Only applications that deploy to an allowed namespace are shown.
        `attention` names the applications that are out of sync or not healthy.
        """
        apps = await anyio.to_thread.run_sync(ctx.argocd().list_applications)
        visible = [a for a in apps if ctx.policy.application_visible(a.destination_namespace)]
        return {
            "count": len(visible),
            "hidden_by_policy": len(apps) - len(visible),
            "attention": [a.name for a in visible if needs_attention(a)],
            "applications": [
                {
                    "name": a.name,
                    "project": a.project,
                    "sync_status": a.sync_status,
                    "health_status": a.health_status,
                    "destination_namespace": a.destination_namespace,
                    "deployed_revision": a.deployed_revision,
                    "last_operation_phase": a.last_operation_phase,
                }
                for a in visible
            ],
        }

    @server.tool()
    @surface_errors
    async def get_application_status(name: str) -> dict[str, Any]:
        """Get the detailed status of one Argo CD application.

        Includes source repo and revision, last sync result, conditions, the
        resources that are unhealthy or out of sync, and plain-language findings.
        """
        ctx.policy.validate_name(name, "application")
        app = await anyio.to_thread.run_sync(ctx.argocd().get_application, name)
        if not ctx.policy.application_visible(app.destination_namespace):
            # Same message as a missing application, so existence is not revealed.
            raise NotFoundError(f"application {name!r} not found or not in an allowed namespace")
        return {**app.to_dict(), "findings": diagnose_application(app)}
