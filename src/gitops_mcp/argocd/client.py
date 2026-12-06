"""Argo CD HTTP API client (read-only: only GET endpoints are used)."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx

from gitops_mcp.argocd.models import ApplicationInfo, ResourceIssue
from gitops_mcp.errors import BackendError, NotFoundError

MAX_ISSUES = 20
MAX_MESSAGE_CHARS = 500


def _clip(text: str | None) -> str | None:
    if text is None:
        return None
    return text if len(text) <= MAX_MESSAGE_CHARS else text[:MAX_MESSAGE_CHARS] + "..."


def to_application_info(item: dict[str, Any]) -> ApplicationInfo:
    """Convert an Argo CD application object (from the API) to ApplicationInfo."""
    spec = item.get("spec", {})
    status = item.get("status", {})
    source = spec.get("source") or (spec.get("sources") or [{}])[0]
    dest = spec.get("destination", {})
    sync = status.get("sync", {})
    health = status.get("health", {})
    op = status.get("operationState") or {}

    issues = [
        ResourceIssue(
            kind=r.get("kind", "?"),
            name=r.get("name", "?"),
            namespace=r.get("namespace"),
            sync_status=r.get("status"),
            health_status=(r.get("health") or {}).get("status"),
            message=_clip((r.get("health") or {}).get("message")),
        )
        for r in status.get("resources", [])
        if r.get("status") not in (None, "Synced")
        or (r.get("health") or {}).get("status") not in (None, "Healthy")
    ]
    return ApplicationInfo(
        name=item.get("metadata", {}).get("name", "?"),
        project=spec.get("project", "default"),
        sync_status=sync.get("status", "Unknown"),
        health_status=health.get("status", "Unknown"),
        health_message=_clip(health.get("message")),
        destination_namespace=dest.get("namespace"),
        destination_server=dest.get("server") or dest.get("name"),
        repo_url=source.get("repoURL"),
        path=source.get("path"),
        target_revision=source.get("targetRevision"),
        deployed_revision=sync.get("revision"),
        last_operation_phase=op.get("phase"),
        last_operation_message=_clip(op.get("message")),
        last_operation_finished_at=op.get("finishedAt"),
        conditions=[
            _clip(f"{c.get('type', '?')}: {c.get('message', '')}") or ""
            for c in status.get("conditions", [])
        ],
        resource_issues=issues[:MAX_ISSUES],
    )


class ArgoCDClient:
    def __init__(
        self,
        base_url: str,
        token: str | None,
        timeout_seconds: int = 10,
        http: httpx.Client | None = None,
    ) -> None:
        if http is None:
            if not token:
                raise BackendError("Argo CD token is not configured. Set GITOPS_MCP_ARGOCD_TOKEN.")
            http = httpx.Client(
                base_url=base_url,
                timeout=timeout_seconds,
                headers={
                    "Authorization": f"Bearer {token}",
                    # Argo CD 3.x rejects API calls without an explicit JSON content type.
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
            )
        self._http = http

    def _get(self, path: str) -> dict[str, Any]:
        try:
            response = self._http.get(path)
        except httpx.HTTPError as exc:
            raise BackendError(f"cannot reach Argo CD: {exc}") from exc
        if response.status_code == 404:
            raise NotFoundError("Argo CD application not found")
        if response.status_code == 401:
            raise BackendError("Argo CD rejected the token (401). Check GITOPS_MCP_ARGOCD_TOKEN.")
        if response.status_code == 403:
            # Argo CD also answers 403 for applications that do not exist, so that
            # limited accounts cannot probe which names are in use.
            raise BackendError(
                "Argo CD denied the request (403): the application may not exist, "
                "or the token lacks permission."
            )
        if response.status_code >= 400:
            raise BackendError(f"Argo CD returned HTTP {response.status_code}")
        try:
            return response.json()
        except ValueError as exc:
            raise BackendError("Argo CD returned a non-JSON response") from exc

    def list_applications(self) -> list[ApplicationInfo]:
        body = self._get("/api/v1/applications")
        return [to_application_info(item) for item in body.get("items") or []]

    def get_application(self, name: str) -> ApplicationInfo:
        return to_application_info(self._get(f"/api/v1/applications/{quote(name, safe='')}"))
