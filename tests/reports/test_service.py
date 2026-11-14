"""Report service: layout, manifest integrity, regeneration (batch E4-Q)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from app.database.repositories import canonical_json, sha256_text
from app.reports.service import ReportNotFound, ReportService
from app.schemas.science import DataProvenance, FinalResult, MatchResult, MatchCandidate
from app.services.result_store import FileResultStore

T0 = datetime(2026, 11, 10, 10, 0, tzinfo=timezone.utc)
EID = "EV-20261110-100000"
AID = "AN-20261110-100000"


def _final() -> FinalResult:
    return FinalResult(
        analysis_id=AID, evidence_id=EID, status="CONSISTENT_WITH_CLAIMED_INTERVAL",
        timestamp_assessment="CONSISTENT_WITH_CLAIMED_INTERVAL", quality_class="usable",
        enf_detected=True, usable_harmonics_hz=[100.0], correlation=0.9, empirical_p_value=0.01,
        timestamp_uncertainty_ms=250.0, candidate_interval_utc=(T0, T0 + timedelta(minutes=5)),
        claimed_interval_utc=(T0, T0 + timedelta(minutes=5)), limitations=["uncalibrated"],
        algorithm_version="ENF-1.0.0", config_hash="deadbeef",
        data_provenance=DataProvenance(audio="measured", reference="measured"),
    )


def _match() -> MatchResult:
    return MatchResult(
        searched=True,
        candidates=[MatchCandidate(rank=1, lag_s=-2.0, correlation=0.9, overlap_count=300,
                                   valid_fraction=0.9)],
        best_correlation=0.9, null_method="segment", null_replicates=99, empirical_p_value=0.01,
        algorithm_version="ENF-1.0.0", config_hash="deadbeef",
    )


@pytest.fixture
def service(tmp_data_root) -> ReportService:
    store = FileResultStore(tmp_data_root / "results")
    store.save(AID, "final", _final())
    store.save(AID, "match", _match())
    return ReportService(store, root=tmp_data_root / "reports")


def test_generate_writes_both_languages_and_a_manifest(service: ReportService, tmp_data_root) -> None:
    manifest = service.generate(AID, now=T0)
    folder = tmp_data_root / "reports" / AID
    assert {p.name for p in folder.iterdir()} == {"report_en.json", "report_ne.json", "manifest.json"}
    assert [a.name for a in manifest.artifacts] == ["report_en", "report_ne"]
    assert manifest.created_utc == T0
    payload = canonical_json([a.model_dump(mode="json") for a in manifest.artifacts])
    assert manifest.manifest_sha256 == sha256_text(payload)
    for artifact in manifest.artifacts:
        assert artifact.size_bytes > 0
        assert len(artifact.sha256) == 64


def test_manifest_matches_the_files_on_disk(service: ReportService, tmp_data_root) -> None:
    manifest = service.generate(AID, now=T0)
    import hashlib

    for artifact in manifest.artifacts:
        raw = (tmp_data_root / "reports" / AID / f"{artifact.name}.json").read_bytes()
        assert hashlib.sha256(raw).hexdigest() == artifact.sha256
        assert len(raw) == artifact.size_bytes


def test_get_returns_the_stored_document(service: ReportService) -> None:
    service.generate(AID, now=T0)
    doc = service.get(AID, "en")
    assert doc.analysis_id == AID and doc.language == "en"
    assert doc.status == "CONSISTENT_WITH_CLAIMED_INTERVAL"
    assert service.markdown(AID, "ne") == service.get(AID, "ne").text_markdown
    assert json.loads(service.as_json(AID, "en"))["template_version"] == "1.0"


def test_missing_report_is_a_report_not_found(service: ReportService) -> None:
    with pytest.raises(ReportNotFound):
        service.get(AID, "en")
    with pytest.raises(ReportNotFound):
        service.manifest(AID)
    assert service.exists(AID) is False


def test_missing_final_cannot_be_reported(tmp_data_root) -> None:
    service = ReportService(FileResultStore(tmp_data_root / "results"),
                            root=tmp_data_root / "reports")
    with pytest.raises(ReportNotFound):
        service.generate("AN-20261110-100001")


def test_ensure_generates_once_and_then_reuses(service: ReportService) -> None:
    first = service.ensure(AID)
    second = service.ensure(AID)
    assert first.manifest_sha256 == second.manifest_sha256


def test_corrupt_report_is_reported_not_crashed(service: ReportService, tmp_data_root) -> None:
    service.generate(AID, now=T0)
    (tmp_data_root / "reports" / AID / "report_en.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(ReportNotFound):
        service.get(AID, "en")
    service.generate(AID, now=T0)
    assert service.get(AID, "en").analysis_id == AID


def test_unknown_language_is_refused(service: ReportService) -> None:
    service.generate(AID, now=T0)
    with pytest.raises(ValueError):
        service.get(AID, "fr")  # type: ignore[arg-type]


def test_path_like_analysis_id_is_refused(service: ReportService) -> None:
    with pytest.raises(ReportNotFound):
        service.generate("../../etc")


def test_reports_live_under_the_data_root(service: ReportService, tmp_data_root) -> None:
    service.generate(AID, now=T0)
    assert (tmp_data_root / "reports").is_dir()
    assert not (tmp_data_root / "results" / AID / "report_en.json").exists()
