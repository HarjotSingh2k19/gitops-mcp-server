"""Runtime configuration, loaded from environment variables.

Nothing is hard-coded to a particular cluster. Every setting has a safe default,
and the write path is disabled unless explicitly enabled.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field

ENV_PREFIX = "GITOPS_MCP_"


class ConfigError(ValueError):
    """Raised when an environment variable holds an invalid value."""


def _split_csv(value: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in value.split(",") if item.strip())


def _parse_bool(name: str, value: str) -> bool:
    lowered = value.strip().lower()
    if lowered in {"1", "true", "yes", "on"}:
        return True
    if lowered in {"0", "false", "no", "off", ""}:
        return False
    raise ConfigError(f"{name} must be a boolean, got {value!r}")


def _parse_int(name: str, value: str, minimum: int) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer, got {value!r}") from exc
    if number < minimum:
        raise ConfigError(f"{name} must be >= {minimum}, got {number}")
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
        argocd_token = get("ARGOCD_TOKEN")
        audit_log = get("AUDIT_LOG")

        return cls(
            allowed_namespaces=(
                _split_csv(namespaces) if namespaces is not None else defaults.allowed_namespaces
            ),
            writes_enabled=(
                _parse_bool(ENV_PREFIX + "WRITES_ENABLED", writes)
                if writes is not None
                else defaults.writes_enabled
            ),
            max_replicas=(
                _parse_int(ENV_PREFIX + "MAX_REPLICAS", max_replicas, 1)
                if max_replicas is not None
                else defaults.max_replicas
            ),
            max_log_lines=(
                _parse_int(ENV_PREFIX + "MAX_LOG_LINES", max_logs, 1)
                if max_logs is not None
                else defaults.max_log_lines
            ),
            prometheus_url=(prom_url or defaults.prometheus_url).rstrip("/"),
            http_timeout_seconds=(
                _parse_int(ENV_PREFIX + "HTTP_TIMEOUT_SECONDS", timeout, 1)
                if timeout is not None
                else defaults.http_timeout_seconds
            ),
            argocd_url=(argocd_url or defaults.argocd_url).rstrip("/"),
            argocd_token=(argocd_token or "").strip() or None,
            audit_log=(audit_log or "").strip() or defaults.audit_log,
        )
