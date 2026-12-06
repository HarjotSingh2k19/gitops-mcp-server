import json

import anyio
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from gitops_mcp.audit import AuditLog
from gitops_mcp.config import Config
from gitops_mcp.k8s.models import DeploymentDetails
from gitops_mcp.server import create_server
from tests.fakes import FakeKube

CONFIG = Config(allowed_namespaces=("demo",), writes_enabled=True, max_replicas=5)


def deployment(replicas=2, managed=False):
    return DeploymentDetails(
        name="web",
        namespace="demo",
        desired_replicas=replicas,
        ready_replicas=replicas,
        updated_replicas=replicas,
        available_replicas=replicas,
        strategy="RollingUpdate",
        argocd_managed=managed,
    )


def setup(kube=None, config=CONFIG):
    lines: list[str] = []
    audit = AuditLog(sink=lines.append, session_id="t")
    kube = kube or FakeKube(deployment=deployment())
    return create_server(config, kube=kube, audit=audit), kube, lines, audit


def call(server, args, name="scale_deployment"):
    async def run():
        return await server.call_tool(name, args)

    return anyio.run(run)


def args(**kw):
    return {"namespace": "demo", "name": "web", "replicas": 4, **kw}


def test_default_call_is_a_preview_and_changes_nothing():
    server, kube, lines, _ = setup()
    data = call(server, args()).structured_content
    assert data["dry_run"] is True
    assert data["applied"] is False
    assert (data["current_replicas"], data["requested_replicas"]) == (2, 4)
    assert "confirm=true" in data["message"]
    assert not any(c[0] == "scale_deployment" for c in kube.calls)
    assert not any(json.loads(line)["event"] == "write_action" for line in lines)


def test_confirm_applies_the_change_and_records_it():
    server, kube, lines, _ = setup()
    data = call(server, args(confirm=True)).structured_content
    assert data["applied"] is True
    assert data["message"] == "Scaled web from 2 to 4 replicas."
    assert ("scale_deployment", "demo", "web", 4) in kube.calls
    action = next(json.loads(x) for x in lines if json.loads(x)["event"] == "write_action")
    assert action["details"] == {
        "namespace": "demo",
        "name": "web",
        "previous_replicas": 2,
        "new_replicas": 4,
        "argocd_managed": False,
    }


def test_already_at_target_is_a_noop_even_with_confirm():
    server, kube, lines, _ = setup()
    data = call(server, args(replicas=2, confirm=True)).structured_content
    assert data["applied"] is False
    assert "No change needed" in data["message"]
    assert not any(c[0] == "scale_deployment" for c in kube.calls)


def test_argocd_managed_deployment_gets_a_warning():
    kube = FakeKube(deployment=deployment(managed=True))
    server, *_ = setup(kube)
    data = call(server, args()).structured_content
    assert "Argo CD" in data["warnings"][0]
    assert "Git" in data["warnings"][0]


@pytest.mark.parametrize("replicas", [0, -1, 6, 100])
def test_replica_limits_are_enforced_before_any_cluster_call(replicas):
    server, kube, *_ = setup()
    with pytest.raises(ToolError, match="between 1 and 5"):
        call(server, args(replicas=replicas, confirm=True))
    assert kube.calls == []


def test_namespace_outside_allowlist_is_refused():
    server, kube, *_ = setup()
    with pytest.raises(ToolError, match="not allowed"):
        call(server, args(namespace="kube-system", confirm=True))
    assert kube.calls == []


def test_unhealthy_audit_log_blocks_writes():
    server, kube, _, audit = setup()
    audit.healthy = False
    with pytest.raises(ToolError, match="audit log"):
        call(server, args(confirm=True))
    assert kube.calls == []


def test_missing_deployment_is_reported():
    server, *_ = setup(FakeKube())  # no deployment
    with pytest.raises(ToolError, match="not found"):
        call(server, args(confirm=True))


def test_invalid_name_is_refused():
    server, kube, *_ = setup()
    with pytest.raises(ToolError, match="invalid deployment"):
        call(server, args(name="../etc", confirm=True))
    assert kube.calls == []


def test_tool_is_not_even_registered_when_writes_are_disabled():
    server, *_ = setup(config=Config(allowed_namespaces=("demo",), writes_enabled=False))

    async def run():
        return [t.name for t in await server.list_tools()]

    assert "scale_deployment" not in anyio.run(run)


def test_tool_is_registered_when_writes_are_enabled_and_defaults_to_no_confirm():
    server, *_ = setup()

    async def run():
        return {t.name: t for t in await server.list_tools()}

    tool = anyio.run(run)["scale_deployment"]
    assert tool.input_schema["required"] == ["namespace", "name", "replicas"]
    assert tool.input_schema["properties"]["confirm"]["default"] is False
    assert "ALWAYS call this first with confirm=false" in tool.description


def test_every_call_is_in_the_audit_log_with_the_confirm_flag():
    server, _, lines, _ = setup()
    call(server, args())
    call(server, args(confirm=True))
    calls = [json.loads(x) for x in lines if json.loads(x)["event"] == "tool_call"]
    assert [c["arguments"]["confirm"] for c in calls] == [False, True]
    assert all(c["tool"] == "scale_deployment" and c["outcome"] == "ok" for c in calls)
