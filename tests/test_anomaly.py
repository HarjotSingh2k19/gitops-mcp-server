import math

from gitops_mcp.prom.anomaly import detect

# A mildly noisy baseline around 10 (std about 0.5).
NOISY = [10 + (0.5 if i % 2 else -0.5) for i in range(30)]


def test_stable_series_is_not_flagged():
    assert detect(NOISY + [10.2] * 5) is None


def test_spike_is_flagged_above():
    result = detect(NOISY + [20.0] * 5)
    assert result is not None
    assert result.direction == "above"
    assert result.current == 20.0
    assert result.z_score > 3
    assert round(result.baseline_mean, 1) == 10.0


def test_drop_is_flagged_below():
    result = detect(NOISY + [1.0] * 5)
    assert result is not None
    assert result.direction == "below"


def test_sigma_threshold_is_respected():
    series = NOISY + [11.0] * 5  # about 2 sigma away
    assert detect(series, sigma=3.0) is None
    assert detect(series, sigma=1.5) is not None


def test_too_little_data_returns_none():
    assert detect([1.0, 2.0, 3.0, 100.0]) is None
    assert detect(NOISY[:9] + [50.0] * 5) is None  # only 9 baseline points


def test_flat_baseline_ignores_tiny_wobble_but_catches_real_change():
    flat = [100.0] * 30
    assert detect(flat + [100.5] * 5) is None  # 0.5% change, below the noise floor
    assert detect(flat + [150.0] * 5) is not None


def test_flat_zero_baseline_flags_any_real_movement():
    assert detect([0.0] * 30 + [5.0] * 5) is not None
    assert detect([0.0] * 30 + [0.0] * 5) is None


def test_non_finite_values_are_ignored():
    series = NOISY + [math.nan, 20.0, 20.0, math.inf, 20.0, 20.0, 20.0]
    result = detect(series)
    assert result is not None
    assert result.current == 20.0


def test_recent_window_is_averaged_so_one_blip_is_not_enough():
    assert detect(NOISY + [10.0, 10.0, 10.0, 10.0, 16.0]) is None


def test_to_dict_rounds_floats():
    result = detect(NOISY + [20.0] * 5)
    data = result.to_dict()
    assert data["direction"] == "above"
    assert data["current"] == 20.0
