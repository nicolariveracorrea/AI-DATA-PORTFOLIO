from __future__ import annotations

import numpy as np
import pytest

from helios.baseline import persistence, seasonal_naive, seasonal_naive_matrix
from helios.metrics import (
    evaluate_forecast,
    improvement_pct,
    mae,
    mae_by_step,
    mape,
    rmse,
)


def test_known_metrics() -> None:
    true = np.array([10.0, 20.0, 30.0, 40.0])
    pred = np.array([12.0, 18.0, 30.0, 44.0])
    assert mae(true, pred) == pytest.approx(2.0)
    assert rmse(true, pred) == pytest.approx(np.sqrt(6.0))
    assert mape(true, pred) == pytest.approx((0.2 + 0.1 + 0.0 + 0.1) / 4 * 100)


def test_evaluate_forecast_and_shape_validation() -> None:
    result = evaluate_forecast(np.ones((2, 3)), np.ones((2, 3)) * 2)
    assert result["mae"] == 1.0
    assert result["rmse"] == 1.0
    assert result["mape"] == 100.0
    assert result["n_obs"] == 6
    with pytest.raises(ValueError, match="Formas"):
        evaluate_forecast(np.ones(3), np.ones(2))
    with pytest.raises(ValueError, match="No hay"):
        evaluate_forecast(np.array([]), np.array([]))


def test_mape_epsilon_protects_zero() -> None:
    value = mape(np.array([0.0]), np.array([0.0]))
    assert value == 0.0
    assert np.isfinite(mape(np.array([0.0]), np.array([1.0])))


def test_seasonal_naive() -> None:
    history = np.arange(1, 25, dtype=float)
    forecast = seasonal_naive(history, 6, season=24)
    np.testing.assert_array_equal(forecast, history[:6])
    with pytest.raises(ValueError, match="al menos"):
        seasonal_naive(np.arange(3), 2, season=24)
    np.testing.assert_array_equal(persistence(np.array([5.0, 7.0]), 3), [7.0, 7.0, 7.0])


def test_seasonal_naive_matrix_uses_only_past() -> None:
    target = np.arange(1, 101, dtype=float)
    starts = np.array([24, 50, 80])
    matrix = seasonal_naive_matrix(target, starts, horizon=4, season=24)
    assert matrix.shape == (3, 4)
    np.testing.assert_array_equal(matrix[0], target[0:4])
    np.testing.assert_array_equal(matrix[1], target[26:30])
    np.testing.assert_array_equal(matrix[2], target[56:60])
    with pytest.raises(ValueError, match="historia"):
        seasonal_naive_matrix(target, np.array([10]), horizon=4, season=24)


def test_mae_by_step_and_improvement() -> None:
    true = np.array([[1.0, 2.0], [3.0, 4.0]])
    pred = np.array([[2.0, 2.0], [5.0, 4.0]])
    assert mae_by_step(true, pred) == pytest.approx([1.5, 0.0])
    assert improvement_pct(10.0, 8.0) == pytest.approx(20.0)
    assert improvement_pct(0.0, 8.0) == 0.0
