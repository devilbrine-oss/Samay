"""Advisory model integration (batch E6-Q): advisory only, never the verdict."""
from __future__ import annotations

import json

import numpy as np
import pytest

from app.ml import registry
from app.ml.features import FEATURE_NAMES_QUALITY, NOT_AVAILABLE_AT_INFERENCE
from app.ml.quality_model import TrainedModel
from app.schemas.platform import ModelInfo
from app.schemas.science import FinalResult, HarmonicQuality, QualityResult
from app.services.ml_advisory import (
    ADVISORY_DISCLAIMER_EN, advisory_for_quality, attach_ml_advisory, available_models,
)
from app.services.result_store import FileResultStore


def _quality(quality_class="usable") -> QualityResult:
    return QualityResult(
        quality_class=quality_class, enf_detected=quality_class != "unusable",
        usable_harmonics=[2] if quality_class != "unusable" else [],
        harmonic_quality=[
            HarmonicQuality(harmonic=k, nominal_centre_hz=50.0 * k, snr_db_median=12.0 - k,
                            snr_db_p10=6.0, peak_sharpness_median=0.4,
                            valid_fraction=0.9, tracking_continuity=0.95, usable=True)
            for k in (2, 3, 4)
        ],
        clipping_ratio=0.001, noise_floor_db=-60.0, spectral_entropy_median=0.5,
        valid_window_fraction=0.9, harmonic_consistency_hz=0.004,
        algorithm_version="test-1.0", config_hash="cfg",
    )


def _train(models_dir):
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline

    rng = np.random.default_rng(7)
    labels = ["unusable", "weak", "usable"] * 12
    matrix = rng.normal(size=(len(labels), len(FEATURE_NAMES_QUALITY)))
    pipeline = Pipeline([("imp", SimpleImputer(strategy="median")),
                         ("clf", LogisticRegression(max_iter=300))])
    pipeline.fit(matrix, labels)
    model = TrainedModel(
        pipeline=pipeline, feature_names=list(FEATURE_NAMES_QUALITY),
        classes=["unusable", "weak", "usable"], threshold_usable=0.5,
        metrics={"n_test": 12}, trained_on={"data_kinds": ["synthetic"]},
        model_card={}, kind="quality", model_version="quality-test-1",
    )
    registry.save_model(model, "quality_demo", directory=models_dir)
    return models_dir


def test_features_from_quality_result_has_exact_names() -> None:
    from app.ml.features import features_from_quality_result

    row = features_from_quality_result(_quality(), duration_s=300.0)
    assert list(row) == FEATURE_NAMES_QUALITY
    assert row["duration_s"] == 300.0
    assert row["snr_db_median_h2"] == 10.0
    assert row["harmonic_consistency_mhz"] == pytest.approx(4.0)
    for name in NOT_AVAILABLE_AT_INFERENCE:
        assert np.isnan(row[name])


def test_no_model_means_no_advisory(tmp_path) -> None:
    assert available_models(tmp_path / "missing") == []
    assert advisory_for_quality(_quality(), models_dir=tmp_path) is None


def test_advisory_is_attached_and_never_touches_the_verdict(tmp_path) -> None:
    models_dir = _train(tmp_path / "models")
    advisory = advisory_for_quality(_quality(), duration_s=300.0, models_dir=models_dir)
    assert advisory is not None
    assert advisory["advisory"] is True and advisory["synthetic_only"] is True
    assert advisory["disclaimer"] == ADVISORY_DISCLAIMER_EN
    assert advisory["deterministic_quality_class"] == "usable"
    total = advisory["p_usable"] + advisory["p_weak"] + advisory["p_unusable"]
    assert total == pytest.approx(1.0, abs=1e-6)


def test_available_models_flags_a_tampered_file(tmp_path) -> None:
    models_dir = _train(tmp_path / "models")
    infos = available_models(models_dir)
    assert len(infos) == 1 and infos[0].hash_ok is True
    assert isinstance(infos[0], ModelInfo)
    assert infos[0].card_path.startswith("models/")  # never an absolute path
    model_path = models_dir / "quality_demo.joblib"
    model_path.write_bytes(model_path.read_bytes() + b"\x00tampered")
    broken = available_models(models_dir)[0]
    assert broken.hash_ok is False
    assert any("SHA-256" in note for note in broken.notes)
    assert advisory_for_quality(_quality(), models_dir=models_dir) is None


def test_attach_updates_quality_but_not_final(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path / "data"))
    _train(tmp_path / "data" / "models")
    store = FileResultStore(tmp_path / "results")
    analysis_id = "AN-20261110-100000"
    store.save(analysis_id, "quality", _quality())
    store.save(analysis_id, "final", FinalResult(
        analysis_id=analysis_id, evidence_id="EV-20261110-100000",
        status="CONSISTENT_WITH_CLAIMED_INTERVAL", quality_class="usable",
        algorithm_version="test-1.0", limitations=["uncalibrated"]))
    before = (tmp_path / "results" / analysis_id / "final.json").read_bytes()

    assert attach_ml_advisory(store, analysis_id, model_name="quality_demo") is True
    quality = store.load(analysis_id, "quality", QualityResult)
    assert quality.quality_class == "usable"
    assert quality.ml_quality is not None and quality.ml_quality["advisory"] is True
    assert (tmp_path / "results" / analysis_id / "final.json").read_bytes() == before


def test_attach_without_a_model_is_a_no_op(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path / "data"))
    store = FileResultStore(tmp_path / "results")
    store.save("AN-20261110-100001", "quality", _quality())
    before = json.loads((tmp_path / "results" / "AN-20261110-100001" / "quality.json").read_text())
    assert attach_ml_advisory(store, "AN-20261110-100001") is False
    after = json.loads((tmp_path / "results" / "AN-20261110-100001" / "quality.json").read_text())
    assert after == before


def test_attach_is_safe_without_artifacts(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path / "data"))
    assert attach_ml_advisory(FileResultStore(tmp_path / "results"), "AN-20261110-100002") is False
