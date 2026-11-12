"""B8 tests: hash-verified registry (joblib files are executable pickles)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import sklearn

from app.ml import registry
from app.ml.quality_model import predict_quality, train_quality_model
from app.ml.features import FEATURE_NAMES_QUALITY


@pytest.fixture
def trained(quality_table, tmp_path):
    X, y, groups = quality_table
    return train_quality_model(X, y, groups, seed=42, data_kinds=("synthetic",),
                               cv_splits=3, include_hist=False)


def test_save_load_roundtrip_and_card(trained, tmp_path: Path) -> None:
    path = registry.save_model(trained, "unit_quality", directory=tmp_path)
    assert path.is_file() and path.suffix == ".joblib"
    card_path = tmp_path / "unit_quality.card.json"
    md_path = tmp_path / "unit_quality.card.md"
    assert card_path.is_file() and md_path.is_file()
    card = json.loads(card_path.read_text(encoding="utf-8"))
    assert len(card["file"]["sha256"]) == 64
    assert card["advisory_only"] is True
    assert card["training_data"]["data_kinds"] == ["synthetic"]
    assert any("synthetic" in w.lower() for w in card["warnings"])
    assert "NOT an AI-speech" in card["not_intended_use"]
    assert "Wilson" in md_path.read_text(encoding="utf-8")

    loaded = registry.load_model("unit_quality", directory=tmp_path)
    a = predict_quality(trained, dict(zip(FEATURE_NAMES_QUALITY, [1.0] * len(FEATURE_NAMES_QUALITY))))
    b = predict_quality(loaded, dict(zip(FEATURE_NAMES_QUALITY, [1.0] * len(FEATURE_NAMES_QUALITY))))
    assert a["predicted"] == b["predicted"]
    assert a["p_usable"] == pytest.approx(b["p_usable"])


def test_tampered_model_file_is_refused(trained, tmp_path: Path) -> None:
    path = registry.save_model(trained, "tampered", directory=tmp_path)
    payload = bytearray(path.read_bytes())
    payload[len(payload) // 2] ^= 0xFF
    path.write_bytes(bytes(payload))
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        registry.load_model("tampered", directory=tmp_path)


def test_missing_card_is_refused(trained, tmp_path: Path) -> None:
    registry.save_model(trained, "nocard", directory=tmp_path)
    (tmp_path / "nocard.card.json").unlink()
    with pytest.raises(FileNotFoundError, match="uncarded"):
        registry.load_model("nocard", directory=tmp_path)


def test_sklearn_version_check(trained, tmp_path: Path) -> None:
    registry.save_model(trained, "versioned", directory=tmp_path)
    card_path = tmp_path / "versioned.card.json"
    card = json.loads(card_path.read_text(encoding="utf-8"))
    card["versions"]["sklearn_version"] = "0.0.0-not-this-one"
    card_path.write_text(json.dumps(card), encoding="utf-8")
    with pytest.raises(ValueError, match="scikit-learn"):
        registry.load_model("versioned", directory=tmp_path)
    assert registry.load_model("versioned", directory=tmp_path,
                               expected_sklearn_version_check=False) is not None
    assert card["versions"]["sklearn_version"] != sklearn.__version__


def test_list_models_and_name_validation(trained, tmp_path: Path) -> None:
    registry.save_model(trained, "listed", directory=tmp_path)
    entries = registry.list_models(directory=tmp_path)
    assert [e["name"] for e in entries] == ["listed"]
    assert entries[0]["hash_ok"] is True and entries[0]["data_kinds"] == ["synthetic"]
    for bad in ("../escape", "a/b", "", ".hidden", "x" * 100):
        with pytest.raises(ValueError, match="invalid model name"):
            registry.save_model(trained, bad, directory=tmp_path)
    assert registry.list_models(directory=tmp_path / "missing") == []
