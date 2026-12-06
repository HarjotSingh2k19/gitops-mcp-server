import httpx
import pytest

from gitops_mcp.argocd.client import ArgoCDClient, to_application_info
from gitops_mcp.errors import BackendError, NotFoundError

HEALTHY_APP = {
    "metadata": {"name": "guestbook"},
    "spec": {
        "project": "default",
        "source": {
            "repoURL": "https://example/repo.git",
            "path": "guestbook",
            "targetRevision": "HEAD",
        },
        "destination": {"server": "https://kubernetes.default.svc", "namespace": "guestbook"},
    },
    "status": {
        "sync": {"status": "Synced", "revision": "abc123"},
        "health": {"status": "Healthy"},
        "operationState": {
            "phase": "Succeeded",
            "message": "successfully synced",
            "finishedAt": "2026-01-01T00:00:00Z",
        },
        "resources": [
            {"kind": "Service", "name": "ui", "status": "Synced", "health": {"status": "Healthy"}}
        ],
    },
}

BROKEN_APP = {
    "metadata": {"name": "shop"},
    "spec": {
        "project": "default",
        "sources": [
            {"repoURL": "https://example/shop.git", "path": "chart", "targetRevision": "main"}
        ],
        "destination": {"name": "in-cluster", "namespace": "shop"},
    },
    "status": {
        "sync": {"status": "OutOfSync"},
        "health": {"status": "Degraded", "message": "deployment has failed"},
        "conditions": [{"type": "ComparisonError", "message": "manifest generation failed"}],
        "resources": [
            {"kind": "Service", "name": "ok", "status": "Synced", "health": {"status": "Healthy"}},
            {
                "kind": "Deployment",
                "name": "api",
                "namespace": "shop",
                "status": "OutOfSync",
                "health": {"status": "Degraded", "message": "x" * 600},
            },
        ],
    },
}


def make_client(handler):
    http = httpx.Client(base_url="http://argocd", transport=httpx.MockTransport(handler))
    return ArgoCDClient("http://argocd", "tok", http=http)


def test_healthy_app_is_parsed_and_has_no_issues():
    info = to_application_info(HEALTHY_APP)
    assert (info.name, info.sync_status, info.health_status) == ("guestbook", "Synced", "Healthy")
    assert info.destination_namespace == "guestbook"
    assert info.repo_url == "https://example/repo.git"
    assert info.deployed_revision == "abc123"
    assert info.last_operation_phase == "Succeeded"
    assert info.resource_issues == []


def test_broken_app_reports_issues_conditions_and_clips_messages():
    info = to_application_info(BROKEN_APP)
    assert info.sync_status == "OutOfSync"
    assert info.health_status == "Degraded"
    assert info.destination_server == "in-cluster"
    assert info.path == "chart"  # taken from the first of `sources`
    assert info.conditions == ["ComparisonError: manifest generation failed"]
    assert [i.name for i in info.resource_issues] == ["api"]
    assert info.resource_issues[0].message.endswith("...")
    assert len(info.resource_issues[0].message) == 503


def test_sparse_application_does_not_crash():
    info = to_application_info({"metadata": {"name": "new"}})
    assert (info.sync_status, info.health_status) == ("Unknown", "Unknown")


def test_list_and_get_use_expected_paths():
    seen = []

    def handler(request):
        seen.append(request.url.path)
        if request.url.path == "/api/v1/applications":
            return httpx.Response(200, json={"items": [HEALTHY_APP, BROKEN_APP]})
        return httpx.Response(200, json=HEALTHY_APP)

    client = make_client(handler)
    assert [a.name for a in client.list_applications()] == ["guestbook", "shop"]
    assert client.get_application("guestbook").name == "guestbook"
    assert seen == ["/api/v1/applications", "/api/v1/applications/guestbook"]


def test_empty_item_list():
    client = make_client(lambda r: httpx.Response(200, json={"items": None}))
    assert client.list_applications() == []


def test_not_found():
    with pytest.raises(NotFoundError):
        make_client(lambda r: httpx.Response(404, json={})).get_application("x")


@pytest.mark.parametrize(
    ("status", "text"), [(401, "rejected the token"), (403, "may not exist"), (500, "HTTP 500")]
)
def test_http_errors_have_readable_messages(status, text):
    with pytest.raises(BackendError, match=text):
        make_client(lambda r: httpx.Response(status, json={})).list_applications()


def test_connection_error():
    def handler(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(BackendError, match="cannot reach Argo CD"):
        make_client(handler).list_applications()


def test_missing_token_is_reported_clearly():
    with pytest.raises(BackendError, match="GITOPS_MCP_ARGOCD_TOKEN"):
        ArgoCDClient("http://argocd", None)


def test_client_sends_json_content_type_and_bearer_token():
    client = ArgoCDClient("http://argocd", "tok")
    headers = client._http.headers
    assert headers["Authorization"] == "Bearer tok"
    assert headers["Content-Type"] == "application/json"
