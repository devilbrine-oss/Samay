"""Constrained Viterbi frequency tracker + greedy baseline.

Public API
----------
    track_viterbi(cands, *, step_s, harmonic, jump_sigma_hz_per_s,
                  jump_lambda, min_rel_mag=0.0) -> (freq_hz, path_cost)
    track_peak(cands) -> (freq_hz, path_cost)

Candidate representation
------------------------
``cands[t]`` is a list of ``(freq_hz, magnitude)`` candidates for frame
``t``.  Frequencies are the harmonic's *own* Hz (≈ k·50).  The tracker
applies the fundamental-equivalent normalisation internally: the jump
penalty is computed on ``Δf0 = (f_t − f_{t-1}) / k``, so a 0.04 Hz jump
at k=2 is penalised as 0.02 Hz.

Cost model
----------
Per-frame emission cost for candidate ``i`` in frame ``t``:

    emission[t][i] = −log( mag_i / mag_max(t) + 1e-12 )

A "no-detection" (gap) state is added to every frame with a fixed per-frame
state cost ``gap_cost = jump_lambda``.  Transition costs:

    cand_i → cand_j   : jump_lambda · (Δf0 / (jump_sigma · step_s))²
    any   → gap       : 0          (the gap state itself costs gap_cost per frame)
    gap   → any       : gap_cost   (re-acquisition toll)
    gap   → gap       : 0

The gap penalty per frame is therefore ``gap_cost``, well below the cost of
a physically implausible jump (a 10σ jump costs 100·jump_lambda per frame).
The gap→candidate toll matters: with a free gap→candidate transition the
cheapest way to combine two strong but inconsistent peaks is to alternate
through the gap (one gap frame per two frames = gap_cost/2 per frame), which
made the tracker abandon a consistent weak track for a random stronger peak.  Ties during backtrack are broken towards the **lower
frequency** predecessor (achieved by sorting candidates by frequency
ascending inside the DP and placing the gap state last).

Complexity: O(T · C²) time, O(T · C) memory; C = candidates per frame
(≤ 5 in practice).
"""
from __future__ import annotations

import numpy as np


def _prepare_candidates(cands: list[list[tuple[float, float]]],
                        min_rel_mag: float) -> tuple[list[np.ndarray], list[np.ndarray]]:
    """Filter / sort candidates per frame.

    Returns
    -------
    freqs : list[np.ndarray]        # sorted ascending by frequency
    emits : list[np.ndarray]        # emission costs, aligned with freqs
    """
    freqs: list[np.ndarray] = []
    emits: list[np.ndarray] = []
    for frame in cands:
        if not frame:
            freqs.append(np.empty(0, dtype=np.float64))
            emits.append(np.empty(0, dtype=np.float64))
            continue
        mags = np.array([m for _, m in frame], dtype=np.float64)
        f_all = np.array([f for f, _ in frame], dtype=np.float64)
        mag_max = float(mags.max())
        if mag_max <= 0.0:
            freqs.append(np.empty(0, dtype=np.float64))
            emits.append(np.empty(0, dtype=np.float64))
            continue
        if min_rel_mag > 0.0:
            keep = mags >= min_rel_mag * mag_max
            f_all = f_all[keep]
            mags = mags[keep]
        if f_all.size == 0:
            freqs.append(np.empty(0, dtype=np.float64))
            emits.append(np.empty(0, dtype=np.float64))
            continue
        order = np.argsort(f_all, kind="stable")
        freqs.append(f_all[order].astype(np.float64, copy=False))
        emits.append(-np.log(mags[order] / mag_max + 1e-12))
    return freqs, emits


def track_viterbi(
    cands: list[list[tuple[float, float]]],
    *,
    step_s: float,
    harmonic: int,
    jump_sigma_hz_per_s: float,
    jump_lambda: float,
    min_rel_mag: float = 0.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Constrained Viterbi tracker over per-frame peak candidates.

    Parameters
    ----------
    cands : list[list[(float, float)]]
        Per-frame candidates ``(freq_hz, magnitude)``.  Frequencies are the
        harmonic's own Hz; the jump penalty is fundamental-equivalent.
        Empty inner lists are allowed.
    step_s : float
        Frame spacing in seconds (> 0).  Must match the STFT hop.
    harmonic : int
        Harmonic number k (>= 1).  Used only to normalise the jump penalty.
    jump_sigma_hz_per_s : float
        1-sigma rate of legitimate wander (Hz/s in fundamental-equivalent
        units).  Must be > 0.
    jump_lambda : float
        Weight on the jump penalty (>= 0).  Doubles as the per-frame cost
        of the "no-detection" gap state.  ``jump_lambda == 0`` makes the
        tracker equivalent to :func:`track_peak` (no jump penalty, free
        gap state).
    min_rel_mag : float, default 0.0
        Drop candidates with magnitude below ``min_rel_mag · mag_max``
        in their frame.  0.0 disables filtering.

    Returns
    -------
    freq_hz : np.ndarray (float64, shape (T,))
        Tracked harmonic frequency per frame (harmonic's own Hz, ≈ k·50).
        ``NaN`` for frames where the optimal path is in the gap state
        (including frames with no candidates at all).
    path_cost : np.ndarray (float64, shape (T,))
        Cumulative optimal-path cost up to and including each frame.

    Raises
    ------
    ValueError
        If ``harmonic < 1``, ``step_s <= 0``, ``jump_sigma_hz_per_s <= 0``,
        ``jump_lambda < 0``.

    Tie-breaking
    ------------
    Candidates are sorted by frequency ascending before DP; ``np.argmin``
    therefore picks the lowest-frequency predecessor among equal-cost
    candidates.  The gap state is the last state so a tie between a
    candidate and gap prefers the candidate.
    """
    T = len(cands)
    if harmonic < 1:
        raise ValueError(f"harmonic must be >= 1, got {harmonic}")
    if step_s <= 0:
        raise ValueError(f"step_s must be > 0, got {step_s}")
    if jump_sigma_hz_per_s <= 0:
        raise ValueError(f"jump_sigma_hz_per_s must be > 0, got {jump_sigma_hz_per_s}")
    if jump_lambda < 0:
        raise ValueError(f"jump_lambda must be >= 0, got {jump_lambda}")

    if T == 0:
        return np.empty(0, dtype=np.float64), np.empty(0, dtype=np.float64)

    freqs, emits = _prepare_candidates(cands, min_rel_mag)

    gap_cost = float(jump_lambda)
    sigma_f0 = float(jump_sigma_hz_per_s) * float(step_s)
    inv_sigma2 = 1.0 / (sigma_f0 * sigma_f0)

    # dp_cost[t]  : (C_t + 1,) — last entry is the gap state
    # dp_back[t]  : (C_t + 1,) — predecessor index in frame t-1
    #                          -2 = no predecessor (t=0)
    #                          -1 = gap predecessor
    #                          >= 0 = candidate index
    dp_cost: list[np.ndarray] = []
    dp_back: list[np.ndarray] = []

    for t in range(T):
        Ct = freqs[t].size
        c_curr = np.full(Ct + 1, np.inf, dtype=np.float64)
        back_curr = np.full(Ct + 1, -2, dtype=np.int64)
        emits_t = emits[t]

        if t == 0:
            if Ct > 0:
                c_curr[:Ct] = emits_t
            c_curr[Ct] = gap_cost
        else:
            Cprev = freqs[t - 1].size
            f_prev = freqs[t - 1]
            f_curr = freqs[t]
            prev_cost = dp_cost[t - 1]
            prev_gap_idx = Cprev  # the gap state is the LAST column of frame t-1
            prev_gap_cost = float(prev_cost[prev_gap_idx])

            # Candidate → gap and gap → gap both cost 0, so the gap state is
            # always reachable for one gap_cost from the cheapest previous state.
            if Cprev > 0:
                from_cands_best = float(np.min(prev_cost[:Cprev]))
                if from_cands_best < prev_gap_cost:
                    back_to_gap = int(np.argmin(prev_cost[:Cprev]))
                    cost_to_gap = from_cands_best
                else:
                    back_to_gap = prev_gap_idx
                    cost_to_gap = prev_gap_cost
            else:
                back_to_gap = prev_gap_idx
                cost_to_gap = prev_gap_cost
            c_curr[Ct] = gap_cost + cost_to_gap
            back_curr[Ct] = back_to_gap

            # Candidate → candidate (jump penalty) or gap → candidate (free).
            # Back pointers always name a real column of the previous frame
            # (candidate index or the gap column); the old -1 sentinel could not
            # be backtracked and silently produced alternating gap frames.
            if Ct > 0:
                base_em = emits_t  # (Ct,)
                # Entering a candidate FROM the gap costs the same gap toll as leaving
                # the signal. With a free gap→candidate transition the cheapest way to
                # combine two strong-but-inconsistent peaks was to hop through the gap
                # (one gap frame per two frames = gap_cost/2 per frame), i.e. the tracker
                # abandoned a consistent weak track for a random stronger peak. Charging
                # both directions makes an isolated dropout cost 2*gap_cost while never
                # blocking a genuine re-acquisition (the emission must be lower).
                cand_cost_from_gap = prev_gap_cost + gap_cost
                if Cprev > 0:
                    # Δf0 in fundamental Hz
                    df0 = (f_curr[:, None] - f_prev[None, :]) / float(harmonic)
                    jumps = jump_lambda * (df0 * df0) * inv_sigma2  # (Ct, Cprev)
                    totals = prev_cost[None, :Cprev] + jumps
                    j_best = np.argmin(totals, axis=1)  # (Ct,)
                    best_from_cand = totals[np.arange(Ct), j_best]
                else:
                    j_best = np.full(Ct, prev_gap_idx, dtype=np.int64)
                    best_from_cand = np.full(Ct, np.inf, dtype=np.float64)
                # <= : a tie between a candidate and the gap prefers the candidate
                # (documented tie-break; also avoids NaN-only paths on flat input).
                take_cand = best_from_cand <= cand_cost_from_gap
                c_curr[:Ct] = base_em + np.where(take_cand, best_from_cand, cand_cost_from_gap)
                back_curr[:Ct] = np.where(take_cand, j_best, prev_gap_idx)

        dp_cost.append(c_curr)
        dp_back.append(back_curr)

    # Backtrack from the best final state. argmin ties go to the lowest index,
    # i.e. the lowest-frequency candidate (candidates are sorted ascending and the
    # gap state is last), matching the documented tie-break.
    path_states = np.zeros(T, dtype=np.int64)
    state = int(np.argmin(dp_cost[T - 1]))
    for t in range(T - 1, -1, -1):
        if state < 0 or state >= dp_cost[t].size:
            state = dp_cost[t].size - 1  # defensive: unresolved → gap
        path_states[t] = state
        if t > 0:
            state = int(dp_back[t][state])

    # Convert to frequencies and cumulative costs
    freq_out = np.full(T, np.nan, dtype=np.float64)
    cost_out = np.zeros(T, dtype=np.float64)
    for t in range(T):
        s = int(path_states[t])
        Ct = freqs[t].size
        if 0 <= s < Ct:
            freq_out[t] = float(freqs[t][s])
        cost_out[t] = float(dp_cost[t][s])

    return freq_out, cost_out


def track_peak(
    cands: list[list[tuple[float, float]]],
) -> tuple[np.ndarray, np.ndarray]:
    """Greedy strongest-peak-per-frame baseline (ablation).

    Parameters
    ----------
    cands : list[list[(float, float)]]
        Per-frame ``(freq_hz, magnitude)`` candidates.

    Returns
    -------
    freq_hz : np.ndarray (float64, shape (T,))
        Largest-magnitude candidate per frame (NaN if no candidates).
    path_cost : np.ndarray (float64, shape (T,))
        Per-frame emission cost of the chosen peak,
        ``−log(mag/mag_max + 1e-12)`` (0 if frame empty).

    Notes
    -----
    Ties on magnitude are broken by lowest frequency (matches Viterbi's
    tie-break for direct comparison).
    """
    T = len(cands)
    if T == 0:
        return np.empty(0, dtype=np.float64), np.empty(0, dtype=np.float64)

    freq_out = np.full(T, np.nan, dtype=np.float64)
    cost_out = np.zeros(T, dtype=np.float64)

    for t, frame in enumerate(cands):
        if not frame:
            continue
        mag_max = max(m for _, m in frame)
        if mag_max <= 0.0:
            continue
        # ties → lowest frequency
        sorted_frame = sorted(frame, key=lambda x: (-x[1], x[0]))
        f_best, m_best = sorted_frame[0]
        freq_out[t] = float(f_best)
        cost_out[t] = float(-np.log(m_best / mag_max + 1e-12))

    return freq_out, cost_out
