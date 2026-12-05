"""MCP server entry point."""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from gitops_mcp import __version__
from gitops_mcp.config import Config

SERVER_NAME = "gitops-mcp-server"


def create_server(config: Config | None = None) -> MCPServer:
    """Build the MCP server. Tools are registered here."""
    config = config or Config.from_env()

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

    return server


def main() -> None:
    """Run the server over stdio, the transport used by local MCP clients."""
    create_server().run(transport="stdio")


if __name__ == "__main__":
    main()
