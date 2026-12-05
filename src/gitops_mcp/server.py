"""MCP server entry point."""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from gitops_mcp import __version__
from gitops_mcp.config import Config
from gitops_mcp.k8s.backend import KubernetesBackend
from gitops_mcp.policy import Policy
from gitops_mcp.tools import deployments, pods
from gitops_mcp.tools.context import ToolContext

SERVER_NAME = "gitops-mcp-server"


def _default_kube() -> KubernetesBackend:
    from gitops_mcp.k8s.client import KubeClient

    return KubeClient()


def create_server(config: Config | None = None, kube: KubernetesBackend | None = None) -> MCPServer:
    """Build the MCP server and register its tools.

    `kube` lets tests inject a fake backend. By default the real client is
    created on first use, so the server starts without a reachable cluster.
    """
    config = config or Config.from_env()
    cache: list[KubernetesBackend] = [kube] if kube else []

    def get_kube() -> KubernetesBackend:
        if not cache:
            cache.append(_default_kube())
        return cache[0]

    ctx = ToolContext(config=config, policy=Policy(config), kube=get_kube)

    server = MCPServer(
        SERVER_NAME,
        version=__version__,
        instructions=(
            "Tools for inspecting a Kubernetes GitOps platform. "
            "Read tools are safe. Write tools preview by default and need confirm=true."
        ),
    )

    @server.tool()
    def ping() -> dict[str, object]:
        """Check that the server is running and show its safety settings."""
        return {
            "status": "ok",
            "server": SERVER_NAME,
            "version": __version__,
            "allowed_namespaces": list(config.allowed_namespaces),
            "writes_enabled": config.writes_enabled,
        }

    pods.register(server, ctx)
    deployments.register(server, ctx)

    return server


def main() -> None:
    """Run the server over stdio, the transport used by local MCP clients."""
    create_server().run(transport="stdio")


if __name__ == "__main__":
    main()
