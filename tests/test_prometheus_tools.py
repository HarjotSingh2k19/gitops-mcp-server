import math

import anyio
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from gitops_mcp.config import Config
from gitops_mcp.errors import BackendError
from gitops_mcp.policy import Policy, PolicyError
from gitops_mcp.prom.models import Sample
from gitops_mcp.server import create_server
from gitops_mcp.tools.prometheus import MAX_SERIES, sample_to_dict
from tests.fakes import FakeProm

CONFIG = Config(allowed_namespaces=("demo",))


def call(server, name, args):
    async def run():
        return await server.call_tool(name, args)

    return anyio.run(run)


def sample(ns="demo", value=1.0, pod="a"):
    labels = {"pod": pod}
    if ns:
        labels["namespace"] = ns
    return Sample(metric=labels, value=value, timestamp=1.0)


def test_metric_visibility_rules():
    policy = Policy(CONFIG)
    assert policy.metric_visible({"namespace": "demo"})
    assert not policy.metric_visible({"namespace": "kube-system"})
    assert policy.metric_visible({"instance": "node-1"})  # no namespace label


@pytest.mark.parametrize("bad", ["", "   ", "x" * 1001])
def test_promql_validation_rejects_bad_input(bad):
    with pytest.raises(PolicyError):
        Policy.validate_promql(bad)


def test_non_finite_values_become_text():
    assert sample_to_dict(sample(value=math.nan))["value"] == "nan"
    assert sample_to_dict(sample(value=math.inf))["value"] == "inf"
    assert sample_to_dict(sample(value=2.5))["value"] == 2.5


def test_query_hides_series_from_disallowed_namespaces():
    prom = FakeProm(samples=[sample("demo"), sample("kube-system"), sample(None, pod="node")])
    data = call(
        create_server(CONFIG, prom=prom), "query_promql", {"query": "up"}
    ).structured_content
    assert data["series_returned"] == 2
    assert data["hidden_by_policy"] == 1
    assert {s["metric"]["pod"] for s in data["samples"]} == {"a", "node"}
    assert "kube-system" not in str(data)


def test_query_caps_number_of_series():
    prom = FakeProm(samples=[sample(pod=f"p{i}") for i in range(MAX_SERIES + 5)])
    data = call(
        create_server(CONFIG, prom=prom), "query_promql", {"query": "up"}
    ).structured_content
    assert data["series_returned"] == MAX_SERIES
    assert data["truncated"] is True


def test_empty_query_is_refused_before_backend_call():
    prom = FakeProm()
    with pytest.raises(ToolError, match="must not be empty"):
        call(create_server(CONFIG, prom=prom), "query_promql", {"query": " "})
    assert prom.calls == []


def test_backend_error_message_reaches_the_client():
    class Broken(FakeProm):
        def query(self, promql):
            raise BackendError("Prometheus bad_data: parse error")

    with pytest.raises(ToolError, match="parse error"):
        call(create_server(CONFIG, prom=Broken()), "query_promql", {"query": "sum("})
