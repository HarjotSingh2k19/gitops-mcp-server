"""Starts the real server process on a free port and talks to it with the MCP client."""

import os
import socket
import subprocess
import sys
import time

import anyio
import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

TOKEN = "integration-test-token-123"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="module")
def server_url():
    port = free_port()
    env = {
        **os.environ,
        "GITOPS_MCP_TRANSPORT": "http",
        "GITOPS_MCP_HTTP_PORT": str(port),
        "GITOPS_MCP_AUTH_TOKEN": TOKEN,
        "GITOPS_MCP_ALLOWED_NAMESPACES": "demo",
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "gitops_mcp"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            if proc.poll() is not None:
                raise RuntimeError(f"server exited early: {proc.stderr.read().decode()}")
            try:
                if httpx.get(f"{base}/healthz", timeout=0.5).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.1)
        else:
            raise RuntimeError("server did not become ready")
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_health_and_unauthenticated_access(server_url):
    assert httpx.get(f"{server_url}/healthz").text == "ok"
    response = httpx.post(f"{server_url}/mcp", json={})
    assert response.status_code == 401


def test_real_mcp_client_lists_and_calls_tools_with_the_token(server_url):
    async def run():
        client = create_mcp_http_client(headers={"Authorization": f"Bearer {TOKEN}"})
        async with client:
            async with streamable_http_client(f"{server_url}/mcp", http_client=client) as streams:
                async with ClientSession(streams[0], streams[1]) as session:
                    await session.initialize()
                    names = [t.name for t in (await session.list_tools()).tools]
                    ping = await session.call_tool("ping", {})
                    return names, ping.structured_content

    names, ping = anyio.run(run)
    assert "list_pods" in names and "ping" in names
    assert "scale_deployment" not in names  # writes are off
    assert ping["allowed_namespaces"] == ["demo"]


def _flatten(exc):
    """All exceptions inside nested exception groups."""
    found = [exc]
    for sub in getattr(exc, "exceptions", ()) or ():
        found.extend(_flatten(sub))
    return found


def test_real_mcp_client_with_wrong_token_is_rejected_and_server_stays_up(server_url):
    from mcp import MCPError

    async def run():
        client = create_mcp_http_client(headers={"Authorization": "Bearer not-the-right-token"})
        async with client:
            async with streamable_http_client(f"{server_url}/mcp", http_client=client) as streams:
                async with ClientSession(streams[0], streams[1]) as session:
                    await session.initialize()

    with pytest.raises(BaseException) as info:  # noqa: B017 - SDK wraps errors in groups
        anyio.run(run)
    assert any(isinstance(e, MCPError) for e in _flatten(info.value))
    # The server rejected the request and kept running.
    assert httpx.get(f"{server_url}/healthz").text == "ok"
