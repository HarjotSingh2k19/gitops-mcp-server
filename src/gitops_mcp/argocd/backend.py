"""The interface the Argo CD tools depend on."""

from __future__ import annotations

from typing import Protocol

from gitops_mcp.argocd.models import ApplicationInfo


class ArgoCDBackend(Protocol):
    def list_applications(self) -> list[ApplicationInfo]: ...

    def get_application(self, name: str) -> ApplicationInfo: ...
