"""Tests for app.evidence.service (database-backed intake, verify, self-healing)."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from app.core import paths
from app.database import Database
from app.database import repositories as repo
from app.evidence.service import EvidenceService
from app.evidence.validation import EvidenceError


@pytest.fixture
def service(tmp_data_root: Path) -> EvidenceService:
    db = Database("sqlite+pysqlite:///:memory:")
    db.create_all()
    return EvidenceService(db)


def wav_bytes(path: Path, seconds: float = 2.0, sr: int = 8000) -> bytes:
    sf.write(str(path), np.zeros(int(seconds * sr), dtype=np.float32), sr, subtype="PCM_16")
    return path.read_bytes()


def test_ingest_records_evidence_and_audit(service, tmp_data_root, tmp_path):
    manifest = service.ingest(chunks=[wav_bytes(tmp_path / "s.wav")], original_filename="clip.wav",
                              consent_recorded=True, data_kind="synthetic")
    assert manifest.evidence_id.startswith("EV-")
    assert service.get(manifest.evidence_id).sha256 == manifest.sha256
    with service._database().session() as session:
        events = repo.list_audit(session, object_id=manifest.evidence_id)
    assert [e.action for e in events] == ["evidence.intake"]
    assert events[0].details["sha256"] == manifest.sha256


def test_duplicate_uploads_are_kept_with_duplicate_of(service, tmp_path):
    payload = wav_bytes(tmp_path / "s.wav")
    first = service.ingest(chunks=[payload], original_filename="a.wav", consent_recorded=True)
    second = service.ingest(chunks=[payload], original_filename="b.wav", consent_recorded=True)
    assert second.duplicate_of == first.evidence_id
    assert service.get(second.evidence_id).duplicate_of == first.evidence_id
    assert len({first.evidence_id, second.evidence_id}) == 2


def test_get_falls_back_to_disk_and_reregisters(service, tmp_data_root, tmp_path):
    manifest = service.ingest(chunks=[wav_bytes(tmp_path / "s.wav")], original_filename="a.wav",
                              consent_recorded=True)
    with service._database().session() as session:
        repo.set_evidence_status(session, manifest.evidence_id, "archived")
    # Simulate a database that lost the row (fresh in-memory DB).
    fresh = EvidenceService(Database("sqlite+pysqlite:///:memory:"))
    fresh._database().create_all()
    found = fresh.get(manifest.evidence_id)
    assert found.sha256 == manifest.sha256


def test_verify_ok_then_mismatch_is_reported_not_raised(service, tmp_path):
    manifest = service.ingest(chunks=[wav_bytes(tmp_path / "s.wav")], original_filename="a.wav",
                              consent_recorded=True)
    assert service.verify(manifest.evidence_id)["ok"] is True

    original = service.original_path(manifest.evidence_id)
    original.chmod(0o666)
    data = bytearray(original.read_bytes())
    data[100] ^= 0xFF
    original.write_bytes(bytes(data))

    result = service.verify(manifest.evidence_id)
    assert result["ok"] is False
    assert result["sha256_actual"] != result["sha256_expected"]
    assert service.get(manifest.evidence_id).status == "rejected"


def test_audio_path_is_the_working_copy(service, tmp_path):
    manifest = service.ingest(chunks=[wav_bytes(tmp_path / "s.wav")], original_filename="a.wav",
                              consent_recorded=True)
    working = service.audio_path(manifest.evidence_id)
    original = service.original_path(manifest.evidence_id)
    assert working != original
    assert working.read_bytes() == original.read_bytes()
    assert paths.get_data_root() in working.parents


def test_unknown_ids_raise_evidence_not_found(service):
    for bad in ("EV-20260101-000000-0000", "../x"):
        with pytest.raises(EvidenceError) as exc:
            service.get(bad)
        assert exc.value.code == "EVIDENCE_NOT_FOUND"
        assert exc.value.status_code == 404


def test_list_skips_legacy_folders_without_a_manifest(service, tmp_data_root):
    legacy = tmp_data_root / "evidence" / "EV-20261111-111238"
    legacy.mkdir(parents=True)
    (legacy / "metadata.json").write_text("{}", encoding="utf-8")
    assert service.list() == []


def test_ingest_existing_file_uses_the_same_pipeline(service, tmp_data_root, tmp_path):
    source = tmp_data_root / "synthetic" / "S1" / "audio.wav"
    source.parent.mkdir(parents=True)
    source.write_bytes(wav_bytes(tmp_path / "s.wav", seconds=2.0))
    manifest = service.ingest_existing_file(
        source, consent_recorded=True, consent_note="synthetic demo audio",
        source="synthetic_demo", data_kind="synthetic",
        recording_start_utc=datetime(2026, 11, 10, 10, 0, tzinfo=timezone.utc),
    )
    assert manifest.data_kind == "synthetic"
    assert manifest.source == "synthetic_demo"
    assert manifest.transfer_method == "local_copy"
    assert service.audio_path(manifest.evidence_id).is_file()
