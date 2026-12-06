import json

import anyio
import pytest
from mcp.server.mcpserver.exceptions import ResourceError

from gitops_mcp.audit import AuditLog
from gitops_mcp.config import Config
from gitops_mcp.errors import BackendError
from gitops_mcp.health import build_health
from gitops_mcp.server import create_server
from tests.fakes import FakeArgoCD, FakeKube, pod
from tests.test_argocd_tools import app

CONFIG = Config(allowed_namespaces=("shop",), argocd_token="x")


def read(server, uri):
    async def run():
        return list(await server.read_resource(uri))[0]

    return anyio.run(run)


def test_all_healthy():
    data = build_health("shop", [pod("a"), pod("b")], [app()])
    assert data["status"] == "healthy"
    assert data["pods"] == {"total": 2, "by_status": {"Running": 2}, "unhealthy": []}
    assert data["argocd"] == {"available": True, "total": 1, "needs_attention": []}


def test_unhealthy_pod_makes_namespace_degraded():
    pods = [pod("ok"), pod("bad", status="CrashLoopBackOff", ready="0/1", restarts=7)]
    data = build_health("shop", pods, [app()])
    assert data["status"] == "degraded"
    assert data["pods"]["unhealthy"] == [
        {"name": "bad", "status": "CrashLoopBackOff", "ready": "0/1", "restarts": 7}
    ]
    assert data["pods"]["by_status"] == {"CrashLoopBackOff": 1, "Running": 1}


def test_app_needing_attention_makes_namespace_degraded():
    data = build_health("shop", [pod("a")], [app(sync="OutOfSync")])
    assert data["status"] == "degraded"
    assert data["argocd"]["needs_attention"][0]["sync"] == "OutOfSync"


def test_argocd_unavailable_is_reported_not_hidden():
    data = build_health("shop", [pod("a")], None, "cannot reach Argo CD")
    assert data["status"] == "healthy_pods_only"
    assert data["argocd"] == {"available": False, "reason": "cannot reach Argo CD"}


def test_empty_namespace_without_argocd_is_unknown():
    assert build_health("shop", [], None)["status"] == "unknown"


def test_health_resource_end_to_end():
    server = create_server(
        CONFIG,
        kube=FakeKube(pods=[pod("a"), pod("b", status="ErrImagePull", ready="0/1")]),
        argocd=FakeArgoCD([app("shop"), app("other", ns="payments")]),
        audit=AuditLog(sink=lambda line: None),
    )
    content = read(server, "gitops://health/shop")
    assert content.mime_type == "application/json"
    data = json.loads(content.content)
    assert data["status"] == "degraded"
    assert data["argocd"]["total"] == 1  # the payments app is not in this namespace


def test_health_resource_degrades_when_argocd_fails():
    class Down(FakeArgoCD):
        def list_applications(self):
            raise BackendError("cannot reach Argo CD: refused")

    server = create_server(
        CONFIG,
        kube=FakeKube(pods=[pod("a")]),
        argocd=Down(),
        audit=AuditLog(sink=lambda line: None),
    )
    data = json.loads(read(server, "gitops://health/shop").content)
    assert data["status"] == "healthy_pods_only"
    assert "refused" in data["argocd"]["reason"]


def test_health_resource_refuses_disallowed_namespace_and_is_audited():
    lines: list[str] = []
    kube = FakeKube()
    server = create_server(CONFIG, kube=kube, audit=AuditLog(sink=lines.append, session_id="t"))
    with pytest.raises(ResourceError, match="not allowed"):
        read(server, "gitops://health/kube-system")
    assert kube.calls == []
    event = json.loads(lines[0])
    assert (event["event"], event["outcome"]) == ("resource_read", "denied")


def test_policy_resource_shows_limits_without_secrets():
    config = Config(
        allowed_namespaces=("shop",), writes_enabled=True, argocd_token="very-secret-token"
    )
    server = create_server(config, audit=AuditLog(sink=lambda line: None))
    text = read(server, "gitops://policy").content
    data = json.loads(text)
    assert data["allowed_namespaces"] == ["shop"]
    assert data["write_tools"] == ["scale_deployment"]
    assert data["argocd_configured"] is True
    assert "very-secret-token" not in text


def test_resources_are_listed():
    server = create_server(CONFIG, audit=AuditLog(sink=lambda line: None))

    async def run():
        return (
            [str(r.uri) for r in await server.list_resources()],
            [t.uri_template for t in await server.list_resource_templates()],
        )

    static, templates = anyio.run(run)
    assert static == ["gitops://policy"]
    assert templates == ["gitops://health/{namespace}"]
