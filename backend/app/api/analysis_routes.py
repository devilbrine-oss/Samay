"""Analysis routes (batch E5-Q): start a run, list runs, read one run."""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_db, get_evidence_service, get_examiner, get_store, require_token
from app.api.errors import ApiError
from app.api.ids import safe_id
from app.schemas.platform import AnalysisRun, AnalysisStartRequest
from app.schemas.science import JobStatus

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/analysis", tags=["analysis"])


def _rows(limit: int, offset: int) -> list[AnalysisRun]:
    try:
        from app.database import repositories as repo

        with get_db().session() as session:
            return repo.list_analyses(session, limit=limit, offset=offset)
    except Exception:  # noqa: BLE001 - no database: derive from the artifacts
        logger.debug("listing analyses from the store", exc_info=True)
    store = get_store()
    runs: list[AnalysisRun] = []
    for analysis_id in sorted(store.list_analyses())[offset: offset + limit]:
        runner = get_examiner()
        try:
            runs.append(runner.get_run(analysis_id))
        except Exception:  # noqa: BLE001
            logger.debug("skipping unreadable run %s", analysis_id, exc_info=True)
    return runs


@router.post("/start", response_model=JobStatus, status_code=202,
             dependencies=[Depends(require_token)])
def start_analysis(req: AnalysisStartRequest,
                   examiner=Depends(get_examiner),
                   evidence=Depends(get_evidence_service)) -> JobStatus:
    try:
        evidence.get(req.evidence_id)  # 404 before a run is created
    except Exception as exc:  # noqa: BLE001 - EvidenceError carries status_code
        status = int(getattr(exc, "status_code", 400))
        code = str(getattr(exc, "code", "INVALID_REQUEST"))
        if status >= 500:  # pragma: no cover - never leak an internal failure
            raise ApiError(400, "INVALID_REQUEST", "evidence could not be read") from exc
        raise ApiError(status, code, str(getattr(exc, "message", "evidence unavailable"))) from exc
    try:
        return examiner.start(req)
    except Exception as exc:  # noqa: BLE001 - a broken examiner must not 500 the API
        logger.exception("could not start the examination")
        raise ApiError(503, "EXAMINER_UNAVAILABLE", "the examiner could not start a run") from exc


@router.get("", response_model=list[AnalysisRun])
def list_analyses(limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0)
                  ) -> list[AnalysisRun]:
    # The list view never carries the transition history (it can be long).
    return [run.model_copy(update={"transitions": []}) for run in _rows(limit, offset)]


@router.get("/{analysis_id}", response_model=AnalysisRun)
def get_analysis(analysis_id: str, examiner=Depends(get_examiner)) -> AnalysisRun:
    analysis_id = safe_id(analysis_id, "analysis id")
    store = get_store()
    known = store.exists(analysis_id, "job") or store.exists(analysis_id, "final")
    if not known:
        try:
            from app.database import repositories as repo

            with get_db().session() as session:
                repo.get_analysis(session, analysis_id)
                known = True
        except Exception:  # noqa: BLE001 - absent row is the normal "not found"
            known = False
    if not known:
        raise ApiError(404, "ANALYSIS_NOT_FOUND", f"unknown analysis {analysis_id}")
    return examiner.get_run(analysis_id)
