"""Edit-detection orchestrator: ``detect_edits_array`` (CONTRACT §3).

Philosophy (repeated for every module in this batch)
====================================================
Edit detection is a **separate question** from timestamp matching.  Output is
a list of suspicious event intervals for expert review — **never** "this was
edited".  Natural grid events, dropouts, and estimator failures can mimic
edits.  Edits that preserve continuity (aligned cuts, crossfades, cuts at
integer multiples of the period) may be **invisible** to any or all of the
detectors.  Provisional thresholds (``EditConfig``) are not validated until a
false-alarm study has been run; ``detector_validated`` stays ``False`` until
then.

Pipeline
--------
1. Precondition: valid_fraction ≥ cfg.min_valid_fraction.
2. First difference → robust standardise (robust to injected jumps).
3. (a) jump candidates (|r| ≥ cfg.jump_z_threshold),
   (b) two-sided CUSUM (k=cfg.cusum_k, h=cfg.cusum_h),
   (c) optional phase-residual spikes (|z| ≥ cfg.phase_z_threshold) if a
       ``narrowband_phase`` product was supplied,
   (d) time-scale estimate vs cfg.time_scale_threshold.
4. Merge candidates whose intervals lie within cfg.merge_gap_s.
5. Score = max over detectors of (|stat| / threshold).  Drop events whose
   score < cfg.min_event_score.
6. Add ``gaps_s`` (valid-data gaps ≥ 3 samples); a gap edge is **never**
   double-reported as an edit.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from app.detection.cusum import cusum_two_sided, long_run_sigma
from app.detection.frequency_changes import (
    first_difference,
    jump_candidates,
    robust_baseline,
    standardized_residual,
)
from app.detection.phase import PhaseProduct, phase_residual
from app.detection.time_scale import estimate_time_scale
from app.dsp.types import FrequencyTrace
from app.physics.config import EditConfig


@dataclass
class EditEventData:
    event_id: str
    time_start_s: float
    time_end_s: float
    detectors: list[str]
    score: float
    class_hint: str
    features: dict[str, float]


@dataclass
class EditEngineResult:
    events: list[EditEventData]
    t_s: np.ndarray
    residual_z: np.ndarray
    cusum_pos: np.ndarray
    cusum_neg: np.ndarray
    phase_t_s: Optional[np.ndarray] = None
    phase_residual_z: Optional[np.ndarray] = None
    time_scale: Optional[float] = None
    time_scale_sigma: Optional[float] = None
    gaps_s: list[tuple[float, float]] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    reason_codes: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- helpers


def _find_gaps(valid: np.ndarray, min_gap: int = 3) -> list[tuple[int, int]]:
    """Runs of ≥ `min_gap` consecutive invalid samples. Returns [(start, end_excl)]."""
    v = np.asarray(valid, dtype=bool)
    n = int(v.shape[0])
    gaps: list[tuple[int, int]] = []
    i = 0
    while i < n:
        if not v[i]:
            start = i
            while i < n and not v[i]:
                i += 1
            if i - start >= int(min_gap):
                gaps.append((start, i))
        else:
            i += 1
    return gaps


def _merge_candidates(events: list[dict], gap: float) -> list[list[dict]]:
    """Group events whose time intervals overlap within `gap` seconds."""
    if not events:
        return []
    events = sorted(events, key=lambda e: (e["t_start"], e["t_end"]))
    groups: list[list[dict]] = []
    current: list[dict] = [events[0]]
    cur_end = events[0]["t_end"]
    for ev in events[1:]:
        if ev["t_start"] <= cur_end + gap:
            current.append(ev)
            cur_end = max(cur_end, ev["t_end"])
        else:
            groups.append(current)
            current = [ev]
            cur_end = ev["t_end"]
    groups.append(current)
    return groups


def _classify(detectors: list[str]) -> str:
    s = set(detectors)
    if s == {"time_scale"}:
        return "speed_change"
    if ("frequency_jump" in s or "phase" in s) and "cusum" in s:
        return "cut_or_splice"
    return "unknown"


# --------------------------------------------------------------------------- orchestrator


def detect_edits_array(
    trace: FrequencyTrace,
    cfg: EditConfig,
    *,
    narrowband_phase: Optional[PhaseProduct] = None,
) -> EditEngineResult:
    """Run all detectors on a single frequency trace.

    Parameters
    ----------
    trace : FrequencyTrace
        Frequency trace (fundamental-equivalent).  ``t_s`` in seconds; ``valid``
        obeys the contract invariant (True ⇒ finite freq_hz).
    cfg : EditConfig
        Thresholds; see ``app.physics.config``.
    narrowband_phase : PhaseProduct or None
        If provided, the phase-continuity detector runs; otherwise it is
        skipped and a limitation is recorded.

    Returns
    -------
    EditEngineResult
        See module docstring.  All events are sorted by ``time_start_s``.
    """
    limitations: list[str] = [
        "Flags indicate suspicious signal behaviour, not proof of editing",
        "Natural grid events, dropouts or estimator failures can mimic edits",
        "Edits preserving phase continuity (aligned cuts, crossfades, integer-period cuts) may be invisible",
    ]
    reasons: list[str] = []
    if not cfg.detector_validated:
        reasons.append("EDIT_DETECTOR_UNVALIDATED")
        limitations.append(
            "Edit detector thresholds are PROVISIONAL, not validated on real data"
        )

    n = len(trace)
    if n == 0:
        limitations.append("empty trace — no edit analysis possible")
        return EditEngineResult(
            events=[],
            t_s=np.array([], dtype=np.float64),
            residual_z=np.array([], dtype=np.float64),
            cusum_pos=np.array([], dtype=np.float64),
            cusum_neg=np.array([], dtype=np.float64),
            limitations=limitations,
            reason_codes=reasons,
        )

    t_s = np.asarray(trace.t_s, dtype=np.float64)

    if trace.valid_fraction < cfg.min_valid_fraction:
        limitations.append(
            f"valid_fraction {trace.valid_fraction:.3f} < {cfg.min_valid_fraction}: "
            "insufficient valid data for edit analysis"
        )
        return EditEngineResult(
            events=[],
            t_s=t_s.copy(),
            residual_z=np.full(n, np.nan),
            cusum_pos=np.zeros(n),
            cusum_neg=np.zeros(n),
            limitations=limitations,
            reason_codes=reasons,
        )

    # ------------------------------------------------------------------ first differences
    d, d_valid = first_difference(trace.freq_hz, trace.valid)
    mu_d, sigma_d = robust_baseline(d, d_valid, mode=cfg.baseline)
    r = standardized_residual(d, d_valid, mu_d, sigma_d)

    # ------------------------------------------------------------------ gaps (not edits)
    raw_gaps = _find_gaps(trace.valid, min_gap=3)
    step_s = float(trace.step_s)
    gaps_s = [(float(t_s[lo]), float(t_s[hi - 1]) + step_s) for lo, hi in raw_gaps]

    # ------------------------------------------------------------------ detector (a): jumps
    jump_idx = jump_candidates(r, cfg.jump_z_threshold)
    candidates: list[dict] = []
    for idx in jump_idx:
        t_center = float(t_s[idx])
        candidates.append(
            {
                "t_start": t_center - step_s / 2.0,
                "t_end": t_center + step_s / 2.0,
                "detector": "frequency_jump",
                "score": float(abs(r[idx]) / cfg.jump_z_threshold),
                "raw": float(abs(r[idx])),
            }
        )

    # ------------------------------------------------------------------ detector (b): CUSUM
    # The CUSUM's ARL0 (and hence h) assumes IID unit-variance increments.  Real
    # ENF first differences are NOT iid: the wander is smooth, so their lag-1
    # autocorrelation is ~0.97 and the long-run variance is ~50x the sample
    # variance.  Dividing by that inflation factor restores the scale the
    # threshold was calibrated for — without it, ordinary wander drifts the
    # statistic far past h on clean audio (measured seg_max = 34 at h = 8 on the
    # clean A_original clip, i.e. a false EDIT_INDICATORS on every scenario).
    cusum = cusum_two_sided(r / long_run_sigma(r), k=cfg.cusum_k, h=cfg.cusum_h)
    for (start, end), _onset in zip(cusum.alarms, cusum.onset_idx):
        seg_pos = cusum.s_pos[start : end + 1]
        seg_neg = cusum.s_neg[start : end + 1]
        seg_pos = seg_pos[np.isfinite(seg_pos)]
        seg_neg = seg_neg[np.isfinite(seg_neg)]
        seg_max = max(
            float(seg_pos.max()) if seg_pos.size else 0.0,
            float(seg_neg.max()) if seg_neg.size else 0.0,
        )
        candidates.append(
            {
                "t_start": float(t_s[max(0, start - 1)]),
                "t_end": float(t_s[min(n - 1, end)]),
                "detector": "cusum",
                "score": seg_max / float(cfg.cusum_h),
                "raw": seg_max,
            }
        )

    # ------------------------------------------------------------------ detector (c): phase
    phase_t: Optional[np.ndarray] = None
    phase_z: Optional[np.ndarray] = None
    if narrowband_phase is not None:
        try:
            phase_t, phase_z = phase_residual(narrowband_phase, step_s=step_s)
        except Exception as exc:  # pragma: no cover - defensive
            phase_t, phase_z = None, None
            limitations.append(f"phase residual failed: {exc}")
        if phase_z is not None and phase_z.size > 0:
            hits = np.abs(phase_z) >= cfg.phase_z_threshold
            for i_hit in np.flatnonzero(hits):
                t_hit = float(phase_t[i_hit])
                candidates.append(
                    {
                        "t_start": t_hit - step_s / 2.0,
                        "t_end": t_hit + step_s / 2.0,
                        "detector": "phase",
                        "score": float(abs(phase_z[i_hit]) / cfg.phase_z_threshold),
                        "raw": float(abs(phase_z[i_hit])),
                    }
                )
    else:
        limitations.append(
            "phase-residual detector not run (no narrowband_phase provided); "
            "continuity-preserving cuts may be missed"
        )

    # ------------------------------------------------------------------ detector (d): time-scale
    a_hat, sigma_a = estimate_time_scale(
        trace.freq_hz, trace.valid, trace.sigma_hz, nominal_hz=cfg.nominal_hz
    )
    time_scale_fired = (
        np.isfinite(a_hat)
        and np.isfinite(sigma_a)
        and abs(a_hat - 1.0) > cfg.time_scale_threshold
    )

    # ------------------------------------------------------------------ merge & build events
    groups = _merge_candidates(candidates, gap=cfg.merge_gap_s)
    events: list[EditEventData] = []
    for j, group in enumerate(groups):
        t_start = min(ev["t_start"] for ev in group)
        t_end = max(ev["t_end"] for ev in group)
        detectors = sorted(set(ev["detector"] for ev in group))
        score = max(ev["score"] for ev in group)
        features: dict[str, float] = {}
        for ev in group:
            features[f"{ev['detector']}_score"] = float(ev["score"])
            features[f"{ev['detector']}_raw"] = float(ev["raw"])
        if score < cfg.min_event_score:
            continue
        events.append(
            EditEventData(
                event_id=f"ED-{j+1:04d}",
                time_start_s=float(t_start),
                time_end_s=float(t_end),
                detectors=detectors,
                score=float(score),
                class_hint=_classify(detectors),
                features=features,
            )
        )

    # Time-scale event is added separately (its interval is the whole trace)
    if time_scale_fired:
        score_ts = abs(a_hat - 1.0) / float(cfg.time_scale_threshold)
        if score_ts >= cfg.min_event_score:
            events.append(
                EditEventData(
                    event_id=f"ED-TS-{len(events)+1:04d}",
                    time_start_s=float(t_s[0]),
                    time_end_s=float(t_s[-1]),
                    detectors=["time_scale"],
                    score=float(score_ts),
                    class_hint="speed_change",
                    features={
                        "a_hat": float(a_hat),
                        "sigma_a": float(sigma_a) if np.isfinite(sigma_a) else float("nan"),
                        "deviation": float(abs(a_hat - 1.0)),
                    },
                )
            )
            if "TIME_SCALE_ANOMALY" not in reasons:
                reasons.append("TIME_SCALE_ANOMALY")

    events.sort(key=lambda e: e.time_start_s)
    if events and "EDIT_EVENTS_FLAGGED" not in reasons:
        reasons.append("EDIT_EVENTS_FLAGGED")

    return EditEngineResult(
        events=events,
        t_s=t_s.copy(),
        residual_z=r,
        cusum_pos=cusum.s_pos,
        cusum_neg=cusum.s_neg,
        phase_t_s=phase_t,
        phase_residual_z=phase_z,
        time_scale=float(a_hat) if np.isfinite(a_hat) else None,
        time_scale_sigma=float(sigma_a) if np.isfinite(sigma_a) else None,
        gaps_s=gaps_s,
        limitations=limitations,
        reason_codes=reasons,
    )
