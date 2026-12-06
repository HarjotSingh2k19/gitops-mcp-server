"""Plain data models returned by the Argo CD backend."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class ResourceIssue:
    """A resource of an application that is unhealthy or out of sync."""

    kind: str
    name: str
    namespace: str | None
    sync_status: str | None
    health_status: str | None
    message: str | None


@dataclass(frozen=True)
class ApplicationInfo:
    name: str
    project: str
    sync_status: str
    health_status: str
    health_message: str | None
    destination_namespace: str | None
    destination_server: str | None
    repo_url: str | None
    path: str | None
    target_revision: str | None
    deployed_revision: str | None
    last_operation_phase: str | None
    last_operation_message: str | None
    last_operation_finished_at: str | None
    conditions: list[str] = field(default_factory=list)
    resource_issues: list[ResourceIssue] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
