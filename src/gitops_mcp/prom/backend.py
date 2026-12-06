"""The interface the Prometheus tools depend on."""

from __future__ import annotations

from typing import Protocol

from gitops_mcp.prom.models import Sample, Series


class PrometheusBackend(Protocol):
    def query(self, promql: str) -> list[Sample]: ...

    def query_range(
        self, promql: str, start: float, end: float, step_seconds: int
    ) -> list[Series]: ...
