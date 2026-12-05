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
