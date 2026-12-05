"""Fake Kubernetes backend shared by tool tests."""

from __future__ import annotations

from gitops_mcp.k8s.backend import NotFoundError
from gitops_mcp.k8s.models import DeploymentDetails, PodSummary


def pod(name, status="Running", ready="1/1", restarts=0, namespace="demo"):
    return PodSummary(
        name=name,
        namespace=namespace,
        phase="Running",
        status=status,
        ready=ready,
        restarts=restarts,
        node="n1",
        age_seconds=60,
    )


class FakeKube:
    def __init__(self, pods=None, logs="", deployment: DeploymentDetails | None = None):
        self.pods = pods or []
        self.logs = logs
        self.deployment = deployment
        self.calls: list[tuple] = []

    def list_pods(self, namespace):
        self.calls.append(("list_pods", namespace))
        return self.pods

    def get_pod_logs(self, namespace, pod, container=None, tail_lines=100, previous=False):
        self.calls.append(("get_pod_logs", namespace, pod, container, tail_lines, previous))
        return self.logs

    def get_deployment(self, namespace, name):
        self.calls.append(("get_deployment", namespace, name))
        if self.deployment is None:
            raise NotFoundError(f"deployment {name!r} not found")
        return self.deployment
