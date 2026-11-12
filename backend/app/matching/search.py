"""Match-search orchestrator (CONTRACT v1.0).

Pipeline (see B4-D spec):
  1. prepare both traces;
  2. fix the search lag range in advance (blueprint requirement) and record it;
  3. masked NCC over that range → S_obs = nanmax(ρ);
  4. top-k distinct peaks → candidates;
  5. null surrogates → null max scores (full-search maxima) → empirical p;
  6. uncertainty budget; claim comparison (no verdict here).
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

import numpy as np

from app.dsp.types import FrequencyTrace
from app.matching.correlation import masked_ncc
from app.matching.null_models import NullSurrogates, make_null_surrogates
from app.matching.ranking import find_distinct_peaks
from app.matching.significance import (
    empirical_p_value,
    min_achievable_p,
    null_max_scores,
)
from app.matching.trace_prepare import PreparedTrace, prepare_trace
from app.matching.uncertainty import timestamp_uncertainty_ms
from app.physics.config import MatchConfig

# B4-D spec: require at least 199 valid null replicates before reporting a p.
_MIN_NULL_REPLICATES = 199


@dataclass
class CandidateData:
    rank: int
    lag_s: float
    start_utc: Optional[datetime]
    end_utc: Optional[datetime]
    correlation: float
    overlap_count: int
    valid_fraction: float
    p_value: Optional[float]


@dataclass
class MatchEngineResult:
    searched: bool
    n_lags_tested: int
    search_start_utc: Optional[datetime]
    search_end_utc: Optional[datetime]
    lags_s: np.ndarray
    rho: np.ndarray
    candidates: list[CandidateData]
    best_correlation: Optional[float]
    secondary_correlation: Optional[float]
    null_method: Optional[str]
    null_scores: np.ndarray
    empirical_p_value: Optional[float]
    p_value_unavailable_reason: Optional[str]
    candidate_interval_utc: Optional[tuple[datetime, datetime]]
    timestamp_uncertainty_ms: Optional[float]
    uncertainty_components_ms: dict
    uncertainty_status: str
    claimed_interval_utc: Optional[tuple[datetime, datetime]]
    claim_lag_s: Optional[float]
    claim_correlation: Optional[float]
    claim_offset_from_best_s: Optional[float]
    reference_coverage_fraction: Optional[float]
    limitations: list[str]
    reason_codes: list[str]
    runtime_s: float


_STATIC_LIMITATIONS = (
    "The frequency pattern may be shared across the synchronous grid.",
    "p-value is conditional on the null model and the searched range.",
    "A high correlation is not a probability of authenticity.",
)


def _empty(
    *,
    reason_codes: list[str],
    limitations: list[str],
    runtime_s: float,
    claimed_interval_utc: Optional[tuple[datetime, datetime]] = None,
    search_start_utc: Optional[datetime] = None,
    search_end_utc: Optional[datetime] = None,
    n_lags_tested: int = 0,
    p_value_unavailable_reason: Optional[str] = None,
) -> MatchEngineResult:
    return MatchEngineResult(
        searched=False,
        n_lags_tested=int(n_lags_tested),
        search_start_utc=search_start_utc,
        search_end_utc=search_end_utc,
        lags_s=np.array([], dtype=np.float64),
        rho=np.array([], dtype=np.float64),
        candidates=[],
        best_correlation=None,
        secondary_correlation=None,
        null_method=None,
        null_scores=np.array([], dtype=np.float64),
        empirical_p_value=None,
        p_value_unavailable_reason=p_value_unavailable_reason,
        candidate_interval_utc=None,
        timestamp_uncertainty_ms=None,
        uncertainty_components_ms={},
        uncertainty_status="uncalibrated",
        claimed_interval_utc=claimed_interval_utc,
        claim_lag_s=None,
        claim_correlation=None,
        claim_offset_from_best_s=None,
        reference_coverage_fraction=None,
        limitations=limitations,
        reason_codes=reason_codes,
        runtime_s=float(runtime_s),
    )


def run_match_search(
    audio_trace: FrequencyTrace,
    reference_trace: FrequencyTrace,
    cfg: MatchConfig,
    claimed_interval_utc: Optional[tuple[datetime, datetime]] = None,
) -> MatchEngineResult:
    """Search the audio trace against the reference trace.

    Complexity: O(M · R log R) dominated by the surrogate searches, where
    R = reference length, M = ``cfg.n_null``.  Vectorised via ``fftconvolve``.
    """
    t_start = time.monotonic()
    limitations: list[str] = list(_STATIC_LIMITATIONS)
    reason_codes: list[str] = []

    if reference_trace.t0_utc is None:
        raise ValueError("run_match_search: reference trace must have t0_utc")

    try:
        audio = prepare_trace(audio_trace, cfg)
        ref = prepare_trace(reference_trace, cfg)
    except Exception as exc:  # pragma: no cover - defensive
        return _empty(
            reason_codes=["INTERNAL_ERROR"],
            limitations=limitations + [f"prepare_trace failed: {exc}"],
            runtime_s=time.monotonic() - t_start,
            claimed_interval_utc=claimed_interval_utc,
        )

    # short audio / degenerate trace: refuse to search
    if audio.degenerate or audio.n * audio.step_s < cfg.min_overlap_s:
        limitations.append(
            "audio too short or degenerate for a meaningful search "
            f"(min_overlap_s={cfg.min_overlap_s})"
        )
        return _empty(
            reason_codes=["SEARCH_NOT_RUN"],
            limitations=limitations,
            runtime_s=time.monotonic() - t_start,
            claimed_interval_utc=claimed_interval_utc,
        )
    if ref.degenerate:
        limitations.append("reference trace is degenerate (too short / constant)")
        return _empty(
            reason_codes=["REFERENCE_QUALITY_FAILED"],
            limitations=limitations,
            runtime_s=time.monotonic() - t_start,
            claimed_interval_utc=claimed_interval_utc,
        )

    L = int(audio.n)
    R = int(ref.n)
    step_s = float(audio.step_s)
    audio_duration_s = float(L) * step_s

    # Origin of reference.values[0] in UTC (spec: reference.t0_utc + reference.t_s[0]).
    ref_origin = reference_trace.t0_utc + timedelta(seconds=float(reference_trace.t_s[0]))

    # --- 1) Fix the search lag range BEFORE looking at any score ---
    if cfg.search_start_utc is not None:
        lag_lo = int(round((cfg.search_start_utc - ref_origin).total_seconds() / step_s))
    else:
        lag_lo = 0
    if cfg.search_end_utc is not None:
        lag_hi = int(round((cfg.search_end_utc - ref_origin).total_seconds() / step_s))
    else:
        lag_hi = R - L
    lag_lo = max(0, lag_lo)
    lag_hi = min(R - L, lag_hi)

    if lag_lo > lag_hi:
        limitations.append("search range contains no feasible lags for this audio length")
        return _empty(
            reason_codes=["REFERENCE_COVERAGE_INSUFFICIENT"],
            limitations=limitations,
            runtime_s=time.monotonic() - t_start,
            claimed_interval_utc=claimed_interval_utc,
        )

    search_start_utc = ref_origin + timedelta(seconds=lag_lo * step_s)
    search_end_utc = ref_origin + timedelta(seconds=lag_hi * step_s)

    # --- 2) NCC over the fixed range ---
    min_overlap = int(np.ceil(cfg.min_overlap_s / step_s))
    ncc = masked_ncc(
        audio.values,
        audio.mask,
        ref.values,
        ref.mask,
        min_overlap=min_overlap,
        min_valid_fraction=float(cfg.min_valid_fraction),
        lag_range=(lag_lo, lag_hi),
    )
    lags = ncc.lags
    rho = ncc.rho

    if lags.size == 0 or np.all(np.isnan(rho)):
        limitations.append("no lags survived the valid-fraction / overlap constraints")
        return _empty(
            reason_codes=["REFERENCE_COVERAGE_INSUFFICIENT"],
            limitations=limitations,
            runtime_s=time.monotonic() - t_start,
            claimed_interval_utc=claimed_interval_utc,
            search_start_utc=search_start_utc,
            search_end_utc=search_end_utc,
        )

    best_idx = int(np.nanargmax(rho))
    s_obs = float(rho[best_idx])
    best_lag = int(lags[best_idx])
    best_lag_s = float(best_lag) * step_s

    # --- 3) Candidates from distinct peaks ---
    exclusion_samples = int(round(cfg.peak_exclusion_s / step_s))
    peaks = find_distinct_peaks(lags, rho, int(cfg.n_candidates), exclusion_samples)

    lag_to_idx = {int(l): i for i, l in enumerate(lags.tolist())}
    candidates: list[CandidateData] = []
    for rank, (peak_lag, peak_rho) in enumerate(peaks, start=1):
        peak_lag_i = int(peak_lag)
        idx = lag_to_idx.get(peak_lag_i)
        if idx is None:
            continue
        start_utc = ref_origin + timedelta(seconds=peak_lag_i * step_s)
        end_utc = start_utc + timedelta(seconds=audio_duration_s)
        candidates.append(
            CandidateData(
                rank=rank,
                lag_s=float(peak_lag_i) * step_s,
                start_utc=start_utc,
                end_utc=end_utc,
                correlation=float(peak_rho),
                overlap_count=int(ncc.overlap[idx]),
                valid_fraction=float(ncc.valid_fraction[idx]),
                p_value=None,
            )
        )
    secondary_corr = candidates[1].correlation if len(candidates) >= 2 else None

    # --- 4) Null surrogates + full-search maxima ---
    rng = np.random.default_rng(int(cfg.random_seed))
    null_method: Optional[str] = None
    null_scores = np.array([], dtype=np.float64)
    p_value: Optional[float] = None
    p_reason: Optional[str] = None

    try:
        surrogates: NullSurrogates = make_null_surrogates(
            audio, ref, (lag_lo, lag_hi), cfg, rng
        )
    except Exception as exc:  # pragma: no cover - defensive
        surrogates = NullSurrogates(
            method="phase_randomized",
            values=[],
            masks=[],
            notes=[f"null generation failed: {exc}"],
            starts=None,
        )

    if len(surrogates.values) > 0:
        null_method = surrogates.method
        null_scores = null_max_scores(audio, ref, surrogates, (lag_lo, lag_hi), cfg)
        n_valid = int(np.sum(np.isfinite(null_scores)))
        if n_valid < _MIN_NULL_REPLICATES:
            p_value = None
            p_reason = (
                f"only {n_valid} valid null replicates (need >= {_MIN_NULL_REPLICATES}); "
                "method = " + str(null_method)
            )
            if "NULL_UNAVAILABLE" not in reason_codes:
                reason_codes.append("NULL_UNAVAILABLE")
        else:
            p_value = empirical_p_value(s_obs, null_scores)
            p_min = min_achievable_p(n_valid)
            if p_min > float(cfg.alpha):
                limitations.append(
                    f"null resolution insufficient: p_min={p_min:.4f} > alpha={cfg.alpha}; "
                    "a non-significant result may be a resolution artefact"
                )
    else:
        if "NULL_UNAVAILABLE" not in reason_codes:
            reason_codes.append("NULL_UNAVAILABLE")
        p_reason = "null surrogates unavailable: " + "; ".join(surrogates.notes)

    if candidates and p_value is not None:
        candidates[0].p_value = float(p_value)

    # --- 5) Reason codes ---
    margin = (s_obs - secondary_corr) if secondary_corr is not None else float("inf")
    if p_value is not None:
        if p_value <= cfg.alpha and s_obs >= cfg.min_correlation:
            if margin >= cfg.ambiguity_margin:
                reason_codes.append("MATCH_SIGNIFICANT")
            else:
                reason_codes.append("AMBIGUOUS_CANDIDATES")
                limitations.append(
                    f"best correlation exceeds the ambiguity margin by "
                    f"{margin:.4f} < {cfg.ambiguity_margin}: top peaks are too close"
                )
        else:
            reason_codes.append("NOT_SIGNIFICANT")
    else:
        if s_obs < cfg.min_correlation:
            reason_codes.append("NOT_SIGNIFICANT")

    # --- 6) Uncertainty budget ---
    lags_s_arr = lags.astype(np.float64) * step_s
    ref_meta_tm = reference_trace.meta.get("time_mapping") or {}
    ref_clock_ms = ref_meta_tm.get("uncertainty_ms") if isinstance(ref_meta_tm, dict) else None
    audio_unc_ms = audio_trace.meta.get("start_utc_uncertainty_ms")
    window_s = audio_trace.meta.get("window_s") or reference_trace.meta.get("window_s")

    unc = timestamp_uncertainty_ms(
        lags_s_arr,
        rho,
        best_idx,
        step_s=step_s,
        reference_clock_uncertainty_ms=ref_clock_ms,
        audio_start_uncertainty_ms=audio_unc_ms,
        window_s=window_s,
        rho_drop=0.05,
        calibrated=bool(cfg.uncertainty_calibrated),
    )

    candidate_interval: Optional[tuple[datetime, datetime]] = None
    if candidates:
        candidate_interval = (candidates[0].start_utc, candidates[0].end_utc)

    # --- 7) Claim comparison (no verdict decision here) ---
    claim_lag_s: Optional[float] = None
    claim_corr: Optional[float] = None
    claim_offset: Optional[float] = None
    if claimed_interval_utc is not None:
        claim_start, _claim_end = claimed_interval_utc
        claim_lag_s = float((claim_start - ref_origin).total_seconds())
        claim_lag_samples = claim_lag_s / step_s

        if claim_lag_samples < 0 or claim_lag_samples > (R - L):
            if "REFERENCE_COVERAGE_INSUFFICIENT" not in reason_codes:
                reason_codes.append("REFERENCE_COVERAGE_INSUFFICIENT")
            limitations.append("claimed interval is not covered by the reference")
            claim_corr = None
        else:
            nearest_idx = int(round(claim_lag_samples)) - lag_lo
            if 0 <= nearest_idx < rho.size:
                r_at = float(rho[nearest_idx])
                claim_corr = r_at if np.isfinite(r_at) else None
            else:
                claim_corr = None
                limitations.append("claimed interval is outside the searched lag range")
        claim_offset = claim_lag_s - best_lag_s

    coverage = float(ref.mask[best_lag : best_lag + L].mean()) if L > 0 else None

    runtime_s = time.monotonic() - t_start

    return MatchEngineResult(
        searched=True,
        n_lags_tested=int(lags.size),
        search_start_utc=search_start_utc,
        search_end_utc=search_end_utc,
        lags_s=lags_s_arr,
        rho=rho.astype(np.float64, copy=True),
        candidates=candidates,
        best_correlation=s_obs,
        secondary_correlation=secondary_corr,
        null_method=null_method,
        null_scores=null_scores,
        empirical_p_value=p_value,
        p_value_unavailable_reason=p_reason,
        candidate_interval_utc=candidate_interval,
        timestamp_uncertainty_ms=float(unc["total_ms"]),
        uncertainty_components_ms=dict(unc["components_ms"]),
        uncertainty_status=str(unc["status"]),
        claimed_interval_utc=claimed_interval_utc,
        claim_lag_s=claim_lag_s,
        claim_correlation=claim_corr,
        claim_offset_from_best_s=claim_offset,
        reference_coverage_fraction=coverage,
        limitations=limitations,
        reason_codes=reason_codes,
        runtime_s=runtime_s,
    )
