"""Spot metrics that moved far from their own recent history.

The idea: split a series into an older "baseline" and a short "recent" window.
Compute the baseline's mean and standard deviation. If the recent average sits
more than `sigma` standard deviations from the baseline mean, flag it.

This is the same 3-sigma approach as a baseline-comparison CronJob, kept as a
pure function so it can be tested without Prometheus.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import asdict, dataclass
from typing import Any

# A perfectly flat baseline has zero deviation, which would flag any tiny wobble.
# Treat deviations smaller than this fraction of the mean as noise.
MIN_RELATIVE_STD = 0.01


@dataclass(frozen=True)
class Anomaly:
    direction: str  # "above" or "below"
    current: float
    baseline_mean: float
    baseline_std: float
    z_score: float

    def to_dict(self) -> dict[str, Any]:
        return {k: round(v, 6) if isinstance(v, float) else v for k, v in asdict(self).items()}


def detect(
    values: list[float],
    recent_points: int = 5,
    sigma: float = 3.0,
    min_baseline_points: int = 10,
) -> Anomaly | None:
    """Return an Anomaly if the recent window deviates from the baseline, else None.

    Returns None as well when there is too little data to judge. Non-finite
    values (NaN, Inf) are ignored.
    """
    clean = [v for v in values if math.isfinite(v)]
    if recent_points < 1 or len(clean) - recent_points < min_baseline_points:
        return None

    baseline, recent = clean[:-recent_points], clean[-recent_points:]
    mean = statistics.fmean(baseline)
    std = statistics.pstdev(baseline)
    effective_std = max(std, abs(mean) * MIN_RELATIVE_STD, 1e-12)

    current = statistics.fmean(recent)
    z = (current - mean) / effective_std
    if abs(z) <= sigma:
        return None
    return Anomaly(
        direction="above" if z > 0 else "below",
        current=current,
        baseline_mean=mean,
        baseline_std=std,
        z_score=z,
    )
