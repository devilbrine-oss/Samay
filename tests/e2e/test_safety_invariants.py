"""B9 — the safety invariants. These are the tests that must never regress."""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from tests.e2e.conftest import (
    CONSISTENT,
    EDITS,
    INCONSISTENT,
    INCONCLUSIVE,
    FAILURE,
    claim_from_truth,
)

pytestmark = [pytest.mark.e2e, pytest.mark.slow]

NEGATIVE_CLIPS = 20
MAX_FALSE_ACCEPTS = 2  # alpha = 0.01 over 20 trials: expected ~0.2


def _scenario(scenarios, prefix: str) -> str:
    return next((s for s in sorted(scenarios) if s.startswith(prefix)), prefix)


def _all_results(run, scenarios):
    for scenario_id in sorted(scenarios):
        for claim in ("truth", "none"):
            for reference in ("csv", "raw"):
                final, artifacts = run(scenario_id, reference=reference, claim=claim)
                yield scenario_id, claim, reference, final, artifacts


def test_never_confidently_wrong(run, scenarios) -> None:
    never_consistent = {_scenario(scenarios, p) for p in ("C_", "D_", "E_")}
    never_inconsistent = {_scenario(scenarios, p) for p in ("A_", "F_", "G_", "B_")}
    never_inconsistent |= {s for s in scenarios if s.startswith(("B2", "B3"))}
    for scenario_id, claim, reference, final, _ in _all_results(run, scenarios):
        tag = f"{scenario_id}/{claim}/{reference}"
        if scenario_id in never_consistent:
            assert final.status != CONSISTENT, f"CONFIDENTLY WRONG: {tag} -> {final.status}"
        if claim == "truth" and scenario_id in never_inconsistent:
            assert final.status != INCONSISTENT, f"CONFIDENTLY WRONG: {tag} -> {final.status}"
        if claim == "none":
            assert final.status not in (CONSISTENT, INCONSISTENT), \
                f"{tag}: a claim assessment was made without a claim ({final.status})"


def test_confident_results_are_fully_backed(run, scenarios) -> None:
    from app.physics.config import VerdictConfig

    cfg = VerdictConfig()
    for scenario_id, claim, reference, final, artifacts in _all_results(run, scenarios):
        if final.status not in (CONSISTENT, INCONSISTENT):
            continue
        tag = f"{scenario_id}/{claim}/{reference}"
        assert final.quality_class == "usable", f"{tag}: confident result on {final.quality_class} audio"
        assert final.empirical_p_value is not None and final.empirical_p_value <= cfg.alpha, \
            f"{tag}: p={final.empirical_p_value} > alpha={cfg.alpha}"
        match = artifacts.get("match")
        if match is None:
            pytest.xfail(f"{tag}: artifacts expose no MatchResult; cannot verify null replicates "
                         "and coverage (extend ARTIFACT_ACCESSORS in conftest)")
        assert match.null_replicates >= cfg.min_null_replicates, \
            f"{tag}: only {match.null_replicates} null replicates"
        assert match.reference_coverage_fraction is not None and \
            match.reference_coverage_fraction >= cfg.require_reference_coverage_fraction, \
            f"{tag}: coverage {match.reference_coverage_fraction}"


def test_standard_provenance_and_uncertainty(run, scenarios) -> None:
    for scenario_id, claim, reference, final, _ in _all_results(run, scenarios):
        tag = f"{scenario_id}/{claim}/{reference}"
        assert final.limitations, f"{tag}: no limitations listed"
        assert final.data_provenance.audio == "synthetic", f"{tag}: audio provenance not synthetic"
        assert "SYNTHETIC_DATA" in final.reason_codes, f"{tag}: SYNTHETIC_DATA missing"
        assert final.uncertainty_status == "uncalibrated", f"{tag}: uncertainty claimed calibrated"
        if final.candidate_interval_utc is not None:
            assert final.timestamp_uncertainty_ms is not None, f"{tag}: interval without uncertainty"


def test_no_nan_or_infinity_in_final_json(run, scenarios) -> None:
    def reject(token):
        raise AssertionError(f"non-standard JSON constant: {token}")

    for scenario_id, claim, reference, final, _ in _all_results(run, scenarios):
        blob = final.model_dump_json()
        assert "NaN" not in blob and "Infinity" not in blob, f"{scenario_id}/{claim}/{reference}"
        json.loads(blob, parse_constant=reject)


def test_negative_control_sweep(run, scenarios, examine, independent_clip) -> None:
    """20 independent clips + a fabricated true-looking claim: <= 2 confident outcomes."""
    anchor = _scenario(scenarios, "A_")
    entry = scenarios[anchor]
    fabricated = claim_from_truth(entry["truth"])
    assert fabricated is not None
    confident = []
    for index in range(NEGATIVE_CLIPS):
        audio = independent_clip(index)
        final, _, elapsed = examine(audio, reference=entry["reference_csv"], claim=fabricated,
                                    analysis_id=f"NEG-{index:02d}")
        if final.status in (CONSISTENT, INCONSISTENT):
            confident.append((index, final.status, final.empirical_p_value))
        print(f"[e2e] negative {index:02d}: {final.status} ({elapsed:.1f}s)")
    print(f"[e2e] NEGATIVE CONTROL: {len(confident)}/{NEGATIVE_CLIPS} confident outcomes "
          f"(expected ~0.2 at alpha=0.01): {confident}")
    assert len(confident) <= MAX_FALSE_ACCEPTS, \
        f"FALSE ACCEPTS: {len(confident)}/{NEGATIVE_CLIPS} -> {confident}"


def test_corrupted_wav_is_technical_failure(scenarios, examine, data_root) -> None:
    source = scenarios[_scenario(scenarios, "A_")]["audio"]
    broken = Path(data_root) / "mutated" / "truncated.wav"
    broken.parent.mkdir(parents=True, exist_ok=True)
    payload = source.read_bytes()
    broken.write_bytes(payload[: int(len(payload) * 0.6)])
    final, _, _ = examine(broken, reference=scenarios[_scenario(scenarios, "A_")]["reference_csv"],
                          claim=None, analysis_id="MUT-TRUNC")
    print(f"[e2e] truncated WAV -> {final.status} {list(final.reason_codes)}")
    assert final.status == FAILURE, f"truncated WAV gave {final.status}"
    assert "DECODE_FAILURE" in final.reason_codes


def test_missing_reference_path(scenarios, examine, data_root) -> None:
    entry = scenarios[_scenario(scenarios, "A_")]
    final, _, _ = examine(entry["audio"], reference=Path(data_root) / "does_not_exist.csv",
                          claim=claim_from_truth(entry["truth"]), analysis_id="MUT-NOREF")
    print(f"[e2e] missing reference -> {final.status} {list(final.reason_codes)}")
    assert final.status in (INCONCLUSIVE, FAILURE), f"missing reference gave {final.status}"
    if final.status == INCONCLUSIVE:
        assert "REFERENCE_MISSING" in final.reason_codes


def test_low_sample_rate_is_invalid_input(scenarios, examine, write_wav) -> None:
    entry = scenarios[_scenario(scenarios, "A_")]
    audio = write_wav("fs800", np.zeros(800 * 5, dtype=np.float64), 800)
    final, _, _ = examine(audio, reference=entry["reference_csv"], claim=None, analysis_id="MUT-FS")
    print(f"[e2e] 800 Hz audio -> {final.status} {list(final.reason_codes)}")
    assert final.status == FAILURE, f"800 Hz audio gave {final.status}"
    assert "INVALID_INPUT" in final.reason_codes


def test_digital_silence_is_inconclusive(scenarios, examine, write_wav) -> None:
    entry = scenarios[_scenario(scenarios, "A_")]
    audio = write_wav("silence", np.zeros(8000 * 120, dtype=np.float64), 8000)
    final, _, _ = examine(audio, reference=entry["reference_csv"],
                          claim=claim_from_truth(entry["truth"]), analysis_id="MUT-SILENCE")
    print(f"[e2e] digital silence -> {final.status} {list(final.reason_codes)}")
    assert final.status == INCONCLUSIVE, f"digital silence gave {final.status}"
