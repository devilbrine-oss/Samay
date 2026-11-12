"""B4-Q tests for app/matching/evaluation.py. Deterministic, no I/O."""
from __future__ import annotations

import pytest

from app.matching.evaluation import TrialOutcome, summarise_trials, wilson_interval


def _pos(accepted, correct, *, found=None, true=10.0, dur=5.0, tags=None):
    return TrialOutcome("positive", true, found, correct, accepted, 0.001, dur, tags or {})


def _neg(accepted, *, dur=5.0, tags=None):
    return TrialOutcome("negative", None, None, None, accepted, 0.5, dur, tags or {})


def test_wilson_known_values():
    lo, hi = wilson_interval(0, 10)
    assert lo == pytest.approx(0.0, abs=1e-12)
    assert hi == pytest.approx(0.2775, abs=5e-4)
    lo, hi = wilson_interval(10, 10)
    assert lo == pytest.approx(0.7225, abs=5e-4)
    assert hi == pytest.approx(1.0, abs=1e-12)
    lo, hi = wilson_interval(5, 10)
    assert lo == pytest.approx(0.2366, abs=5e-4)
    assert hi == pytest.approx(0.7634, abs=5e-4)


def test_wilson_edges_and_validation():
    assert wilson_interval(0, 0) == (0.0, 1.0)
    lo, hi = wilson_interval(1, 1)
    assert 0.0 < lo < 1.0 and hi == pytest.approx(1.0, abs=1e-12)
    with pytest.raises(ValueError):
        wilson_interval(11, 10)
    with pytest.raises(ValueError):
        wilson_interval(-1, 10)
    with pytest.raises(ValueError):
        wilson_interval(0, 10, z=0.0)


def test_far_frr_bookkeeping_hand_built():
    outcomes = [
        _pos(True, True),                    # TP
        _pos(False, True),                   # FN (rank1 correct but rejected)
        _pos(False, False),                  # FN
        _pos(True, False),                   # FN (accepted at wrong lag)
        _pos(True, None, found=None),        # inconclusive (accepted, unverifiable)
        _neg(True),                          # FP
        _neg(False), _neg(False), _neg(False),  # TN x3
    ]
    rows = summarise_trials(outcomes, lag_tolerance_s=0.5)
    assert len(rows) == 1
    g = rows[0]
    assert g["group"] == {"duration_s": 5.0}
    assert g["n_pos"] == 5 and g["n_neg"] == 4
    assert g["rank1"]["k"] == 2 and g["rank1"]["n"] == 4
    assert g["rank1"]["rate"] == pytest.approx(0.5)
    assert g["far"]["fp"] == 1 and g["far"]["tn"] == 3 and g["far"]["n"] == 4
    assert g["far"]["rate"] == pytest.approx(0.25)
    assert g["frr"]["fn"] == 3 and g["frr"]["tp"] == 1 and g["frr"]["n"] == 4
    assert g["frr"]["rate"] == pytest.approx(0.75)
    assert g["inconclusive"] == 1
    # denominators always present; CIs ordered and bracket the rate
    for block in ("rank1", "far", "frr"):
        b = g[block]
        assert b["n"] > 0
        assert 0.0 <= b["wilson_lo"] <= b["rate"] <= b["wilson_hi"] <= 1.0


def test_rank1_derived_from_lag_tolerance():
    o = _pos(True, None, found=12.0, true=12.4)
    g = summarise_trials([o], lag_tolerance_s=0.5)[0]
    assert g["rank1"]["k"] == 1 and g["frr"]["tp"] == 1 and g["frr"]["fn"] == 0
    g = summarise_trials([o], lag_tolerance_s=0.3)[0]
    assert g["rank1"]["k"] == 0 and g["frr"]["tp"] == 0 and g["frr"]["fn"] == 1
    # rejected with no candidate is a clear FN, not inconclusive
    g = summarise_trials([_pos(False, None, found=None)], lag_tolerance_s=0.5)[0]
    assert g["frr"]["fn"] == 1 and g["inconclusive"] == 0


def test_groups_by_duration_sorted_and_empty_denominators():
    outcomes = [
        _pos(True, True, dur=5.0), _pos(False, False, dur=5.0),
        _neg(True, dur=60.0), _neg(False, dur=60.0),
    ]
    rows = summarise_trials(outcomes, lag_tolerance_s=0.5)
    assert [r["group"]["duration_s"] for r in rows] == [5.0, 60.0]
    g5, g60 = rows
    assert g5["n_pos"] == 2 and g5["n_neg"] == 0
    assert g5["far"]["n"] == 0 and g5["far"]["rate"] is None
    assert g5["far"]["wilson_lo"] == 0.0 and g5["far"]["wilson_hi"] == 1.0
    assert g5["frr"]["rate"] == pytest.approx(0.5)
    assert g60["n_pos"] == 0 and g60["rank1"]["n"] == 0 and g60["rank1"]["rate"] is None
    assert g60["far"]["rate"] == pytest.approx(0.5)


def test_group_by_tags_and_missing_tag():
    outcomes = [
        _neg(True, tags={"device": "A"}), _neg(False, tags={"device": "A"}),
        _neg(False, tags={"device": "B"}), _neg(True),  # no device tag
    ]
    rows = summarise_trials(outcomes, lag_tolerance_s=0.5, group_by=("device",))
    keys = [r["group"]["device"] for r in rows]
    assert keys == ["<missing>", "A", "B"]
    by = {r["group"]["device"]: r for r in rows}
    assert by["A"]["far"]["rate"] == pytest.approx(0.5)
    assert by["B"]["far"]["rate"] == pytest.approx(0.0)
    assert by["<missing>"]["far"]["fp"] == 1


def test_empty_input_and_validation():
    assert summarise_trials([], lag_tolerance_s=0.5) == []
    with pytest.raises(ValueError):
        summarise_trials([], lag_tolerance_s=-1.0)
