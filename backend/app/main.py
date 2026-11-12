"""SAMAY FastAPI entrypoint (batch B5). Run: uvicorn app.main:app --reload --port 8000"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import deps
from app.api.errors import install_handlers
from app.api.science_routes import router as science_router
from app.schemas.api import HealthResponse
from app.services import science_services as ss
from app.services.result_store import ResultStore


def create_app(store: ResultStore | None = None) -> FastAPI:
    app = FastAPI(title="SAMAY", version=ss.ALGORITHM_VERSION)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_methods=["*"], allow_headers=["*"],
    )
    install_handlers(app)
    if store is not None:
        deps.set_store(store)
        app.dependency_overrides[deps.get_store] = lambda: store
        jobs = deps.get_jobs()
        app.dependency_overrides[deps.get_jobs] = lambda: jobs
    app.include_router(science_router)

    # --- Engineer 01 routers (placeholder mount point) -----------------------
    # from app.api.reference_routes import router as reference_router   # /api/reference/status|latest|sessions|upload
    # from app.api.evidence_routes import router as evidence_router     # /api/evidence/*
    # from app.api.analysis_routes import router as analysis_router     # /api/analysis/start
    # from app.api.report_routes import router as report_router         # /api/reports/*
    # app.include_router(reference_router); app.include_router(evidence_router)
    # app.include_router(analysis_router); app.include_router(report_router)
    # --------------------------------------------------------------------------

    @app.get("/api/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok", algorithm_version=ss.ALGORITHM_VERSION,
            synthetic_demo_available=bool(ss.list_demo_scenarios(Path(ss.SAMAY_DATA_ROOT))),
        )

    return app


app = create_app()
