"""MCP server entry point."""

from __future__ import annotations

import sys

from mcp.server.mcpserver import MCPServer

from gitops_mcp import __version__, prompts, resources
from gitops_mcp.argocd.backend import ArgoCDBackend
from gitops_mcp.audit import AuditLog
from gitops_mcp.config import Config, ConfigError
from gitops_mcp.k8s.backend import KubernetesBackend
from gitops_mcp.logs import harden_logging
from gitops_mcp.policy import Policy
from gitops_mcp.prom.backend import PrometheusBackend
from gitops_mcp.tools import anomalies, deployments, pods, prometheus, scale
from gitops_mcp.tools import argocd as argocd_tools
from gitops_mcp.tools.context import ToolContext

SERVER_NAME = "gitops-mcp-server"


def _default_kube() -> KubernetesBackend:
    from gitops_mcp.k8s.client import KubeClient

    return KubeClient()


def _default_prom(config: Config) -> PrometheusBackend:
    from gitops_mcp.prom.client import PrometheusClient

    return PrometheusClient(config.prometheus_url, config.http_timeout_seconds)


def _default_argocd(config: Config) -> ArgoCDBackend:
    from gitops_mcp.argocd.client import ArgoCDClient

    return ArgoCDClient(config.argocd_url, config.argocd_token, config.http_timeout_seconds)


def create_server(
    config: Config | None = None,
    kube: KubernetesBackend | None = None,
    prom: PrometheusBackend | None = None,
    argocd: ArgoCDBackend | None = None,
    audit: AuditLog | None = None,
) -> MCPServer:
    """Build the MCP server and register its tools.

    `kube`, `prom`, `argocd` and `audit` let tests inject fakes. By default the real
    clients are created on first use, so the server starts without a reachable
    cluster or Prometheus.
    """
    config = config or Config.from_env()
    cache: list[KubernetesBackend] = [kube] if kube else []

    def get_kube() -> KubernetesBackend:
        if not cache:
            cache.append(_default_kube())
        return cache[0]

    prom_cache: list[PrometheusBackend] = [prom] if prom else []

    def get_prom() -> PrometheusBackend:
        if not prom_cache:
            prom_cache.append(_default_prom(config))
        return prom_cache[0]

    argocd_cache: list[ArgoCDBackend] = [argocd] if argocd else []

    def get_argocd() -> ArgoCDBackend:
        if not argocd_cache:
            argocd_cache.append(_default_argocd(config))
        return argocd_cache[0]

    ctx = ToolContext(
        config=config,
        policy=Policy(config),
        kube=get_kube,
        prom=get_prom,
        argocd=get_argocd,
        audit=audit or AuditLog.to_destination(config.audit_log),
    )

    server = MCPServer(
        SERVER_NAME,
        version=__version__,
        instructions=(
            "Tools for inspecting a Kubernetes GitOps platform. "
            "Read tools are safe. Write tools preview by default and need confirm=true."
        ),
    )

    # The SDK configures logging when the server is created, so harden afterwards.
    harden_logging()

    @server.tool()
    @ctx.guard
    async def ping() -> dict[str, object]:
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
    prometheus.register(server, ctx)
    anomalies.register(server, ctx)
    argocd_tools.register(server, ctx)
    resources.register(server, ctx)
    prompts.register(server, ctx)
    # Write tools exist only when explicitly enabled, so by default the AI cannot
    # even see them.
    if config.writes_enabled:
        scale.register(server, ctx)

    return server


def main() -> None:
    """Run the server over the configured transport (stdio by default)."""
    try:
        config = Config.from_env()
        audit = AuditLog.to_destination(config.audit_log)
        server = create_server(config, audit=audit)
    except ConfigError as exc:
        # A configuration mistake is the user's to fix: one clear line, no traceback.
        print(f"gitops-mcp-server: configuration error: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
    try:
        if config.transport == "http":
            from gitops_mcp.http_app import run_http

            run_http(server, config, audit)
        else:
            server.run(transport="stdio")
    finally:
        audit.close()


if __name__ == "__main__":
    main()
