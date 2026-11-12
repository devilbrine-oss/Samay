"""Multi-harmonic fusion of per-harmonic ENF traces.

Design rules
------------
1. **Never average away disagreement.**  When ≥ 2 harmonics are valid in a
   frame and the spread of their fundamental-equivalent values exceeds
   ``cfg.quality.harmonic_disagreement_max_hz``, the frame is flagged in
   ``disagreement_mask`` and the fused value is set invalid (NaN).
2. **Single harmonic fallback.**  If only one harmonic is valid in a frame,
   its value is used as-is (``n_used == 1``).
3. **Fusion methods**
   - ``inverse_variance``: ``w_k = 1/σ_k²`` (σ floored at 1 mHz)
   - ``quality_weighted``: ``w_k ∝ 10^(snr_k/10)``
   - ``unweighted``: ``w_k = 1`` where valid

Fused σ₀
--------
For inverse-variance weights the *theoretical* fused std is
``σ_fused = 1 / sqrt(Σ w_k)``.  For the other methods σ_fused is computed
as the weighted average of the per-harmonic σ (heuristic — not a calibrated
uncertainty).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from app.dsp.harmonics import HarmonicProduct
from app.physics.config import ExtractionConfig


@dataclass
class FusionResult:
    """Output of :func:`fuse_harmonics`.

    Attributes
    ----------
    freq0_hz : np.ndarray (float64)
        Fused fundamental-equivalent frequency per frame; NaN where
        invalid (no usable harmonics OR disagreement).
    sigma0_hz : np.ndarray (float64)
        Fused σ estimate (fundamental Hz).  See module docstring.
    valid : np.ndarray (bool)
        Frame contributes to the fused trace.
    times_s : np.ndarray (float64)
        Frame-centre times (identical to the inputs' grid).
    weights : dict[int, np.ndarray]
        Per-harmonic per-frame weights (0 where that harmonic is unused).
    mean_weight : dict[int, float]
        Mean weight per harmonic across frames.
    disagreement_mask : np.ndarray (bool)
        Frames where ≥ 2 harmonics disagreed beyond tolerance (these
        frames are invalid in the fused trace).
    n_used : np.ndarray (int)
        Number of harmonics contributing per frame.
    method : str
        Fusion method used (matches ``cfg.fusion_method``).
    """

    freq0_hz: np.ndarray
    sigma0_hz: np.ndarray
    valid: np.ndarray
    times_s: np.ndarray
    weights: dict[int, np.ndarray]
    mean_weight: dict[int, float]
    disagreement_mask: np.ndarray
    n_used: np.ndarray
    method: str


def fuse_harmonics(
    products: dict[int, HarmonicProduct], cfg: ExtractionConfig
) -> FusionResult:
    """Fuse per-harmonic traces into a single fundamental-equivalent trace.

    Parameters
    ----------
    products : dict[int, HarmonicProduct]
        At least one product.  All products must share the same ``times_s``
        grid (same length and values to 1e-9 tolerance).
    cfg : ExtractionConfig
        ``cfg.fusion_method`` and ``cfg.quality.harmonic_disagreement_max_hz``
        are used.

    Returns
    -------
    FusionResult

    Raises
    ------
    ValueError
        If ``products`` is empty or the frame grids differ.

    Notes
    -----
    ``inverse_variance`` σ floor: 1 mHz (per B3-D2 prompt).
    """
    if not products:
        raise ValueError("products must not be empty")
    ks = sorted(products.keys())
    times_ref = products[ks[0]].times_s
    n_frames = int(times_ref.size)
    for k in ks[1:]:
        t = products[k].times_s
        if t.shape != times_ref.shape or not np.allclose(t, times_ref, atol=1e-9):
            raise ValueError(
                f"products[{k}].times_s does not match products[{ks[0]}].times_s"
            )

    n_k = len(ks)
    f0_mat = np.full((n_k, n_frames), np.nan, dtype=np.float64)
    valid_mat = np.zeros((n_k, n_frames), dtype=bool)
    snr_mat = np.full((n_k, n_frames), np.nan, dtype=np.float64)
    sigma_mat = np.full((n_k, n_frames), np.nan, dtype=np.float64)

    for i, k in enumerate(ks):
        p = products[k]
        f0_mat[i] = p.freq0_hz
        valid_mat[i] = p.valid & np.isfinite(p.freq0_hz)
        snr_mat[i] = p.snr_db
        sigma_mat[i] = p.sigma0_hz

    # ---- weights
    method = str(cfg.fusion_method)
    if method == "inverse_variance":
        sigma_floor = 1e-3
        sigma_safe = np.where(valid_mat, np.fmax(sigma_mat, sigma_floor), 1.0)
        w_mat = np.where(valid_mat, 1.0 / (sigma_safe ** 2), 0.0)
    elif method == "quality_weighted":
        snr_lin = np.where(valid_mat & np.isfinite(snr_mat), 10.0 ** (snr_mat / 10.0), 0.0)
        w_mat = np.where(valid_mat, snr_lin, 0.0)
    elif method == "unweighted":
        w_mat = np.where(valid_mat, 1.0, 0.0)
    else:
        raise ValueError(f"Unknown fusion_method: {method!r}")

    # ---- disagreement
    disagreement = np.zeros(n_frames, dtype=bool)
    tol = float(cfg.quality.harmonic_disagreement_max_hz)
    for t in range(n_frames):
        col = valid_mat[:, t]
        n_here = int(col.sum())
        if n_here < 2:
            continue
        vals = f0_mat[col, t]
        if float(vals.max() - vals.min()) > tol:
            disagreement[t] = True

    # ---- fused value
    w_sum = w_mat.sum(axis=0)
    n_used = (w_mat > 0).sum(axis=0).astype(np.int64)
    has_any = w_sum > 0

    fused_f0 = np.full(n_frames, np.nan, dtype=np.float64)
    if has_any.any():
        weighted = (w_mat * np.where(np.isnan(f0_mat), 0.0, f0_mat)).sum(axis=0)
        fused_f0[has_any] = weighted[has_any] / w_sum[has_any]

    # ---- fused sigma
    fused_sigma = np.full(n_frames, np.nan, dtype=np.float64)
    if method == "inverse_variance":
        fused_sigma[has_any] = 1.0 / np.sqrt(w_sum[has_any])
    else:
        sigma_safe = np.where(valid_mat & np.isfinite(sigma_mat), sigma_mat, 0.0)
        num = (w_mat * sigma_safe).sum(axis=0)
        fused_sigma[has_any] = num[has_any] / w_sum[has_any]

    # ---- validity
    fused_valid = has_any & ~disagreement
    fused_f0 = np.where(fused_valid, fused_f0, np.nan)
    fused_sigma = np.where(fused_valid, fused_sigma, np.nan)

    # ---- per-frame normalised weights (sum to 1 across harmonics where used)
    # The raw weights above are relative precisions (1/σ² can be ~1e6); exposing them
    # as "weights" made every consumer (fusion_weights, dashboards) see numbers that
    # do not sum to 1. Normalise per frame for reporting only; the fused value and σ
    # above are computed from the raw precisions, which is equivalent.
    w_norm = np.zeros_like(w_mat)
    if has_any.any():
        w_norm[:, has_any] = w_mat[:, has_any] / w_sum[has_any]

    mean_weight: dict[int, float] = {}
    weights: dict[int, np.ndarray] = {}
    for i, k in enumerate(ks):
        weights[k] = w_norm[i].copy()
        tot = float(w_norm[i].sum())
        mean_weight[k] = tot / n_frames if n_frames > 0 else 0.0

    return FusionResult(
        freq0_hz=fused_f0,
        sigma0_hz=fused_sigma,
        valid=fused_valid,
        times_s=times_ref.copy(),
        weights=weights,
        mean_weight=mean_weight,
        disagreement_mask=disagreement,
        n_used=n_used,
        method=method,
    )
