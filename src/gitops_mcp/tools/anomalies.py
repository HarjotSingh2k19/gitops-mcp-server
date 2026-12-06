"""Anomaly tool: flag pods whose CPU or memory left their normal range."""

from __future__ import annotations

import math
import time
from typing import Any

import anyio
from mcp.server.mcpserver import MCPServer

from gitops_mcp.errors import BackendError
from gitops_mcp.policy import PolicyError
from gitops_mcp.prom.anomaly import detect
from gitops_mcp.tools.context import ToolContext

MAX_POINTS = 500  # keep range queries small whatever the baseline length
MIN_BASELINE_POINTS = 10
MAX_FLAGS = 20


def _check_range(name: str, value: float, low: float, high: float) -> None:
    if not low <= value <= high:
        raise PolicyError(f"{name} must be between {low:g} and {high:g}, got {value:g}")


def signal_queries(namespace: str, step_seconds: int, recent_minutes: int) -> dict[str, str]:
    """PromQL for each signal. `namespace` is validated (DNS-1123) before it gets here."""
    rate_window = max(2, math.ceil(step_seconds * 2 / 60))
    return {
        "cpu_cores": (
            f"sum by (pod) (rate(container_cpu_usage_seconds_total"
            f'{{namespace="{namespace}",container!=""}}[{rate_window}m]))'
        ),
        "memory_bytes": (
            f"sum by (pod) (container_memory_working_set_bytes"
            f'{{namespace="{namespace}",container!=""}})'
        ),
        "restarts_recent": (
            f"sum by (pod) (increase(kube_pod_container_status_restarts_total"
            f'{{namespace="{namespace}"}}[{recent_minutes}m]))'
        ),
    }


def register(server: MCPServer, ctx: ToolContext) -> None:
    @server.tool()
    @ctx.guard
    async def get_anomaly_flags(
        namespace: str,
        baseline_minutes: int = 60,
        recent_minutes: int = 5,
        sigma: float = 3.0,
    ) -> dict[str, Any]:
        """Find pods whose CPU or memory is unusual compared to their own recent history.

        The last `recent_minutes` are compared with the preceding `baseline_minutes`.
        A pod is flagged when the recent average is more than `sigma` standard
        deviations from the baseline mean. Pods that restarted in the recent window
        are listed too. Needs enough history in Prometheus to build a baseline.
        """
        ns = ctx.policy.require_namespace(namespace)
        _check_range("baseline_minutes", baseline_minutes, 10, 10_080)
        _check_range("recent_minutes", recent_minutes, 1, 60)
        _check_range("sigma", sigma, 1, 10)

        baseline_s = baseline_minutes * 60
        step = max(60, math.ceil(baseline_s / MAX_POINTS))
        recent_points = max(1, recent_minutes * 60 // step)
        end = time.time()
        start = end - baseline_s - recent_minutes * 60
        queries = signal_queries(ns, step, recent_minutes)
        prom = ctx.prom()

        anomalies: list[dict[str, Any]] = []
        skipped = 0
        for signal in ("cpu_cores", "memory_bytes"):
            series_list = await anyio.to_thread.run_sync(
                prom.query_range, queries[signal], start, end, step
            )
            for series in series_list:
                if not ctx.policy.metric_visible(series.metric):
                    continue
                values = [v for _, v in series.points]
                found = detect(values, recent_points, sigma, MIN_BASELINE_POINTS)
                if found is None:
                    if len(values) - recent_points < MIN_BASELINE_POINTS:
                        skipped += 1
                    continue
                anomalies.append(
                    {"signal": signal, "pod": series.metric.get("pod", "?"), **found.to_dict()}
                )
        anomalies.sort(key=lambda a: abs(a["z_score"]), reverse=True)

        # A pod that was just replaced looks anomalous (its usage drops to zero as it
        # stops). Only report pods that still exist. If the pod list cannot be read,
        # keep everything and say so rather than hide a possible problem.
        gone = 0
        try:
            live = {p.name for p in await anyio.to_thread.run_sync(ctx.kube().list_pods, ns)}
        except BackendError:
            live = None
        if live is not None:
            kept = [a for a in anomalies if a["pod"] in live]
            gone = len(anomalies) - len(kept)
            anomalies = kept

        restart_samples = await anyio.to_thread.run_sync(prom.query, queries["restarts_recent"])
        restarting = sorted(
            {
                s.metric.get("pod", "?"): round(s.value)
                for s in restart_samples
                if s.value >= 0.5 and ctx.policy.metric_visible(s.metric)
            }.items()
        )

        notes: list[str] = []
        if live is None:
            notes.append(
                "Could not list current pods, so pods that no longer exist may be included."
            )
        if gone:
            notes.append(f"{gone} anomaly(ies) on pods that no longer exist were left out.")
        if skipped:
            notes.append(
                f"{skipped} series skipped: not enough history for a {baseline_minutes}-minute "
                "baseline. Try a smaller baseline_minutes."
            )
        return {
            "namespace": ns,
            "baseline_minutes": baseline_minutes,
            "recent_minutes": recent_minutes,
            "sigma": sigma,
            "anomalies": anomalies[:MAX_FLAGS],
            "restarting_pods": [{"pod": pod, "restarts": n} for pod, n in restarting],
            "notes": notes,
        }
