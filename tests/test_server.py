import anyio

from gitops_mcp import __version__
from gitops_mcp.config import Config
from gitops_mcp.server import SERVER_NAME, create_server


def test_ping_tool_is_registered_and_reports_settings():
    config = Config(allowed_namespaces=("app",), writes_enabled=False)
    server = create_server(config)

    async def run():
        tools = await server.list_tools()
        assert "ping" in [t.name for t in tools]
        return await server.call_tool("ping", {})

    result = anyio.run(run)
    assert result.structured_content == {
        "status": "ok",
        "server": SERVER_NAME,
        "version": __version__,
        "allowed_namespaces": ["app"],
        "writes_enabled": False,
    }


def test_main_reports_bad_config_in_one_line_and_exits_with_code_2(monkeypatch, capsys):
    import pytest

    from gitops_mcp.server import main

    monkeypatch.setenv("GITOPS_MCP_MAX_REPLICAS", "abc")
    with pytest.raises(SystemExit) as exit_info:
        main()
    assert exit_info.value.code == 2
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1
    assert err[0].startswith("gitops-mcp-server: configuration error:")
    assert "GITOPS_MCP_MAX_REPLICAS" in err[0]


def test_main_reports_unopenable_audit_log_cleanly(monkeypatch, tmp_path, capsys):
    import pytest

    from gitops_mcp.server import main

    monkeypatch.setenv("GITOPS_MCP_AUDIT_LOG", str(tmp_path / "nope" / "a.jsonl"))
    with pytest.raises(SystemExit) as exit_info:
        main()
    assert exit_info.value.code == 2
    assert "cannot open the audit log" in capsys.readouterr().err
