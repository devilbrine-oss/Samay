"""Two-sided CUSUM change detector on standardised first differences.

Philosophy
==========
Same as ``frequency_changes.py``: this flags *sustained* changes in the rate
of change (a step-like drift in frequency) for expert review, not "edits".
Natural grid behaviour, estimator dropouts and transient noise can mimic
CUSUM alarms.  The thresholds ``k`` and ``h`` (EditConfig) are PROVISIONAL
unless a validation study has set ``detector_validated=True``.

Algorithm (per 00_CONTEXT / B5-D spec)::

    S+_i = max(0, S+_{i-1} + r_i - k)
    S-_i = max(0, S-_{i-1} - r_i - k)

At a NaN input sample the statistic is **held unchanged** (no update, no
reset, no alarm).  After an alarm run ends — when ``max(S+, S-)`` falls back
below ``h/2`` — both accumulators reset to 0, so multiple events can be found
in one trace.

Onset estimate: for each alarm, the "onset" is the last index where the side
that fired was zero before the alarm; this is the start of the run that grew
into the alarm.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np


@dataclass
class CusumResult:
    """Output of ``cusum_two_sided``.

    Attributes
    ----------
    s_pos, s_neg : np.ndarray (float64)
        Per-sample statistics (NaNs carried as the previous finite value).
    alarms : list[(start_idx, end_idx)]
        Inclusive sample index ranges where the max statistic exceeded ``h``.
    onset_idx : list[int]
        Best estimate of the change onset for each alarm: the first sample
        after the last zero of the firing side before the alarm.
    """

    s_pos: np.ndarray
    s_neg: np.ndarray
    alarms: list[tuple[int, int]]
    onset_idx: list[int]


def _find_onset(series: np.ndarray, i: int) -> int:
    """Last index j < i where series[j] == 0, plus 1; 0 if none."""
    for j in range(i - 1, -1, -1):
        if series[j] == 0.0:
            return j + 1
    return 0


def cusum_two_sided(r: np.ndarray, *, k: float, h: float) -> CusumResult:
    """Two-sided CUSUM with NaN-hold and reset-on-return.

    Complexity: O(N).  See module docstring for semantics.
    """
    rr = np.asarray(r, dtype=np.float64)
    n = rr.shape[0]
    s_pos = np.zeros(n, dtype=np.float64)
    s_neg = np.zeros(n, dtype=np.float64)
    alarms: list[tuple[int, int]] = []
    onset: list[int] = []

    k = float(k)
    h = float(h)
    if k < 0 or h <= 0:
        raise ValueError("cusum_two_sided: require k >= 0 and h > 0")

    sp = 0.0
    sn = 0.0
    in_alarm = False
    alarm_start: int | None = None
    alarm_onset: int | None = None

    for i in range(n):
        ri = rr[i]
        if not np.isfinite(ri):
            # hold statistics unchanged; no reset, no alarm
            s_pos[i] = sp
            s_neg[i] = sn
            continue

        sp = max(0.0, sp + ri - k)
        sn = max(0.0, sn - ri - k)
        s_pos[i] = sp
        s_neg[i] = sn

        if not in_alarm and max(sp, sn) > h:
            in_alarm = True
            alarm_start = i
            alarm_onset = _find_onset(s_pos, i) if sp >= sn else _find_onset(s_neg, i)

        if in_alarm and max(sp, sn) < h / 2.0:
            alarms.append((int(alarm_start), int(i)))
            onset.append(int(alarm_onset))
            sp = 0.0
            sn = 0.0
            s_pos[i] = 0.0
            s_neg[i] = 0.0
            in_alarm = False
            alarm_start = None
            alarm_onset = None

    if in_alarm:
        alarms.append((int(alarm_start), n - 1))
        onset.append(int(alarm_onset))

    return CusumResult(s_pos=s_pos, s_neg=s_neg, alarms=alarms, onset_idx=onset)


def long_run_sigma(r: np.ndarray, *, block: Optional[int] = None, max_scale: float = 20.0) -> float:
    """Variance-inflation factor of a non-IID series (>= 1).

    The CUSUM threshold ``h`` is calibrated for IID unit-variance increments.
    A smooth frequency trace has strongly autocorrelated first differences, whose
    long-run variance is ``sigma^2 * s^2`` with ``s`` = this function; dividing the
    increments by ``s`` restores the IID scale the threshold assumes.

    Estimated from the spread of block means against the IID expectation
    ``sd/sqrt(block)`` (so it is an effective-sample-size estimate, not an AR(1)
    assumption).  Returns 1.0 for short or white series; the result is clipped to
    ``[1, max_scale]`` so a degenerate trace cannot zero the detector.
    """
    rr = np.asarray(r, dtype=np.float64)
    rr = rr[np.isfinite(rr)]
    n = rr.size
    if n < 8:
        return 1.0
    size = int(block) if block is not None else max(10, n // 8)
    n_blocks = n // size
    if n_blocks < 3:
        return 1.0
    sd = float(rr.std(ddof=1))
    if not np.isfinite(sd) or sd <= 0.0:
        return 1.0
    means = rr[: n_blocks * size].reshape(n_blocks, size).mean(axis=1)
    se = float(means.std(ddof=1))
    if not np.isfinite(se) or se <= 0.0:
        return 1.0
    scale = se / (sd / np.sqrt(size))
    return float(min(max(scale, 1.0), max_scale))


def false_alarm_rate_per_min(
    r_clean_runs: list[np.ndarray], *, k: float, h: float, step_s: float
) -> float:
    """Alarms per minute on edit-free traces (calibration helper).

    Counts only finite samples when budgeting time.  Returns NaN if there is
    no data.
    """
    if step_s <= 0:
        raise ValueError("false_alarm_rate_per_min: step_s must be > 0")
    total_alarms = 0
    total_seconds = 0.0
    for run in r_clean_runs:
        arr = np.asarray(run, dtype=np.float64)
        res = cusum_two_sided(arr, k=k, h=h)
        total_alarms += len(res.alarms)
        total_seconds += float(np.sum(np.isfinite(arr))) * float(step_s)
    if total_seconds <= 0:
        return float("nan")
    return total_alarms / (total_seconds / 60.0)
