"""B5-Q tests for app.detection.evaluation (hand-computed, no engine needed)."""
from __future__ import annotations

import pytest

from app.detection.evaluation import (
    TruthEvent,
    event_scores,
    false_alarms_per_minute,
    macro_f1,
    match_events,
)


def test_point_event_tolerance_boundary() -> None:
    truth = [TruthEvent(10.0, 10.0, "cut")]
    # both intervals extended by 1.0 s => point events match up to 2*tolerance apart
    assert match_events([(12.0, 12.0)], truth, tolerance_s=1.0)["tp"] == 1
    assert match_events([(8.0, 8.0)], truth, tolerance_s=1.0)["tp"] == 1
    just_outside = match_events([(12.0001, 12.0001)], truth, tolerance_s=1.0)
    assert (just_outside["tp"], just_outside["fp"], just_outside["fn"]) == (0, 1, 1)
    assert match_events([(11.9999, 11.9999)], truth, tolerance_s=1.0)["tp"] == 1
    # zero tolerance requires exact contact
    assert match_events([(10.0, 10.0)], truth, tolerance_s=0.0)["tp"] == 1
    assert match_events([(10.0001, 10.0001)], truth, tolerance_s=0.0)["tp"] == 0


def test_double_detection_counts_one_false_positive() -> None:
    truth = [TruthEvent(10.0, 10.0, "cut")]
    out = match_events([(10.0, 10.0), (10.5, 10.5)], truth, tolerance_s=1.0)
    assert (out["tp"], out["fp"], out["fn"]) == (1, 1, 0)
    assert out["matches"] == [(0, 0)]
    assert out["unmatched_pred"] == [1]
    assert out["missed_truth"] == []
    assert out["tolerance_s"] == 1.0
    assert (out["n_pred"], out["n_truth"]) == (2, 1)


def test_one_to_one_greedy_prefers_nearest() -> None:
    truth = [TruthEvent(10.0, 10.0, "cut"), TruthEvent(11.0, 11.0, "cut")]
    out = match_events([(10.4, 10.4)], truth, tolerance_s=1.0)
    assert out["matches"] == [(0, 0)]  # 0.4 s from truth 0 vs 0.6 s from truth 1
    assert (out["tp"], out["fp"], out["fn"]) == (1, 0, 1)
    assert out["missed_truth"] == [1]
    both = match_events([(10.1, 10.1), (11.2, 11.2)], truth, tolerance_s=1.0)
    assert both["matches"] == [(0, 0), (1, 1)]


def test_interval_overlap_and_extension() -> None:
    truth = [TruthEvent(20.0, 30.0, "splice")]
    assert match_events([(25.0, 26.0)], truth, 1.0)["tp"] == 1  # inside
    assert match_events([(31.0, 32.0)], truth, 1.0)["tp"] == 1  # extended: 30+1 >= 31-1
    assert match_events([(32.5, 33.0)], truth, 1.0)["tp"] == 0  # 31.5 > 31.0
    assert match_events([(19.0, 19.5)], truth, 1.0)["tp"] == 1


def test_empty_inputs_and_tolerance_echo() -> None:
    empty = match_events([], [], tolerance_s=2.5)
    assert empty == {"tp": 0, "fp": 0, "fn": 0, "matches": [], "unmatched_pred": [],
                     "missed_truth": [], "tolerance_s": 2.5, "n_pred": 0, "n_truth": 0}
    only_pred = match_events([(1.0, 2.0)], [], 1.0)
    assert (only_pred["tp"], only_pred["fp"], only_pred["fn"]) == (0, 1, 0)
    only_truth = match_events([], [TruthEvent(1.0, 2.0, "cut")], 1.0)
    assert (only_truth["tp"], only_truth["fp"], only_truth["fn"]) == (0, 0, 1)


def test_matching_is_order_independent() -> None:
    truth = [TruthEvent(5.0, 5.0, "cut"), TruthEvent(40.0, 42.0, "splice")]
    a = match_events([(41.0, 41.5), (5.5, 5.5)], truth, 1.0)
    b = match_events([(5.5, 5.5), (41.0, 41.5)], truth, 1.0)
    assert {t for _, t in a["matches"]} == {t for _, t in b["matches"]}
    assert (a["tp"], a["fp"], a["fn"]) == (b["tp"], b["fp"], b["fn"]) == (2, 0, 0)


@pytest.mark.parametrize("tol", [-1.0, float("nan"), float("inf")])
def test_bad_tolerance(tol: float) -> None:
    with pytest.raises(ValueError, match="tolerance_s"):
        match_events([], [], tol)


def test_bad_intervals() -> None:
    with pytest.raises(ValueError, match="precedes start"):
        match_events([(5.0, 4.0)], [], 1.0)
    with pytest.raises(ValueError, match="finite"):
        match_events([(float("nan"), 1.0)], [], 1.0)
    with pytest.raises(ValueError, match="t_end_s"):
        TruthEvent(5.0, 4.0, "cut")
    with pytest.raises(ValueError, match="type"):
        TruthEvent(1.0, 2.0, "")


def test_event_scores_hand_computed() -> None:
    s = event_scores(3, 1, 2)
    assert s["precision"] == pytest.approx(0.75)            # 3/4
    assert s["recall"] == pytest.approx(0.6)                # 3/5
    assert s["f1"] == pytest.approx(2 * 0.75 * 0.6 / 1.35)  # 0.666666...
    assert s["precision_denominator"] == 4 and s["recall_denominator"] == 5
    assert (s["n_pred"], s["n_truth"]) == (4, 5)


def test_event_scores_undefined_is_zero() -> None:
    for counts in [(0, 0, 0), (0, 5, 0), (0, 0, 5)]:
        s = event_scores(*counts)
        assert s["precision"] == 0.0 and s["recall"] == 0.0 and s["f1"] == 0.0
    assert event_scores(0, 5, 0)["precision_denominator"] == 5
    assert event_scores(0, 0, 5)["recall_denominator"] == 5


@pytest.mark.parametrize("counts", [(-1, 0, 0), (0, -1, 0), (0, 0, -1), (1.5, 0, 0)])
def test_event_scores_validation(counts: tuple) -> None:
    with pytest.raises(ValueError):
        event_scores(*counts)


def test_false_alarms_per_minute() -> None:
    assert false_alarms_per_minute(3, 180.0) == pytest.approx(1.0)
    assert false_alarms_per_minute(0, 600.0) == 0.0
    assert false_alarms_per_minute(5, 0.0) == 0.0  # no observation time => no rate
    assert false_alarms_per_minute(1, 30.0) == pytest.approx(2.0)
    with pytest.raises(ValueError):
        false_alarms_per_minute(-1, 60.0)
    with pytest.raises(ValueError):
        false_alarms_per_minute(1, -60.0)
    with pytest.raises(ValueError):
        false_alarms_per_minute(1, float("nan"))


def test_macro_f1_hand_computed_confusion_matrix() -> None:
    labels = ["cut", "splice", "none"]
    y_true = ["cut", "cut", "cut", "splice", "splice", "none", "none", "none"]
    y_pred = ["cut", "cut", "none", "splice", "cut", "none", "none", "cut"]
    out = macro_f1(y_true, y_pred, labels)
    assert out["confusion_matrix"] == {
        "cut": {"cut": 2, "splice": 0, "none": 1},
        "splice": {"cut": 1, "splice": 1, "none": 0},
        "none": {"cut": 1, "splice": 0, "none": 2},
    }
    assert out["n"] == 8 and out["accuracy"] == pytest.approx(5 / 8)
    cut, splice, none = (out["per_class"][k] for k in labels)
    assert (cut["tp"], cut["fp"], cut["fn"], cut["support"]) == (2, 2, 1, 3)
    assert cut["precision"] == pytest.approx(0.5)
    assert cut["recall"] == pytest.approx(2 / 3)
    assert cut["f1"] == pytest.approx(4 / 7)
    assert (splice["tp"], splice["fp"], splice["fn"]) == (1, 0, 1)
    assert splice["precision"] == 1.0 and splice["recall"] == 0.5
    assert splice["f1"] == pytest.approx(2 / 3)
    assert (none["tp"], none["fp"], none["fn"]) == (2, 1, 1)
    assert none["f1"] == pytest.approx(2 / 3)
    assert out["macro_f1"] == pytest.approx((4 / 7 + 2 / 3 + 2 / 3) / 3)  # 40/63
    assert out["macro_f1"] == pytest.approx(40 / 63)


def test_macro_f1_zero_support_class_counts_as_zero() -> None:
    out = macro_f1(["a", "a"], ["a", "a"], ["a", "b"])
    assert out["per_class"]["a"]["f1"] == 1.0
    assert out["per_class"]["b"]["f1"] == 0.0 and out["per_class"]["b"]["support"] == 0
    assert out["macro_f1"] == pytest.approx(0.5)  # unweighted mean over BOTH labels
    assert out["confusion_matrix"]["b"] == {"a": 0, "b": 0}


def test_macro_f1_empty_and_validation() -> None:
    empty = macro_f1([], [], ["a"])
    assert empty["n"] == 0 and empty["macro_f1"] == 0.0 and empty["accuracy"] == 0.0
    with pytest.raises(ValueError, match="length mismatch"):
        macro_f1(["a"], [], ["a"])
    with pytest.raises(ValueError, match="outside the vocabulary"):
        macro_f1(["a"], ["z"], ["a"])
    with pytest.raises(ValueError, match="non-empty"):
        macro_f1([], [], [])
    with pytest.raises(ValueError, match="unique"):
        macro_f1(["a"], ["a"], ["a", "a"])
