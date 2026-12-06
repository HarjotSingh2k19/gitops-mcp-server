import anyio
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from gitops_mcp.config import Config
from gitops_mcp.prom.models import Sample, Series
from gitops_mcp.server import create_server
from gitops_mcp.tools.anomalies import signal_queries
from tests.fakes import FakeKube, FakeProm, pod

CONFIG = Config(allowed_namespaces=("demo",))
NOISY = [10 + (0.5 if i % 2 else -0.5) for i in range(40)]


def live(*names):
    """A fake cluster where these pods currently exist."""
    return FakeKube(pods=[pod(n) for n in names])


ALL_PODS = ("hot", "calm", "crashy", "fine", "leak", "new")


def make_server(prom):
    return create_server(CONFIG, prom=prom, kube=live(*ALL_PODS))


def call(server, args):
    async def run():
        return await server.call_tool("get_anomaly_flags", args)

    return anyio.run(run)


def series(pod, values, ns="demo"):
    points = [(float(i * 60), v) for i, v in enumerate(values)]
    return Series(metric={"pod": pod, "namespace": ns}, points=points)


def test_queries_embed_namespace_and_scale_with_step():
    q = signal_queries("demo", step_seconds=60, recent_minutes=5)
    assert 'namespace="demo"' in q["cpu_cores"]
    assert "[2m]" in q["cpu_cores"]
    assert "[5m]" in q["restarts_recent"]
    assert "[10m]" in signal_queries("demo", step_seconds=300, recent_minutes=5)["cpu_cores"]


def test_flags_spiking_pod_and_ignores_steady_pod():
    prom = FakeProm(
        series_map={
            "cpu": [series("hot", NOISY + [30.0] * 5), series("calm", NOISY + [10.1] * 5)],
            "memory": [],
        }
    )
    data = call(make_server(prom), {"namespace": "demo"}).structured_content
    flagged = [(a["pod"], a["signal"], a["direction"]) for a in data["anomalies"]]
    assert flagged == [("hot", "cpu_cores", "above")]
    assert data["notes"] == []


def test_reports_recently_restarted_pods():
    prom = FakeProm(
        samples=[
            Sample({"pod": "crashy", "namespace": "demo"}, 3.0, 1.0),
            Sample({"pod": "fine", "namespace": "demo"}, 0.0, 1.0),
            Sample({"pod": "other", "namespace": "kube-system"}, 9.0, 1.0),
        ]
    )
    data = call(make_server(prom), {"namespace": "demo"}).structured_content
    assert data["restarting_pods"] == [{"pod": "crashy", "restarts": 3}]


def test_hides_series_from_other_namespaces():
    prom = FakeProm(series_map={"cpu": [series("leak", NOISY + [30.0] * 5, ns="kube-system")]})
    data = call(make_server(prom), {"namespace": "demo"}).structured_content
    assert data["anomalies"] == []


def test_notes_when_history_is_too_short():
    prom = FakeProm(series_map={"cpu": [series("new", [1.0, 2.0, 3.0])]})
    data = call(make_server(prom), {"namespace": "demo"}).structured_content
    assert data["anomalies"] == []
    assert "not enough history" in data["notes"][0]


def test_large_baseline_uses_coarser_step():
    prom = FakeProm()
    call(make_server(prom), {"namespace": "demo", "baseline_minutes": 10_080})
    steps = {c[2] for c in prom.calls if c[0] == "query_range"}
    assert steps == {1210}  # 7 days / 500 points, rounded up


@pytest.mark.parametrize(
    "args",
    [
        {"baseline_minutes": 5},
        {"baseline_minutes": 99_999},
        {"recent_minutes": 0},
        {"sigma": 0.1},
        {"sigma": 50},
    ],
)
def test_out_of_range_parameters_are_refused_without_querying(args):
    prom = FakeProm()
    with pytest.raises(ToolError, match="must be between"):
        call(make_server(prom), {"namespace": "demo", **args})
    assert prom.calls == []


def test_disallowed_namespace_never_queries_prometheus():
    prom = FakeProm()
    with pytest.raises(ToolError, match="not allowed"):
        call(make_server(prom), {"namespace": "kube-system"})
    assert prom.calls == []


def test_anomalies_on_pods_that_no_longer_exist_are_left_out_and_counted():
    prom = FakeProm(
        series_map={
            "cpu": [series("hot", NOISY + [30.0] * 5)],
            # the replaced pod's memory fell to zero as it stopped
            "memory": [series("old-replaced", NOISY + [0.0] * 5)],
        }
    )
    server = create_server(CONFIG, prom=prom, kube=live("hot"))
    data = call(server, {"namespace": "demo"}).structured_content
    assert [a["pod"] for a in data["anomalies"]] == ["hot"]
    assert "1 anomaly(ies) on pods that no longer exist were left out." in data["notes"]


def test_if_pods_cannot_be_listed_nothing_is_hidden():
    from gitops_mcp.errors import BackendError

    class Down(FakeKube):
        def list_pods(self, namespace):
            raise BackendError("Kubernetes API error 503")

    prom = FakeProm(series_map={"cpu": [series("hot", NOISY + [30.0] * 5)]})
    server = create_server(CONFIG, prom=prom, kube=Down())
    data = call(server, {"namespace": "demo"}).structured_content
    assert [a["pod"] for a in data["anomalies"]] == ["hot"]
    assert any("Could not list current pods" in n for n in data["notes"])
