"""Access policy: which namespaces tools may touch and what input is acceptable.

Every tool calls the policy before talking to a backend. A denied request never
reaches the cluster.
"""

from __future__ import annotations

import re

from gitops_mcp.config import Config

# Kubernetes object names are DNS-1123 labels/subdomains.
_NAME_RE = re.compile(r"^[a-z0-9]([-a-z0-9.]{0,251}[a-z0-9])?$")


class PolicyError(PermissionError):
    """The request is not allowed by the server's policy or is malformed."""


class Policy:
    def __init__(self, config: Config) -> None:
        self._config = config

    def require_namespace(self, namespace: str) -> str:
        """Return the namespace if it is valid and allowlisted, else raise PolicyError."""
        self.validate_name(namespace, "namespace")
        if namespace not in self._config.allowed_namespaces:
            allowed = ", ".join(self._config.allowed_namespaces) or "(none)"
            raise PolicyError(f"namespace {namespace!r} is not allowed. Allowed: {allowed}")
        return namespace

    @staticmethod
    def validate_name(value: str, what: str = "name") -> str:
        """Reject anything that is not a valid Kubernetes object name."""
        if not isinstance(value, str) or not _NAME_RE.fullmatch(value):
            raise PolicyError(f"invalid {what}: {value!r}")
        return value

    def require_write_allowed(self, namespace: str, audit_healthy: bool) -> str:
        """The single gate every write action must pass. Returns the namespace.

        Refuses unless writes are switched on, the namespace is allowlisted and
        the audit log is working (an action that cannot be recorded must not run).
        """
        if not self._config.writes_enabled:
            raise PolicyError(
                "write actions are disabled on this server. "
                "Set GITOPS_MCP_WRITES_ENABLED=true to allow them."
            )
        ns = self.require_namespace(namespace)
        if not audit_healthy:
            raise PolicyError("the audit log is not writable, so write actions are refused")
        return ns

    def validate_replicas(self, replicas: int) -> int:
        """Replica count for a scale request: from 1 up to the configured maximum.

        Zero is refused on purpose: scaling to zero is an outage, not a scale.
        """
        if isinstance(replicas, bool) or not isinstance(replicas, int):
            raise PolicyError(f"replicas must be a whole number, got {replicas!r}")
        maximum = self._config.max_replicas
        if not 1 <= replicas <= maximum:
            raise PolicyError(f"replicas must be between 1 and {maximum}, got {replicas}")
        return replicas

    def metric_visible(self, labels: dict[str, str]) -> bool:
        """Whether a metric series may be shown.

        PromQL can read any namespace, and queries cannot be parsed reliably, so
        results are filtered instead: a series that carries a `namespace` label
        outside the allowlist is hidden. Series with no namespace label (for
        example node metrics) are shown.
        """
        namespace = labels.get("namespace")
        return namespace is None or namespace in self._config.allowed_namespaces

    def application_visible(self, destination_namespace: str | None) -> bool:
        """Whether an Argo CD application may be shown.

        Applications are judged by the namespace they deploy to. An application
        with no single destination namespace is hidden (fail closed).
        """
        return destination_namespace in self._config.allowed_namespaces

    @staticmethod
    def validate_promql(query: str, max_length: int = 1000) -> str:
        """Basic sanity check on a PromQL expression."""
        if not isinstance(query, str) or not query.strip():
            raise PolicyError("query must not be empty")
        if len(query) > max_length:
            raise PolicyError(f"query is too long ({len(query)} > {max_length} characters)")
        return query.strip()

    def clamp_log_lines(self, requested: int) -> int:
        """Keep the log request between 1 and the configured maximum."""
        return max(1, min(requested, self._config.max_log_lines))
