"""Real Kubernetes backend built on the official Python client.

Conversion helpers are module-level functions so they can be tested with
plain client model objects, without a cluster.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException

from gitops_mcp.errors import BackendError, NotFoundError
from gitops_mcp.k8s.models import (
    ContainerInfo,
    DeploymentCondition,
    DeploymentDetails,
    DeploymentSummary,
    EventInfo,
    PodSummary,
)

MAX_EVENTS = 10
# Argo CD marks the objects it manages with one of these (depends on tracking method).
ARGOCD_TRACKING_ANNOTATION = "argocd.argoproj.io/tracking-id"
ARGOCD_INSTANCE_LABEL = "app.kubernetes.io/instance"


def is_argocd_managed(dep: client.V1Deployment) -> bool:
    annotations = dep.metadata.annotations or {}
    labels = dep.metadata.labels or {}
    return ARGOCD_TRACKING_ANNOTATION in annotations or ARGOCD_INSTANCE_LABEL in labels


def load_kube_config() -> None:
    """Use in-cluster credentials when running in a pod, otherwise the local kubeconfig."""
    if os.environ.get("KUBERNETES_SERVICE_HOST"):
        config.load_incluster_config()
    else:
        config.load_kube_config()


def _age_seconds(created: datetime | None, now: datetime | None = None) -> int | None:
    if created is None:
        return None
    now = now or datetime.now(UTC)
    return max(0, int((now - created).total_seconds()))


def pod_status(pod: client.V1Pod) -> str:
    """Return the most useful single-word status for a pod.

    Container waiting/terminated reasons (CrashLoopBackOff, ErrImagePull,
    OOMKilled) say far more than the pod phase, so they win when present.
    """
    if pod.metadata and pod.metadata.deletion_timestamp:
        return "Terminating"
    status = pod.status
    if status is None:
        return "Unknown"
    for cs in (status.init_container_statuses or []) + (status.container_statuses or []):
        state = cs.state
        if state is None:
            continue
        if state.waiting and state.waiting.reason:
            return state.waiting.reason
        if state.terminated and state.terminated.reason and state.terminated.exit_code != 0:
            return state.terminated.reason
    return status.reason or status.phase or "Unknown"


def to_pod_summary(pod: client.V1Pod, now: datetime | None = None) -> PodSummary:
    statuses = pod.status.container_statuses or [] if pod.status else []
    total = len(pod.spec.containers) if pod.spec and pod.spec.containers else len(statuses)
    ready = sum(1 for cs in statuses if cs.ready)
    return PodSummary(
        name=pod.metadata.name,
        namespace=pod.metadata.namespace,
        phase=(pod.status.phase if pod.status else None) or "Unknown",
        status=pod_status(pod),
        ready=f"{ready}/{total}",
        restarts=sum(cs.restart_count or 0 for cs in statuses),
        node=pod.spec.node_name if pod.spec else None,
        age_seconds=_age_seconds(pod.metadata.creation_timestamp, now),
    )


def to_deployment_details(
    dep: client.V1Deployment, events: list[EventInfo] | None = None
) -> DeploymentDetails:
    spec, status = dep.spec, dep.status
    containers = [
        ContainerInfo(name=c.name, image=c.image) for c in (spec.template.spec.containers or [])
    ]
    conditions = [
        DeploymentCondition(type=c.type, status=c.status, reason=c.reason, message=c.message)
        for c in (status.conditions or [])
    ]
    return DeploymentDetails(
        name=dep.metadata.name,
        namespace=dep.metadata.namespace,
        desired_replicas=spec.replicas if spec.replicas is not None else 1,
        ready_replicas=status.ready_replicas or 0,
        updated_replicas=status.updated_replicas or 0,
        available_replicas=status.available_replicas or 0,
        strategy=spec.strategy.type if spec.strategy else None,
        argocd_managed=is_argocd_managed(dep),
        containers=containers,
        conditions=conditions,
        recent_events=events or [],
    )


def _api_message(exc: ApiException) -> str | None:
    """The human-readable message Kubernetes put in the error body, if there is one.

    It is what makes errors actionable: "a container name must be specified ...
    choose one of: [a b]" or 'User "x" cannot list resource "pods" ...'.
    """
    try:
        message = json.loads(exc.body or "")["message"]
    except (ValueError, TypeError, KeyError):
        return None
    if not isinstance(message, str) or not message.strip():
        return None
    return message.strip()[:300]


def _wrap(exc: ApiException, what: str) -> Exception:
    detail = _api_message(exc)
    if exc.status == 404:
        return NotFoundError(f"{what} not found")
    suffix = detail or exc.reason
    return BackendError(f"Kubernetes API error {exc.status} for {what}: {suffix}")


class KubeClient:
    """KubernetesBackend implementation."""

    def __init__(
        self,
        core: client.CoreV1Api | None = None,
        apps: client.AppsV1Api | None = None,
    ) -> None:
        if core is None or apps is None:
            load_kube_config()
        self._core = core or client.CoreV1Api()
        self._apps = apps or client.AppsV1Api()

    def list_pods(self, namespace: str) -> list[PodSummary]:
        try:
            pods = self._core.list_namespaced_pod(namespace)
        except ApiException as exc:
            raise _wrap(exc, f"pods in namespace {namespace!r}") from exc
        return [to_pod_summary(p) for p in pods.items]

    def get_pod_logs(
        self,
        namespace: str,
        pod: str,
        container: str | None = None,
        tail_lines: int = 100,
        previous: bool = False,
    ) -> str:
        kwargs: dict[str, object] = {"tail_lines": tail_lines, "previous": previous}
        if container:
            kwargs["container"] = container
        try:
            return self._core.read_namespaced_pod_log(pod, namespace, **kwargs)
        except ApiException as exc:
            raise _wrap(exc, f"logs for pod {pod!r}") from exc

    def get_deployment(self, namespace: str, name: str) -> DeploymentDetails:
        try:
            dep = self._apps.read_namespaced_deployment(name, namespace)
            raw_events = self._core.list_namespaced_event(namespace)
        except ApiException as exc:
            raise _wrap(exc, f"deployment {name!r}") from exc
        events = _events_for(name, raw_events.items)
        return to_deployment_details(dep, events)

    def list_deployments(self, namespace: str) -> list[DeploymentSummary]:
        try:
            deployments = self._apps.list_namespaced_deployment(namespace)
        except ApiException as exc:
            raise _wrap(exc, f"deployments in namespace {namespace!r}") from exc
        return [
            DeploymentSummary(
                name=d.metadata.name,
                desired_replicas=d.spec.replicas if d.spec.replicas is not None else 1,
                ready_replicas=(d.status.ready_replicas or 0) if d.status else 0,
            )
            for d in deployments.items
        ]

    def scale_deployment(self, namespace: str, name: str, replicas: int) -> None:
        """Set the replica count through the scale subresource (needs deployments/scale)."""
        try:
            self._apps.patch_namespaced_deployment_scale(
                name, namespace, {"spec": {"replicas": replicas}}
            )
        except ApiException as exc:
            raise _wrap(exc, f"scaling deployment {name!r}") from exc


def _events_for(
    deployment: str, events: list[client.CoreV1Event], now: datetime | None = None
) -> list[EventInfo]:
    """Events about the deployment, its ReplicaSets or its pods (all share the name prefix)."""
    prefix = deployment + "-"
    matching = [
        e
        for e in events
        if e.involved_object
        and e.involved_object.name
        and (e.involved_object.name == deployment or e.involved_object.name.startswith(prefix))
    ]

    def last_seen(e: client.CoreV1Event) -> datetime | None:
        return e.last_timestamp or e.event_time or e.metadata.creation_timestamp

    matching.sort(key=lambda e: last_seen(e) or datetime.min.replace(tzinfo=UTC), reverse=True)
    return [
        EventInfo(
            type=e.type or "Normal",
            reason=e.reason or "",
            message=(e.message or "").strip(),
            object=f"{e.involved_object.kind}/{e.involved_object.name}",
            count=e.count or 1,
            age_seconds=_age_seconds(last_seen(e), now),
        )
        for e in matching[:MAX_EVENTS]
    ]
