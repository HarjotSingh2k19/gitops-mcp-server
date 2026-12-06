"""Prometheus HTTP API client (read-only: only the query endpoints are used)."""

from __future__ import annotations

from typing import Any

import httpx

from gitops_mcp.errors import BackendError
from gitops_mcp.prom.models import Sample, Series


def _number(raw: Any) -> float:
    try:
        return float(raw)
    except (TypeError, ValueError) as exc:
        raise BackendError(f"Prometheus returned a non-numeric value: {raw!r}") from exc


class PrometheusClient:
    def __init__(
        self, base_url: str, timeout_seconds: int = 10, http: httpx.Client | None = None
    ) -> None:
        self._http = http or httpx.Client(base_url=base_url, timeout=timeout_seconds)

    def _get(self, path: str, params: dict[str, Any]) -> Any:
        try:
            response = self._http.get(path, params=params)
        except httpx.HTTPError as exc:
            raise BackendError(f"cannot reach Prometheus: {exc}") from exc
        try:
            body = response.json()
        except ValueError as exc:
            raise BackendError(
                f"Prometheus returned a non-JSON response (HTTP {response.status_code})"
            ) from exc
        if body.get("status") != "success":
            kind = body.get("errorType", "error")
            raise BackendError(f"Prometheus {kind}: {body.get('error', 'unknown error')}")
        return body["data"]

    def query(self, promql: str) -> list[Sample]:
        data = self._get("/api/v1/query", {"query": promql})
        kind = data.get("resultType")
        if kind == "scalar":
            ts, raw = data["result"]
            return [Sample(metric={}, value=_number(raw), timestamp=float(ts))]
        if kind != "vector":
            raise BackendError(f"unsupported Prometheus result type: {kind!r}")
        return [
            Sample(
                metric=item["metric"],
                value=_number(item["value"][1]),
                timestamp=float(item["value"][0]),
            )
            for item in data["result"]
        ]

    def query_range(self, promql: str, start: float, end: float, step_seconds: int) -> list[Series]:
        data = self._get(
            "/api/v1/query_range",
            {"query": promql, "start": start, "end": end, "step": step_seconds},
        )
        if data.get("resultType") != "matrix":
            raise BackendError(f"unsupported Prometheus result type: {data.get('resultType')!r}")
        return [
            Series(
                metric=item["metric"],
                points=[(float(ts), _number(v)) for ts, v in item["values"]],
            )
            for item in data["result"]
        ]
