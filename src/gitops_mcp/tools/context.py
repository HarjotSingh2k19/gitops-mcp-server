"""Shared dependencies handed to every tool module."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from gitops_mcp.config import Config
from gitops_mcp.k8s.backend import KubernetesBackend
from gitops_mcp.policy import Policy


@dataclass(frozen=True)
class ToolContext:
    config: Config
    policy: Policy
    # Called on first use, so the server starts even when no cluster is reachable.
    kube: Callable[[], KubernetesBackend]
