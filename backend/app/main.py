"""SAMAY FastAPI entrypoint: one app serving the science engine and the platform layer.

Run: uvicorn app.main:app --reload --port 8000
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import deps
from app.api.analysis_routes import router as analysis_router
from app.api.errors import install_evidence_handler, install_handlers
from app.api.middleware import install_body_limit
from app.api.evidence_routes import router as evidence_router
from app.api.reference_routes import router as reference_router
from app.api.report_routes import router as report_router
from app.api.science_routes import router as science_router
from app.core import paths
from app.schemas.api import HealthResponse
from app.services import science_services as ss
from app.services.result_store import ResultStore

logger = logging.getLogger(__name__)


def _startup() -> None:
    try:
        paths.ensure_dirs()
    except Exception:  # noqa: BLE001 - a read-only data dir must still answer /health
        logger.warning("could not create the data directories", exc_info=True)
    try:
        deps.get_db().create_all()
    except Exception:  # noqa: BLE001
        logger.warning("database unavailable at startup", exc_info=True)
    try:
        from app.acquisition.session_manager import SessionManager

        recovered = SessionManager(deps.get_db()).recover_orphans()
        if recovered:
            logger.info("marked %d orphaned reference session(s) as aborted", len(recovered))
    except Exception:  # noqa: BLE001
        logger.warning("orphan recovery failed", exc_info=True)


def create_app(store: Optional[ResultStore] = None, examiner=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        _startup()
        try:
            yield
        finally:
            deps.reset_all()  # stops the examiner pool, the acquisition threads and the jobs

    app = FastAPI(title="SAMAY", version=ss.ALGORITHM_VERSION, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        # Loopback development origins only; the dashboard runs on 3000, and 3210
        # is used when a second local instance is needed for a demo rehearsal.
        allow_origins=[
            "http://localhost:3000", "http://127.0.0.1:3000",
            "http://localhost:3210", "http://127.0.0.1:3210",
        ],
        allow_methods=["*"], allow_headers=["*"],
    )
    install_body_limit(app)
    install_handlers(app)
    install_evidence_handler(app)
    if store is not None:
        deps.set_store(store)
        app.dependency_overrides[deps.get_store] = lambda: store
        jobs = deps.get_jobs()
        app.dependency_overrides[deps.get_jobs] = lambda: jobs
    if examiner is not None:
        deps.set_examiner(examiner)
        app.dependency_overrides[deps.get_examiner] = lambda: examiner

    app.include_router(science_router, tags=["science"])
    app.include_router(evidence_router)
    app.include_router(analysis_router)
    app.include_router(report_router)
    app.include_router(reference_router)
    try:  # E6: advisory model status (optional module)
        from app.api.ml_routes import router as ml_router

        app.include_router(ml_router)
    except ImportError:
        logger.debug("ml_routes is not available", exc_info=True)

    @app.get("/api/health", response_model=HealthResponse, tags=["science"])
    def health() -> HealthResponse:
        database = "unavailable"
        evidence_count = 0
        try:
            database = "ok" if deps.get_db().schema_version is not None else "unavailable"
        except Exception:  # noqa: BLE001 - health must answer even when the DB is broken
            database = "unavailable"
        try:
            evidence_count = len(deps.get_evidence_service().list(limit=500))
        except Exception:  # noqa: BLE001
            evidence_count = 0
        return HealthResponse(
            status="ok", algorithm_version=ss.ALGORITHM_VERSION,
            synthetic_demo_available=bool(ss.list_demo_scenarios()),
            database=database, evidence_count=evidence_count,
        )

    return app


app = create_app()
