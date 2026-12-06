import anyio
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from gitops_mcp.config import Config
from gitops_mcp.k8s.models import ContainerInfo, DeploymentCondition, DeploymentDetails, EventInfo
from gitops_mcp.server import create_server
from gitops_mcp.tools.deployments import diagnose
from tests.fakes import FakeKube

CONFIG = Config(allowed_namespaces=("demo",))


def details(**overrides):
    base = dict(
        name="web",
        namespace="demo",
        desired_replicas=3,
        ready_replicas=3,
        updated_replicas=3,
        available_replicas=3,
        strategy="RollingUpdate",
        containers=[ContainerInfo(name="web", image="nginx:1")],
    )
    base.update(overrides)
    return DeploymentDetails(**base)


def call(server, name, args):
    async def run():
        return await server.call_tool(name, args)

    return anyio.run(run)


def test_healthy_deployment_has_no_findings():
    assert diagnose(details()) == []


def test_scaled_to_zero():
    assert "zero" in diagnose(details(desired_replicas=0, ready_replicas=0))[0]


def test_unready_and_stuck_rollout_are_reported():
    findings = diagnose(
        details(
            ready_replicas=1,
            updated_replicas=1,
            conditions=[
                DeploymentCondition("Progressing", "False", "ProgressDeadlineExceeded", None),
                DeploymentCondition("Available", "False", "MinimumReplicasUnavailable", None),
            ],
            recent_events=[EventInfo("Warning", "Failed", "pull error", "Pod/web-1", 3)],
        )
    )
    text = " ".join(findings)
    assert "1/3 replicas are ready" in text
    assert "latest spec" in text
    assert "ProgressDeadlineExceeded" in text
    assert "MinimumReplicasUnavailable" in text
    assert "newest: Failed" in text


def test_old_warnings_are_not_findings_for_a_recovered_deployment():
    old = EventInfo("Warning", "Failed", "pull error", "Pod/web-gone", 3, age_seconds=64 * 60)
    assert diagnose(details(recent_events=[old])) == []


def test_recent_warnings_are_still_findings():
    fresh = EventInfo("Warning", "BackOff", "x", "Pod/web-1", 1, age_seconds=120)
    assert "last 15 minutes; newest: BackOff" in " ".join(diagnose(details(recent_events=[fresh])))


def test_warning_with_unknown_age_is_kept_to_be_safe():
    unknown = EventInfo("Warning", "Failed", "x", "Pod/web-1", 1, age_seconds=None)
    assert diagnose(details(recent_events=[unknown]))


def test_describe_deployment_returns_details_and_findings():
    kube = FakeKube(deployment=details(ready_replicas=0))
    data = call(
        create_server(CONFIG, kube), "describe_deployment", {"namespace": "demo", "name": "web"}
    ).structured_content
    assert data["desired_replicas"] == 3
    assert data["containers"] == [{"name": "web", "image": "nginx:1"}]
    assert data["findings"]
    assert kube.calls == [("get_deployment", "demo", "web")]


def test_missing_deployment_gives_readable_error():
    with pytest.raises(ToolError, match="not found"):
        call(
            create_server(CONFIG, FakeKube()),
            "describe_deployment",
            {"namespace": "demo", "name": "ghost"},
        )


def test_denied_namespace_never_reaches_backend():
    kube = FakeKube(deployment=details())
    with pytest.raises(ToolError, match="not allowed"):
        call(
            create_server(CONFIG, kube),
            "describe_deployment",
            {"namespace": "kube-system", "name": "web"},
        )
    assert kube.calls == []
