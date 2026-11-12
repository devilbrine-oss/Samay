"""Shared B8 fixtures: separable synthetic feature tables with grouped structure.

Everything here is synthetic and deterministic. No engine, no audio, no network.
"""
from __future__ import annotations

import numpy as np
import pytest

from app.ml.features import FEATURE_NAMES_EDIT, FEATURE_NAMES_QUALITY

QUALITY_CLASSES = ["usable", "weak", "unusable"]
EDIT_CLASSES = ["unmodified", "cut", "insert_or_splice", "speed_change"]


def _table(names, classes, n_groups, per_class, seed, shift=6.0):
    rng = np.random.default_rng(seed)
    rows, labels, groups = [], [], []
    centres = {label: rng.normal(i * shift, 1.0, len(names)) for i, label in enumerate(classes)}
    for g in range(n_groups):
        group_offset = rng.normal(0.0, 0.3, len(names))
        for label in classes:
            for _ in range(per_class):
                rows.append(centres[label] + group_offset + rng.normal(0.0, 1.0, len(names)))
                labels.append(label)
                groups.append(f"session-{g:03d}")
    return np.asarray(rows, dtype=np.float64), labels, groups


@pytest.fixture
def quality_table():
    """12 sessions x 3 classes x 4 rows = 144 rows, well separated."""
    return _table(FEATURE_NAMES_QUALITY, QUALITY_CLASSES, n_groups=12, per_class=4, seed=7)


@pytest.fixture
def edit_table():
    """24 sessions x 4 classes x 3 rows = 288 rows (>= 20 groups per class)."""
    return _table(FEATURE_NAMES_EDIT, EDIT_CLASSES, n_groups=24, per_class=3, seed=11)


@pytest.fixture
def tiny_edit_table():
    """4 sessions only -> must be refused by train_edit_model."""
    return _table(FEATURE_NAMES_EDIT, EDIT_CLASSES, n_groups=4, per_class=3, seed=13)
