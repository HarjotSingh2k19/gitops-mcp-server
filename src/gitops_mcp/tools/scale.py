"""Write tool: scale a deployment, with preview, confirmation and audit."""

from __future__ import annotations

from typing import Any

import anyio
from mcp.server.mcpserver import MCPServer

from gitops_mcp.tools.context import ToolContext

ARGOCD_WARNING = (
    "This deployment is managed by Argo CD. If self-heal is enabled, Argo CD will "
    "revert this change. To make it permanent, change the replica count in Git."
)


def register(server: MCPServer, ctx: ToolContext) -> None:
    @server.tool()
    @ctx.guard
    async def scale_deployment(
        namespace: str, name: str, replicas: int, confirm: bool = False
    ) -> dict[str, Any]:
        """Change the replica count of a deployment. This modifies the cluster.

        ALWAYS call this first with confirm=false (the default). That only returns a
        preview of the change. Show the preview to the user and call again with
        confirm=true ONLY after the user has explicitly agreed.

        Limits: the namespace must be allowed, replicas must be between 1 and the
        server maximum, and every applied change is written to the audit log.
        """
        ns = ctx.policy.require_write_allowed(namespace, ctx.audit.healthy)
        ctx.policy.validate_name(name, "deployment")
        target = ctx.policy.validate_replicas(replicas)

        kube = ctx.kube()
        current = await anyio.to_thread.run_sync(kube.get_deployment, ns, name)
        previous = current.desired_replicas

        result: dict[str, Any] = {
            "namespace": ns,
            "name": name,
            "current_replicas": previous,
            "requested_replicas": target,
            "warnings": [ARGOCD_WARNING] if current.argocd_managed else [],
        }

        if target == previous:
            return {
                **result,
                "applied": False,
                "dry_run": False,
                "message": f"No change needed: already at {previous} replicas.",
            }

        if not confirm:
            return {
                **result,
                "applied": False,
                "dry_run": True,
                "message": (
                    f"Preview only: would change {name} from {previous} to {target} replicas. "
                    "Nothing was changed. Call again with confirm=true to apply."
                ),
            }

        await anyio.to_thread.run_sync(kube.scale_deployment, ns, name, target)
        ctx.audit.record_action(
            "scale_deployment",
            {
                "namespace": ns,
                "name": name,
                "previous_replicas": previous,
                "new_replicas": target,
                "argocd_managed": current.argocd_managed,
            },
        )
        return {
            **result,
            "applied": True,
            "dry_run": False,
            "message": f"Scaled {name} from {previous} to {target} replicas.",
        }
