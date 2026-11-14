"""Security fixtures: the platform app with a redirected data root and database."""
from __future__ import annotations

import io

import numpy as np
import pytest
import soundfile as sf
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from app.api import deps
from app.api.analysis_routes import router as analysis_router
from app.api.errors import install_evidence_handler, install_handlers
from app.api.evidence_routes import router as evidence_router
from app.api.middleware import install_body_limit
from app.api.reference_routes import router as reference_router
from app.api.report_routes import router as report_router
from app.schemas.platform import AnalysisRun
from app.schemas.science import JobStatus


class FakeExaminer:
    """Security tests never run the science engine: a fake keeps them fast and isolated."""

    def start(self, req) -> JobStatus:
        return JobStatus(analysis_id="AN-20261110-100000", state="pending", stage="queued")

    def get_run(self, analysis_id: str) -> AnalysisRun:
        return AnalysisRun(analysis_id=analysis_id, state="RECEIVED",
                           created_utc=__import__("datetime").datetime.now(
                               __import__("datetime").timezone.utc),
                           updated_utc=__import__("datetime").datetime.now(
                               __import__("datetime").timezone.utc),
                           algorithm_version="test-1.0")

    def shutdown(self) -> None:
        pass


def wav_bytes(seconds: float = 2.0, fs: int = 8000) -> bytes:
    t = np.arange(int(seconds * fs)) / fs
    buffer = io.BytesIO()
    sf.write(buffer, (0.2 * np.sin(2 * np.pi * 100.0 * t)).astype(np.float32), fs,
             format="WAV", subtype="PCM_16")
    return buffer.getvalue()


@pytest.fixture
def world(tmp_path, monkeypatch):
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
    install_body_limit(app, max_bytes=1024 * 1024)  # 1 MiB: the security suite's own cap
    install_handlers(app)
    install_evidence_handler(app)
    for router in (evidence_router, analysis_router, report_router, reference_router):
        app.include_router(router)
    app.dependency_overrides[deps.get_examiner] = lambda: FakeExaminer()
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client, root
    deps.reset_all()
