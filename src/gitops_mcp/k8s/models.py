"""Plain data models returned by the Kubernetes backend.

They hold only what an operator (or an AI) needs to diagnose a problem, so
tool output stays small and never includes secrets or full object specs.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class PodSummary:
    name: str
    namespace: str
    phase: str
    # Human-friendly state, e.g. Running, CrashLoopBackOff, ImagePullBackOff.
    status: str
    ready: str  # "1/2" style
    restarts: int
    node: str | None
    age_seconds: int | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DeploymentSummary:
    name: str
    desired_replicas: int
    ready_replicas: int


@dataclass(frozen=True)
class ContainerInfo:
    name: str
    image: str


@dataclass(frozen=True)
class DeploymentCondition:
    type: str
    status: str
    reason: str | None
    message: str | None


@dataclass(frozen=True)
class EventInfo:
    type: str
    reason: str
    message: str
    object: str
    count: int
    # Seconds since the event was last seen. Kubernetes keeps events for about an
    # hour, so an old warning may describe a problem that is already gone.
    age_seconds: int | None = None


@dataclass(frozen=True)
class DeploymentDetails:
    name: str
    namespace: str
    desired_replicas: int
    ready_replicas: int
    updated_replicas: int
    available_replicas: int
    strategy: str | None
    # True when Argo CD tracks this deployment. A manual change may be reverted
    # by Argo CD self-heal, so the source of truth is Git.
    argocd_managed: bool = False
    containers: list[ContainerInfo] = field(default_factory=list)
    conditions: list[DeploymentCondition] = field(default_factory=list)
    recent_events: list[EventInfo] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
