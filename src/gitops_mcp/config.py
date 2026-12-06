"""Runtime configuration, loaded from environment variables.

Nothing is hard-coded to a particular cluster. Every setting has a safe default,
and the write path is disabled unless explicitly enabled.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlparse

ENV_PREFIX = "GITOPS_MCP_"


class ConfigError(ValueError):
    """Raised when an environment variable holds an invalid value."""


# A namespace is a DNS-1123 label.
_NAMESPACE_RE = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")

# Sanity ceilings. These settings are safety limits, so a typo such as an extra
# zero should fail at startup instead of silently widening the limit.
MAX_REPLICAS_CEILING = 1000
MAX_LOG_LINES_CEILING = 5000
HTTP_TIMEOUT_CEILING = 300

TRANSPORTS = ("stdio", "http")
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")
# Host header values accepted when the server listens on loopback only.
LOOPBACK_ALLOWED_HOSTS = ("127.0.0.1:*", "localhost:*", "[::1]:*")
MIN_AUTH_TOKEN_LENGTH = 16
_HOST_ENTRY_RE = re.compile(r"^[A-Za-z0-9.\-\[\]:*]+$")


def _split_csv(value: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in value.split(",") if item.strip())


def _parse_namespaces(name: str, value: str) -> tuple[str, ...]:
    """Split a comma list and reject entries that can never match a real namespace."""
    result: list[str] = []
    for item in _split_csv(value):
        if not _NAMESPACE_RE.fullmatch(item):
            raise ConfigError(
                f"{name} has an invalid namespace {item!r}. "
                "Use lowercase letters, digits and '-' (wildcards are not supported)."
            )
        if item not in result:
            result.append(item)
    return tuple(result)


def _parse_transport(value: str) -> str:
    transport = value.strip().lower()
    if transport not in TRANSPORTS:
        raise ConfigError(
            f"{ENV_PREFIX}TRANSPORT must be one of {', '.join(TRANSPORTS)}, got {value!r}"
        )
    return transport


MAX_SECRET_FILE_BYTES = 8192


def _read_secret(source: Mapping[str, str], key: str) -> str | None:
    """A secret from `GITOPS_MCP_<KEY>`, or from the file named by `GITOPS_MCP_<KEY>_FILE`.

    Files are preferred in production: environment variables show up in process
    listings and crash dumps, and mounted files are what secret stores (such as the
    Secrets Store CSI driver) deliver. Setting both is a mistake and is refused.
    """
    var = ENV_PREFIX + key
    file_var = var + "_FILE"
    value = source.get(var)
    path = (source.get(file_var) or "").strip()
    if value and path:
        raise ConfigError(f"set only one of {var} and {file_var}")
    if not path:
        return value
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_SECRET_FILE_BYTES + 1)
    except OSError as exc:
        raise ConfigError(f"cannot read {file_var} ({path!r}): {exc.strerror}") from exc
    if len(raw) > MAX_SECRET_FILE_BYTES:
        raise ConfigError(f"{file_var} ({path!r}) is larger than {MAX_SECRET_FILE_BYTES} bytes")
    text = raw.decode("utf-8", errors="replace").strip()
    if not text:
        raise ConfigError(f"{file_var} ({path!r}) is empty")
    return text


def _parse_auth_token(value: str | None) -> str | None:
    token = (value or "").strip()
    if not token:
        return None
    if len(token) < MIN_AUTH_TOKEN_LENGTH:
        raise ConfigError(
            f"{ENV_PREFIX}AUTH_TOKEN is too short: use at least {MIN_AUTH_TOKEN_LENGTH} characters"
        )
    return token


def _parse_hosts(name: str, value: str) -> tuple[str, ...]:
    """Host header allowlist entries: `name`, `name:port` or `name:*`."""
    hosts = _split_csv(value)
    for host in hosts:
        if not _HOST_ENTRY_RE.fullmatch(host):
            raise ConfigError(f"{name} has an invalid entry {host!r}")
    return hosts


def _parse_url(name: str, value: str) -> str:
    parsed = urlparse(value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ConfigError(
            f"{name} must be a full http(s) URL such as http://host:9090, got {value!r}"
        )
    return value.strip().rstrip("/")


def _parse_bool(name: str, value: str) -> bool:
    lowered = value.strip().lower()
    if lowered in {"1", "true", "yes", "on"}:
        return True
    if lowered in {"0", "false", "no", "off", ""}:
        return False
    raise ConfigError(f"{name} must be a boolean, got {value!r}")


def _parse_int(name: str, value: str, minimum: int, maximum: int | None = None) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer, got {value!r}") from exc
    if number < minimum:
        raise ConfigError(f"{name} must be >= {minimum}, got {number}")
    if maximum is not None and number > maximum:
        raise ConfigError(f"{name} must be <= {maximum}, got {number}")
    return number


@dataclass(frozen=True)
class Config:
    """Settings for the server. Build with :meth:`Config.from_env`."""

    # Namespaces the tools may touch. Empty means no namespace is allowed.
    allowed_namespaces: tuple[str, ...] = ("default",)
    # Writes (such as scaling) are refused unless this is True.
    writes_enabled: bool = False
    # Upper bound for scale_deployment.
    max_replicas: int = 5
    # Cap on log lines returned by log tools.
    max_log_lines: int = 200
    # Base URL of the Prometheus HTTP API.
    prometheus_url: str = "http://localhost:9090"
    # Timeout for calls to Prometheus (and other HTTP backends).
    http_timeout_seconds: int = 10
    # Argo CD API base URL and token. The token is a secret: it is excluded from
    # repr() so it cannot leak into logs or error messages by accident.
    argocd_url: str = "http://localhost:8081"
    argocd_token: str | None = field(default=None, repr=False)
    # Where audit events go: "stderr" (default) or a file path. Never stdout,
    # which carries the MCP protocol when running over stdio.
    audit_log: str = "stderr"
    # How clients connect: "stdio" (local client starts the process) or "http"
    # (streamable HTTP, for running in a cluster).
    transport: str = "stdio"
    http_host: str = "127.0.0.1"
    http_port: int = 8080
    # Secret the HTTP clients must present as a bearer token. Required for http.
    auth_token: str | None = field(default=None, repr=False)
    # Accepted Host header values (DNS rebinding protection). Needed when the
    # server listens on a non-loopback address.
    allowed_hosts: tuple[str, ...] = ()

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Config:
        source = os.environ if env is None else env
        defaults = cls()

        def get(key: str) -> str | None:
            return source.get(ENV_PREFIX + key)

        namespaces = get("ALLOWED_NAMESPACES")
        writes = get("WRITES_ENABLED")
        max_replicas = get("MAX_REPLICAS")
        max_logs = get("MAX_LOG_LINES")
        prom_url = get("PROMETHEUS_URL")
        timeout = get("HTTP_TIMEOUT_SECONDS")
        argocd_url = get("ARGOCD_URL")
        argocd_token = _read_secret(source, "ARGOCD_TOKEN")
        audit_log = get("AUDIT_LOG")
        transport = get("TRANSPORT")
        http_host = get("HTTP_HOST")
        http_port = get("HTTP_PORT")
        auth_token = _read_secret(source, "AUTH_TOKEN")
        allowed_hosts = get("ALLOWED_HOSTS")

        config = cls(
            allowed_namespaces=(
                _parse_namespaces(ENV_PREFIX + "ALLOWED_NAMESPACES", namespaces)
                if namespaces is not None
                else defaults.allowed_namespaces
            ),
            writes_enabled=(
                _parse_bool(ENV_PREFIX + "WRITES_ENABLED", writes)
                if writes is not None
                else defaults.writes_enabled
            ),
            max_replicas=(
                _parse_int(ENV_PREFIX + "MAX_REPLICAS", max_replicas, 1, MAX_REPLICAS_CEILING)
                if max_replicas is not None
                else defaults.max_replicas
            ),
            max_log_lines=(
                _parse_int(ENV_PREFIX + "MAX_LOG_LINES", max_logs, 1, MAX_LOG_LINES_CEILING)
                if max_logs is not None
                else defaults.max_log_lines
            ),
            prometheus_url=(
                _parse_url(ENV_PREFIX + "PROMETHEUS_URL", prom_url)
                if prom_url
                else defaults.prometheus_url
            ),
            http_timeout_seconds=(
                _parse_int(ENV_PREFIX + "HTTP_TIMEOUT_SECONDS", timeout, 1, HTTP_TIMEOUT_CEILING)
                if timeout is not None
                else defaults.http_timeout_seconds
            ),
            argocd_url=(
                _parse_url(ENV_PREFIX + "ARGOCD_URL", argocd_url)
                if argocd_url
                else defaults.argocd_url
            ),
            argocd_token=(argocd_token or "").strip() or None,
            audit_log=(audit_log or "").strip() or defaults.audit_log,
            transport=_parse_transport(transport) if transport else defaults.transport,
            http_host=(http_host or "").strip() or defaults.http_host,
            http_port=(
                _parse_int(ENV_PREFIX + "HTTP_PORT", http_port, 1, 65535)
                if http_port is not None
                else defaults.http_port
            ),
            auth_token=_parse_auth_token(auth_token),
            allowed_hosts=(
                _parse_hosts(ENV_PREFIX + "ALLOWED_HOSTS", allowed_hosts)
                if allowed_hosts
                else defaults.allowed_hosts
            ),
        )
        config.check_transport_settings()
        return config

    def check_transport_settings(self) -> None:
        """Cross-field rules for HTTP mode. Fails at startup, not at first request."""
        if self.transport != "http":
            return
        if not self.auth_token:
            raise ConfigError(
                f"{ENV_PREFIX}AUTH_TOKEN is required when {ENV_PREFIX}TRANSPORT=http "
                f"(at least {MIN_AUTH_TOKEN_LENGTH} characters)"
            )
        if self.http_host not in LOOPBACK_HOSTS and not self.allowed_hosts:
            raise ConfigError(
                f"{ENV_PREFIX}ALLOWED_HOSTS is required when listening on {self.http_host!r}. "
                "List the Host header values clients use, for example my-svc.my-ns.svc:*"
            )

    def effective_allowed_hosts(self) -> tuple[str, ...]:
        """Host header allowlist: the configured one, or loopback names by default."""
        return self.allowed_hosts or LOOPBACK_ALLOWED_HOSTS
