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


TOKEN = "a-long-enough-secret-token"


def http_env(**extra):
    env = {"GITOPS_MCP_TRANSPORT": "http", "GITOPS_MCP_AUTH_TOKEN": TOKEN}
    env.update(extra)
    return env


def test_transport_defaults_to_stdio_on_loopback():
    config = Config.from_env({})
    assert (config.transport, config.http_host, config.http_port) == ("stdio", "127.0.0.1", 8080)
    assert config.auth_token is None
    assert config.allowed_hosts == ()


def test_http_mode_reads_settings():
    config = Config.from_env(
        http_env(
            GITOPS_MCP_HTTP_HOST="0.0.0.0",
            GITOPS_MCP_HTTP_PORT="9000",
            GITOPS_MCP_ALLOWED_HOSTS="gitops-mcp.mcp.svc:*, localhost:*",
        )
    )
    assert config.transport == "http"
    assert (config.http_host, config.http_port) == ("0.0.0.0", 9000)
    assert config.auth_token == TOKEN
    assert config.allowed_hosts == ("gitops-mcp.mcp.svc:*", "localhost:*")
    assert config.effective_allowed_hosts() == config.allowed_hosts


def test_loopback_http_gets_default_host_allowlist():
    config = Config.from_env(http_env())
    assert "localhost:*" in config.effective_allowed_hosts()
    assert "127.0.0.1:*" in config.effective_allowed_hosts()


def test_http_mode_requires_a_token():
    with pytest.raises(ConfigError, match="AUTH_TOKEN is required"):
        Config.from_env({"GITOPS_MCP_TRANSPORT": "http"})


def test_short_token_is_rejected_in_any_mode():
    with pytest.raises(ConfigError, match="too short"):
        Config.from_env({"GITOPS_MCP_AUTH_TOKEN": "short"})


def test_non_loopback_listen_address_requires_allowed_hosts():
    with pytest.raises(ConfigError, match="ALLOWED_HOSTS is required"):
        Config.from_env(http_env(GITOPS_MCP_HTTP_HOST="0.0.0.0"))


@pytest.mark.parametrize("bad", ["", "grpc", "HTTP2", "sse"])
def test_unknown_transport_is_rejected(bad):
    if bad == "":
        assert Config.from_env({"GITOPS_MCP_TRANSPORT": bad}).transport == "stdio"
        return
    with pytest.raises(ConfigError, match="TRANSPORT must be one of"):
        Config.from_env({"GITOPS_MCP_TRANSPORT": bad})


@pytest.mark.parametrize("port", ["0", "65536", "-1", "http"])
def test_invalid_port_is_rejected(port):
    with pytest.raises(ConfigError):
        Config.from_env(http_env(GITOPS_MCP_HTTP_PORT=port))


@pytest.mark.parametrize("bad", ["a b", "host/path", "x;y", "http://host"])
def test_invalid_allowed_host_entries_are_rejected(bad):
    env = http_env(GITOPS_MCP_HTTP_HOST="0.0.0.0", GITOPS_MCP_ALLOWED_HOSTS=bad)
    with pytest.raises(ConfigError, match="invalid entry"):
        Config.from_env(env)


def test_auth_token_is_hidden_from_repr():
    assert TOKEN not in repr(Config.from_env(http_env()))


def write_secret(tmp_path, text, name="secret"):
    path = tmp_path / name
    path.write_text(text)
    return str(path)


def test_tokens_can_be_read_from_files_and_are_stripped(tmp_path):
    config = Config.from_env(
        {
            "GITOPS_MCP_TRANSPORT": "http",
            "GITOPS_MCP_AUTH_TOKEN_FILE": write_secret(tmp_path, TOKEN + "\n", "auth"),
            "GITOPS_MCP_ARGOCD_TOKEN_FILE": write_secret(tmp_path, "argo-token-value\n\n", "argo"),
        }
    )
    assert config.auth_token == TOKEN
    assert config.argocd_token == "argo-token-value"
    assert TOKEN not in repr(config)


def test_variable_and_file_together_are_refused(tmp_path):
    env = {
        "GITOPS_MCP_AUTH_TOKEN": TOKEN,
        "GITOPS_MCP_AUTH_TOKEN_FILE": write_secret(tmp_path, TOKEN),
    }
    with pytest.raises(ConfigError, match="only one of GITOPS_MCP_AUTH_TOKEN and"):
        Config.from_env(env)


def test_missing_secret_file_is_a_clear_error_that_names_the_path(tmp_path):
    missing = str(tmp_path / "nope")
    with pytest.raises(ConfigError, match="cannot read GITOPS_MCP_AUTH_TOKEN_FILE") as info:
        Config.from_env({"GITOPS_MCP_AUTH_TOKEN_FILE": missing})
    assert missing in str(info.value)


def test_empty_secret_file_is_refused(tmp_path):
    with pytest.raises(ConfigError, match="is empty"):
        Config.from_env({"GITOPS_MCP_ARGOCD_TOKEN_FILE": write_secret(tmp_path, " \n")})


def test_oversized_secret_file_is_refused(tmp_path):
    with pytest.raises(ConfigError, match="larger than"):
        Config.from_env({"GITOPS_MCP_ARGOCD_TOKEN_FILE": write_secret(tmp_path, "x" * 9000)})


def test_secret_file_content_is_never_in_error_messages(tmp_path):
    secret = "short"  # fails the minimum-length rule
    with pytest.raises(ConfigError) as info:
        Config.from_env({"GITOPS_MCP_AUTH_TOKEN_FILE": write_secret(tmp_path, secret)})
    assert "too short" in str(info.value)
    assert secret not in str(info.value).replace("too short", "")


def test_http_mode_accepts_a_token_from_a_file(tmp_path):
    config = Config.from_env(
        {
            "GITOPS_MCP_TRANSPORT": "http",
            "GITOPS_MCP_AUTH_TOKEN_FILE": write_secret(tmp_path, TOKEN),
        }
    )
    assert config.transport == "http"
