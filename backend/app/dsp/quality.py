"""Per-harmonic and overall ENF quality classification.

The returned dict is shaped to slot directly into ``QualityResult`` /
``HarmonicQuality`` Pydantic models (the services layer adds
``algorithm_version`` / ``config_hash`` / ``evidence_id``).

Rules (all thresholds from ``ExtractionConfig.quality``):

* A harmonic is **usable** when median SNR ≥ ``snr_usable_db``,
  valid fraction ≥ ``valid_fraction_usable``, and tracking continuity
  ≥ 0.7.
* ``quality_class = "usable"`` requires ≥ 1 usable harmonic, fused (or
  primary) valid fraction ≥ ``valid_fraction_usable``, duration ≥
  ``min_usable_duration_s``, and clipping ≤ ``max_clipping_ratio``.
* ``quality_class = "weak"`` when some harmonic has SNR ≥ ``snr_weak_db``
  and valid fraction ≥ ``valid_fraction_weak``; otherwise ``"unusable"``.
* ``enf_detected`` requires a harmonic whose SNR and validity pass the
  *weak* thresholds, whose tracking continuity is ≥ 0.5, AND whose
  fundamental has non-trivial wander: ``freq0_std_hz < 1 mHz`` over
  ≥ 60 s of valid track is treated as a **constant artificial peak**,
  not ENF.
"""
from __future__ import annotations

import numpy as np

from app.dsp.fusion import FusionResult
from app.dsp.harmonics import HarmonicProduct
from app.physics.config import ExtractionConfig


# --------------------------------------------------------------------------- helpers
def _safe_nanmedian(x: np.ndarray) -> float:
    if x.size == 0 or not np.any(np.isfinite(x)):
        return float("nan")
    return float(np.nanmedian(x))


def _safe_nanpercentile(x: np.ndarray, q: float) -> float:
    if x.size == 0 or not np.any(np.isfinite(x)):
        return float("nan")
    return float(np.nanpercentile(x, q))


def _tracking_continuity(
    p: HarmonicProduct, jump_sigma_hz_per_s: float, step_s: float
) -> float:
    """Fraction of consecutive valid frame pairs with |Δf0| ≤ 3·σ·step."""
    f0 = p.freq0_hz
    valid = np.isfinite(f0)
    if valid.sum() < 2:
        return 0.0
    diff = np.diff(f0)
    pair_valid = valid[:-1] & valid[1:]
    n_pairs = int(pair_valid.sum())
    if n_pairs == 0:
        return 0.0
    threshold = 3.0 * float(jump_sigma_hz_per_s) * float(step_s)
    good = np.abs(diff[pair_valid]) <= threshold
    return float(good.mean())


def _harmonic_all_nan(p: HarmonicProduct) -> bool:
    return not np.any(np.isfinite(p.freq0_hz))


def _any_harmonic_weak(
    products: dict[int, HarmonicProduct], cfg: ExtractionConfig
) -> bool:
    for p in products.values():
        snr_med = _safe_nanmedian(p.snr_db)
        valid_frac = float(p.valid.mean()) if p.valid.size > 0 else 0.0
        if (
            np.isfinite(snr_med)
            and snr_med >= cfg.quality.snr_weak_db
            and valid_frac >= cfg.quality.valid_fraction_weak
        ):
            return True
    return False


# --------------------------------------------------------------------------- main entry
def compute_quality(
    products: dict[int, HarmonicProduct],
    fusion: FusionResult | None,
    audio_stats: dict,
    duration_s: float,
    cfg: ExtractionConfig,
) -> dict:
    """Classify ENF quality per harmonic and overall.

    Parameters
    ----------
    products : dict[int, HarmonicProduct]
        Per-harmonic extraction products (may be empty).
    fusion : FusionResult or None
        Output of :func:`fuse_harmonics` if available.
    audio_stats : dict
        Must contain at least ``"clipping_ratio"`` (float in 0..1).  May
        contain ``"noise_floor_db"``.
    duration_s : float
        Audio duration in seconds.
    cfg : ExtractionConfig

    Returns
    -------
    dict
        Keys match ``QualityResult`` / ``HarmonicQuality`` fields:
        ``quality_class``, ``enf_detected``, ``usable_harmonics``,
        ``harmonic_quality``, ``clipping_ratio``, ``noise_floor_db``,
        ``spectral_entropy_median``, ``valid_window_fraction``,
        ``harmonic_consistency_hz``, ``reason_codes``, ``reasons``.

    Notes
    -----
    This function **never raises** for degenerate products — all-NaN,
    empty-dict, etc. return ``quality_class="unusable"`` with reasons.
    """
    clipping_ratio = float(audio_stats.get("clipping_ratio", 0.0))
    noise_floor_db = audio_stats.get("noise_floor_db", None)

    if not products:
        return {
            "quality_class": "unusable",
            "enf_detected": False,
            "usable_harmonics": [],
            "harmonic_quality": [],
            "clipping_ratio": clipping_ratio,
            "noise_floor_db": noise_floor_db,
            "spectral_entropy_median": None,
            "valid_window_fraction": 0.0,
            "harmonic_consistency_hz": None,
            "reason_codes": ["NO_USABLE_ENF"],
            "reasons": ["No harmonics were successfully extracted"],
        }

    # ---- per-harmonic quality
    harmonic_quality: list[dict] = []
    usable_harmonics: list[int] = []
    for k in sorted(products.keys()):
        p = products[k]
        snr_med = _safe_nanmedian(p.snr_db)
        snr_p10 = _safe_nanpercentile(p.snr_db, 10.0)
        sharp_med = _safe_nanmedian(p.peak_sharpness)
        valid_frac = float(p.valid.mean()) if p.valid.size > 0 else 0.0
        cont = _tracking_continuity(
            p, float(cfg.jump_sigma_hz_per_s), float(cfg.hop_s)
        )
        f0_valid = p.freq0_hz[np.isfinite(p.freq0_hz)]
        f0_std = float(np.std(f0_valid)) if f0_valid.size >= 2 else float("nan")

        usable = bool(
            np.isfinite(snr_med)
            and snr_med >= cfg.quality.snr_usable_db
            and valid_frac >= cfg.quality.valid_fraction_usable
            and cont >= 0.7
        )

        harmonic_quality.append({
            "harmonic": int(k),
            "nominal_centre_hz": float(k * cfg.nominal_hz),
            "snr_db_median": None if not np.isfinite(snr_med) else float(snr_med),
            "snr_db_p10": None if not np.isfinite(snr_p10) else float(snr_p10),
            "peak_sharpness_median": None if not np.isfinite(sharp_med) else float(sharp_med),
            "valid_fraction": valid_frac,
            "tracking_continuity": cont,
            "freq0_std_hz": None if not np.isfinite(f0_std) else float(f0_std),
            "usable": usable,
        })
        if usable:
            usable_harmonics.append(int(k))

    n_usable = len(usable_harmonics)

    # ---- fused (or primary) valid fraction
    if fusion is not None:
        fused_valid_frac = float(fusion.valid.mean()) if fusion.valid.size > 0 else 0.0
    else:
        k_prim = cfg.primary_harmonic
        if k_prim in products:
            fused_valid_frac = float(products[k_prim].valid.mean())
        else:
            fused_valid_frac = 0.0

    # ---- quality class
    if (
        n_usable >= 1
        and fused_valid_frac >= cfg.quality.valid_fraction_usable
        and duration_s >= cfg.quality.min_usable_duration_s
        and clipping_ratio <= cfg.quality.max_clipping_ratio
    ):
        quality_class = "usable"
    elif _any_harmonic_weak(products, cfg):
        quality_class = "weak"
    else:
        quality_class = "unusable"

    # ---- ENF detection (constant-peak rejection + harmonic agreement)
    enf_detected = False
    const_peak_reason: str | None = None
    # Peaks that the individual harmonics disagree about are not one fundamental:
    # ENF is a single f0 whose harmonics move together.  Without this, noise peaks
    # near the nominal centres (D_no_enf: speech-like noise, harmonic
    # disagreement 100% of frames) were reported as enf_detected = True.
    harmonics_agree = True
    if fusion is not None and fusion.disagreement_mask.size > 0:
        harmonics_agree = float(fusion.disagreement_mask.mean()) <= 0.2
    if not harmonics_agree:
        const_peak_reason = (
            "peaks present but the harmonics disagree on the fundamental "
            f"({float(fusion.disagreement_mask.mean()) * 100:.1f}% of frames)"
        )
    for k in ([] if not harmonics_agree else sorted(products.keys())):
        p = products[k]
        snr_med = _safe_nanmedian(p.snr_db)
        valid_frac = float(p.valid.mean()) if p.valid.size > 0 else 0.0
        cont = _tracking_continuity(
            p, float(cfg.jump_sigma_hz_per_s), float(cfg.hop_s)
        )
        if not (
            np.isfinite(snr_med)
            and snr_med >= cfg.quality.snr_weak_db
            and valid_frac >= cfg.quality.valid_fraction_weak
            and cont >= 0.5
        ):
            continue
        f0_valid = p.freq0_hz[np.isfinite(p.freq0_hz)]
        if f0_valid.size < 2:
            continue
        f0_std = float(np.std(f0_valid))
        dur_valid = valid_frac * float(duration_s)
        if dur_valid >= 60.0 and f0_std < 1e-3:
            const_peak_reason = (
                "peak present but time variation not trackable "
                f"(f0 std {f0_std * 1e3:.2f} mHz over {dur_valid:.0f} s)"
            )
            continue
        enf_detected = True
        break

    # ---- reasons
    reason_codes: list[str] = []
    reasons: list[str] = []

    if n_usable == 0:
        all_nan = all(_harmonic_all_nan(products[k]) for k in products)
        if all_nan:
            reason_codes.append("NO_USABLE_ENF")
            reasons.append("All extracted harmonics have empty tracks")
        elif not _any_harmonic_weak(products, cfg):
            reason_codes.append("LOW_SNR")
            reasons.append(
                f"No harmonic has median SNR >= {cfg.quality.snr_weak_db} dB "
                f"with valid fraction >= {cfg.quality.valid_fraction_weak}"
            )
        else:
            reason_codes.append("NO_USABLE_ENF")
            reasons.append("No harmonic satisfied all usability criteria")

    if duration_s < cfg.quality.min_usable_duration_s:
        reason_codes.append("SHORT_DURATION")
        reasons.append(
            f"Audio duration {duration_s:.1f} s < "
            f"{cfg.quality.min_usable_duration_s} s threshold"
        )

    if fusion is not None and fusion.disagreement_mask.size > 0:
        dis_frac = float(fusion.disagreement_mask.mean())
        if dis_frac > 0.2:
            reason_codes.append("HARMONIC_DISAGREEMENT")
            reasons.append(
                f"Harmonics disagree in {dis_frac * 100:.1f}% of frames "
                "(>20% threshold)"
            )

    if clipping_ratio > cfg.quality.max_clipping_ratio:
        reasons.append(
            f"Clipping ratio {clipping_ratio * 100:.2f}% exceeds "
            f"{cfg.quality.max_clipping_ratio * 100:.2f}% threshold"
        )

    if const_peak_reason is not None and not enf_detected:
        reasons.append(const_peak_reason)

    # ---- ancillary stats
    spec_ent_all = np.concatenate(
        [p.spectral_entropy[np.isfinite(p.spectral_entropy)] for p in products.values()]
    ) if products else np.empty(0)
    spectral_entropy_median = (
        float(np.median(spec_ent_all)) if spec_ent_all.size > 0 else None
    )

    h_cons: float | None = None
    if len(usable_harmonics) >= 2:
        diffs: list[np.ndarray] = []
        for i, k1 in enumerate(usable_harmonics):
            for k2 in usable_harmonics[i + 1:]:
                f1 = products[k1].freq0_hz
                f2 = products[k2].freq0_hz
                both = np.isfinite(f1) & np.isfinite(f2)
                if both.any():
                    diffs.append(np.abs(f1[both] - f2[both]))
        if diffs:
            h_cons = float(np.median(np.concatenate(diffs)))

    return {
        "quality_class": quality_class,
        "enf_detected": bool(enf_detected),
        "usable_harmonics": usable_harmonics,
        "harmonic_quality": harmonic_quality,
        "clipping_ratio": clipping_ratio,
        "noise_floor_db": None if noise_floor_db is None else float(noise_floor_db),
        "spectral_entropy_median": spectral_entropy_median,
        "valid_window_fraction": float(fused_valid_frac),
        "harmonic_consistency_hz": h_cons,
        "reason_codes": reason_codes,
        "reasons": reasons,
    }
