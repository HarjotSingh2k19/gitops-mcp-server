"""Namespace health summary, built from pod and Argo CD data.

Pure functions, so the logic is testable without any backend.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from gitops_mcp.argocd.models import ApplicationInfo
from gitops_mcp.k8s.models import PodSummary
from gitops_mcp.tools.argocd import needs_attention
from gitops_mcp.tools.pods import is_unhealthy


def summarize_pods(pods: list[PodSummary]) -> dict[str, Any]:
    unhealthy = [p for p in pods if is_unhealthy(p)]
    return {
        "total": len(pods),
        "by_status": dict(sorted(Counter(p.status for p in pods).items())),
        "unhealthy": [
            {"name": p.name, "status": p.status, "ready": p.ready, "restarts": p.restarts}
            for p in unhealthy
        ],
    }


def summarize_apps(apps: list[ApplicationInfo]) -> dict[str, Any]:
    return {
        "available": True,
        "total": len(apps),
        "needs_attention": [
            {"name": a.name, "sync": a.sync_status, "health": a.health_status}
            for a in apps
            if needs_attention(a)
        ],
    }


def build_health(
    namespace: str,
    pods: list[PodSummary],
    apps: list[ApplicationInfo] | None,
    apps_error: str | None = None,
) -> dict[str, Any]:
    """Overall verdict plus per-source detail.

    `apps` is None when Argo CD could not be queried; the verdict then rests on
    pods alone and the Argo CD section says why it is missing.
    """
    pod_part = summarize_pods(pods)
    if apps is None:
        argocd_part: dict[str, Any] = {"available": False, "reason": apps_error or "unavailable"}
        argocd_problem = False
    else:
        argocd_part = summarize_apps(apps)
        argocd_problem = bool(argocd_part["needs_attention"])

    if pod_part["unhealthy"] or argocd_problem:
        status = "degraded"
    elif apps is None:
        status = "unknown" if not pods else "healthy_pods_only"
    else:
        status = "healthy"
    return {"namespace": namespace, "status": status, "pods": pod_part, "argocd": argocd_part}
