from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from helios.windows import (
    last_window,
    make_windows,
    temporal_boundaries,
    temporal_split_windows,
)


def test_make_windows_shapes_and_values() -> None:
    features = np.arange(100, dtype=np.float32).reshape(-1, 1)
    target = np.arange(100, dtype=np.float32) + 1000
    windows = make_windows(features, target, lookback=5, horizon=3)
    assert windows.X.shape == (93, 5, 1)
    assert windows.y.shape == (93, 3)
    np.testing.assert_array_equal(windows.X[0, :, 0], [0, 1, 2, 3, 4])
    np.testing.assert_array_equal(windows.y[0], [1005, 1006, 1007])
    assert windows.starts[0] == 0
    assert windows.starts[-1] == 92


def test_make_windows_stride_and_empty() -> None:
    features = np.arange(30, dtype=np.float32).reshape(-1, 1)
    target = np.arange(30, dtype=np.float32)
    windows = make_windows(features, target, lookback=4, horizon=2, stride=3)
    assert windows.n_windows == len(range(0, 30 - 4 - 2 + 1, 3))
    empty = make_windows(features[:5], target[:5], lookback=4, horizon=2)
    assert empty.n_windows == 0
    assert empty.X.shape == (0, 4, 1)
    assert empty.y.shape == (0, 2)


def test_make_windows_validation() -> None:
    with pytest.raises(ValueError, match="2D"):
        make_windows(np.zeros(10), np.zeros(10), 3, 2)
    with pytest.raises(ValueError, match="misma cantidad"):
        make_windows(np.zeros((10, 1)), np.zeros(9), 3, 2)
    with pytest.raises(ValueError, match="stride"):
        make_windows(np.zeros((10, 1)), np.zeros(10), 3, 2, stride=0)


def test_temporal_boundaries() -> None:
    timestamps = pd.date_range("2024-01-01", periods=100, freq="h")
    train_end, val_end = temporal_boundaries(timestamps, 0.7, 0.15)
    assert (train_end, val_end) == (70, 85)


def test_temporal_split_windows_no_crossing() -> None:
    n = 100
    features = np.arange(n, dtype=np.float32).reshape(-1, 1)
    target = np.arange(n, dtype=np.float32) + 1000
    timestamps = pd.date_range("2024-01-01", periods=n, freq="h")
    windows = temporal_split_windows(
        features, target, timestamps, lookback=5, horizon=3
    )
    train, val, test = windows["train"], windows["val"], windows["test"]
    assert train.n_windows == 70 - 5 - 3 + 1
    assert val.n_windows > 0 and test.n_windows > 0
    assert train.starts.max() + 5 + 3 <= 70
    assert val.starts.min() >= 70
    assert val.starts.max() + 5 + 3 <= 85
    assert test.starts.min() >= 85
    # Los starts globales coinciden con la matriz completa.
    np.testing.assert_array_equal(val.X[0, :, 0], features[val.starts[0] : val.starts[0] + 5, 0])
    np.testing.assert_array_equal(test.y[0], target[test.starts[0] + 5 : test.starts[0] + 8])


def test_last_window() -> None:
    features = np.arange(20, dtype=np.float32).reshape(-1, 1)
    window = last_window(features, 5)
    assert window.shape == (1, 5, 1)
    np.testing.assert_array_equal(window[0, :, 0], [15, 16, 17, 18, 19])
    with pytest.raises(ValueError, match="al menos"):
        last_window(features[:3], 5)
