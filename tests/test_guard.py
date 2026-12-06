import json

import anyio
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from gitops_mcp.audit import AuditLog
from gitops_mcp.config import Config
from gitops_mcp.errors import BackendError
from gitops_mcp.server import create_server
from tests.fakes import FakeArgoCD, FakeKube, FakeProm, pod

CONFIG = Config(allowed_namespaces=("demo",))


def make(**backends):
    lines: list[str] = []
    audit = AuditLog(sink=lines.append, session_id="t")
    server = create_server(CONFIG, audit=audit, **backends)
    return server, lines, audit


def call(server, name, args=None):
    async def run():
        return await server.call_tool(name, args or {})

    return anyio.run(run)


def events(lines):
    return [json.loads(line) for line in lines]


def test_successful_call_is_audited_with_arguments_and_size():
    server, lines, _ = make(kube=FakeKube(pods=[pod("a")]))
    call(server, "list_pods", {"namespace": "demo"})
    (event,) = events(lines)
    assert event["tool"] == "list_pods"
    assert event["arguments"] == {"namespace": "demo"}
    assert event["outcome"] == "ok"
    assert event["result_chars"] > 0
    assert event["duration_ms"] >= 0
    assert "error" not in event


def test_default_argument_values_are_recorded():
    server, lines, _ = make(kube=FakeKube(logs="x"))
    call(server, "get_pod_logs", {"namespace": "demo", "pod": "web-1"})
    args = events(lines)[0]["arguments"]
    assert args["tail_lines"] == 100
    assert args["previous"] is False


def test_policy_denial_is_audited_as_denied():
    server, lines, _ = make(kube=FakeKube())
    with pytest.raises(ToolError, match="not allowed"):
        call(server, "list_pods", {"namespace": "kube-system"})
    (event,) = events(lines)
    assert event["outcome"] == "denied"
    assert "kube-system" in event["arguments"]["namespace"]
    assert "not allowed" in event["error"]


def test_not_found_and_backend_errors_have_their_own_outcomes():
    class Broken(FakeProm):
        def query(self, promql):
            raise BackendError("Prometheus unreachable")

    server, lines, _ = make(kube=FakeKube(), prom=Broken(), argocd=FakeArgoCD())
    with pytest.raises(ToolError):
        call(server, "describe_deployment", {"namespace": "demo", "name": "ghost"})
    with pytest.raises(ToolError):
        call(server, "query_promql", {"query": "up"})
    assert [e["outcome"] for e in events(lines)] == ["not_found", "error"]


def test_unexpected_exception_is_audited_as_crash_and_still_raised():
    class Exploding(FakeKube):
        def list_pods(self, namespace):
            raise ZeroDivisionError("boom")

    server, lines, _ = make(kube=Exploding())
    with pytest.raises(Exception, match="Error executing tool list_pods"):
        call(server, "list_pods", {"namespace": "demo"})
    (event,) = events(lines)
    assert event["outcome"] == "crash"
    assert "ZeroDivisionError" in event["error"]


def test_secrets_in_arguments_never_reach_the_audit_log():
    server, lines, _ = make(prom=FakeProm())
    call(server, "query_promql", {"query": 'up{token="abc123secret"}'})
    assert "abc123secret" not in lines[0]


def test_ping_is_audited_too():
    server, lines, _ = make()
    call(server, "ping")
    assert events(lines)[0]["tool"] == "ping"


def test_a_broken_audit_sink_does_not_break_tools():
    def broken(line):
        raise OSError("disk full")

    audit = AuditLog(sink=broken)
    server = create_server(CONFIG, kube=FakeKube(pods=[pod("a")]), audit=audit)
    result = call(server, "list_pods", {"namespace": "demo"})
    assert result.structured_content["count"] == 1
    assert audit.healthy is False


def test_tool_schemas_are_unchanged_by_the_guard():
    server, _, _ = make()

    async def run():
        return {t.name: t for t in await server.list_tools()}

    tools = anyio.run(run)
    schema = tools["get_pod_logs"].input_schema
    assert set(schema["properties"]) == {"namespace", "pod", "container", "tail_lines", "previous"}
    assert schema["required"] == ["namespace", "pod"]


def test_resource_reads_are_audited_as_resource_read_with_readable_errors():
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ResourceError

    from gitops_mcp.policy import PolicyError
    from gitops_mcp.tools.guard import guard

    lines: list[str] = []
    audit = AuditLog(sink=lines.append, session_id="t")
    server = MCPServer("t")

    @server.resource("demo://{name}")
    @guard(audit, event="resource_read", error_cls=ResourceError)
    async def demo(name: str) -> str:
        if name == "bad":
            raise PolicyError("namespace 'bad' is not allowed")
        return "fine"

    async def run():
        assert list(await server.read_resource("demo://ok"))[0].content == "fine"
        with pytest.raises(ResourceError, match="not allowed"):
            list(await server.read_resource("demo://bad"))

    anyio.run(run)
    first, second = events(lines)
    assert (first["event"], first["outcome"], first["tool"]) == ("resource_read", "ok", "demo")
    assert (second["event"], second["outcome"]) == ("resource_read", "denied")
