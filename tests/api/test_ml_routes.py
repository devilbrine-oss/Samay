"""GET /api/science/models (batch E6-Q): status only, never a filesystem path."""
from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.ml_routes import router


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_empty_registry_returns_an_empty_list(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path))
    response = _client().get("/api/science/models")
    assert response.status_code == 200 and response.json() == []


def test_populated_registry_lists_models(tmp_path, monkeypatch) -> None:
    from tests.services.test_ml_advisory import _train

    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path))
    _train(tmp_path / "models")
    body = _client().get("/api/science/models").json()
    assert len(body) == 1
    entry = body[0]
    assert entry["name"] == "quality_demo" and entry["hash_ok"] is True
    assert entry["advisory"] is True
    assert entry["trained_on_data_kinds"] == ["synthetic"]
    assert entry["card_path"].startswith("models/")
    assert str(tmp_path) not in json.dumps(body)


def test_tampered_model_is_flagged_not_hidden(tmp_path, monkeypatch) -> None:
    from tests.services.test_ml_advisory import _train

    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path))
    _train(tmp_path / "models")
    model = tmp_path / "models" / "quality_demo.joblib"
    model.write_bytes(b"not a model any more")
    entry = _client().get("/api/science/models").json()[0]
    assert entry["hash_ok"] is False
    assert any("SHA-256" in note for note in entry["notes"])
