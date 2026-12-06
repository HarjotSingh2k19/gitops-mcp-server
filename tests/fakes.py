"""Fake Kubernetes backend shared by tool tests."""

from __future__ import annotations

from gitops_mcp.errors import NotFoundError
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
    def __init__(
        self,
        pods=None,
        logs="",
        deployment: DeploymentDetails | None = None,
        deployments=None,
    ):
        self.pods = pods or []
        self.deployments = deployments or []
        self.logs = logs
        self.deployment = deployment
        self.calls: list[tuple] = []

    def list_pods(self, namespace):
        self.calls.append(("list_pods", namespace))
        return self.pods

    def get_pod_logs(self, namespace, pod, container=None, tail_lines=100, previous=False):
        self.calls.append(("get_pod_logs", namespace, pod, container, tail_lines, previous))
        return self.logs

    def list_deployments(self, namespace):
        self.calls.append(("list_deployments", namespace))
        return self.deployments

    def scale_deployment(self, namespace, name, replicas):
        self.calls.append(("scale_deployment", namespace, name, replicas))
        if self.deployment is None:
            raise NotFoundError(f"deployment {name!r} not found")
        self.scaled_to = replicas

    def get_deployment(self, namespace, name):
        self.calls.append(("get_deployment", namespace, name))
        if self.deployment is None:
            raise NotFoundError(f"deployment {name!r} not found")
        return self.deployment


class FakeProm:
    """Fake Prometheus. `series_map` picks range results by a substring of the query."""

    def __init__(self, samples=None, series=None, series_map=None):
        self.samples = samples or []
        self.series = series or []
        self.series_map = series_map or {}
        self.calls: list[tuple] = []

    def query(self, promql):
        self.calls.append(("query", promql))
        return self.samples

    def query_range(self, promql, start, end, step_seconds):
        self.calls.append(("query_range", promql, step_seconds, end - start))
        for key, value in self.series_map.items():
            if key in promql:
                return value
        return self.series


class FakeArgoCD:
    def __init__(self, apps=None):
        self.apps = apps or []
        self.calls: list[tuple] = []

    def list_applications(self):
        self.calls.append(("list_applications",))
        return self.apps

    def get_application(self, name):
        self.calls.append(("get_application", name))
        for app in self.apps:
            if app.name == name:
                return app
        raise NotFoundError(f"application {name!r} not found")
