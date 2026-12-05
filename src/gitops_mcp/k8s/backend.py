"""The interface the tools depend on. Tests use a fake, production uses KubeClient."""

from __future__ import annotations

from typing import Protocol

from gitops_mcp.k8s.models import DeploymentDetails, PodSummary


class KubernetesBackend(Protocol):
    def list_pods(self, namespace: str) -> list[PodSummary]: ...

    def get_pod_logs(
        self,
        namespace: str,
        pod: str,
        container: str | None = None,
        tail_lines: int = 100,
        previous: bool = False,
    ) -> str: ...

    def get_deployment(self, namespace: str, name: str) -> DeploymentDetails: ...


class NotFoundError(LookupError):
    """The requested Kubernetes object does not exist."""


class BackendError(RuntimeError):
    """The Kubernetes API call failed for a reason other than not-found."""
