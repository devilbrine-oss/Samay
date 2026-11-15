import os
from datetime import datetime, timezone
from sqlalchemy import create_engine, Column, String, Integer, Float, DateTime, ForeignKey, Text
from sqlalchemy.orm import declarative_base, sessionmaker, relationship

DATABASE_FILE = "samay.db"
engine = create_engine(f"sqlite:///{DATABASE_FILE}", echo=False)
Base = declarative_base()
SessionLocal = sessionmaker(bind=engine)

# 1. Device Table
class Device(Base):
    __tablename__ = "devices"
    device_id = Column(String, primary_key=True)
    board_model = Column(String, default="ESP32-WROOM-32")
    firmware_version = Column(String, default="0.1.0")
    sensor = Column(String, default="INMP441")

# 2. Reference Sessions Table (Phase 1 / 4)
class ReferenceSession(Base):
    __tablename__ = "reference_sessions"
    session_id = Column(String, primary_key=True)
    device_id = Column(String, ForeignKey("devices.device_id"), nullable=True)
    measurement_interface = Column(String, default="ISOLATED-LV-SENSOR-01")
    start_utc = Column(String, nullable=False)
    end_utc = Column(String, nullable=False)
    sampling_rate_nominal_hz = Column(Integer, default=1000)
    total_blocks = Column(Integer, default=0)
    total_samples = Column(Integer, default=0)
    gap_count = Column(Integer, default=0)
    raw_file_sha256 = Column(String(64), nullable=True)
    manifest_path = Column(String, nullable=False)

# 3. Evidence File Table
class EvidenceFile(Base):
    __tablename__ = "evidence_files"
    evidence_id = Column(String, primary_key=True)
    device_id = Column(String, ForeignKey("devices.device_id"), nullable=True)
    original_filename = Column(String, nullable=False)
    file_path = Column(String, nullable=False)
    sha256 = Column(String(64), nullable=False, unique=True)
    sample_rate_hz = Column(Integer, nullable=False)
    channels = Column(Integer, default=1)
    duration_seconds = Column(Float, nullable=False)
    intake_utc = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    analyses = relationship("AnalysisRun", back_populates="evidence")

# 4. Analysis Run Table (State Machine Tracking)
class AnalysisRun(Base):
    __tablename__ = "analysis_runs"
    analysis_id = Column(String, primary_key=True)
    evidence_id = Column(String, ForeignKey("evidence_files.evidence_id"), nullable=False)
    status = Column(String, default="RECEIVED")
    algorithm_version = Column(String, default="1.0.0")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    verdict = Column(String, nullable=True)

    evidence = relationship("EvidenceFile", back_populates="analyses")
    edit_events = relationship("EditEvent", back_populates="analysis")

# 5. Edit Events Table (Tamper Detections)
class EditEvent(Base):
    __tablename__ = "edit_events"
    id = Column(Integer, primary_key=True, autoincrement=True)
    analysis_id = Column(String, ForeignKey("analysis_runs.analysis_id"), nullable=False)
    timestamp_seconds = Column(Float, nullable=False)
    discontinuity_score = Column(Float, nullable=False)
    detector = Column(String, default="ENF_CUSUM_DIFF")

    analysis = relationship("AnalysisRun", back_populates="edit_events")

# 6. Audit Events Table (Chain-of-Custody Log)
class AuditEvent(Base):
    __tablename__ = "audit_events"
    id = Column(Integer, primary_key=True, autoincrement=True)
    entity_type = Column(String, nullable=False)
    entity_id = Column(String, nullable=False)
    action = Column(String, nullable=False)
    details = Column(Text, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

def init_db():
    Base.metadata.create_all(engine)
    print(f"[OK] Database initialized: {DATABASE_FILE}")

if __name__ == "__main__":
    init_db()