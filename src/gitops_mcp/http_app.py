"""The HTTP face of the server: MCP over streamable HTTP behind a bearer token.

Layers, outermost first:
1. BearerAuthMiddleware: every request except GET /healthz needs
   `Authorization: Bearer <token>`. Failures are audited (without the credential).
2. The SDK's transport security: Host and Origin header checks that block DNS
   rebinding attacks.
3. The MCP endpoint at /mcp.
"""

from __future__ import annotations

import hmac
import sys

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.datastructures import Headers
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from gitops_mcp.audit import AuditLog
from gitops_mcp.config import Config

HEALTH_PATH = "/healthz"


class BearerAuthMiddleware:
    def __init__(self, app: ASGIApp, token: str, audit: AuditLog) -> None:
        self.app = app
        self._token = token.encode("utf-8")
        self._audit = audit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":  # lifespan events
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if path == HEALTH_PATH and scope.get("method") == "GET":
            await PlainTextResponse("ok")(scope, receive, send)
            return

        reason = self._check(Headers(scope=scope).get("authorization", ""))
        if reason is not None:
            client = scope["client"][0] if scope.get("client") else None
            self._audit.record_auth_failure(path, client, reason)
            response = JSONResponse(
                {"error": "unauthorized"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)

    def _check(self, header: str) -> str | None:
        """None when the header carries the right token, otherwise the reason."""
        if not header:
            return "missing"
        scheme, _, supplied = header.partition(" ")
        if scheme.lower() != "bearer" or not supplied.strip():
            return "malformed"
        # Constant-time comparison, so response timing reveals nothing about the token.
        if not hmac.compare_digest(supplied.strip().encode("utf-8"), self._token):
            return "invalid"
        return None


def build_http_app(server: MCPServer, config: Config, audit: AuditLog) -> ASGIApp:
    """Wrap the MCP server's HTTP app with authentication and host checks."""
    if not config.auth_token:
        raise ValueError("an auth token is required to build the HTTP app")
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=list(config.effective_allowed_hosts()),
        allowed_origins=[],  # MCP clients are not browsers; reject cross-origin requests
    )
    app = server.streamable_http_app(transport_security=security, host=config.http_host)
    app.add_middleware(BearerAuthMiddleware, token=config.auth_token, audit=audit)
    return app


def run_http(server: MCPServer, config: Config, audit: AuditLog) -> None:
    """Serve the MCP endpoint over HTTP until the process is stopped (SIGTERM or Ctrl-C)."""
    import uvicorn

    app = build_http_app(server, config, audit)
    print(
        f"gitops-mcp-server: listening on http://{config.http_host}:{config.http_port}/mcp "
        "(plain HTTP: put TLS in front of it for anything beyond the local machine or cluster)",
        file=sys.stderr,
    )
    uvicorn.run(
        app,
        host=config.http_host,
        port=config.http_port,
        log_level="warning",
        access_log=False,  # access lines would repeat request URLs
        server_header=False,
    )
