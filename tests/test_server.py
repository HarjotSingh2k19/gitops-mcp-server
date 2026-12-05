import anyio

from gitops_mcp import __version__
from gitops_mcp.config import Config
from gitops_mcp.server import SERVER_NAME, create_server


def test_ping_tool_is_registered_and_reports_settings():
    config = Config(allowed_namespaces=("app",), writes_enabled=False)
    server = create_server(config)

    async def run():
        tools = await server.list_tools()
        assert [t.name for t in tools] == ["ping"]
        return await server.call_tool("ping", {})

    result = anyio.run(run)
    assert result.structured_content == {
        "status": "ok",
        "server": SERVER_NAME,
        "version": __version__,
        "allowed_namespaces": ["app"],
        "writes_enabled": False,
    }
