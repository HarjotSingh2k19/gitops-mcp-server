import anyio
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from gitops_mcp.argocd.models import ApplicationInfo, ResourceIssue
from gitops_mcp.config import Config
from gitops_mcp.server import create_server
from gitops_mcp.tools.argocd import diagnose_application, needs_attention
from tests.fakes import FakeArgoCD

CONFIG = Config(allowed_namespaces=("shop",))


def app(name="shop", sync="Synced", health="Healthy", ns="shop", **kw):
    base = dict(
        name=name,
        project="default",
        sync_status=sync,
        health_status=health,
        health_message=None,
        destination_namespace=ns,
        destination_server="https://kubernetes.default.svc",
        repo_url="https://example/repo.git",
        path="chart",
        target_revision="main",
        deployed_revision="abc1234",
        last_operation_phase="Succeeded",
        last_operation_message="ok",
        last_operation_finished_at=None,
    )
    base.update(kw)
    return ApplicationInfo(**base)


def call(server, name, args=None):
    async def run():
        return await server.call_tool(name, args or {})

    return anyio.run(run)


def test_needs_attention():
    assert not needs_attention(app())
    assert needs_attention(app(sync="OutOfSync"))
    assert needs_attention(app(health="Progressing"))


def test_healthy_app_has_no_findings():
    assert diagnose_application(app()) == []


def test_findings_for_broken_app():
    issue = ResourceIssue("Deployment", "api", "shop", "OutOfSync", "Degraded", None)
    findings = diagnose_application(
        app(
            sync="OutOfSync",
            health="Degraded",
            last_operation_phase="Failed",
            last_operation_message="one or more objects failed to apply",
            conditions=["ComparisonError: bad manifest"],
            resource_issues=[issue],
        )
    )
    text = " ".join(findings)
    assert "OutOfSync" in text
    assert "Degraded" in text
    assert "last sync failed: one or more objects failed to apply" in text
    assert "ComparisonError: bad manifest" in text
    assert "Deployment/api" in text


def test_list_hides_apps_for_other_namespaces_and_flags_attention():
    argocd = FakeArgoCD(
        [
            app("good"),
            app("sick", health="Degraded"),
            app("secret", ns="payments"),
            app("cluster-wide", ns=None),
        ]
    )
    data = call(create_server(CONFIG, argocd=argocd), "list_applications").structured_content
    assert [a["name"] for a in data["applications"]] == ["good", "sick"]
    assert data["attention"] == ["sick"]
    assert data["hidden_by_policy"] == 2
    assert "payments" not in str(data)


def test_get_status_returns_details_and_findings():
    argocd = FakeArgoCD([app("sick", sync="OutOfSync")])
    data = call(
        create_server(CONFIG, argocd=argocd), "get_application_status", {"name": "sick"}
    ).structured_content
    assert data["name"] == "sick"
    assert data["deployed_revision"] == "abc1234"
    assert data["findings"]


def test_get_status_for_disallowed_namespace_looks_like_not_found():
    argocd = FakeArgoCD([app("secret", ns="payments")])
    server = create_server(CONFIG, argocd=argocd)
    with pytest.raises(ToolError, match="not found or not in an allowed namespace"):
        call(server, "get_application_status", {"name": "secret"})


def test_get_status_missing_app():
    with pytest.raises(ToolError, match="not found"):
        call(create_server(CONFIG, argocd=FakeArgoCD()), "get_application_status", {"name": "x"})


@pytest.mark.parametrize("bad", ["../x", "A B", ""])
def test_invalid_application_names_are_rejected_before_backend_call(bad):
    argocd = FakeArgoCD()
    with pytest.raises(ToolError, match="invalid application"):
        call(create_server(CONFIG, argocd=argocd), "get_application_status", {"name": bad})
    assert argocd.calls == []
