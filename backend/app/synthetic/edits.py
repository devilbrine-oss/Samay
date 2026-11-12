"""Synthetic edits (cut / insert / splice / speed-change) with exact truth.

All times in truth are in the OUTPUT timeline (seconds).
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Optional

import numpy as np
from scipy.signal import resample_poly


@dataclass
class EditTruth:
    type: str  # "cut" | "insert" | "splice" | "speed_change"
    t_start_s: float
    t_end_s: float
    params: dict


def _apply_boundary_fades(y: np.ndarray, i_boundary: int, cf_n: int,
                          *, len_before: int, len_after: int) -> None:
    """In-place linear fade-out/fade-in at a boundary (best effort, no overlap)."""
    m = min(cf_n, len_before, len_after)
    if m <= 0:
        return
    fade_out = np.linspace(1.0, 0.0, m)
    fade_in = np.linspace(0.0, 1.0, m)
    y[i_boundary - m:i_boundary] *= fade_out
    y[i_boundary:i_boundary + m] *= fade_in


def apply_cut(x, fs: float, t_start_s: float, t_end_s: float, *,
              crossfade_ms: float = 0.0) -> tuple[np.ndarray, EditTruth]:
    if fs < 1000:
        raise ValueError("fs must be >= 1000")
    if t_start_s < 0 or t_end_s <= t_start_s:
        raise ValueError("need 0 <= t_start_s < t_end_s")
    x = np.asarray(x, dtype=np.float64)
    if x.ndim != 1:
        raise ValueError("x must be 1-D")
    i0 = int(round(t_start_s * fs))
    i1 = int(round(t_end_s * fs))
    if i1 > len(x):
        raise ValueError("cut extends past end of signal")
    removed_s = (i1 - i0) / fs
    head = x[:i0].copy()
    tail = x[i1:].copy()
    if crossfade_ms > 0:
        cf_n = int(round(crossfade_ms / 1000.0 * fs))
        if cf_n >= len(head) or cf_n >= len(tail):
            raise ValueError("crossfade longer than segment")
    y = np.concatenate([head, tail])
    if crossfade_ms > 0:
        _apply_boundary_fades(y, i0, int(round(crossfade_ms / 1000.0 * fs)),
                              len_before=i0, len_after=len(y) - i0)
    return y, EditTruth(type="cut", t_start_s=float(t_start_s), t_end_s=float(t_start_s),
                        params={"removed_s": float(removed_s)})


def apply_insert(x, fs: float, t_insert_s: float, segment,
                 *, crossfade_ms: float = 0.0) -> tuple[np.ndarray, EditTruth]:
    if fs < 1000:
        raise ValueError("fs must be >= 1000")
    if t_insert_s < 0:
        raise ValueError("t_insert_s must be >= 0")
    x = np.asarray(x, dtype=np.float64)
    segment = np.asarray(segment, dtype=np.float64)
    if x.ndim != 1 or segment.ndim != 1:
        raise ValueError("x and segment must be 1-D")
    i = int(round(t_insert_s * fs))
    if i > len(x):
        raise ValueError("insert position past end of signal")
    if crossfade_ms > 0:
        cf_n = int(round(crossfade_ms / 1000.0 * fs))
        if cf_n >= len(segment):
            raise ValueError("crossfade longer than segment")
    y = np.concatenate([x[:i], segment.copy(), x[i:]])
    if crossfade_ms > 0:
        cf_n = int(round(crossfade_ms / 1000.0 * fs))
        _apply_boundary_fades(y, i, cf_n, len_before=i, len_after=len(y) - i)
        _apply_boundary_fades(y, i + len(segment), cf_n,
                              len_before=i + len(segment), len_after=len(y) - (i + len(segment)))
    seg_len_s = len(segment) / fs
    return y, EditTruth(type="insert",
                        t_start_s=float(t_insert_s),
                        t_end_s=float(t_insert_s + seg_len_s),
                        params={"segment_len_s": float(seg_len_s)})


def apply_splice(x_a, x_b, fs: float, t_join_s: float, *,
                 crossfade_ms: float = 0.0) -> tuple[np.ndarray, EditTruth]:
    if fs < 1000:
        raise ValueError("fs must be >= 1000")
    if t_join_s < 0:
        raise ValueError("t_join_s must be >= 0")
    x_a = np.asarray(x_a, dtype=np.float64)
    x_b = np.asarray(x_b, dtype=np.float64)
    if x_a.ndim != 1 or x_b.ndim != 1:
        raise ValueError("x_a and x_b must be 1-D")
    i_join = int(round(t_join_s * fs))
    if i_join > len(x_a) or i_join > len(x_b):
        raise ValueError("join position past end of signal")
    y = np.concatenate([x_a[:i_join].copy(), x_b[i_join:].copy()])
    if crossfade_ms > 0:
        cf_n = int(round(crossfade_ms / 1000.0 * fs))
        _apply_boundary_fades(y, i_join, cf_n,
                              len_before=i_join, len_after=len(y) - i_join)
    return y, EditTruth(type="splice",
                        t_start_s=float(t_join_s), t_end_s=float(t_join_s),
                        params={})


def apply_speed_change(x, fs: float, factor: float) -> tuple[np.ndarray, EditTruth]:
    """Playback-rate change: content plays `factor`x faster (frequencies scale by factor)."""
    if fs < 1000:
        raise ValueError("fs must be >= 1000")
    if factor <= 0:
        raise ValueError("factor must be > 0")
    x = np.asarray(x, dtype=np.float64)
    if x.ndim != 1:
        raise ValueError("x must be 1-D")
    frac = Fraction(1.0 / float(factor)).limit_denominator(1000)
    up, down = frac.numerator, frac.denominator
    y = resample_poly(x, up, down)
    factor_actual = float(down) / float(up)
    new_duration_s = len(y) / fs
    return y, EditTruth(type="speed_change",
                        t_start_s=0.0, t_end_s=float(new_duration_s),
                        params={"factor": float(factor),
                                "factor_actual": float(factor_actual)})
