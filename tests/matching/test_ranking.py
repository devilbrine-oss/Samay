"""B4-Q tests for app/matching/ranking.py. Deterministic, no I/O."""
from __future__ import annotations

import numpy as np
import pytest

from app.matching.ranking import find_distinct_peaks


def test_two_peaks_strongest_first():
    lags = np.arange(-5, 6)
    rho = np.array([0.1, 0.2, 0.9, 0.2, 0.1, 0.0, 0.1, 0.2, 0.8, 0.2, 0.1])
    assert find_distinct_peaks(lags, rho, 2, 1) == [(-3, 0.9), (3, 0.8)]


def test_exclusion_inclusive_boundary():
    lags = np.arange(-5, 6)
    rho = np.array([0.1, 0.2, 0.9, 0.2, 0.1, 0.0, 0.1, 0.2, 0.8, 0.2, 0.1])
    assert find_distinct_peaks(lags, rho, 2, 6) == [(-3, 0.9)]   # |3-(-3)|=6 suppressed
    assert find_distinct_peaks(lags, rho, 2, 5) == [(-3, 0.9), (3, 0.8)]


def test_plateau_resolved_to_lowest_lag():
    lags = np.array([0, 1, 2, 3])
    rho = np.array([1.0, 3.0, 3.0, 2.0])
    assert find_distinct_peaks(lags, rho, 5, 0) == [(1, 3.0)]


def test_plateau_not_peak_when_followed_by_higher():
    assert find_distinct_peaks(np.arange(3), np.array([3.0, 3.0, 4.0]), 5, 0) == [(2, 4.0)]


def test_all_nan_and_empty_and_n_zero():
    assert find_distinct_peaks(np.arange(4), np.full(4, np.nan), 3, 1) == []
    assert find_distinct_peaks(np.empty(0, dtype=int), np.empty(0), 3, 1) == []
    assert find_distinct_peaks(np.arange(3), np.array([1.0, 2.0, 1.0]), 0, 1) == []


def test_single_lag_and_constant_curve():
    assert find_distinct_peaks(np.array([7]), np.array([0.5]), 3, 2) == [(7, 0.5)]
    # all-equal plateau spanning the array -> lowest lag
    assert find_distinct_peaks(np.arange(4), np.full(4, 0.7), 3, 0) == [(0, 0.7)]


def test_ties_deterministic_lowest_lag_first():
    lags = np.arange(5)
    rho = np.array([2.0, 1.0, 2.0, 1.0, 2.0])
    assert find_distinct_peaks(lags, rho, 2, 1) == [(0, 2.0), (2, 2.0)]
    assert find_distinct_peaks(lags, rho, 5, 1) == [(0, 2.0), (2, 2.0), (4, 2.0)]


def test_endpoints_can_be_peaks():
    assert find_distinct_peaks(np.arange(3), np.array([1.0, 2.0, 3.0]), 1, 0) == [(2, 3.0)]
    assert find_distinct_peaks(np.arange(3), np.array([3.0, 2.0, 1.0]), 1, 0) == [(0, 3.0)]


def test_nan_ignored_as_neighbour():
    lags = np.array([0, 1, 2])
    rho = np.array([1.0, np.nan, 2.0])
    assert find_distinct_peaks(lags, rho, 5, 0) == [(2, 2.0), (0, 1.0)]


def test_n_greater_than_available():
    lags = np.arange(-5, 6)
    rho = np.array([0.1, 0.2, 0.9, 0.2, 0.1, 0.0, 0.1, 0.2, 0.8, 0.2, 0.1])
    assert len(find_distinct_peaks(lags, rho, 50, 1)) == 2


def test_invalid_inputs_raise():
    with pytest.raises(ValueError):
        find_distinct_peaks(np.array([2, 1]), np.array([0.5, 0.6]), 1, 0)  # not ascending
    with pytest.raises(ValueError):
        find_distinct_peaks(np.arange(3), np.array([1.0, 2.0]), 1, 0)      # shape mismatch
    with pytest.raises(ValueError):
        find_distinct_peaks(np.arange(3), np.array([1.0, 2.0, 1.0]), -1, 0)
    with pytest.raises(ValueError):
        find_distinct_peaks(np.arange(3), np.array([1.0, 2.0, 1.0]), 1, -2)
