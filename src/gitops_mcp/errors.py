"""Errors shared by all backends (Kubernetes, Prometheus, ArgoCD)."""

from __future__ import annotations


class NotFoundError(LookupError):
    """The requested object does not exist."""


class BackendError(RuntimeError):
    """A backend call failed for a reason other than not-found."""
