"""Namespace health summary, built from pod and Argo CD data.

Pure functions, so the logic is testable without any backend.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from gitops_mcp.argocd.models import ApplicationInfo
from gitops_mcp.k8s.models import DeploymentSummary, PodSummary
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


def summarize_deployments(deployments: list[DeploymentSummary]) -> dict[str, Any]:
    """Deployments that are short of replicas, and those scaled to zero.

    Pod checks alone miss a deployment with no pods at all: a database scaled to zero
    leaves nothing unhealthy to count, while everything that depends on it fails.
    """
    return {
        "total": len(deployments),
        "not_ready": [
            {"name": d.name, "ready": d.ready_replicas, "desired": d.desired_replicas}
            for d in deployments
            if d.desired_replicas > 0 and d.ready_replicas < d.desired_replicas
        ],
        "scaled_to_zero": [d.name for d in deployments if d.desired_replicas == 0],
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
    deployments: list[DeploymentSummary] | None = None,
) -> dict[str, Any]:
    """Overall verdict plus per-source detail.

    Status, most severe first:
    - degraded: an unhealthy pod, a deployment short of ready replicas, or an Argo CD
      application that is out of sync or not healthy
    - attention: nothing is failing, but a deployment is scaled to zero (that can be
      intentional, so it is not called broken, but it is not called healthy either)
    - healthy / healthy_pods_only (Argo CD unavailable) / unknown (no pods, no Argo CD)

    `apps` is None when Argo CD could not be queried.
    """
    pod_part = summarize_pods(pods)
    dep_part = summarize_deployments(deployments or [])
    if apps is None:
        argocd_part: dict[str, Any] = {"available": False, "reason": apps_error or "unavailable"}
        argocd_problem = False
    else:
        argocd_part = summarize_apps(apps)
        argocd_problem = bool(argocd_part["needs_attention"])

    if pod_part["unhealthy"] or dep_part["not_ready"] or argocd_problem:
        status = "degraded"
    elif dep_part["scaled_to_zero"]:
        status = "attention"
    elif apps is None:
        status = "unknown" if not pods else "healthy_pods_only"
    else:
        status = "healthy"
    return {
        "namespace": namespace,
        "status": status,
        "pods": pod_part,
        "deployments": dep_part,
        "argocd": argocd_part,
    }
