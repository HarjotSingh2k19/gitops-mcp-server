"""The interface the tools depend on. Tests use a fake, production uses KubeClient."""

from __future__ import annotations

from typing import Protocol

from gitops_mcp.k8s.models import DeploymentDetails, DeploymentSummary, PodSummary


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

    def list_deployments(self, namespace: str) -> list[DeploymentSummary]: ...

    def scale_deployment(self, namespace: str, name: str, replicas: int) -> None: ...
