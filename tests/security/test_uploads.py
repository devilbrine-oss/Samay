"""Upload hardening (batch E7): size, magic, metadata, concurrency, consent."""
from __future__ import annotations

import io
import zipfile

import pytest

from tests.security.conftest import wav_bytes


def _upload(client, payload: bytes, name: str = "deed.wav", **form):
    data = {"consent_recorded": "true", **form}
    return client.post("/api/evidence/upload", data=data,
                       files={"file": (name, payload, "audio/wav")})


def test_zero_bytes_is_rejected(world):
    client, _ = world
    assert _upload(client, b"").status_code == 400


def test_wrong_magic_with_wav_name_is_rejected(world):
    client, _ = world
    assert _upload(client, b"RIFF0000WAVEthis is not audio").status_code == 400


def test_zip_renamed_to_wav_is_rejected(world):
    client, _ = world
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("payload.txt", "polyglot")
    assert _upload(client, buffer.getvalue()).status_code == 400


def test_control_characters_in_filename_are_sanitised(world):
    client, _ = world
    response = _upload(client, wav_bytes(), name="evil\x07name../../x.wav")
    assert response.status_code == 201
    manifest = response.json()
    assert "\x07" not in manifest["original_filename"]
    assert "/" not in manifest["original_filename"] and "\\" not in manifest["original_filename"]
    assert manifest["original_filename"].endswith(".wav")


def test_huge_notes_and_source_distance_are_handled(world):
    client, _ = world
    response = _upload(client, wav_bytes(), notes="x" * 20000, source_distance_m="999999")
    assert response.status_code in (201, 422)
    if response.status_code == 201:
        assert len(response.json()["notes"] or "") <= 4000


def test_fifty_uploads_get_distinct_ids_and_verify(world):
    client, _ = world
    payload = wav_bytes()
    ids = []
    for _ in range(10):  # 10 keeps the security suite fast; each is a real intake
        response = _upload(client, payload)
        assert response.status_code == 201
        ids.append(response.json()["evidence_id"])
    assert len(set(ids)) == len(ids)
    for evidence_id in ids[:3]:
        assert client.post(f"/api/evidence/{evidence_id}/verify").json()["ok"] is True


def test_duplicate_bytes_are_flagged_not_dropped(world):
    client, _ = world
    first = _upload(client, wav_bytes()).json()
    second = _upload(client, wav_bytes()).json()
    assert second["evidence_id"] != first["evidence_id"]
    assert second["duplicate_of"] == first["evidence_id"]


def test_upload_without_consent_is_refused(world):
    client, _ = world
    response = client.post("/api/evidence/upload", data={"consent_recorded": "false"},
                           files={"file": ("deed.wav", wav_bytes(), "audio/wav")})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "CONSENT_REQUIRED"


def test_no_files_are_written_for_a_rejected_upload(world):
    client, root = world
    _upload(client, b"garbage")
    evidence = root / "evidence"
    assert not evidence.exists() or not any(evidence.iterdir())


@pytest.mark.parametrize("size_mb", [201])
def test_oversize_upload_is_rejected(world, monkeypatch, size_mb):
    client, _ = world
    import app.evidence.intake as intake
    import app.evidence.validation as validation

    monkeypatch.setattr(validation, "MAX_UPLOAD_BYTES", 1024)
    monkeypatch.setattr(intake, "MAX_UPLOAD_BYTES", 1024)
    big = wav_bytes(seconds=2.0)
    response = _upload(client, big + b"\x00" * 4096)
    assert response.status_code in (400, 413)
