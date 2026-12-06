"""Plain data models returned by the Prometheus backend."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class Sample:
    """One instant value of a series."""

    metric: dict[str, str]
    value: float
    timestamp: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Series:
    """A series over time: (timestamp, value) points, oldest first."""

    metric: dict[str, str]
    points: list[tuple[float, float]] = field(default_factory=list)
