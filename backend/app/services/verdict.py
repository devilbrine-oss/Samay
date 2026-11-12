"""Deterministic verdict logic (CONTRACT v1.0).

Mirrors the blueprint's state-machine rules and the closed verdict vocabulary:

    CONSISTENT_WITH_CLAIMED_INTERVAL
    INCONSISTENT_WITH_CLAIMED_INTERVAL
    EDIT_INDICATORS
    INCONCLUSIVE
    TECHNICAL_FAILURE

The function is pure: no I/O, no randomness, no LLM.  All thresholds come from
``VerdictConfig``.  Rules are evaluated in the order documented in the B6-D
spec; the first terminal outcome stops the chain.  Every reason code
encountered is recorded (deduped, first-occurrence order preserved).

Verdict vocabulary (rule 10 of 00_CONTEXT §2)
----------------------------------------------
A mismatch means "conflict with the claim", NOT proof of fabrication.  An edit
flag means "suspicious discontinuity at a candidate interval", NOT proof of
editing.  "INCONCLUSIVE" is a valid and frequent output when the signal is weak
or the reference is incomplete — it is not a failure of the tool.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Literal, Optional

import numpy as np

from app.physics.config import ALGORITHM_VERSION, VerdictConfig, config_hash as _cfg_hash
from app.schemas.science import (
    DataKind,
    DataProvenance,
    EditEvent,
    EditResult,
    ExtractionResult,
    FinalResult,
    MatchResult,
    QualityClass,
    QualityResult,
    ReasonCode,
    ReferenceResult,
    Status,
)


# --------------------------------------------------------------------------- constants

_ALWAYS_LIMITATIONS: tuple[str, ...] = (
    "Signal availability and quality are environment- and device-dependent.",
    "Reference completeness and clock quality limit timestamp conclusions.",
    "The frequency pattern may be shared by multiple locations in a synchronous "
    "grid (Nepal is synchronously interconnected with India), so ENF cannot "
    "identify the place.",
    "A high match score is not a probability of authenticity.",
    "A p-value is conditional on the null model and the searched range.",
    "Edit flags are not proof of deliberate edits.",
    "ENF is not a cryptographic watermark; a synthetic signal could be introduced.",
    "This prototype has not been independently validated as court evidence.",
)

_NOMINAL_HZ = 50.0


# --------------------------------------------------------------------------- helpers


def _claim_offset_s(
    match: MatchResult, effective_claim: Optional[tuple[datetime, datetime]]
) -> Optional[float]:
    """Resolve the claim's offset from the best lag (in seconds) or None.

    ``MatchResult`` in CONTRACT v1.0 does not declare ``claim_offset_from_best_s``;
    if the caller's model provides it, use it.  Otherwise compute it from
    ``candidate_interval_utc`` and the claim, EXCEPT when the match engine has
    flagged ``REFERENCE_COVERAGE_INSUFFICIENT`` — that flag means "claim is
    outside coverage / not testable" (search.py semantics) and we must return
    None in that case, not a best-effort number.
    """
    direct = getattr(match, "claim_offset_from_best_s", None)
    if direct is not None:
        return float(direct)

    if "REFERENCE_COVERAGE_INSUFFICIENT" in match.reason_codes:
        return None

    if match.candidate_interval_utc is None or effective_claim is None:
        return None
    return (effective_claim[0] - match.candidate_interval_utc[0]).total_seconds()


def _quantile_nulls(null_scores: list[float], q: float) -> float:
    """q-quantile of finite null scores, or ``-inf`` when unavailable.

    ``-inf`` means "no upper bound from nulls known" — any finite
    claim_correlation will be treated as "not distinguishable from the null"
    (conservative: AMBIGUOUS).
    """
    arr = np.asarray([x for x in null_scores if np.isfinite(x)], dtype=np.float64)
    if arr.size == 0:
        return float("-inf")
    return float(np.quantile(arr, q))


# --------------------------------------------------------------------------- main entry point


def decide_verdict(
    quality: Optional[QualityResult],
    match: Optional[MatchResult],
    edits: Optional[EditResult],
    reference: Optional[ReferenceResult],
    extraction: Optional[ExtractionResult],
    cfg: VerdictConfig,
    *,
    analysis_id: str,
    evidence_id: str,
    claimed_interval_utc: Optional[tuple[datetime, datetime]] = None,
    failure_code: Optional[ReasonCode] = None,
    failure_message: Optional[str] = None,
    config_hashes: Optional[list[str]] = None,
    now: Optional[datetime] = None,
) -> FinalResult:
    """Produce a :class:`FinalResult`.  Pure, deterministic, no I/O.

    Parameters
    ----------
    quality, match, edits, reference, extraction
        Engine outputs; any may be ``None`` (interpreted per the rules below).
    cfg
        Thresholds.  All thresholds and gating values live here.
    analysis_id, evidence_id
        Identity of the analysis; echo in the result.
    claimed_interval_utc
        Explicit claimed interval from the caller (overrides
        ``match.claimed_interval_utc``).  Echoed in the result.
    failure_code, failure_message
        If ``failure_code`` is set, the result is ``TECHNICAL_FAILURE`` and
        ``failure_message`` becomes a limitation.  Used by upper layers
        (services, jobs) to surface decode failures etc.
    config_hashes
        Additional upstream config hashes (audio, reference, extraction, match,
        edit).  Folded into the final ``config_hash`` together with ``cfg``'s
        own hash.
    now
        Injection point for deterministic tests.  Defaults to current UTC.
    """
    now = now or datetime.now(timezone.utc)

    # -- mutable state ---------------------------------------------------------
    reason_codes: list[ReasonCode] = []
    limitations: list[str] = []

    def add_reason(rc: ReasonCode) -> None:
        if rc not in reason_codes:
            reason_codes.append(rc)

    def add_lim(s: Optional[str]) -> None:
        if s and s not in limitations:
            limitations.append(s)

    status: Status = "INCONCLUSIVE"
    timestamp_assessment: Optional[Status] = None
    enf_detected: Optional[bool] = None
    quality_class: Optional[QualityClass] = None
    usable_harmonics_hz: list[float] = []
    candidate_interval_utc: Optional[tuple[datetime, datetime]] = None
    correlation: Optional[float] = None
    empirical_p_value: Optional[float] = None
    timestamp_uncertainty_ms: Optional[float] = None
    uncertainty_status: Literal["uncalibrated", "calibrated"] = "uncalibrated"
    edit_events: list[EditEvent] = []

    # -- provenance ------------------------------------------------------------
    audio_kind: DataKind = "measured"
    if extraction is not None and getattr(extraction, "audio", None) is not None:
        audio_kind = extraction.audio.data_kind
    reference_kind: DataKind = audio_kind
    if reference is not None:
        reference_kind = reference.data_kind
    data_provenance = DataProvenance(audio=audio_kind, reference=reference_kind)

    # -- claim echo (caller argument wins over match.claimed_interval_utc) ----
    effective_claim: Optional[tuple[datetime, datetime]] = (
        claimed_interval_utc
        if claimed_interval_utc is not None
        else (match.claimed_interval_utc if match is not None else None)
    )

    # -- gate bookkeeping for edit promotion -----------------------------------
    quality_gate_passed = False
    reference_gate_passed = False

    # -- finalizers ------------------------------------------------------------
    def _finalize() -> FinalResult:
        for lim in _ALWAYS_LIMITATIONS:
            add_lim(lim)
        if quality is not None:
            for lim in quality.reasons:
                add_lim(lim)
        if reference is not None:
            for lim in reference.health.warnings:
                add_lim(lim)
        if match is not None:
            for lim in match.limitations:
                add_lim(lim)
        if edits is not None:
            for lim in edits.limitations:
                add_lim(lim)

        cfg_h = _cfg_hash(cfg)
        payload = "|".join(config_hashes or []) + cfg_h
        final_cfg_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()

        return FinalResult(
            analysis_id=analysis_id,
            evidence_id=evidence_id,
            status=status,
            algorithm_version=ALGORITHM_VERSION,
            enf_detected=enf_detected,
            quality_class=quality_class,
            usable_harmonics_hz=usable_harmonics_hz,
            candidate_interval_utc=candidate_interval_utc,
            correlation=correlation,
            empirical_p_value=empirical_p_value,
            timestamp_uncertainty_ms=timestamp_uncertainty_ms,
            edit_events=edit_events,
            limitations=limitations,
            timestamp_assessment=timestamp_assessment,
            reason_codes=reason_codes,
            claimed_interval_utc=effective_claim,
            uncertainty_status=uncertainty_status,
            data_provenance=data_provenance,
            config_hash=final_cfg_hash,
            created_utc=now,
        )

    def _process_edits_and_finalize() -> FinalResult:
        nonlocal edit_events, status
        if quality_gate_passed and reference_gate_passed:
            if edits is not None:
                promoted = [e for e in edits.events if e.score >= cfg.edit_min_score]
                if promoted:
                    edit_events = list(promoted)
                    add_reason("EDIT_EVENTS_FLAGGED")
                    if not edits.detector_validated:
                        add_reason("EDIT_DETECTOR_UNVALIDATED")
                    if any("time_scale" in e.detectors for e in promoted):
                        add_reason("TIME_SCALE_ANOMALY")
                    status = "EDIT_INDICATORS"
                    # timestamp_assessment intentionally NOT changed here: the
                    # verdict taxonomy forbids merging "timestamp conflict" and
                    # "edit flag" into one label.
                    add_lim(
                        "Edit flags indicate suspicious signal behaviour at "
                        "candidate intervals, not proof of deliberate editing."
                    )
        else:
            if edits is not None and edits.events:
                add_lim(
                    "Edit analysis was not promoted because an upstream gate "
                    "(quality or reference) failed."
                )
        return _finalize()

    # === Step 0: Failure ======================================================
    if failure_code is not None:
        status = "TECHNICAL_FAILURE"
        add_reason(failure_code)
        if failure_message:
            add_lim(failure_message)
        return _finalize()

    # === Step 1: Provenance (non-terminal) ====================================
    if audio_kind in ("synthetic", "placeholder") or reference_kind in (
        "synthetic",
        "placeholder",
    ):
        add_reason("SYNTHETIC_DATA")
        add_lim(
            "This result was produced on synthetic/placeholder data and is not "
            "a measured SAMAY result."
        )

    # === Step 2: Quality gate =================================================
    if quality is None:
        status = "TECHNICAL_FAILURE"
        add_reason("INTERNAL_ERROR")
        return _finalize()

    quality_class = quality.quality_class
    enf_detected = quality.enf_detected

    if quality.quality_class != "usable":
        status = "INCONCLUSIVE"
        timestamp_assessment = "INCONCLUSIVE"
        for rc in quality.reason_codes:
            add_reason(rc)
        if quality.quality_class == "unusable" and "NO_USABLE_ENF" not in reason_codes:
            add_reason("NO_USABLE_ENF")
        if quality.quality_class == "weak" and "LOW_SNR" not in reason_codes:
            add_reason("LOW_SNR")
        add_lim(
            "Reference search was not used for a conclusion because the "
            "signal-quality gate failed."
        )
        add_lim(
            "Missing or weak ENF is not proof of AI generation or editing."
        )
        return _process_edits_and_finalize()

    # quality is usable from here
    quality_gate_passed = True
    usable_harmonics_hz = [float(k) * _NOMINAL_HZ for k in quality.usable_harmonics]

    # === Step 3: Reference gate ===============================================
    if reference is None:
        status = "INCONCLUSIVE"
        timestamp_assessment = "INCONCLUSIVE"
        add_reason("REFERENCE_MISSING")
        add_lim(
            "No reference trace is available; timestamp analysis could not be "
            "performed."
        )
        return _process_edits_and_finalize()

    if (
        reference.source_kind == "measured_raw"
        and cfg.require_reference_health_for_raw
        and not reference.health.passed
    ):
        status = "INCONCLUSIVE"
        timestamp_assessment = "INCONCLUSIVE"
        add_reason("REFERENCE_QUALITY_FAILED")
        warn = (
            "; ".join(reference.health.warnings)
            if reference.health.warnings
            else "health check failed"
        )
        add_lim(f"Reference quality check failed: {warn}")
        return _process_edits_and_finalize()

    # Non-blocking: clock uncertainty
    clock_ms = reference.health.clock_uncertainty_ms
    if clock_ms is not None and clock_ms > cfg.max_reference_clock_uncertainty_ms:
        add_reason("REFERENCE_CLOCK_UNCERTAIN")
        add_lim(
            f"Reference clock uncertainty ({clock_ms:.0f} ms) exceeds the "
            f"configured threshold ({cfg.max_reference_clock_uncertainty_ms:.0f} ms)."
        )

    reference_gate_passed = True

    # === Step 4: Match gate ===================================================
    if match is None or not match.searched:
        status = "INCONCLUSIVE"
        timestamp_assessment = "INCONCLUSIVE"
        add_reason("SEARCH_NOT_RUN")
        if match is not None:
            for rc in match.reason_codes:
                add_reason(rc)
            for lim in match.limitations:
                add_lim(lim)
        add_lim("Reference search was not run; no timestamp conclusion is possible.")
        return _process_edits_and_finalize()

    # Carry match reason codes and limitations before the local gates so
    # providers' own flags (e.g. SEARCH_NOT_RUN from an internal sub-check)
    # are never lost.
    for rc in match.reason_codes:
        add_reason(rc)
    for lim in match.limitations:
        add_lim(lim)

    if (
        match.reference_coverage_fraction is not None
        and match.reference_coverage_fraction < cfg.require_reference_coverage_fraction
    ):
        status = "INCONCLUSIVE"
        timestamp_assessment = "INCONCLUSIVE"
        add_reason("REFERENCE_COVERAGE_INSUFFICIENT")
        add_lim(
            f"Reference coverage fraction ({match.reference_coverage_fraction:.3f}) "
            f"is below the required minimum ({cfg.require_reference_coverage_fraction:.3f})."
        )
        return _process_edits_and_finalize()

    if (
        match.empirical_p_value is None
        or match.null_replicates < cfg.min_null_replicates
    ):
        status = "INCONCLUSIVE"
        timestamp_assessment = "INCONCLUSIVE"
        add_reason("NULL_UNAVAILABLE")
        if match.p_value_unavailable_reason:
            add_lim(
                f"Empirical p-value unavailable: {match.p_value_unavailable_reason}"
            )
        return _process_edits_and_finalize()

    if match.empirical_p_value > cfg.alpha or "NOT_SIGNIFICANT" in match.reason_codes:
        status = "INCONCLUSIVE"
        timestamp_assessment = "INCONCLUSIVE"
        add_reason("NOT_SIGNIFICANT")
        add_lim("Trace is not statistically distinguishable from the null.")
        return _process_edits_and_finalize()

    if "AMBIGUOUS_CANDIDATES" in match.reason_codes:
        status = "INCONCLUSIVE"
        timestamp_assessment = "INCONCLUSIVE"
        add_reason("AMBIGUOUS_CANDIDATES")
        add_lim(
            "Multiple candidate intervals have similar correlation; the match "
            "is ambiguous."
        )
        return _process_edits_and_finalize()

    # === Step 5: Significant match ============================================
    candidate_interval_utc = match.candidate_interval_utc
    correlation = match.best_correlation
    empirical_p_value = match.empirical_p_value
    timestamp_uncertainty_ms = match.timestamp_uncertainty_ms

    if match.uncertainty_status == "calibrated":
        uncertainty_status = "calibrated"
    else:
        uncertainty_status = "uncalibrated"
        add_reason("UNCERTAINTY_UNCALIBRATED")

    claim_offset = _claim_offset_s(match, effective_claim)

    if effective_claim is None:
        timestamp_assessment = "INCONCLUSIVE"
        add_reason("CLAIM_NOT_PROVIDED")
        add_lim(
            "A significant candidate interval was recovered but there is no "
            "claimed interval to compare with; this is not a statement about "
            "authenticity."
        )
    elif claim_offset is None:
        timestamp_assessment = "INCONCLUSIVE"
        add_reason("REFERENCE_COVERAGE_INSUFFICIENT")
        add_lim(
            "The claimed interval is outside reference coverage or search "
            "range; it cannot be tested."
        )
    else:
        ts_unc_s = (timestamp_uncertainty_ms or 0.0) / 1000.0
        tol_s = cfg.claim_tolerance_s + cfg.uncertainty_multiplier * ts_unc_s

        if abs(claim_offset) <= tol_s:
            timestamp_assessment = "CONSISTENT_WITH_CLAIMED_INTERVAL"
            add_reason("CLAIM_CONSISTENT")
        else:
            q = _quantile_nulls(list(match.null_scores), 1.0 - cfg.alpha)
            claim_corr = match.claim_correlation
            if claim_corr is None or claim_corr <= q:
                timestamp_assessment = "INCONSISTENT_WITH_CLAIMED_INTERVAL"
                add_reason("CLAIM_CONFLICT")
                add_lim(
                    "Best-supported interval differs from the claim beyond the "
                    "stated uncertainty; this is a conflict with the claim, "
                    "not proof of fabrication."
                )
            else:
                timestamp_assessment = "INCONCLUSIVE"
                add_reason("AMBIGUOUS_CANDIDATES")
                add_lim(
                    "Both the best-supported interval and the claimed interval "
                    "match significantly; the result is ambiguous."
                )

    status = timestamp_assessment if timestamp_assessment is not None else "INCONCLUSIVE"

    # === Step 6: Edits ========================================================
    return _process_edits_and_finalize()
