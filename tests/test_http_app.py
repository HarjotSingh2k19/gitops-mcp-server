import json

import pytest
from starlette.testclient import TestClient

from gitops_mcp.audit import AuditLog
from gitops_mcp.config import Config
from gitops_mcp.http_app import BearerAuthMiddleware, build_http_app
from gitops_mcp.server import create_server

TOKEN = "a-long-enough-secret-token"
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}
HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
}


@pytest.fixture
def app_and_log():
    lines: list[str] = []
    audit = AuditLog(sink=lines.append, session_id="t")
    config = Config(transport="http", auth_token=TOKEN)
    server = create_server(config, audit=audit)
    return build_http_app(server, config, audit), lines


@pytest.fixture
def client(app_and_log):
    app, _ = app_and_log
    with TestClient(app, base_url="http://localhost:8080") as c:
        yield c


def auth(token=TOKEN):
    return {**HEADERS, "Authorization": f"Bearer {token}"}


def test_health_endpoint_needs_no_token_and_reveals_nothing(client):
    response = client.get("/healthz")
    assert (response.status_code, response.text) == (200, "ok")


def test_mcp_endpoint_without_token_is_rejected(client):
    response = client.post("/mcp", json=INIT, headers=HEADERS)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json() == {"error": "unauthorized"}


@pytest.mark.parametrize("header", ["Bearer wrong-token-value-here", "Basic abc", "Bearer", "x"])
def test_wrong_or_malformed_credentials_are_rejected(client, header):
    response = client.post("/mcp", json=INIT, headers={**HEADERS, "Authorization": header})
    assert response.status_code == 401


def test_correct_token_reaches_the_mcp_endpoint(client):
    response = client.post("/mcp", json=INIT, headers=auth())
    assert response.status_code == 200
    assert "gitops-mcp-server" in response.text


def test_token_check_is_case_insensitive_for_the_scheme_only(client):
    ok = client.post("/mcp", json=INIT, headers={**HEADERS, "Authorization": f"bearer {TOKEN}"})
    bad = client.post("/mcp", json=INIT, headers=auth(TOKEN.upper()))
    assert ok.status_code == 200
    assert bad.status_code == 401


def test_unexpected_host_header_is_refused_after_authentication(client):
    headers = {**auth(), "Host": "evil.example.com"}
    assert client.post("/mcp", json=INIT, headers=headers).status_code == 421


def test_cross_origin_requests_are_refused(client):
    headers = {**auth(), "Origin": "http://evil.example.com"}
    assert client.post("/mcp", json=INIT, headers=headers).status_code == 403


def test_failures_are_audited_without_the_credential(app_and_log):
    app, lines = app_and_log
    with TestClient(app, base_url="http://localhost:8080") as c:
        c.post("/mcp", json=INIT, headers=HEADERS)
        c.post("/mcp", json=INIT, headers=auth("guess-guess-guess-guess"))
        c.post("/mcp", json=INIT, headers=auth())  # success is not an auth failure
    events = [json.loads(line) for line in lines]
    failures = [e for e in events if e["event"] == "auth_failure"]
    assert [f["reason"] for f in failures] == ["missing", "invalid"]
    assert all(f["path"] == "/mcp" for f in failures)
    assert "guess-guess" not in "".join(lines)
    assert TOKEN not in "".join(lines)


def test_lifespan_events_pass_through_the_middleware():
    calls = []

    async def inner(scope, receive, send):
        calls.append(scope["type"])

    middleware = BearerAuthMiddleware(inner, TOKEN, AuditLog(sink=lambda line: None))

    import anyio

    anyio.run(middleware, {"type": "lifespan"}, None, None)
    assert calls == ["lifespan"]


def test_building_the_app_without_a_token_is_an_error():
    config = Config()
    server = create_server(config, audit=AuditLog(sink=lambda line: None))
    with pytest.raises(ValueError, match="auth token"):
        build_http_app(server, config, AuditLog(sink=lambda line: None))
