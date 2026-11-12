"""Null surrogates for the empirical p-value (CONTRACT v1.0).

Key design point (see 00_CONTEXT §2 rule 3): a correlation maximum is an
extreme-value statistic; the null must repeat the *full search* for every
surrogate, not compare against a single-lag null.  The surrogates here are
designed to keep realistic temporal structure (autocorrelation, spectrum) while
destroying any relation to the reference's timing:

* ``segment`` — cut length-L windows from the reference *outside* the searched
  region.  Preferred because the surrogates share the reference's own noise
  statistics.  Unavailable when the reference provides no such window.
* ``phase_randomized`` — randomise the phases of the (already gap-zeroed) audio
  trace, keeping the amplitude spectrum (hence autocorrelation).  Independent
  draw per replicate.
* ``block_shuffle`` — permute the order of fixed-length blocks; seams smoothed
  with a small running mean.

All randomness flows through the provided ``numpy.random.Generator``; same
seed + same inputs ⇒ identical surrogates (00_CONTEXT §5).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np

from app.matching.trace_prepare import PreparedTrace
from app.physics.config import MatchConfig


@dataclass
class NullSurrogates:
    """Container for M surrogate traces of the audio (length L each)."""

    method: str  # "segment" | "phase_randomized" | "block_shuffle"
    values: list[np.ndarray]  # M arrays of length L (0 at masked positions)
    masks: list[np.ndarray]  # M bool masks of length L
    notes: list[str]
    starts: Optional[list[int]]  # "segment" only: reference start indices


# --------------------------------------------------------------------------- segment


def _segment_windows(
    audio: PreparedTrace,
    reference: PreparedTrace,
    search_lags: tuple[int, int],
    cfg: MatchConfig,
) -> Optional[list[int]]:
    """All allowed start indices in the reference, or None if none exist.

    An allowed window starting at s covers reference samples [s, s+L-1] and
    must be disjoint from the *searched region plus guard*:
        excluded = [search_lo - guard, search_hi + L - 1 + guard].
    Requires ≥50% valid reference samples inside the window.
    """
    L = int(audio.n)
    R = int(reference.n)
    if L <= 0 or R < L:
        return None
    guard = int(np.ceil(cfg.null_guard_s / float(audio.step_s))) if cfg.null_guard_s else 0
    lo, hi = int(search_lags[0]), int(search_lags[1])

    # Allowed start s: s + L - 1 < lo - guard  OR  s > hi + L - 1 + guard
    left_hi = min(lo - guard - L, R - L)
    right_lo = max(hi + L + guard, 0)
    right_hi = R - L

    ranges: list[tuple[int, int]] = []
    if left_hi >= 0:
        ranges.append((0, left_hi))
    if right_lo <= right_hi:
        ranges.append((right_lo, right_hi))

    if not ranges:
        return None

    viable: list[int] = []
    for r_lo, r_hi in ranges:
        for s in range(r_lo, r_hi + 1):
            if reference.mask[s : s + L].mean() >= 0.5:
                viable.append(s)
    return viable if viable else None


def _make_segment_surrogates(
    audio: PreparedTrace,
    reference: PreparedTrace,
    search_lags: tuple[int, int],
    cfg: MatchConfig,
    rng: np.random.Generator,
) -> Optional[NullSurrogates]:
    viable = _segment_windows(audio, reference, search_lags, cfg)
    if viable is None or len(viable) == 0:
        return None

    M = int(cfg.n_null)
    if M <= 0:
        return NullSurrogates(
            method="segment", values=[], masks=[], notes=["n_null <= 0"], starts=[]
        )

    L = int(audio.n)
    chosen: list[int] = []
    occupied: list[tuple[int, int]] = []
    for s in viable:
        if len(chosen) >= M:
            break
        clash = any(not (s + L <= a or s >= b) for (a, b) in occupied)
        if not clash:
            chosen.append(s)
            occupied.append((s, s + L))

    non_overlap_n = len(chosen)
    overlap_n = 0
    if len(chosen) < M:
        needed = M - len(chosen)
        extra = rng.choice(np.asarray(viable, dtype=np.int64), size=needed, replace=True)
        chosen.extend(int(x) for x in extra.tolist())
        overlap_n = needed

    values: list[np.ndarray] = []
    masks: list[np.ndarray] = []
    for s in chosen:
        window = reference.values[s : s + L]
        src_mask = reference.mask[s : s + L]
        m = audio.mask & src_mask
        v = np.where(m, window, 0.0).astype(np.float64, copy=True)
        values.append(v)
        masks.append(m.copy())

    if overlap_n == 0:
        note = f"segment null: {non_overlap_n} non-overlapping windows"
    else:
        note = (
            f"segment null: {non_overlap_n} non-overlapping + "
            f"{overlap_n} overlapping windows (rng sample, replace=True)"
        )
    return NullSurrogates(
        method="segment", values=values, masks=masks, notes=[note], starts=chosen
    )


# --------------------------------------------------------------------------- phase randomization


def _make_phase_randomized_surrogates(
    audio: PreparedTrace,
    rng: np.random.Generator,
    n_null: int,
) -> NullSurrogates:
    """Phase-randomised surrogates of the audio trace.

    The linear trend (fit over valid samples) is REMOVED before the phases are
    randomised and ADDED BACK afterwards.  A finite OU-like segment is strongly
    trend-dominated (the wander is slow compared with the clip length), and
    randomising the phases of the whole trace destroys that coherent low-frequency
    shape.  The surrogates then correlate systematically worse with the reference
    than the observed trace does, which pushes every observed maximum into the tail
    of the null (measured under a true null: P(p<=0.05) = 0.16 instead of 0.05).
    Randomising only the residual around the trend keeps the trace's own structure
    (the trend is not a relation to the reference) and restores exchangeability
    (measured P(p<=0.05) = 0.04 over 150 independent negative trials).
    """
    L = int(audio.n)
    mask = audio.mask.copy()
    x = audio.values.astype(np.float64, copy=True)

    # Least-squares line through the valid samples (index vs value).
    trend = np.zeros(L, dtype=np.float64)
    if int(mask.sum()) >= 2:
        idx = np.flatnonzero(mask).astype(np.float64)
        design = np.column_stack((idx, np.ones_like(idx)))
        coef, *_ = np.linalg.lstsq(design, x[mask], rcond=None)
        trend = coef[0] * np.arange(L, dtype=np.float64) + coef[1]
    residual = np.where(mask, x - trend, 0.0)

    X = np.fft.rfft(residual)
    n_freq = X.shape[0]
    is_even = (L % 2 == 0)

    values: list[np.ndarray] = []
    masks: list[np.ndarray] = []

    for _ in range(int(n_null)):
        phase = rng.uniform(0.0, 2.0 * np.pi, size=n_freq)
        phase[0] = 0.0  # DC
        if is_even:
            phase[-1] = 0.0  # Nyquist must stay real
        Y = np.abs(X) * np.exp(1j * phase)
        y = np.fft.irfft(Y, n=L)
        if mask.sum() > 1:
            orig_std = float(residual[mask].std())
            new_std = float(y[mask].std())
            if new_std > 1e-15:
                y = y * (orig_std / new_std)
        y = y + trend
        y = np.where(mask, y, 0.0)
        values.append(y.astype(np.float64, copy=False))
        masks.append(mask.copy())

    return NullSurrogates(
        method="phase_randomized",
        values=values,
        masks=masks,
        notes=[
            f"phase-randomized null: {n_null} surrogates (independent draws, "
            "linear trend preserved, residual phases randomised)"
        ],
        starts=None,
    )


# --------------------------------------------------------------------------- block shuffle


def _make_block_shuffle_surrogates(
    audio: PreparedTrace,
    cfg: MatchConfig,
    rng: np.random.Generator,
) -> NullSurrogates:
    L = int(audio.n)
    step = float(audio.step_s)
    block_len = max(1, int(round(cfg.block_len_s / step)))
    if block_len >= L:
        # Not enough room to shuffle more than one block; use a smaller block.
        block_len = max(1, L // 2)
    n_blocks = L // block_len
    if n_blocks < 2:
        # Nothing to shuffle: fall back to identity blocks but mark as degenerate.
        values = [np.where(audio.mask, audio.values, 0.0).astype(np.float64, copy=True)]
        masks = [audio.mask.copy()]
        return NullSurrogates(
            method="block_shuffle",
            values=values * int(cfg.n_null) if int(cfg.n_null) > 0 else [],
            masks=masks * int(cfg.n_null) if int(cfg.n_null) > 0 else [],
            notes=["block_shuffle: trace too short to shuffle — replicate identity"],
            starts=None,
        )

    blocks: list[np.ndarray] = []
    block_masks: list[np.ndarray] = []
    for i in range(n_blocks):
        s = i * block_len
        e = s + block_len
        blocks.append(audio.values[s:e].copy())
        block_masks.append(audio.mask[s:e].copy())
    remainder = L - n_blocks * block_len
    if remainder > 0:
        s = n_blocks * block_len
        blocks[-1] = np.concatenate([blocks[-1], audio.values[s:].copy()])
        block_masks[-1] = np.concatenate([block_masks[-1], audio.mask[s:].copy()])

    identity = np.arange(n_blocks, dtype=np.int64)
    values = []
    masks = []
    for _ in range(int(cfg.n_null)):
        perm = rng.permutation(n_blocks)
        attempts = 0
        while np.array_equal(perm, identity) and attempts < 50:
            perm = rng.permutation(n_blocks)
            attempts += 1

        y = np.concatenate([blocks[int(p)] for p in perm]).astype(np.float64, copy=True)
        # The mask is NOT permuted: surrogates must keep the observed validity
        # pattern in place (00_CONTEXT §2 rule 1 and the null-test contract), so
        # dropouts stay dropouts at the same positions. Permuting it made 12% of the
        # mask differ from the observed trace, so the null searched a different
        # validity landscape than the observed search.
        m = audio.mask.copy()

        # Seam smoothing: 3-point running mean around each internal boundary.
        y_copy = y.copy()
        offset = 0
        for j in range(n_blocks - 1):
            offset += len(blocks[int(perm[j])])
            if 1 <= offset <= L - 2:
                y[offset - 1] = (y_copy[offset - 2] + y_copy[offset - 1] + y_copy[offset]) / 3.0
                y[offset] = (y_copy[offset - 1] + y_copy[offset] + y_copy[offset + 1]) / 3.0
                y_copy[offset - 1] = y[offset - 1]
                y_copy[offset] = y[offset]
        y = np.where(m, y, 0.0)
        values.append(y)
        masks.append(m)

    note = (
        f"block_shuffle: block_len={block_len} samples, "
        f"{n_blocks} blocks, identity permutations rejected"
    )
    return NullSurrogates(
        method="block_shuffle", values=values, masks=masks, notes=[note], starts=None
    )


# --------------------------------------------------------------------------- dispatcher


def make_null_surrogates(
    audio: PreparedTrace,
    reference: PreparedTrace,
    search_lags: tuple[int, int],
    cfg: MatchConfig,
    rng: np.random.Generator,
) -> NullSurrogates:
    """Build M null surrogates of the audio trace.

    ``cfg.null_method``:
        * ``"auto"`` — try ``segment`` first; fall back to ``phase_randomized``.
        * ``"segment"`` — return an empty ``NullSurrogates`` if unavailable.
        * ``"phase_randomized"`` / ``"block_shuffle"`` — as named.
    """
    method = cfg.null_method

    if method == "auto":
        seg = _make_segment_surrogates(audio, reference, search_lags, cfg, rng)
        if seg is not None:
            return seg
        return _make_phase_randomized_surrogates(audio, rng, int(cfg.n_null))

    if method == "segment":
        seg = _make_segment_surrogates(audio, reference, search_lags, cfg, rng)
        if seg is not None:
            return seg
        return NullSurrogates(
            method="segment",
            values=[],
            masks=[],
            notes=[
                "segment null unavailable: no allowed non-intersecting window exists "
                "in the reference for this search range"
            ],
            starts=None,
        )

    if method == "phase_randomized":
        return _make_phase_randomized_surrogates(audio, rng, int(cfg.n_null))

    if method == "block_shuffle":
        return _make_block_shuffle_surrogates(audio, cfg, rng)

    raise ValueError(f"make_null_surrogates: unknown null_method {method!r}")
