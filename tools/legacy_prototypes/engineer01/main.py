import os
import json
import shutil
import tempfile
from contextlib import asynccontextmanager
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from database import (
    SessionLocal,
    init_db,
    EvidenceFile,
    AnalysisRun,
    EditEvent,
    ReferenceSession,
    AuditEvent,
)
from intake_evidence import ingest_audio_evidence
from examiner import ForensicExaminer
from explainer import generate_bilingual_reports

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield

app = FastAPI(
    title="SAMAY Local Forensic API",
    description="Engineer 01 — Evidence Intake, Reference Ingestion, Examiner State Machine & Bilingual Reporting",
    version="1.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000", "*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/", include_in_schema=False)
def root_redirect():
    return RedirectResponse(url="/docs")

class AnalysisStartRequest(BaseModel):
    evidence_id: str

class ReferenceRegisterRequest(BaseModel):
    session_id: str

def _log_audit(entity_type: str, entity_id: str, action: str, details: str = ""):
    db = SessionLocal()
    try:
        db.add(AuditEvent(entity_type=entity_type, entity_id=entity_id, action=action, details=details))
        db.commit()
    finally:
        db.close()

def _run_examiner_and_explain(examiner: ForensicExaminer):
    examiner.run_examination()
    if examiner.state == "REPORT_READY":
        generate_bilingual_reports(examiner.analysis_id, use_llm=True)
        _log_audit("analysis", examiner.analysis_id, "REPORT_GENERATED", f"verdict={examiner.analysis_record.verdict}")

@app.get("/api/health")
def health_check():
    return {
        "status": "ok",
        "service": "SAMAY-Backend-Engineer01",
        "database_connected": os.path.exists("samay.db"),
    }

# --- Evidence Intake ---
@app.post("/api/evidence/upload")
async def upload_evidence(
    file: UploadFile = File(...),
    device_id: str = Form("SAMAY-ESP32-01"),
):
    if not file.filename.lower().endswith(".wav"):
        raise HTTPException(status_code=400, detail="Only uncompressed PCM .wav files are supported.")

    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".wav") as tmp:
            shutil.copyfileobj(file.file, tmp)
            tmp_path = tmp.name

        manifest = ingest_audio_evidence(tmp_path, device_id=device_id)
        safe_name = os.path.basename(file.filename)

        db = SessionLocal()
        try:
            ev = db.query(EvidenceFile).filter(EvidenceFile.evidence_id == manifest["evidence_id"]).first()
            if ev:
                ev.original_filename = safe_name
                db.commit()
        finally:
            db.close()

        manifest["original_filename"] = safe_name
        _log_audit("evidence", manifest["evidence_id"], "INGESTED", f"sha256={manifest['sha256']}")
        return {"message": "Evidence ingested and hashed successfully", "evidence": manifest}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Evidence intake failed: {str(e)}")
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.remove(tmp_path)

@app.get("/api/evidence/{evidence_id}")
def get_evidence(evidence_id: str):
    db = SessionLocal()
    try:
        ev = db.query(EvidenceFile).filter(EvidenceFile.evidence_id == evidence_id).first()
        if not ev:
            raise HTTPException(status_code=404, detail="Evidence ID not found")
        return {
            "evidence_id": ev.evidence_id,
            "device_id": ev.device_id,
            "original_filename": ev.original_filename,
            "sha256": ev.sha256,
            "sample_rate_hz": ev.sample_rate_hz,
            "channels": ev.channels,
            "duration_seconds": ev.duration_seconds,
            "intake_utc": ev.intake_utc.isoformat(),
        }
    finally:
        db.close()

# --- Reference Sessions ---
@app.post("/api/reference/register")
def register_reference_session(payload: ReferenceRegisterRequest):
    safe_id = os.path.basename(payload.session_id)
    manifest_path = os.path.join("data", "reference", safe_id, "reference_manifest.json")
    if not os.path.exists(manifest_path):
        raise HTTPException(status_code=404, detail="Reference manifest not found on disk")

    with open(manifest_path, "r", encoding="utf-8") as f:
        m = json.load(f)

    db = SessionLocal()
    try:
        existing = db.query(ReferenceSession).filter(ReferenceSession.session_id == safe_id).first()
        if not existing:
            rec = ReferenceSession(
                session_id=safe_id,
                device_id=m.get("device_id"),
                measurement_interface=m.get("measurement_interface", "ISOLATED-LV-SENSOR-01"),
                start_utc=m["start_utc"],
                end_utc=m["end_utc"],
                sampling_rate_nominal_hz=m.get("sampling_rate_nominal_hz", 1000),
                total_blocks=m.get("total_blocks", 0),
                total_samples=m.get("total_samples", 0),
                gap_count=len(m.get("gaps", [])),
                raw_file_sha256=m.get("raw_file_sha256"),
                manifest_path=manifest_path,
            )
            db.add(rec)
            db.commit()
        _log_audit("reference", safe_id, "REGISTERED", f"blocks={m.get('total_blocks', 0)}")
        return {"message": "Reference session registered", "manifest": m}
    finally:
        db.close()

@app.get("/api/reference/{session_id}")
def get_reference_session(session_id: str):
    safe_id = os.path.basename(session_id)
    manifest_path = os.path.join("data", "reference", safe_id, "reference_manifest.json")
    if not os.path.exists(manifest_path):
        raise HTTPException(status_code=404, detail="Reference session not found")
    with open(manifest_path, "r", encoding="utf-8") as f:
        return json.load(f)

# --- Analysis & Reports ---
@app.post("/api/analysis/start")
def start_analysis(payload: AnalysisStartRequest, background_tasks: BackgroundTasks):
    try:
        examiner = ForensicExaminer(payload.evidence_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    _log_audit("analysis", examiner.analysis_id, "STARTED", f"evidence_id={examiner.evidence_id}")
    background_tasks.add_task(_run_examiner_and_explain, examiner)

    return {
        "message": "Forensic examination started",
        "analysis_id": examiner.analysis_id,
        "evidence_id": examiner.evidence_id,
        "status": examiner.state,
    }

@app.get("/api/analysis/{analysis_id}")
def get_analysis_status(analysis_id: str):
    db = SessionLocal()
    try:
        run = db.query(AnalysisRun).filter(AnalysisRun.analysis_id == analysis_id).first()
        if not run:
            raise HTTPException(status_code=404, detail="Analysis ID not found")

        edits = db.query(EditEvent).filter(EditEvent.analysis_id == analysis_id).all()
        return {
            "analysis_id": run.analysis_id,
            "evidence_id": run.evidence_id,
            "status": run.status,
            "verdict": run.verdict,
            "algorithm_version": run.algorithm_version,
            "created_at": run.created_at.isoformat(),
            "edit_events": [
                {
                    "timestamp_seconds": e.timestamp_seconds,
                    "discontinuity_score": e.discontinuity_score,
                    "detector": e.detector,
                }
                for e in edits
            ],
        }
    finally:
        db.close()

@app.get("/api/reports/{analysis_id}")
def get_forensic_report(analysis_id: str):
    safe_id = os.path.basename(analysis_id)
    report_path = os.path.join("data", "reports", safe_id, "forensic_report.json")
    if not os.path.exists(report_path):
        raise HTTPException(status_code=404, detail="Report not found or analysis still in progress")
    with open(report_path, "r", encoding="utf-8") as f:
        return json.load(f)

@app.get("/api/reports/{analysis_id}/summary")
def get_bilingual_summary(analysis_id: str):
    safe_id = os.path.basename(analysis_id)
    report_dir = os.path.join("data", "reports", safe_id)
    en_path = os.path.join(report_dir, "report_en.txt")
    ne_path = os.path.join(report_dir, "report_ne.txt")
    if not os.path.exists(en_path) or not os.path.exists(ne_path):
        raise HTTPException(status_code=404, detail="Bilingual summary not generated yet")
    with open(en_path, "r", encoding="utf-8") as fe, open(ne_path, "r", encoding="utf-8") as fn:
        return {"analysis_id": safe_id, "english": fe.read(), "nepali": fn.read()}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000, reload=False)