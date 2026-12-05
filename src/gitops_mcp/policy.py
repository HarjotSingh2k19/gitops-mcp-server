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

    def clamp_log_lines(self, requested: int) -> int:
        """Keep the log request between 1 and the configured maximum."""
        return max(1, min(requested, self._config.max_log_lines))
