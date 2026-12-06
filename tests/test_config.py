import pytest

from gitops_mcp.config import Config, ConfigError


def test_defaults_are_safe():
    config = Config.from_env({})
    assert config.allowed_namespaces == ("default",)
    assert config.writes_enabled is False
    assert config.max_replicas == 5
    assert config.max_log_lines == 200


def test_reads_environment():
    config = Config.from_env(
        {
            "GITOPS_MCP_ALLOWED_NAMESPACES": "app, monitoring ,,argocd",
            "GITOPS_MCP_WRITES_ENABLED": "true",
            "GITOPS_MCP_MAX_REPLICAS": "10",
            "GITOPS_MCP_MAX_LOG_LINES": "50",
        }
    )
    assert config.allowed_namespaces == ("app", "monitoring", "argocd")
    assert config.writes_enabled is True
    assert config.max_replicas == 10
    assert config.max_log_lines == 50


def test_empty_namespace_list_allows_nothing():
    config = Config.from_env({"GITOPS_MCP_ALLOWED_NAMESPACES": ""})
    assert config.allowed_namespaces == ()


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("GITOPS_MCP_WRITES_ENABLED", "maybe"),
        ("GITOPS_MCP_MAX_REPLICAS", "many"),
        ("GITOPS_MCP_MAX_REPLICAS", "0"),
        ("GITOPS_MCP_MAX_LOG_LINES", "-3"),
    ],
)
def test_invalid_values_raise(key, value):
    with pytest.raises(ConfigError):
        Config.from_env({key: value})


def test_prometheus_settings():
    defaults = Config.from_env({})
    assert defaults.prometheus_url == "http://localhost:9090"
    assert defaults.http_timeout_seconds == 10
    config = Config.from_env(
        {
            "GITOPS_MCP_PROMETHEUS_URL": "http://prometheus-server.monitoring:80/",
            "GITOPS_MCP_HTTP_TIMEOUT_SECONDS": "3",
        }
    )
    assert config.prometheus_url == "http://prometheus-server.monitoring:80"
    assert config.http_timeout_seconds == 3


def test_invalid_timeout_raises():
    with pytest.raises(ConfigError):
        Config.from_env({"GITOPS_MCP_HTTP_TIMEOUT_SECONDS": "0"})


def test_argocd_settings_and_token_is_hidden_from_repr():
    config = Config.from_env(
        {
            "GITOPS_MCP_ARGOCD_URL": "http://argocd-server.argocd:80/",
            "GITOPS_MCP_ARGOCD_TOKEN": " s3cret-token ",
        }
    )
    assert config.argocd_url == "http://argocd-server.argocd:80"
    assert config.argocd_token == "s3cret-token"
    assert "s3cret-token" not in repr(config)
    assert Config.from_env({}).argocd_token is None
    assert Config.from_env({"GITOPS_MCP_ARGOCD_TOKEN": "  "}).argocd_token is None


def test_audit_log_destination():
    assert Config.from_env({}).audit_log == "stderr"
    assert Config.from_env({"GITOPS_MCP_AUDIT_LOG": " /var/log/mcp.jsonl "}).audit_log == (
        "/var/log/mcp.jsonl"
    )
    assert Config.from_env({"GITOPS_MCP_AUDIT_LOG": ""}).audit_log == "stderr"


@pytest.mark.parametrize(
    "bad", ["Demo", "kube system", "*", "a_b", "-x", "x-", "demo,Prod", "a" * 64]
)
def test_invalid_namespaces_fail_at_startup(bad):
    with pytest.raises(ConfigError, match="invalid namespace"):
        Config.from_env({"GITOPS_MCP_ALLOWED_NAMESPACES": bad})


def test_duplicate_namespaces_are_collapsed_in_order():
    config = Config.from_env({"GITOPS_MCP_ALLOWED_NAMESPACES": "b,a,b, a"})
    assert config.allowed_namespaces == ("b", "a")


@pytest.mark.parametrize("bad", ["localhost:9090", "ftp://host", "http://", "just-a-host", "//x"])
@pytest.mark.parametrize("key", ["GITOPS_MCP_PROMETHEUS_URL", "GITOPS_MCP_ARGOCD_URL"])
def test_urls_must_be_full_http_urls(key, bad):
    with pytest.raises(ConfigError, match="http"):
        Config.from_env({key: bad})


def test_valid_urls_are_accepted_and_trimmed():
    config = Config.from_env(
        {
            "GITOPS_MCP_PROMETHEUS_URL": " https://prom.example.com:9090/prefix/ ",
            "GITOPS_MCP_ARGOCD_URL": "http://argocd-server.argocd.svc",
        }
    )
    assert config.prometheus_url == "https://prom.example.com:9090/prefix"
    assert config.argocd_url == "http://argocd-server.argocd.svc"


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("GITOPS_MCP_MAX_REPLICAS", "1001"),
        ("GITOPS_MCP_MAX_REPLICAS", "100000"),
        ("GITOPS_MCP_MAX_LOG_LINES", "5001"),
        ("GITOPS_MCP_HTTP_TIMEOUT_SECONDS", "301"),
    ],
)
def test_safety_limits_have_a_sanity_ceiling(key, value):
    with pytest.raises(ConfigError, match="<="):
        Config.from_env({key: value})


def test_ceiling_values_themselves_are_allowed():
    config = Config.from_env(
        {
            "GITOPS_MCP_MAX_REPLICAS": "1000",
            "GITOPS_MCP_MAX_LOG_LINES": "5000",
            "GITOPS_MCP_HTTP_TIMEOUT_SECONDS": "300",
        }
    )
    assert (config.max_replicas, config.max_log_lines, config.http_timeout_seconds) == (
        1000,
        5000,
        300,
    )
