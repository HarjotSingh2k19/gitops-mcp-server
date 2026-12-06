import math

import httpx
import pytest

from gitops_mcp.errors import BackendError
from gitops_mcp.prom.client import PrometheusClient


def make_client(handler):
    http = httpx.Client(base_url="http://prom", transport=httpx.MockTransport(handler))
    return PrometheusClient("http://prom", http=http)


def ok(data):
    return httpx.Response(200, json={"status": "success", "data": data})


def test_instant_vector_query():
    seen = {}

    def handler(request):
        seen["path"] = request.url.path
        seen["query"] = request.url.params["query"]
        return ok(
            {
                "resultType": "vector",
                "result": [{"metric": {"pod": "a"}, "value": [1700000000.5, "3.5"]}],
            }
        )

    samples = make_client(handler).query("up")
    assert seen == {"path": "/api/v1/query", "query": "up"}
    assert samples[0].metric == {"pod": "a"}
    assert samples[0].value == 3.5
    assert samples[0].timestamp == 1700000000.5


def test_scalar_result():
    client = make_client(lambda r: ok({"resultType": "scalar", "result": [1700000000, "2"]}))
    assert client.query("scalar(up)")[0].value == 2.0


def test_nan_values_are_parsed():
    client = make_client(
        lambda r: ok({"resultType": "vector", "result": [{"metric": {}, "value": [1, "NaN"]}]})
    )
    assert math.isnan(client.query("x")[0].value)


def test_range_query_builds_series_and_sends_params():
    seen = {}

    def handler(request):
        seen.update(request.url.params)
        return ok(
            {
                "resultType": "matrix",
                "result": [{"metric": {"pod": "a"}, "values": [[1, "1"], [61, "2"]]}],
            }
        )

    series = make_client(handler).query_range("m", 1, 61, 60)
    assert series[0].points == [(1.0, 1.0), (61.0, 2.0)]
    assert seen["step"] == "60"
    assert seen["query"] == "m"


def test_prometheus_error_body_becomes_backend_error():
    def handler(request):
        return httpx.Response(
            400, json={"status": "error", "errorType": "bad_data", "error": "parse error"}
        )

    with pytest.raises(BackendError, match="bad_data: parse error"):
        make_client(handler).query("sum(")


def test_connection_failure_becomes_backend_error():
    def handler(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(BackendError, match="cannot reach Prometheus"):
        make_client(handler).query("up")


def test_non_json_response_becomes_backend_error():
    with pytest.raises(BackendError, match="non-JSON"):
        make_client(lambda r: httpx.Response(502, text="bad gateway")).query("up")


def test_unsupported_result_type():
    client = make_client(lambda r: ok({"resultType": "string", "result": [1, "x"]}))
    with pytest.raises(BackendError, match="unsupported"):
        client.query("x")
