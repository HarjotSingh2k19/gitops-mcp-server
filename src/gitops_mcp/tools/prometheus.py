"""Prometheus tools: run PromQL queries."""

from __future__ import annotations

import math
from typing import Any

import anyio
from mcp.server.mcpserver import MCPServer

from gitops_mcp.prom.models import Sample
from gitops_mcp.tools.context import ToolContext
from gitops_mcp.tools.errors import surface_errors

# Upper bound on series returned by one call, to protect the AI's context window.
MAX_SERIES = 50


def sample_to_dict(sample: Sample) -> dict[str, Any]:
    # NaN and Infinity are not valid JSON numbers, so they are sent as text.
    value: float | str = sample.value if math.isfinite(sample.value) else str(sample.value)
    return {"metric": sample.metric, "value": value, "timestamp": sample.timestamp}


def register(server: MCPServer, ctx: ToolContext) -> None:
    @server.tool()
    @surface_errors
    async def query_promql(query: str) -> dict[str, Any]:
        """Run an instant PromQL query and return the matching series.

        Series from namespaces that are not allowed are hidden. Results are capped
        at 50 series, so use aggregations such as `sum by (pod) (...)` for broad questions.
        Example: sum by (pod) (rate(container_cpu_usage_seconds_total{namespace="demo"}[5m]))
        """
        promql = ctx.policy.validate_promql(query)
        samples = await anyio.to_thread.run_sync(ctx.prom().query, promql)
        visible = [s for s in samples if ctx.policy.metric_visible(s.metric)]
        shown = visible[:MAX_SERIES]
        return {
            "query": promql,
            "series_returned": len(shown),
            "truncated": len(visible) > MAX_SERIES,
            "hidden_by_policy": len(samples) - len(visible),
            "samples": [sample_to_dict(s) for s in shown],
        }
