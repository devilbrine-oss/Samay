"""Tests for app.services.verdict.decide_verdict."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from app.physics.config import VerdictConfig
from app.schemas.science import (
    AudioInfo,
    DataProvenance,
    EditEvent,
    EditResult,
    ExtractionResult,
    FinalResult,
    MatchResult,
    QualityResult,
    ReferenceHealth,
    ReferenceResult,
    TraceModel,
)
from app.services.verdict import decide_verdict


# --------------------------------------------------------------------------- fixtures


NOW = datetime(2026, 11, 10, 10, 0, 0, tzinfo=timezone.utc)
T0 = NOW
T1 = NOW + timedelta(minutes=5)

# Null scores with a known distribution so quantile-based tests are predictable.
_NULL_SCORES = np.linspace(-0.5, 0.5, 199).tolist()


def _quality(
    class_="usable",
    enf=True,
    usable_harmonics=(2, 3),
    reasons=None,
    reason_codes=None,
):
    return QualityResult(
        quality_class=class_,
        enf_detected=enf,
        usable_harmonics=list(usable_harmonics),
        harmonic_quality=[],
        clipping_ratio=0.0,
        noise_floor_db=None,
        spectral_entropy_median=None,
        valid_window_fraction=0.9,
        harmonic_consistency_hz=0.005,
        reason_codes=list(reason_codes or []),
        reasons=list(reasons or []),
        algorithm_version="0.1.0",
        config_hash="a" * 64,
    )


def _extraction(audio_kind="measured"):
    return ExtractionResult(
        audio=AudioInfo(
            evidence_id="ev1",
            source_sha256="a" * 64,
            sample_rate_hz=16000.0,
            n_channels_original=1,
            channel_used="0",
            duration_s=300.0,
            bit_depth=16,
            codec="PCM_WAV",
            start_utc=T0,
            start_utc_uncertainty_ms=100.0,
            data_kind=audio_kind,
            transformations=[],
        ),
        harmonic_traces={},
        fused=None,
        fusion_weights={},
        fusion_method=None,
        disagreement_mask=None,
        quality=_quality(),
        work_fs_hz={},
        config={},
        algorithm_version="0.1.0",
        config_hash="a" * 64,
        runtime_s=1.0,
    )


def _reference(
    health_passed=True,
    source_kind="measured_raw",
    data_kind="measured",
    warnings=None,
    clock_uncertainty_ms=50.0,
):
    return ReferenceResult(
        session_id="sess1",
        device_id="dev1",
        source_kind=source_kind,
        data_kind=data_kind,
        calibration_id=None,
        trace=TraceModel(
            kind="reference",
            harmonic=1,
            step_s=1.0,
            t0_utc=T0,
            t_s=[0.0, 1.0],
            freq_hz=[50.0, 50.001],
            sigma_hz=[None, None],
            quality=[1.0, 1.0],
            valid=[True, True],
            data_kind=data_kind,
        ),
        trace_estimator_b=None,
        health=ReferenceHealth(
            n_blocks=10,
            n_samples=10000,
            clip_ratio=0.0,
            peak_to_peak_counts=1000.0,
            flatline_fraction=0.0,
            noise_rms_counts=10.0,
            estimator_disagreement_rms_mhz=1.0,
            fs_nominal_hz=2000.0,
            fs_est_hz=2000.0,
            clock_uncertainty_ms=clock_uncertainty_ms,
            time_mapping_method="theil_sen_host_utc",
            gaps=[],
            resets=0,
            passed=health_passed,
            warnings=list(warnings or []),
        ),
        config={},
        algorithm_version="0.1.0",
        config_hash="b" * 64,
    )


def _match(**kwargs):
    defaults = dict(
        searched=True,
        reference_coverage_fraction=1.0,
        empirical_p_value=0.001,
        null_replicates=199,
        null_scores=list(_NULL_SCORES),
        p_value_unavailable_reason=None,
        best_correlation=0.9,
        candidate_interval_utc=(T0, T1),
        timestamp_uncertainty_ms=100.0,
        uncertainty_status="uncalibrated",
        claimed_interval_utc=None,
        claim_correlation=None,
        reason_codes=["MATCH_SIGNIFICANT"],
        limitations=[],
    )
    defaults.update(kwargs)
    return MatchResult(
        searched=defaults["searched"],
        search_start_utc=None,
        search_end_utc=None,
        n_lags_tested=1000,
        candidates=[],
        best_correlation=defaults["best_correlation"],
        secondary_correlation=None,
        null_method="phase_randomized",
        null_replicates=defaults["null_replicates"],
        null_scores=list(defaults["null_scores"]),
        empirical_p_value=defaults["empirical_p_value"],
        p_value_unavailable_reason=defaults["p_value_unavailable_reason"],
        candidate_interval_utc=defaults["candidate_interval_utc"],
        timestamp_uncertainty_ms=defaults["timestamp_uncertainty_ms"],
        uncertainty_status=defaults["uncertainty_status"],
        correlation_curve=None,
        claimed_interval_utc=defaults["claimed_interval_utc"],
        claim_correlation=defaults["claim_correlation"],
        reference_coverage_fraction=defaults["reference_coverage_fraction"],
        limitations=list(defaults["limitations"]),
        reason_codes=list(defaults["reason_codes"]),
        config={},
        algorithm_version="0.1.0",
        config_hash="c" * 64,
    )


def _edits(events=(), detector_validated=False):
    return EditResult(
        events=list(events),
        series=None,
        time_scale_estimate=None,
        time_scale_sigma=None,
        detector_validated=detector_validated,
        false_alarm_rate_per_min=None,
        limitations=[],
        reason_codes=[],
        config={},
        algorithm_version="0.1.0",
        config_hash="d" * 64,
    )


def _edit_event(
    t_start=100.0,
    detectors=("frequency_jump", "cusum"),
    score=2.0,
    event_id="ED-1",
):
    return EditEvent(
        event_id=event_id,
        time_start_s=t_start,
        time_end_s=t_start + 1.0,
        detectors=list(detectors),
        score=score,
        class_hint="cut_or_splice",
        features={},
    )


def _run(
    quality=None,
    match=None,
    edits=None,
    reference=None,
    extraction=None,
    cfg=None,
    claim=None,
    **kwargs,
) -> FinalResult:
    cfg = cfg or VerdictConfig()
    return decide_verdict(
        quality,
        match,
        edits,
        reference,
        extraction,
        cfg,
        analysis_id="an1",
        evidence_id="ev1",
        claimed_interval_utc=claim,
        now=NOW,
        **kwargs,
    )


# --------------------------------------------------------------------------- per-branch tests


def test_failure_code_short_circuits():
    res = _run(
        quality=_quality(),
        reference=_reference(),
        extraction=_extraction(),
        failure_code="DECODE_FAILURE",
        failure_message="cannot decode WAV",
    )
    assert res.status == "TECHNICAL_FAILURE"
    assert res.reason_codes == ["DECODE_FAILURE"]
    assert res.enf_detected is None
    assert "cannot decode WAV" in " ".join(res.limitations)


def test_quality_none_is_internal_error():
    res = _run(quality=None, reference=_reference(), extraction=_extraction())
    assert res.status == "TECHNICAL_FAILURE"
    assert "INTERNAL_ERROR" in res.reason_codes


def test_quality_unusable_short_circuits():
    res = _run(
        quality=_quality(class_="unusable", reason_codes=[]),
        match=_match(),  # present but should be ignored
        reference=_reference(),
        extraction=_extraction(),
    )
    assert res.status == "INCONCLUSIVE"
    assert res.timestamp_assessment == "INCONCLUSIVE"
    assert "NO_USABLE_ENF" in res.reason_codes
    assert res.enf_detected is True  # echoed from quality
    text = " ".join(res.limitations).lower()
    assert "signal-quality gate failed" in text
    assert "not proof of ai generation" in text


def test_quality_weak_uses_low_snr():
    res = _run(
        quality=_quality(class_="weak"),
        reference=_reference(),
        extraction=_extraction(),
    )
    assert res.status == "INCONCLUSIVE"
    assert "LOW_SNR" in res.reason_codes


def test_reference_missing():
    res = _run(
        quality=_quality(),
        match=_match(),
        reference=None,
        extraction=_extraction(),
    )
    assert res.status == "INCONCLUSIVE"
    assert "REFERENCE_MISSING" in res.reason_codes


def test_reference_health_failed_blocks():
    res = _run(
        quality=_quality(),
        match=_match(),
        reference=_reference(health_passed=False, warnings=["clipping too high"]),
        extraction=_extraction(),
    )
    assert res.status == "INCONCLUSIVE"
    assert "REFERENCE_QUALITY_FAILED" in res.reason_codes
    assert "clipping too high" in " ".join(res.limitations)


def test_reference_clock_uncertain_does_not_block():
    cfg = VerdictConfig(max_reference_clock_uncertainty_ms=500.0)
    # Significant match with consistent claim; reference clock is 5000 ms > 500.
    res = _run(
        quality=_quality(),
        match=_match(),
        reference=_reference(clock_uncertainty_ms=5000.0),
        extraction=_extraction(),
        cfg=cfg,
        claim=(T0, T1),  # claim offset 0, tol ≈ 30 s
    )
    assert "REFERENCE_CLOCK_UNCERTAIN" in res.reason_codes
    assert res.timestamp_assessment == "CONSISTENT_WITH_CLAIMED_INTERVAL"


def test_match_none_is_search_not_run():
    res = _run(
        quality=_quality(),
        match=None,
        reference=_reference(),
        extraction=_extraction(),
    )
    assert res.status == "INCONCLUSIVE"
    assert "SEARCH_NOT_RUN" in res.reason_codes


def test_match_not_searched():
    res = _run(
        quality=_quality(),
        match=_match(searched=False),
        reference=_reference(),
        extraction=_extraction(),
    )
    assert res.status == "INCONCLUSIVE"
    assert "SEARCH_NOT_RUN" in res.reason_codes


def test_match_coverage_insufficient():
    res = _run(
        quality=_quality(),
        match=_match(reference_coverage_fraction=0.5),
        reference=_reference(),
        extraction=_extraction(),
    )
    assert res.status == "INCONCLUSIVE"
    assert "REFERENCE_COVERAGE_INSUFFICIENT" in res.reason_codes


def test_match_null_unavailable():
    res = _run(
        quality=_quality(),
        match=_match(
            empirical_p_value=None,
            null_replicates=50,
            p_value_unavailable_reason="not enough replicates",
        ),
        reference=_reference(),
        extraction=_extraction(),
    )
    assert res.status == "INCONCLUSIVE"
    assert "NULL_UNAVAILABLE" in res.reason_codes
    assert "not enough replicates" in " ".join(res.limitations)


def test_match_not_significant():
    res = _run(
        quality=_quality(),
        match=_match(empirical_p_value=0.5, reason_codes=["NOT_SIGNIFICANT"]),
        reference=_reference(),
        extraction=_extraction(),
    )
    assert res.status == "INCONCLUSIVE"
    assert "NOT_SIGNIFICANT" in res.reason_codes


def test_match_ambiguous():
    res = _run(
        quality=_quality(),
        match=_match(
            empirical_p_value=0.001,
            reason_codes=["MATCH_SIGNIFICANT", "AMBIGUOUS_CANDIDATES"],
        ),
        reference=_reference(),
        extraction=_extraction(),
    )
    assert res.status == "INCONCLUSIVE"
    assert "AMBIGUOUS_CANDIDATES" in res.reason_codes


def test_significant_match_no_claim():
    res = _run(
        quality=_quality(),
        match=_match(),
        reference=_reference(),
        extraction=_extraction(),
    )
    assert res.status == "INCONCLUSIVE"
    assert res.timestamp_assessment == "INCONCLUSIVE"
    assert "CLAIM_NOT_PROVIDED" in res.reason_codes
    assert res.candidate_interval_utc == (T0, T1)
    assert res.correlation == 0.9
    assert res.empirical_p_value == pytest.approx(0.001)


def test_claim_consistent():
    claim = (T0 + timedelta(seconds=10), T1 + timedelta(seconds=10))
    res = _run(
        quality=_quality(),
        match=_match(),
        reference=_reference(),
        extraction=_extraction(),
        claim=claim,
    )
    assert res.timestamp_assessment == "CONSISTENT_WITH_CLAIMED_INTERVAL"
    assert res.status == "CONSISTENT_WITH_CLAIMED_INTERVAL"
    assert "CLAIM_CONSISTENT" in res.reason_codes
    assert res.claimed_interval_utc == claim


def test_claim_inconsistent():
    claim = (T0 + timedelta(seconds=1000), T1 + timedelta(seconds=1000))
    res = _run(
        quality=_quality(),
        match=_match(claim_correlation=0.0),  # below q (≈0.49)
        reference=_reference(),
        extraction=_extraction(),
        claim=claim,
    )
    assert res.timestamp_assessment == "INCONSISTENT_WITH_CLAIMED_INTERVAL"
    assert "CLAIM_CONFLICT" in res.reason_codes
    text = " ".join(res.limitations).lower()
    assert "conflict with the claim" in text
    assert "not proof of fabrication" in text


def test_claim_also_significant_is_ambiguous():
    claim = (T0 + timedelta(seconds=1000), T1 + timedelta(seconds=1000))
    res = _run(
        quality=_quality(),
        match=_match(claim_correlation=0.9),  # above q
        reference=_reference(),
        extraction=_extraction(),
        claim=claim,
    )
    assert res.timestamp_assessment == "INCONCLUSIVE"
    assert "AMBIGUOUS_CANDIDATES" in res.reason_codes


def test_claim_outside_coverage():
    claim = (T0 + timedelta(days=1000), T1 + timedelta(days=1000))
    res = _run(
        quality=_quality(),
        match=_match(reason_codes=["MATCH_SIGNIFICANT", "REFERENCE_COVERAGE_INSUFFICIENT"]),
        reference=_reference(),
        extraction=_extraction(),
        claim=claim,
    )
    assert res.timestamp_assessment == "INCONCLUSIVE"
    assert "REFERENCE_COVERAGE_INSUFFICIENT" in res.reason_codes


def test_edits_promoted_when_all_gates_pass():
    claim = (T0 + timedelta(seconds=10), T1 + timedelta(seconds=10))
    edits = _edits(events=[_edit_event(score=3.0)], detector_validated=False)
    res = _run(
        quality=_quality(),
        match=_match(),
        edits=edits,
        reference=_reference(),
        extraction=_extraction(),
        claim=claim,
    )
    assert res.status == "EDIT_INDICATORS"
    assert res.timestamp_assessment == "CONSISTENT_WITH_CLAIMED_INTERVAL"
    assert "EDIT_EVENTS_FLAGGED" in res.reason_codes
    assert "EDIT_DETECTOR_UNVALIDATED" in res.reason_codes
    assert len(res.edit_events) == 1


def test_edits_with_time_scale_add_reason():
    edits = _edits(
        events=[_edit_event(detectors=("time_scale",), score=2.0)], detector_validated=True
    )
    res = _run(
        quality=_quality(),
        match=_match(),
        edits=edits,
        reference=_reference(),
        extraction=_extraction(),
        claim=(T0, T1),
    )
    assert "TIME_SCALE_ANOMALY" in res.reason_codes


def test_edits_promoted_even_when_match_fails():
    edits = _edits(events=[_edit_event(score=3.0)])
    res = _run(
        quality=_quality(),
        match=_match(empirical_p_value=0.5, reason_codes=["NOT_SIGNIFICANT"]),
        edits=edits,
        reference=_reference(),
        extraction=_extraction(),
    )
    assert res.status == "EDIT_INDICATORS"
    assert res.timestamp_assessment == "INCONCLUSIVE"
    assert "EDIT_EVENTS_FLAGGED" in res.reason_codes


def test_edits_not_promoted_when_quality_fails():
    edits = _edits(events=[_edit_event(score=3.0)])
    res = _run(
        quality=_quality(class_="unusable"),
        edits=edits,
        reference=_reference(),
        extraction=_extraction(),
    )
    assert res.status == "INCONCLUSIVE"
    assert res.edit_events == []
    assert "EDIT_EVENTS_FLAGGED" not in res.reason_codes


def test_edits_below_min_score_dropped():
    cfg = VerdictConfig(edit_min_score=2.0)
    edits = _edits(events=[_edit_event(score=1.5)])
    res = _run(
        quality=_quality(),
        match=_match(),
        edits=edits,
        reference=_reference(),
        extraction=_extraction(),
        cfg=cfg,
        claim=(T0, T1),
    )
    assert res.edit_events == []
    assert "EDIT_EVENTS_FLAGGED" not in res.reason_codes


def test_synthetic_provenance_adds_warning():
    res = _run(
        quality=_quality(),
        match=_match(),
        reference=_reference(),
        extraction=_extraction(audio_kind="synthetic"),
    )
    assert "SYNTHETIC_DATA" in res.reason_codes
    assert res.data_provenance.audio == "synthetic"
    text = " ".join(res.limitations).lower()
    assert "synthetic" in text or "placeholder" in text


def test_data_provenance_reference_default():
    # reference is None -> reference_kind inherits audio_kind
    res = _run(
        quality=_quality(),
        match=None,
        reference=None,
        extraction=_extraction(audio_kind="synthetic"),
    )
    assert res.data_provenance.audio == "synthetic"
    assert res.data_provenance.reference == "synthetic"


def test_always_present_limitations():
    res = _run(
        quality=_quality(),
        match=_match(),
        reference=_reference(),
        extraction=_extraction(),
    )
    text = " ".join(res.limitations).lower()
    assert "court evidence" in text
    assert "not a probability of authenticity" in text
    assert "synchronous grid" in text
    assert "cryptographic watermark" in text


def test_reason_codes_are_deduped_and_stable_ordered():
    # Provoke SYNTHETIC_DATA and NO_USABLE_ENF and check order
    res = _run(
        quality=_quality(class_="unusable", reason_codes=["SYNTHETIC_DATA"]),
        reference=_reference(),
        extraction=_extraction(audio_kind="synthetic"),
    )
    # Both reasons should appear once each; the first occurrence of
    # SYNTHETIC_DATA is added during provenance, so it precedes
    # the quality-carried code.
    assert res.reason_codes.count("SYNTHETIC_DATA") == 1
    assert res.reason_codes.count("NO_USABLE_ENF") == 1
    # Order: SYNTHETIC_DATA must be first (added at step 1)
    assert res.reason_codes.index("SYNTHETIC_DATA") < res.reason_codes.index("NO_USABLE_ENF")


def test_technical_failure_has_no_timestamp_assessment():
    res = _run(
        quality=_quality(),
        reference=_reference(),
        extraction=_extraction(),
        failure_code="DECODE_FAILURE",
    )
    assert res.status == "TECHNICAL_FAILURE"
    assert res.timestamp_assessment is None


# --------------------------------------------------------------------------- table-driven matrix


_MATRIX_CASES = [
    # (desc, quality_class, match_overrides, edits_events, claim, expected_status, expected_ts, must_have_reasons)
    (
        "unusable quality",
        "unusable",
        None,  # match not consulted
        [],
        None,
        "INCONCLUSIVE",
        "INCONCLUSIVE",
        {"NO_USABLE_ENF"},
    ),
    (
        "weak quality",
        "weak",
        None,
        [],
        None,
        "INCONCLUSIVE",
        "INCONCLUSIVE",
        {"LOW_SNR"},
    ),
    (
        "match missing",
        "usable",
        "MISSING",
        [],
        None,
        "INCONCLUSIVE",
        "INCONCLUSIVE",
        {"SEARCH_NOT_RUN"},
    ),
    (
        "match not searched",
        "usable",
        {"searched": False},
        [],
        None,
        "INCONCLUSIVE",
        "INCONCLUSIVE",
        {"SEARCH_NOT_RUN"},
    ),
    (
        "coverage insufficient",
        "usable",
        {"reference_coverage_fraction": 0.5},
        [],
        None,
        "INCONCLUSIVE",
        "INCONCLUSIVE",
        {"REFERENCE_COVERAGE_INSUFFICIENT"},
    ),
    (
        "null unavailable",
        "usable",
        {"empirical_p_value": None, "null_replicates": 50},
        [],
        None,
        "INCONCLUSIVE",
        "INCONCLUSIVE",
        {"NULL_UNAVAILABLE"},
    ),
    (
        "not significant",
        "usable",
        {"empirical_p_value": 0.5, "reason_codes": ["NOT_SIGNIFICANT"]},
        [],
        None,
        "INCONCLUSIVE",
        "INCONCLUSIVE",
        {"NOT_SIGNIFICANT"},
    ),
    (
        "ambiguous candidates",
        "usable",
        {"reason_codes": ["MATCH_SIGNIFICANT", "AMBIGUOUS_CANDIDATES"]},
        [],
        None,
        "INCONCLUSIVE",
        "INCONCLUSIVE",
        {"AMBIGUOUS_CANDIDATES"},
    ),
    (
        "significant match, no claim",
        "usable",
        {},
        [],
        None,
        "INCONCLUSIVE",
        "INCONCLUSIVE",
        {"CLAIM_NOT_PROVIDED"},
    ),
    (
        "claim consistent",
        "usable",
        {},
        [],
        ("+10s",),
        "CONSISTENT_WITH_CLAIMED_INTERVAL",
        "CONSISTENT_WITH_CLAIMED_INTERVAL",
        {"CLAIM_CONSISTENT"},
    ),
    (
        "claim inconsistent (claim_corr low)",
        "usable",
        {"claim_correlation": 0.0},
        [],
        ("+1000s",),
        "INCONSISTENT_WITH_CLAIMED_INTERVAL",
        "INCONSISTENT_WITH_CLAIMED_INTERVAL",
        {"CLAIM_CONFLICT"},
    ),
    (
        "claim also significant => ambiguous",
        "usable",
        {"claim_correlation": 0.9},
        [],
        ("+1000s",),
        "INCONCLUSIVE",
        "INCONCLUSIVE",
        {"AMBIGUOUS_CANDIDATES"},
    ),
    (
        "claim outside coverage",
        "usable",
        {"reason_codes": ["MATCH_SIGNIFICANT", "REFERENCE_COVERAGE_INSUFFICIENT"]},
        [],
        ("+1000d",),
        "INCONCLUSIVE",
        "INCONCLUSIVE",
        {"REFERENCE_COVERAGE_INSUFFICIENT"},
    ),
    (
        "significant + edits",
        "usable",
        {},
        [_edit_event(score=3.0)],
        ("+10s",),
        "EDIT_INDICATORS",
        "CONSISTENT_WITH_CLAIMED_INTERVAL",
        {"CLAIM_CONSISTENT", "EDIT_EVENTS_FLAGGED"},
    ),
    (
        "match fails + edits still promote",
        "usable",
        {"empirical_p_value": 0.5, "reason_codes": ["NOT_SIGNIFICANT"]},
        [_edit_event(score=3.0)],
        None,
        "EDIT_INDICATORS",
        "INCONCLUSIVE",
        {"EDIT_EVENTS_FLAGGED", "NOT_SIGNIFICANT"},
    ),
    (
        "unusable + edits => edits NOT promoted",
        "unusable",
        None,
        [_edit_event(score=3.0)],
        None,
        "INCONCLUSIVE",
        "INCONCLUSIVE",
        {"NO_USABLE_ENF"},
    ),
]


def _resolve_claim(spec):
    if spec is None:
        return None
    if isinstance(spec, tuple) and len(spec) == 1 and isinstance(spec[0], str):
        token = spec[0]
        if token.endswith("d"):
            delta = timedelta(days=int(token[1:-1]))
        elif token.endswith("s"):
            delta = timedelta(seconds=int(token[1:-1]))
        else:
            raise ValueError(token)
        return (T0 + delta, T1 + delta)
    return spec


@pytest.mark.parametrize(
    "desc,quality_class,match_overrides,edit_events,claim_spec,exp_status,exp_ts,must_have",
    _MATRIX_CASES,
    ids=[c[0] for c in _MATRIX_CASES],
)
def test_matrix(
    desc,
    quality_class,
    match_overrides,
    edit_events,
    claim_spec,
    exp_status,
    exp_ts,
    must_have,
):
    quality = _quality(class_=quality_class)
    if match_overrides is None:
        match = None
    elif match_overrides == "MISSING":
        match = None
    else:
        match = _match(**match_overrides)
    edits = _edits(events=edit_events) if edit_events is not None else None
    claim = _resolve_claim(claim_spec)

    res = _run(
        quality=quality,
        match=match,
        edits=edits,
        reference=_reference(),
        extraction=_extraction(),
        claim=claim,
    )
    assert res.status == exp_status, f"{desc}: status {res.status} != {exp_status}"
    assert res.timestamp_assessment == exp_ts, (
        f"{desc}: ts_assess {res.timestamp_assessment} != {exp_ts}"
    )
    for rc in must_have:
        assert rc in res.reason_codes, f"{desc}: missing reason {rc}; got {res.reason_codes}"


# --------------------------------------------------------------------------- invariants


def _status_consistency_ok(res: FinalResult) -> bool:
    """(a) Time-consistency verdict requires a strong, significant match."""
    if res.status in ("CONSISTENT_WITH_CLAIMED_INTERVAL", "INCONSISTENT_WITH_CLAIMED_INTERVAL"):
        if res.quality_class != "usable":
            return False
        if res.empirical_p_value is None or res.empirical_p_value > VerdictConfig().alpha:
            return False
        if res.timestamp_uncertainty_ms is None:
            return False  # no budget
    return True


def test_invariant_status_requires_usable():
    # sanity: force a scenario that would normally produce CONSISTENT and
    # check the invariant holds; also verify unusable case cannot produce it.
    q = _quality(class_="unusable")
    m = _match()  # even a great match present
    res = _run(
        quality=q,
        match=m,
        reference=_reference(),
        extraction=_extraction(),
        claim=(T0, T1),
    )
    assert res.status == "INCONCLUSIVE"
    assert _status_consistency_ok(res)


def test_invariant_edit_indicators_requires_usable_quality():
    # Edit promotion is gated on quality_gate_passed
    res = _run(
        quality=_quality(class_="weak"),
        match=_match(),
        edits=_edits(events=[_edit_event(score=3.0)]),
        reference=_reference(),
        extraction=_extraction(),
    )
    assert res.status != "EDIT_INDICATORS"


def test_invariant_synthetic_provenance_forces_flag():
    for audio_kind in ("synthetic", "placeholder"):
        res = _run(
            quality=_quality(),
            match=_match(),
            reference=_reference(),
            extraction=_extraction(audio_kind=audio_kind),
        )
        assert "SYNTHETIC_DATA" in res.reason_codes
        joined = " ".join(res.limitations).lower()
        assert "synthetic/placeholder" in joined or "synthetic" in joined


def test_invariant_status_vocabulary_is_closed():
    allowed = {
        "CONSISTENT_WITH_CLAIMED_INTERVAL",
        "INCONSISTENT_WITH_CLAIMED_INTERVAL",
        "EDIT_INDICATORS",
        "INCONCLUSIVE",
        "TECHNICAL_FAILURE",
    }
    # Probe several representative branches
    scenarios = [
        dict(quality=_quality(), reference=_reference(), extraction=_extraction(),
             failure_code="DECODE_FAILURE"),
        dict(quality=None, reference=_reference(), extraction=_extraction()),
        dict(quality=_quality(class_="unusable"), reference=_reference(),
             extraction=_extraction()),
        dict(quality=_quality(), reference=None, extraction=_extraction()),
        dict(quality=_quality(), match=None, reference=_reference(),
             extraction=_extraction()),
        dict(quality=_quality(), match=_match(), reference=_reference(),
             extraction=_extraction(), claim=(T0, T1)),
    ]
    for kwargs in scenarios:
        res = _run(**kwargs)
        assert res.status in allowed


def test_result_is_json_roundtrippable():
    res = _run(
        quality=_quality(),
        match=_match(),
        reference=_reference(),
        extraction=_extraction(),
    )
    payload = res.model_dump(mode="json")
    # No NaN in JSON dump
    import json
    blob = json.dumps(payload, allow_nan=False)  # raises if any NaN
    assert isinstance(blob, str)
    # Round-trip
    re_parsed = FinalResult.model_validate_json(blob)
    assert re_parsed.status == res.status


def test_deterministic_with_injected_now():
    kwargs = dict(
        quality=_quality(),
        match=_match(),
        reference=_reference(),
        extraction=_extraction(),
    )
    a = _run(**kwargs)
    b = _run(**kwargs)
    assert a.model_dump() == b.model_dump()
    assert a.created_utc == NOW


# --------------------------------------------------------------------------- boundary tests


def test_p_equals_alpha_not_significant():
    cfg = VerdictConfig(alpha=0.01)
    res = _run(
        quality=_quality(),
        match=_match(empirical_p_value=0.01),
        reference=_reference(),
        extraction=_extraction(),
        cfg=cfg,
    )
    # p == alpha is NOT significant (needs strict <).  Wait — the spec says
    # "p > alpha OR NOT_SIGNIFICANT".  So p == alpha does NOT trigger NOT_SIGNIFICANT.
    # It proceeds to significant branch.  Verify.
    assert res.timestamp_assessment in (
        "INCONCLUSIVE",  # no claim
        "CONSISTENT_WITH_CLAIMED_INTERVAL",
    )
    assert "NOT_SIGNIFICANT" not in res.reason_codes


def test_p_greater_than_alpha_not_significant():
    cfg = VerdictConfig(alpha=0.01)
    res = _run(
        quality=_quality(),
        match=_match(empirical_p_value=0.011),
        reference=_reference(),
        extraction=_extraction(),
        cfg=cfg,
    )
    assert "NOT_SIGNIFICANT" in res.reason_codes
    assert res.status == "INCONCLUSIVE"


def test_coverage_exactly_at_threshold_passes():
    cfg = VerdictConfig(require_reference_coverage_fraction=0.95)
    res = _run(
        quality=_quality(),
        match=_match(reference_coverage_fraction=0.95),
        reference=_reference(),
        extraction=_extraction(),
        cfg=cfg,
        claim=(T0, T1),
    )
    # Exactly at threshold should NOT fail coverage
    assert res.timestamp_assessment == "CONSISTENT_WITH_CLAIMED_INTERVAL"


def test_offset_exactly_at_tolerance_consistent():
    cfg = VerdictConfig(claim_tolerance_s=30.0, uncertainty_multiplier=2.0)
    # match.timestamp_uncertainty_ms = 100 ms -> tol = 30 + 2*0.1 = 30.2 s
    tol = 30.0 + 2.0 * (100.0 / 1000.0)
    claim = (T0 + timedelta(seconds=tol), T1 + timedelta(seconds=tol))
    res = _run(
        quality=_quality(),
        match=_match(),
        reference=_reference(),
        extraction=_extraction(),
        cfg=cfg,
        claim=claim,
    )
    assert res.timestamp_assessment == "CONSISTENT_WITH_CLAIMED_INTERVAL"


def test_claim_correlation_equal_to_q_is_inconsistent():
    # null_scores = linspace(-0.5, 0.5, 199); q at 0.99 is near 0.49
    q = float(np.quantile(_NULL_SCORES, 0.99))
    claim = (T0 + timedelta(seconds=1000), T1 + timedelta(seconds=1000))
    res = _run(
        quality=_quality(),
        match=_match(claim_correlation=q),
        reference=_reference(),
        extraction=_extraction(),
        claim=claim,
    )
    # Spec: claim_corr <= q => INCONSISTENT
    assert res.timestamp_assessment == "INCONSISTENT_WITH_CLAIMED_INTERVAL"


# --------------------------------------------------------------------------- "weak signal" test


def test_weak_signal_never_yields_consistency_even_with_high_corr():
    """Rule 5 of 00_CONTEXT: a weak signal is INCONCLUSIVE regardless of a
    (possibly spurious) high correlation."""
    quality = _quality(class_="weak", enf=True)
    # Even a "perfect" match should be ignored
    match = _match(best_correlation=0.99, empirical_p_value=0.0001)
    res = _run(
        quality=quality,
        match=match,
        reference=_reference(),
        extraction=_extraction(),
        claim=(T0, T1),
    )
    assert res.status == "INCONCLUSIVE"
    assert res.timestamp_assessment == "INCONCLUSIVE"
    assert res.status not in (
        "CONSISTENT_WITH_CLAIMED_INTERVAL",
        "INCONSISTENT_WITH_CLAIMED_INTERVAL",
        "EDIT_INDICATORS",
    )
