from __future__ import annotations

import numpy as np
import pytest

from sentinel.threshold import (
    confusion_counts,
    expected_cost,
    tune_threshold,
)


def test_perfect_separation_chooses_zero_cost_threshold() -> None:
    y = [0, 0, 1, 1]
    probabilities = [0.01, 0.02, 0.80, 0.90]
    amounts = [10, 20, 100, 200]
    result = tune_threshold(y, probabilities, amounts, review_cost=5.0)
    assert result.cost_threshold == pytest.approx(0.80)
    assert result.cost == 0.0
    assert result.f1_threshold == pytest.approx(0.80)
    assert result.f1 == pytest.approx(1.0)
    assert result.alerts_at_cost_threshold == 2


def test_review_cost_changes_threshold_only_when_economics_change() -> None:
    # Six positives: four at 0.6, one at 0.5, one at 0.4. Ten negatives at
    # 0.45. At 0.6 two frauds (200) are missed; at 0.5 one (100) is missed;
    # at 0.4 all fraud is caught but ten reviews are paid.
    y = [1] * 6 + [0] * 10
    probabilities = [0.6] * 4 + [0.5, 0.4] + [0.45] * 10
    amounts = [100] * 6 + [10] * 10

    cheap_review = tune_threshold(y, probabilities, amounts, review_cost=5.0)
    assert cheap_review.cost_threshold == pytest.approx(0.40)
    assert cheap_review.cost == 50.0

    expensive_review = tune_threshold(y, probabilities, amounts, review_cost=20.0)
    assert expensive_review.cost_threshold == pytest.approx(0.50)
    assert expensive_review.cost == 100.0


def test_threshold_never_alerts_is_valid_when_review_is_expensive() -> None:
    # All negatives outrank the only fraud, so catching it requires many reviews.
    y = [1, 0, 0, 0]
    probabilities = [0.40, 0.50, 0.60, 0.70]
    amounts = [50, 10, 10, 10]
    result = tune_threshold(y, probabilities, amounts, review_cost=1_000.0)
    assert result.cost_threshold == 1.0
    assert result.alerts_at_cost_threshold == 0
    assert result.cost == 50.0


def test_ties_are_scored_as_one_group() -> None:
    y = [0, 1, 1]
    probabilities = [0.5, 0.5, 0.5]
    amounts = [10, 100, 100]
    result = tune_threshold(y, probabilities, amounts, review_cost=5.0)
    assert result.cost_threshold == 0.5
    assert result.alerts_at_cost_threshold == 3
    assert result.cost == 5.0


def test_expected_cost_and_confusion_counts() -> None:
    y = [0, 1, 1]
    predicted = [True, False, True]
    amounts = [50, 100, 80]
    assert expected_cost(y, predicted, amounts, review_cost=5.0) == pytest.approx(105.0)
    assert expected_cost(
        y, predicted, amounts, review_cost=5.0, amount_cap=60.0
    ) == pytest.approx(65.0)
    assert confusion_counts(y, predicted) == {"tp": 1, "fp": 1, "tn": 0, "fn": 1}


def test_tuning_requires_both_classes() -> None:
    with pytest.raises(ValueError, match="both"):
        tune_threshold([1, 1], [0.8, 0.9], [10, 20])
    with pytest.raises(ValueError, match="both"):
        tune_threshold([0, 0], [0.1, 0.2], [10, 20])


def test_tuning_rejects_invalid_probabilities_and_lengths() -> None:
    with pytest.raises(ValueError, match="probabilities"):
        tune_threshold([0, 1], [0.1, 1.5], [10, 20])
    with pytest.raises(ValueError, match="equal length"):
        tune_threshold([0, 1], [0.1], [10, 20])
    with pytest.raises(ValueError, match="amounts"):
        tune_threshold([0, 1], [0.1, 0.9], [10, -1])


def test_cost_uses_amount_cap() -> None:
    y = [1, 0, 0]
    probabilities = [0.1, 0.2, 0.3]
    result = tune_threshold(
        y, probabilities, [10_000, 10, 10], review_cost=10_000.0, amount_cap=1_000.0
    )
    assert result.fraud_count == 1
    assert result.cost_threshold == 1.0
    assert result.cost == 1_000.0


def test_probability_boundaries_are_accepted() -> None:
    result = tune_threshold(
        [0, 1],
        np.array([0.0, 1.0]),
        np.array([10.0, 10.0]),
        review_cost=5.0,
    )
    assert result.cost_threshold == 1.0
    assert result.cost == 0.0
