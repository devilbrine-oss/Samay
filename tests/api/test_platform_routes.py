"""Platform API (batch E5-Q): envelope, evidence, analysis, reports, reference, token.

The app here mounts the **platform** routers on a bare FastAPI instance instead of
``app.main``: the science router pulls in pandas, and the platform layer must be
testable (and runnable) without the audio stack.
"""
from __future__ import annotations

import io
import json
import os
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
import soundfile as sf
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import deps
from app.api.analysis_routes import router as analysis_router
from app.api.errors import ApiError, install_evidence_handler, install_handlers
from app.api.evidence_routes import router as evidence_router
from app.api.reference_routes import router as reference_router
from app.api.report_routes import router as report_router
from app.schemas.platform import AnalysisRun, StateTransition
from app.schemas.science import FinalResult, JobStatus, MatchResult

T0 = datetime(2026, 11, 10, 10, 0, tzinfo=timezone.utc)


def _wav(seconds: float = 3.0, fs: int = 8000) -> bytes:
    t = np.arange(int(seconds * fs)) / fs
    signal = 0.2 * np.sin(2 * np.pi * 100.0 * t)
    buffer = io.BytesIO()
    sf.write(buffer, signal.astype(np.float32), fs, format="WAV", subtype="PCM_16")
    return buffer.getvalue()


class FakeExaminer:
    def __init__(self, store) -> None:
        self.store = store
        self.started: list[str] = []

    def start(self, req) -> JobStatus:
        analysis_id = "AN-20261110-100000"
        job = JobStatus(analysis_id=analysis_id, state="pending", stage="queued", updated_utc=T0)
        self.store.save(analysis_id, "job", job)
        self.started.append(req.evidence_id)
        return job

    def get_run(self, analysis_id: str) -> AnalysisRun:
        return AnalysisRun(
            analysis_id=analysis_id, evidence_id="EV-20261110-100000", state="CLOSED",
            final_status="INCONCLUSIVE", created_utc=T0, updated_utc=T0,
            algorithm_version="test-1.0",
            transitions=[StateTransition(analysis_id=analysis_id, from_state="RECEIVED",
                                         to_state="HASHED", at_utc=T0, tool="test")],
        )

    def shutdown(self) -> None:
        pass


@pytest.fixture
def api(tmp_path, monkeypatch):
    root = tmp_path / "data"
    root.mkdir()
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(root))
    monkeypatch.delenv("SAMAY_DB_URL", raising=False)
    monkeypatch.delenv("SAMAY_API_TOKEN", raising=False)
    deps.reset_all()
    deps.get_db().create_all()

    app = FastAPI()
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3000",
                                                     "http://127.0.0.1:3000"],
                       allow_methods=["*"], allow_headers=["*"])
    install_handlers(app)
    install_evidence_handler(app)
    for router in (evidence_router, analysis_router, report_router, reference_router):
        app.include_router(router)

    @app.get("/api/_boom")
    def boom():
        raise RuntimeError("secret internal detail")

    @app.get("/api/_typed")
    def typed():
        raise ApiError(418, "TEAPOT", "short and stout")

    @app.get("/api/_http")
    def http_error():
        raise StarletteHTTPException(status_code=405, detail="nope")

    examiner = FakeExaminer(deps.get_store())
    app.dependency_overrides[deps.get_examiner] = lambda: examiner
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client, root, examiner
    deps.reset_all()


def _upload(client: TestClient, **overrides):
    data = {"consent_recorded": "true"}
    data.update(overrides.pop("data", {}))
    files = {"file": ("deed.wav", _wav(), "audio/wav")}
    return client.post("/api/evidence/upload", data=data, files=files)


# --------------------------------------------------------------------------- envelope
def test_envelope_is_nested_for_every_error(api):
    client, _, _ = api
    r = client.get("/api/evidence/EV-20261110-999999")
    assert r.status_code == 404
    body = r.json()
    assert set(body) == {"error"} and body["error"]["code"] == "EVIDENCE_NOT_FOUND"
    assert client.get("/api/_typed").json()["error"]["code"] == "TEAPOT"
    assert client.get("/api/_http").json()["error"]["code"] == "METHOD_NOT_ALLOWED"
    boom = client.get("/api/_boom")
    assert boom.status_code == 500 and boom.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "secret internal detail" not in json.dumps(boom.json())
    assert "Traceback" not in boom.text


def test_validation_errors_are_sanitised(api):
    client, _, _ = api
    r = client.post("/api/evidence/upload", data={"consent_recorded": "true"})
    assert r.status_code == 422
    errors = r.json()["error"]["details"]["errors"]
    assert errors and set(errors[0]) == {"loc", "msg"}  # never an input echo


def test_unknown_route_and_method_use_the_envelope(api):
    client, _, _ = api
    assert client.get("/api/nope").json()["error"]["code"] == "NOT_FOUND"
    assert client.delete("/api/evidence").json()["error"]["code"] == "METHOD_NOT_ALLOWED"


# --------------------------------------------------------------------------- evidence
def test_upload_creates_manifest_sidecar_and_row(api):
    client, root, _ = api
    r = _upload(client, data={"recording_start_utc": T0.isoformat(),
                              "clock_uncertainty_ms": "250", "notes": "test"})
    assert r.status_code == 201
    manifest = r.json()
    assert manifest["consent_recorded"] is True
    assert len(manifest["sha256"]) == 64
    assert (root / manifest["original_path"]).is_file()
    assert (root / "evidence" / manifest["evidence_id"] / "manifest.json").is_file()
    assert client.get("/api/evidence").json()[0]["evidence_id"] == manifest["evidence_id"]
    assert client.get(f"/api/evidence/{manifest['evidence_id']}").status_code == 200


def test_upload_requires_consent(api):
    client, _, _ = api
    r = client.post("/api/evidence/upload", data={"consent_recorded": "false"},
                    files={"file": ("deed.wav", _wav(), "audio/wav")})
    assert r.status_code == 400 and r.json()["error"]["code"] == "CONSENT_REQUIRED"


def test_upload_rejects_naive_datetime_and_non_audio(api):
    client, _, _ = api
    r = _upload(client, data={"recording_start_utc": "2026-11-10T10:00:00"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_REQUEST"
    bad = client.post("/api/evidence/upload", data={"consent_recorded": "true"},
                      files={"file": ("notes.wav", b"not audio at all", "audio/wav")})
    assert bad.status_code == 400


def test_verify_detects_a_corrupted_original(api):
    client, root, _ = api
    manifest = _upload(client).json()
    evidence_id = manifest["evidence_id"]
    ok = client.post(f"/api/evidence/{evidence_id}/verify").json()
    assert ok["ok"] is True and ok["sha256_expected"] == ok["sha256_actual"]
    original = root / manifest["original_path"]
    os.chmod(original, 0o644)  # the stored original is read-only by design
    original.write_bytes(b"corrupted bytes")
    after = client.post(f"/api/evidence/{evidence_id}/verify").json()
    assert after["ok"] is False
    assert after["sha256_actual"] != after["sha256_expected"]


def test_audio_endpoint_supports_range(api):
    client, _, _ = api
    evidence_id = _upload(client).json()["evidence_id"]
    full = client.get(f"/api/evidence/{evidence_id}/audio")
    assert full.status_code == 200 and full.headers["accept-ranges"] == "bytes"
    part = client.get(f"/api/evidence/{evidence_id}/audio", headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and len(part.content) == 100


# --------------------------------------------------------------------------- analysis
def test_analysis_start_list_and_get(api):
    client, _, examiner = api
    evidence_id = _upload(client).json()["evidence_id"]
    r = client.post("/api/analysis/start", json={"evidence_id": evidence_id,
                                                 "reference_source": "."})
    assert r.status_code == 202 and r.json()["state"] == "pending"
    assert examiner.started == [evidence_id]
    analysis_id = r.json()["analysis_id"]
    detail = client.get(f"/api/analysis/{analysis_id}").json()
    assert detail["transitions"][0]["to_state"] == "HASHED"
    listing = client.get("/api/analysis").json()
    assert listing and listing[0]["transitions"] == []


def test_analysis_start_with_unknown_evidence_is_404(api):
    client, _, _ = api
    r = client.post("/api/analysis/start",
                    json={"evidence_id": "EV-20261110-999999", "reference_source": "."})
    assert r.status_code == 404 and r.json()["error"]["code"] == "EVIDENCE_NOT_FOUND"


def test_unknown_analysis_is_404(api):
    client, _, _ = api
    r = client.get("/api/analysis/AN-20261110-999999")
    assert r.status_code == 404 and r.json()["error"]["code"] == "ANALYSIS_NOT_FOUND"


# --------------------------------------------------------------------------- reports
def _seed_final(store) -> str:
    analysis_id = "AN-20261110-101500"
    store.save(analysis_id, "final", FinalResult(
        analysis_id=analysis_id, evidence_id="EV-20261110-100000", status="INCONCLUSIVE",
        limitations=["uncalibrated"], algorithm_version="test-1.0",
        claimed_interval_utc=(T0, T0 + timedelta(minutes=5)), correlation=0.4,
        timestamp_uncertainty_ms=250.0))
    store.save(analysis_id, "match", MatchResult(
        searched=True, null_method="segment", null_replicates=99, empirical_p_value=0.4,
        algorithm_version="test-1.0", config_hash="cfg"))
    return analysis_id


def test_report_lifecycle(api):
    client, _, _ = api
    analysis_id = _seed_final(deps.get_store())
    missing = client.get(f"/api/reports/{analysis_id}")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "REPORT_NOT_READY"

    assert client.post(f"/api/reports/{analysis_id}/regenerate").status_code == 200
    en = client.get(f"/api/reports/{analysis_id}").json()
    ne = client.get(f"/api/reports/{analysis_id}?lang=ne").json()
    assert en["language"] == "en" and ne["language"] == "ne"
    assert en["headline"] != ne["headline"]
    assert client.get(f"/api/reports/{analysis_id}/manifest").json()["artifacts"]

    md = client.get(f"/api/reports/{analysis_id}/download?format=md")
    assert md.status_code == 200 and md.headers["content-type"].startswith("text/markdown")
    assert f"SAMAY-{analysis_id}-en.md" in md.headers["content-disposition"]
    assert md.headers["content-disposition"].startswith("attachment;")
    js = client.get(f"/api/reports/{analysis_id}/download?lang=ne&format=json")
    assert js.status_code == 200 and js.json()["language"] == "ne"

    assert client.get(f"/api/reports/{analysis_id}?lang=fr").status_code == 422
    assert client.get(f"/api/reports/{analysis_id}/download?format=pdf").status_code == 422


# --------------------------------------------------------------------------- reference
def test_reference_status_and_sessions(api):
    client, _, _ = api
    status = client.get("/api/reference/status")
    assert status.status_code == 200 and status.json()["healthy"] is False
    assert client.get("/api/reference/latest").status_code == 200
    assert client.get("/api/reference/sessions").json() == []


def test_simulator_start_and_stop(api):
    client, _, _ = api
    started = client.post("/api/reference/simulator/start",
                          json={"duration_s": 60, "speedup": 1, "seed": 1})
    assert started.status_code == 200, started.text
    session = started.json()
    assert session["data_kind"] == "synthetic"
    assert "SIMULATED" in " ".join(client.get("/api/reference/status").json()["warnings"])
    assert client.post("/api/reference/simulator/start", json={"duration_s": 10}).status_code == 409
    stopped = client.post("/api/reference/stop")
    assert stopped.status_code == 200
    assert client.post("/api/reference/simulator/stop").json()["error"]["code"] == "NO_ACTIVE_SESSION"


def test_serial_and_tcp_inputs_are_validated(api):
    client, _, _ = api
    assert client.post("/api/reference/serial/ports").status_code == 200
    r = client.post("/api/reference/serial/start", json={"port": "/dev/evil"})
    assert r.status_code == 422
    r = client.post("/api/reference/tcp/start", json={"host": "8.8.8.8", "port": 1234})
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_REQUEST"


def test_reference_upload_validation(api):
    client, _, _ = api
    r = client.post("/api/reference/upload", files={"trace_csv": ("ref.csv", b"bad", "text/csv")})
    assert r.status_code in (201, 422)
    empty = client.post("/api/reference/upload")
    assert empty.status_code == 422


# --------------------------------------------------------------------------- token + ids
def test_token_is_enforced_on_mutating_routes(api, monkeypatch):
    client, _, _ = api
    monkeypatch.setenv("SAMAY_API_TOKEN", "s3cret")
    assert client.post("/api/reference/simulator/start", json={"duration_s": 10}).status_code == 401
    wrong = client.post("/api/reference/simulator/start", json={"duration_s": 10},
                        headers={"X-Samay-Token": "nope"})
    assert wrong.status_code == 401 and wrong.json()["error"]["code"] == "UNAUTHORIZED"
    assert client.get("/api/evidence").status_code == 200  # reads unaffected
    ok = client.post("/api/reference/simulator/start", json={"duration_s": 10},
                     headers={"X-Samay-Token": "s3cret"})
    assert ok.status_code == 200
    client.post("/api/reference/stop", headers={"X-Samay-Token": "s3cret"})


@pytest.mark.parametrize("bad", ["../etc/passwd", "..%2f..%2fetc", "a" * 300, "%00x", "C:\\evil"])
def test_path_like_ids_never_500(api, bad):
    client, _, _ = api
    for path in (f"/api/evidence/{bad}", f"/api/analysis/{bad}", f"/api/reports/{bad}"):
        response = client.get(path)
        assert 400 <= response.status_code < 500, (path, response.status_code)


def test_cors_preflight(api):
    client, _, _ = api
    r = client.options("/api/evidence", headers={
        "Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"})
    assert r.status_code in (200, 204)
