import os
from datetime import datetime, timezone
from sqlalchemy import create_engine, Column, String, Integer, Float, DateTime, ForeignKey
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

# 2. Evidence File Table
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

# 3. Analysis Run Table (State Machine Tracking)
class AnalysisRun(Base):
    __tablename__ = "analysis_runs"
    analysis_id = Column(String, primary_key=True)
    evidence_id = Column(String, ForeignKey("evidence_files.evidence_id"), nullable=False)
    status = Column(String, default="RECEIVED")
    algorithm_version = Column(String, default="0.1.0")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    verdict = Column(String, nullable=True)

    evidence = relationship("EvidenceFile", back_populates="analyses")
    edit_events = relationship("EditEvent", back_populates="analysis")

# 4. Edit Events Table (Tamper Detections)
class EditEvent(Base):
    __tablename__ = "edit_events"
    id = Column(Integer, primary_key=True, autoincrement=True)
    analysis_id = Column(String, ForeignKey("analysis_runs.analysis_id"), nullable=False)
    timestamp_seconds = Column(Float, nullable=False)
    discontinuity_score = Column(Float, nullable=False)
    detector = Column(String, default="ENF_CUSUM_DIFF")

    analysis = relationship("AnalysisRun", back_populates="edit_events")

def init_db():
    Base.metadata.create_all(engine)
    print(f"[OK] Database initialized: {DATABASE_FILE}")

if __name__ == "__main__":
    init_db()