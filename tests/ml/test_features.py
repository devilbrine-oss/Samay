"""B8 tests: artifact-only features, stable name order, explicit NaN policy."""
from __future__ import annotations

import numpy as np
import pytest

from app.dsp.types import FrequencyTrace, utc
from app.ml.features import (
    FEATURE_NAMES_EDIT,
    FEATURE_NAMES_QUALITY,
    RecordingArtifacts,
    event_edit_features,
    recording_quality_features,
    to_matrix,
    window_quality_features,
)


def _trace(n: int = 180, kind: str = "audio_fused", snr: float = 10.0) -> FrequencyTrace:
    t = np.arange(n, dtype=np.float64)
    freq = 50.0 + 0.01 * np.sin(t / 20.0)
    valid = np.ones(n, dtype=bool)
    valid[[40, 41, 100]] = False
    return FrequencyTrace(kind=kind, t_s=t, freq_hz=freq, sigma_hz=np.full(n, 0.002),
                          quality=np.full(n, 0.9), valid=valid, step_s=1.0,
                          t0_utc=utc(2026, 11, 10, 10, 0, 0.0), snr_db=np.full(n, snr),
                          data_kind="synthetic")


def _artifacts() -> RecordingArtifacts:
    from types import SimpleNamespace
    fused = _trace()
    harmonics = {2: _trace(snr=12.0), 3: _trace(snr=6.0), 4: _trace(snr=2.0)}
    quality = {"clipping_ratio": 0.001, "noise_floor_db": -60.0, "spectral_entropy_median": 0.7,
               "harmonic_consistency_hz": 0.004,
               "harmonic_quality": [{"harmonic": k, "snr_db_median": float(np.nanmedian(v.snr_db)),
                                     "snr_db_p10": 1.0, "peak_sharpness_median": 3.0,
                                     "tracking_continuity": 0.98, "usable": k == 2}
                                    for k, v in harmonics.items()]}
    series = SimpleNamespace(t_s=fused.t_s, residual_z=np.zeros(180), cusum_pos=np.ones(180),
                             cusum_neg=np.zeros(180), phase_residual_z=np.full(180, 0.5),
                             phase_t_s=fused.t_s)
    edits = SimpleNamespace(events=[SimpleNamespace(time_start_s=90.0, time_end_s=90.0, score=7.0,
                                                    features={"peak_width_hz": 0.12})],
                            series=series, time_scale_estimate=1.01)
    return RecordingArtifacts(harmonic_traces=harmonics, fused=fused, quality=quality,
                              edits=edits, duration_s=180.0, sample_id="s0")


def test_feature_name_lists_are_stable_and_unique() -> None:
    for names in (FEATURE_NAMES_QUALITY, FEATURE_NAMES_EDIT):
        assert isinstance(names, list) and names
        assert len(set(names)) == len(names)
    assert FEATURE_NAMES_QUALITY[0] == "duration_s"
    assert "snr_db_median_h2" in FEATURE_NAMES_QUALITY
    assert "mean_diff_post_pre_mhz" in FEATURE_NAMES_EDIT


def test_recording_quality_features_units_and_values() -> None:
    row = recording_quality_features(_artifacts())
    assert list(row) == FEATURE_NAMES_QUALITY
    assert row["duration_s"] == 180.0
    assert row["snr_db_median_h2"] == pytest.approx(12.0)
    assert row["snr_db_median_h4"] == pytest.approx(2.0)
    assert row["harmonic_consistency_mhz"] == pytest.approx(4.0)  # 0.004 Hz -> 4 mHz
    assert row["clipping_ratio"] == pytest.approx(0.001)
    assert 0.0 < row["valid_window_fraction"] < 1.0
    assert row["freq_variance_mhz2"] > 0.0
    assert row["n_harmonics_usable"] == 1.0


def test_missing_artifacts_give_nan_not_zero() -> None:
    row = recording_quality_features(RecordingArtifacts())
    assert all(np.isnan(v) for v in row.values())
    matrix = to_matrix([row], FEATURE_NAMES_QUALITY)
    assert np.isnan(matrix).all()  # never silently imputed here


def test_window_features_cover_the_recording() -> None:
    rows = window_quality_features(_artifacts(), window_s=60.0)
    assert len(rows) == 3
    assert sum(r["duration_s"] for r in rows) == pytest.approx(180.0)
    assert all(list(r) == FEATURE_NAMES_QUALITY for r in rows)
    assert window_quality_features(RecordingArtifacts()) == []
    with pytest.raises(ValueError, match="window_s"):
        window_quality_features(_artifacts(), window_s=0.0)


def test_event_edit_features() -> None:
    artifacts = _artifacts()
    event = artifacts.edits.events[0]
    row = event_edit_features(artifacts, event, window_s=10.0)
    assert list(row) == FEATURE_NAMES_EDIT
    assert row["window_s"] == 10.0
    assert row["event_duration_s"] == 0.0          # a cut is a point event
    assert row["n_samples_window"] == 20.0
    assert row["event_score"] == 7.0
    assert row["peak_width_hz_window"] == pytest.approx(0.12)
    assert row["time_scale_estimate"] == pytest.approx(1.01)
    assert np.isfinite(row["fd_abs_median_mhz"]) and np.isfinite(row["mean_diff_post_pre_mhz"])
    assert np.isnan(row["corr_before"])            # no match artifact -> NaN, not 0
    with pytest.raises(ValueError, match="window_s"):
        event_edit_features(artifacts, event, window_s=-1.0)


def test_to_matrix_order_missing_and_bad_values() -> None:
    rows = [{"duration_s": 10.0, "clipping_ratio": None}, {"duration_s": 20.0}]
    matrix = to_matrix(rows, ["clipping_ratio", "duration_s"])
    assert matrix.shape == (2, 2) and matrix.dtype == np.float64
    assert np.isnan(matrix[0, 0]) and matrix[0, 1] == 10.0
    assert np.isnan(matrix[1, 0]) and matrix[1, 1] == 20.0
    with pytest.raises(ValueError, match="duplicates"):
        to_matrix(rows, ["a", "a"])
    with pytest.raises(ValueError, match="non-empty"):
        to_matrix(rows, [])
    with pytest.raises(ValueError, match="non-numeric"):
        to_matrix([{"a": "loud"}], ["a"])
