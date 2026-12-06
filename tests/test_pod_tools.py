import anyio
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from gitops_mcp.config import Config
from gitops_mcp.server import create_server
from gitops_mcp.tools.pods import MAX_LOG_CHARS, is_unhealthy, truncate_tail
from tests.fakes import FakeKube, pod

CONFIG = Config(allowed_namespaces=("demo",), max_log_lines=200)


def call(server, name, args):
    async def run():
        return await server.call_tool(name, args)

    return anyio.run(run)


def test_unhealthy_detection():
    assert not is_unhealthy(pod("a"))
    assert is_unhealthy(pod("b", status="CrashLoopBackOff", ready="0/1"))
    assert is_unhealthy(pod("c", status="Running", ready="1/2"))
    assert not is_unhealthy(pod("d", status="Completed", ready="0/1"))


def test_truncate_keeps_the_tail():
    text, cut = truncate_tail("abcdef", limit=3)
    assert (text, cut) == ("def", True)
    assert truncate_tail("abc", limit=3) == ("abc", False)


def test_list_pods_reports_unhealthy_pods():
    kube = FakeKube(pods=[pod("ok"), pod("bad", status="ErrImagePull", ready="0/1")])
    result = call(create_server(CONFIG, kube), "list_pods", {"namespace": "demo"})
    data = result.structured_content
    assert data["count"] == 2
    assert data["unhealthy"] == ["bad"]
    assert data["pods"][1]["status"] == "ErrImagePull"
    assert kube.calls == [("list_pods", "demo")]


def test_list_pods_denies_namespace_outside_allowlist_without_calling_backend():
    kube = FakeKube()
    with pytest.raises(ToolError, match="not allowed"):
        call(create_server(CONFIG, kube), "list_pods", {"namespace": "kube-system"})
    assert kube.calls == []


def test_get_pod_logs_clamps_lines_and_passes_options():
    kube = FakeKube(logs="hello")
    result = call(
        create_server(CONFIG, kube),
        "get_pod_logs",
        {"namespace": "demo", "pod": "web-1", "tail_lines": 99999, "previous": True},
    )
    data = result.structured_content
    assert data["logs"] == "hello"
    assert data["requested_lines"] == 200
    assert data["truncated"] is False
    assert kube.calls == [("get_pod_logs", "demo", "web-1", None, 200, True)]


def test_get_pod_logs_truncates_large_output():
    kube = FakeKube(logs="x" * (MAX_LOG_CHARS + 50))
    result = call(
        create_server(CONFIG, kube), "get_pod_logs", {"namespace": "demo", "pod": "web-1"}
    )
    data = result.structured_content
    assert data["truncated"] is True
    assert len(data["logs"]) == MAX_LOG_CHARS


@pytest.mark.parametrize("bad_pod", ["../etc/passwd", "Pod;rm", ""])
def test_get_pod_logs_rejects_invalid_pod_names(bad_pod):
    kube = FakeKube()
    with pytest.raises(ToolError, match="invalid pod"):
        call(create_server(CONFIG, kube), "get_pod_logs", {"namespace": "demo", "pod": bad_pod})
    assert kube.calls == []


def test_get_pod_logs_redacts_secrets_and_says_so():
    kube = FakeKube(logs="starting\nDB_PASSWORD=hunter2\nready")
    data = call(
        create_server(CONFIG, kube), "get_pod_logs", {"namespace": "demo", "pod": "web-1"}
    ).structured_content
    assert "hunter2" not in data["logs"]
    assert "starting" in data["logs"] and "ready" in data["logs"]
    assert data["secrets_redacted"] is True


def test_get_pod_logs_reports_no_redaction_for_clean_logs():
    kube = FakeKube(logs="all good")
    data = call(
        create_server(CONFIG, kube), "get_pod_logs", {"namespace": "demo", "pod": "web-1"}
    ).structured_content
    assert data["secrets_redacted"] is False


def test_get_pod_logs_handles_one_enormous_line_quickly():
    import time

    kube = FakeKube(logs="x" * 2_000_000 + " password=hunter2")
    started = time.perf_counter()
    data = call(
        create_server(CONFIG, kube), "get_pod_logs", {"namespace": "demo", "pod": "web-1"}
    ).structured_content
    assert time.perf_counter() - started < 3.0
    assert "hunter2" not in data["logs"]
