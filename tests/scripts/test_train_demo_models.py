"""scripts/train_demo_models.py (batch E6-Q). Slow: it trains on synthetic audio."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

pytest.importorskip("pandas", reason="the synthetic audio engine needs pandas")

REPO = Path(__file__).resolve().parents[2]


def _load_script():
    path = REPO / "scripts" / "train_demo_models.py"
    spec = importlib.util.spec_from_file_location("train_demo_models", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules["train_demo_models"] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.slow
def test_quick_training_writes_the_registry_entry(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path))
    module = _load_script()
    assert module.main(["--quick", "--seed", "42", "--out-dir", str(tmp_path / "demo")]) == 0
    assert (tmp_path / "models" / "quality_demo.joblib").is_file()
    card = (tmp_path / "models" / "quality_demo.card.json").read_text(encoding="utf-8")
    assert "sha256" in card
    assert "SYNTHETIC" in card.upper()
