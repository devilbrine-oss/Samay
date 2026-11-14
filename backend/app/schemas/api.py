"""SAMAY API-layer schemas (batch B5). Additive only — contract models live in app.schemas."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class ExamineRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    audio_path: str
    reference_source: str
    claimed_interval_utc: tuple[datetime, datetime] | None = None
    evidence_id: str | None = None
    source_sha256: str | None = None
    extraction: dict[str, Any] | None = None
    reference: dict[str, Any] | None = None
    match: dict[str, Any] | None = None
    edits: dict[str, Any] | None = None
    verdict: dict[str, Any] | None = None


class DemoScenario(BaseModel):
    scenario_id: str
    title: str
    audio_path: str
    reference_source: str
    claimed_interval_utc: tuple[datetime, datetime] | None = None
    data_kind: Literal["synthetic", "measured"] = "synthetic"
    expected_status_hint: str | None = None


class SpectrogramView(BaseModel):
    freqs_hz: list[float]
    times_s: list[float]
    mag_db: list[list[float | None]]
    harmonic: int
    data_kind: str


class UploadAudioResponse(BaseModel):
    audio_path: str
    sha256: str
    size_bytes: int
    original_name: str


class HealthResponse(BaseModel):
    status: str
    algorithm_version: str
    synthetic_demo_available: bool
    # Batch E5-Q additions (defaults keep older clients and tests working).
    database: Literal["ok", "unavailable"] = "unavailable"
    evidence_count: int = 0


class ReferenceTraceWindow(BaseModel):
    session_id: str
    t0_utc: datetime | None
    step_s: float
    harmonic: int
    data_kind: str
    source_kind: str
    t_s: list[float]
    freq_hz: list[float | None]
    valid: list[bool]
    n_points: int
    window_start: datetime | None = None
    window_end: datetime | None = None
