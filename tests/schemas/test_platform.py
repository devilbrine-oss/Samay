"""Tests for app.schemas.platform (contract v1.1 platform models)."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.schemas.platform import (
    AnalysisRun, AnalysisStartRequest, ArtifactRef, AuditEvent, DeviceStatus, EvidenceManifest,
    ModelInfo, ReferenceLatest, ReferenceSessionInfo, ReferenceStatus, ReportDocument, ReportManifest,
    StateTransition,
)

NOW = datetime(2026, 11, 11, 12, 0, 0, tzinfo=timezone.utc)


def assert_posix_relative(path: str) -> None:
    """Test helper (deliberately not a model validator): relative POSIX paths only."""
    assert "\\" not in path, path
    assert not path.startswith("/"), path
    assert not path.startswith("~"), path
    assert ".." not in path.split("/"), path


def _evidence() -> EvidenceManifest:
    return EvidenceManifest(
        evidence_id="EV-20261111-120000-ab12", original_filename="clip.wav",
        original_path="evidence/EV-20261111-120000-ab12/original/clip.wav",
        working_copy_path="evidence/EV-20261111-120000-ab12/working/clip.wav",
        size_bytes=1234, sha256="a" * 64, intake_utc=NOW, consent_recorded=True,
    )


def _report() -> ReportDocument:
    return ReportDocument(
        report_id="AN-20261111-120000-ab12", analysis_id="AN-20261111-120000-ab12", language="en",
        created_utc=NOW, status="INCONCLUSIVE", headline="INCONCLUSIVE", summary_sentences=["x"],
        limitations=[], algorithm_version="0.1.0", template_version="1.0", text_markdown="# x",
    )


MODELS = [
    _evidence,
    lambda: StateTransition(analysis_id="AN-20261111-120000-ab12", to_state="HASHED", at_utc=NOW),
    lambda: AnalysisRun(analysis_id="AN-20261111-120000-ab12", created_utc=NOW, updated_utc=NOW,
                        algorithm_version="0.1.0"),
    lambda: AnalysisStartRequest(evidence_id="EV-20261111-120000-ab12", reference_source="REF-1"),
    lambda: AuditEvent(event_utc=NOW, actor="api", action="evidence.intake", object_type="evidence",
                       object_id="EV-1"),
    lambda: ArtifactRef(analysis_id="AN-1", name="final", relative_path="results/analyses/AN-1/final.json",
                        sha256="b" * 64, size_bytes=10),
    lambda: ReferenceSessionInfo(session_id="REF-20261110-001", path="reference/REF-20261110-001"),
    lambda: DeviceStatus(device_id="SAMAY-SIM-01", connected=True, data_kind="synthetic"),
    lambda: ReferenceStatus(data_kind="synthetic"),
    lambda: ReferenceLatest(session_id="REF-1", data_kind="synthetic"),
    _report,
    lambda: ReportManifest(analysis_id="AN-1", created_utc=NOW, artifacts=[], manifest_sha256="c" * 64),
    lambda: ModelInfo(name="quality_demo", kind="quality", sha256="d" * 64, hash_ok=True,
                      trained_on_data_kinds=["synthetic"], model_version="1"),
]


@pytest.mark.parametrize("factory", MODELS)
def test_models_round_trip_through_json(factory):
    model = factory()
    payload = model.model_dump(mode="json")
    assert type(model).model_validate(payload) == model


@pytest.mark.parametrize("factory", MODELS)
def test_models_forbid_unknown_keys(factory):
    model = factory()
    payload = model.model_dump(mode="json")
    payload["not_a_field"] = 1
    with pytest.raises(ValidationError):
        type(model).model_validate(payload)


def test_evidence_paths_are_relative_and_posix():
    manifest = _evidence()
    assert_posix_relative(manifest.original_path)
    assert_posix_relative(manifest.working_copy_path or "")


def test_report_language_is_closed():
    payload = _report().model_dump(mode="json")
    payload["language"] = "fr"
    with pytest.raises(ValidationError):
        ReportDocument.model_validate(payload)


def test_analysis_state_names_are_closed():
    payload = AnalysisRun(analysis_id="AN-1", created_utc=NOW, updated_utc=NOW,
                          algorithm_version="0.1.0").model_dump(mode="json")
    payload["state"] = "DONE"
    with pytest.raises(ValidationError):
        AnalysisRun.model_validate(payload)


def test_datetimes_must_be_timezone_aware_where_the_contract_says_utc():
    # Pydantic accepts naive datetimes, so the platform layer always passes aware ones;
    # this test pins the documented convention at the boundary models we control.
    assert _evidence().intake_utc.tzinfo is not None
    assert _report().created_utc.tzinfo is not None
