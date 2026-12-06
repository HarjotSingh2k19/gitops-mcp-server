import json
from datetime import UTC, datetime, timedelta

import pytest
from kubernetes import client
from kubernetes.client.exceptions import ApiException

from gitops_mcp.errors import BackendError, NotFoundError
from gitops_mcp.k8s.client import (
    KubeClient,
    _events_for,
    pod_status,
    to_deployment_details,
    to_pod_summary,
)

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def make_pod(name="p", waiting=None, terminated=None, ready=True, restarts=0, phase="Running"):
    state = client.V1ContainerState(
        waiting=client.V1ContainerStateWaiting(reason=waiting) if waiting else None,
        terminated=terminated,
    )
    return client.V1Pod(
        metadata=client.V1ObjectMeta(
            name=name, namespace="demo", creation_timestamp=NOW - timedelta(seconds=90)
        ),
        spec=client.V1PodSpec(containers=[client.V1Container(name="c")], node_name="n1"),
        status=client.V1PodStatus(
            phase=phase,
            container_statuses=[
                client.V1ContainerStatus(
                    name="c",
                    image="img",
                    image_id="",
                    ready=ready,
                    restart_count=restarts,
                    state=state,
                )
            ],
        ),
    )


def test_pod_status_prefers_waiting_reason():
    assert pod_status(make_pod(waiting="CrashLoopBackOff", ready=False)) == "CrashLoopBackOff"


def test_pod_status_reports_failed_termination_reason():
    term = client.V1ContainerStateTerminated(exit_code=137, reason="OOMKilled")
    assert pod_status(make_pod(terminated=term, ready=False)) == "OOMKilled"


def test_pod_status_falls_back_to_phase():
    assert pod_status(make_pod()) == "Running"


def test_pod_status_terminating():
    pod = make_pod()
    pod.metadata.deletion_timestamp = NOW
    assert pod_status(pod) == "Terminating"


def test_to_pod_summary():
    summary = to_pod_summary(make_pod(waiting="ErrImagePull", ready=False, restarts=3), now=NOW)
    assert summary.status == "ErrImagePull"
    assert summary.ready == "0/1"
    assert summary.restarts == 3
    assert summary.node == "n1"
    assert summary.age_seconds == 90


def make_deployment():
    return client.V1Deployment(
        metadata=client.V1ObjectMeta(name="web", namespace="demo"),
        spec=client.V1DeploymentSpec(
            replicas=3,
            selector=client.V1LabelSelector(match_labels={"app": "web"}),
            strategy=client.V1DeploymentStrategy(type="RollingUpdate"),
            template=client.V1PodTemplateSpec(
                spec=client.V1PodSpec(containers=[client.V1Container(name="web", image="nginx:1")])
            ),
        ),
        status=client.V1DeploymentStatus(
            ready_replicas=1,
            updated_replicas=3,
            conditions=[
                client.V1DeploymentCondition(
                    type="Available", status="False", reason="MinimumReplicasUnavailable"
                )
            ],
        ),
    )


def test_to_deployment_details():
    details = to_deployment_details(make_deployment())
    assert details.desired_replicas == 3
    assert details.ready_replicas == 1
    assert details.available_replicas == 0
    assert details.strategy == "RollingUpdate"
    assert details.containers[0].image == "nginx:1"
    assert details.conditions[0].reason == "MinimumReplicasUnavailable"


def make_event(obj_name, kind="Pod", minutes=0, etype="Warning", reason="Failed"):
    return client.CoreV1Event(
        metadata=client.V1ObjectMeta(name=f"e-{obj_name}-{minutes}", namespace="demo"),
        involved_object=client.V1ObjectReference(kind=kind, name=obj_name),
        type=etype,
        reason=reason,
        message=" boom ",
        count=2,
        last_timestamp=NOW + timedelta(minutes=minutes),
    )


def test_events_filtered_by_name_prefix_and_sorted_newest_first():
    events = [
        make_event("web-abc-1", minutes=1),
        make_event("web", kind="Deployment", minutes=5),
        make_event("webserver-xyz", minutes=9),  # different deployment, must be excluded
        make_event("other-1", minutes=9),
    ]
    result = _events_for("web", events, now=NOW + timedelta(minutes=10))
    assert [e.object for e in result] == ["Deployment/web", "Pod/web-abc-1"]
    assert [e.age_seconds for e in result] == [300, 540]
    assert result[0].message == "boom"
    assert result[0].count == 2


class FakeCore:
    def __init__(self, error=None):
        self.error = error

    def list_namespaced_pod(self, namespace):
        if self.error:
            raise self.error
        return client.V1PodList(items=[make_pod("a"), make_pod("b")])

    def read_namespaced_pod_log(self, pod, namespace, **kwargs):
        if self.error:
            raise self.error
        self.last_kwargs = kwargs
        return "line1\nline2"

    def list_namespaced_event(self, namespace):
        return client.CoreV1EventList(items=[make_event("web-1", minutes=1)])


class FakeApps:
    def __init__(self, error=None):
        self.error = error
        self.patched = None

    def read_namespaced_deployment(self, name, namespace):
        return make_deployment()

    def list_namespaced_deployment(self, namespace):
        db = make_deployment()
        db.metadata.name = "db"
        db.spec.replicas = 0
        db.status.ready_replicas = None
        return client.V1DeploymentList(items=[make_deployment(), db])

    def patch_namespaced_deployment_scale(self, name, namespace, body):
        if self.error:
            raise self.error
        self.patched = (name, namespace, body)


def test_kube_client_lists_pods():
    kube = KubeClient(core=FakeCore(), apps=FakeApps())
    assert [p.name for p in kube.list_pods("demo")] == ["a", "b"]


def test_kube_client_passes_log_options():
    core = FakeCore()
    kube = KubeClient(core=core, apps=FakeApps())
    out = kube.get_pod_logs("demo", "a", container="c", tail_lines=5, previous=True)
    assert out == "line1\nline2"
    assert core.last_kwargs == {"tail_lines": 5, "previous": True, "container": "c"}


def test_kube_client_get_deployment_includes_events():
    kube = KubeClient(core=FakeCore(), apps=FakeApps())
    details = kube.get_deployment("demo", "web")
    assert details.recent_events[0].object == "Pod/web-1"


def test_not_found_maps_to_not_found_error():
    kube = KubeClient(core=FakeCore(error=ApiException(status=404)), apps=FakeApps())
    with pytest.raises(NotFoundError):
        kube.list_pods("nope")


def test_other_api_errors_map_to_backend_error():
    forbidden = ApiException(status=403, reason="Forbidden")
    kube = KubeClient(core=FakeCore(error=forbidden), apps=FakeApps())
    with pytest.raises(BackendError, match="403"):
        kube.list_pods("demo")


def test_scale_deployment_patches_the_scale_subresource():
    apps = FakeApps()
    KubeClient(core=FakeCore(), apps=apps).scale_deployment("demo", "web", 4)
    assert apps.patched == ("web", "demo", {"spec": {"replicas": 4}})


def test_scale_forbidden_maps_to_backend_error():
    apps = FakeApps(error=ApiException(status=403, reason="Forbidden"))
    with pytest.raises(BackendError, match="403"):
        KubeClient(core=FakeCore(), apps=apps).scale_deployment("demo", "web", 4)


def test_scale_missing_deployment_maps_to_not_found():
    apps = FakeApps(error=ApiException(status=404))
    with pytest.raises(NotFoundError):
        KubeClient(core=FakeCore(), apps=apps).scale_deployment("demo", "web", 4)


def test_argocd_managed_detection():
    plain = make_deployment()
    assert to_deployment_details(plain).argocd_managed is False

    tracked = make_deployment()
    tracked.metadata.annotations = {"argocd.argoproj.io/tracking-id": "app:apps/Deployment:x/web"}
    assert to_deployment_details(tracked).argocd_managed is True

    labelled = make_deployment()
    labelled.metadata.labels = {"app.kubernetes.io/instance": "guestbook"}
    assert to_deployment_details(labelled).argocd_managed is True


def api_error(status, message=None, reason="Bad Request"):
    body = json.dumps({"kind": "Status", "message": message}) if message else None
    return _exc(status, reason, body)


def _exc(status, reason, body):
    exc = ApiException(status=status, reason=reason)
    exc.body = body
    return exc


def test_api_error_message_is_passed_to_the_caller():
    msg = "a container name must be specified for pod web-1, choose one of: [app sidecar]"
    kube = KubeClient(core=FakeCore(error=api_error(400, msg)), apps=FakeApps())
    with pytest.raises(BackendError) as info:
        kube.get_pod_logs("demo", "web-1")
    assert "choose one of: [app sidecar]" in str(info.value)
    assert "Bad Request" not in str(info.value)


def test_forbidden_error_names_the_missing_permission():
    msg = 'pods is forbidden: User "system:serviceaccount:mcp:mcp" cannot list resource "pods"'
    kube = KubeClient(core=FakeCore(error=api_error(403, msg, "Forbidden")), apps=FakeApps())
    with pytest.raises(BackendError, match='cannot list resource "pods"'):
        kube.list_pods("demo")


@pytest.mark.parametrize("body", [None, "", "not json", '{"no_message": 1}', '{"message": ""}'])
def test_falls_back_to_the_reason_when_the_body_has_no_message(body):
    error = _exc(500, "Internal Server Error", body)
    kube = KubeClient(core=FakeCore(error=error), apps=FakeApps())
    with pytest.raises(BackendError, match="Internal Server Error"):
        kube.list_pods("demo")


def test_very_long_api_messages_are_clipped():
    kube = KubeClient(core=FakeCore(error=api_error(400, "x" * 5000)), apps=FakeApps())
    with pytest.raises(BackendError) as info:
        kube.list_pods("demo")
    assert len(str(info.value)) < 450


def test_list_deployments_reports_desired_and_ready():
    result = KubeClient(core=FakeCore(), apps=FakeApps()).list_deployments("demo")
    assert [(d.name, d.desired_replicas, d.ready_replicas) for d in result] == [
        ("web", 3, 1),
        ("db", 0, 0),
    ]
