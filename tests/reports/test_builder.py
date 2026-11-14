"""Report builder: honesty rules, bilingual parity, formatting (batch E4-Q)."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from app.reports.builder import MISSING, build_report, render_markdown
from app.schemas.platform import EvidenceManifest
from app.schemas.science import (
    DataProvenance, EditEvent, EditResult, FinalResult, HarmonicQuality, MatchCandidate,
    MatchResult, QualityResult,
)
from app.reports.templates import template_for

T0 = datetime(2026, 11, 10, 10, 0, tzinfo=timezone.utc)
T1 = T0 + timedelta(minutes=10)
EID = "EV-20261110-100000"


def _final(**overrides) -> FinalResult:
    base = dict(
        analysis_id="AN-report01", evidence_id=EID, status="CONSISTENT_WITH_CLAIMED_INTERVAL",
        timestamp_assessment="CONSISTENT_WITH_CLAIMED_INTERVAL", quality_class="usable",
        enf_detected=True, usable_harmonics_hz=[100.0, 150.0], correlation=0.9123,
        empirical_p_value=0.004, timestamp_uncertainty_ms=250.0,
        candidate_interval_utc=(T0, T1), claimed_interval_utc=(T0, T1),
        limitations=["Uncertainty budget is uncalibrated.", "Edit detectors are unvalidated."],
        algorithm_version="ENF-1.0.0", config_hash="deadbeef",
        data_provenance=DataProvenance(audio="measured", reference="measured"),
    )
    base.update(overrides)
    return FinalResult(**base)


def _quality() -> QualityResult:
    return QualityResult(
        quality_class="usable", enf_detected=True, usable_harmonics=[2],
        harmonic_quality=[HarmonicQuality(harmonic=2, nominal_centre_hz=100.0, snr_db_median=12.5,
                                         valid_fraction=0.91, usable=True)],
        clipping_ratio=0.001, reason_codes=[], algorithm_version="ENF-1.0.0", config_hash="deadbeef",
    )


def _match() -> MatchResult:
    return MatchResult(
        searched=True,
        candidates=[MatchCandidate(rank=1, lag_s=-3.0, correlation=0.9123, overlap_count=600,
                                   valid_fraction=0.93)],
        best_correlation=0.9123, null_method="phase_randomized", null_replicates=199,
        empirical_p_value=0.004, algorithm_version="ENF-1.0.0", config_hash="deadbeef",
    )


def _edits() -> EditResult:
    return EditResult(
        events=[EditEvent(event_id="EVT-1", time_start_s=64.0, time_end_s=66.0, detectors=["cusum"],
                          score=9.4, class_hint="cut_or_splice")],
        time_scale_estimate=1.000012, detector_validated=False,
        algorithm_version="ENF-1.0.0", config_hash="deadbeef",
    )


def _evidence() -> EvidenceManifest:
    return EvidenceManifest(
        evidence_id=EID, original_filename="deed.wav",
        original_path=f"evidence/{EID}/original.wav", size_bytes=999,
        sha256="f" * 64, intake_utc=T0, consent_recorded=True, source="upload",
    )


def _build(lang: str, **overrides):
    return build_report(
        final=_final(**overrides), quality=_quality(), extraction=None, match=_match(),
        edits=_edits(), reference=None, evidence=_evidence(),
        artifact_hashes={"final": "0" * 64}, lang=lang, now=T0,
    )


def test_summary_uses_the_fixed_template() -> None:
    doc = _build("en")
    for sentence in template_for("CONSISTENT_WITH_CLAIMED_INTERVAL", "en"):
        assert sentence in doc.summary_sentences
    assert doc.headline == "Consistent with the claimed interval"
    assert doc.template_version == "1.0"
    assert doc.generated_by == "deterministic_template"
    assert doc.report_id == doc.analysis_id


def test_numbers_are_identical_in_both_languages() -> None:
    en, ne = _build("en"), _build("ne")
    digits = lambda doc: sorted(re.findall(r"\d+(?:\.\d+)?", " ".join(doc.key_numbers.values())))
    assert digits(en) == digits(ne)
    assert en.key_numbers != ne.key_numbers  # labels and verdict are translated
    assert "p = 0.004" in " ".join(en.key_numbers.values())
    assert "M = 199" in " ".join(en.key_numbers.values())


def test_prose_is_translated() -> None:
    en, ne = _build("en"), _build("ne")
    assert en.summary_sentences != ne.summary_sentences
    assert any("\u0900" <= ch <= "\u097f" for ch in "".join(ne.summary_sentences))
    assert en.headline != ne.headline


def test_no_none_or_nan_leaks() -> None:
    doc = _build("en", candidate_interval_utc=None, claimed_interval_utc=None,
                 correlation=None, empirical_p_value=None)
    blob = " ".join([doc.text_markdown, " ".join(doc.key_numbers.values()),
                     " ".join(doc.limitations), " ".join(doc.hashes.values())])
    assert re.search(r"\bNone\b", blob) is None
    assert re.search(r"\bNaN\b", blob) is None
    assert re.search(r":\s*(null|None|NaN|nan)\b", doc.text_markdown) is None
    for value in doc.key_numbers.values():
        assert value.strip() not in {"None", "null", "nan", "NaN"}
    assert MISSING in doc.text_markdown


def test_every_timestamp_carries_its_uncertainty() -> None:
    doc = _build("en")
    for line in doc.text_markdown.splitlines():
        if "UTC (" in line:
            assert "± 250 ms" in line
            assert "uncalibrated" in line


def test_kathmandu_offset_is_used() -> None:
    assert "+05:45" in _build("en").text_markdown


def test_all_limitations_are_reported() -> None:
    limitations = [f"limitation {i}" for i in range(6)]
    doc = _build("en", limitations=limitations)
    for item in limitations:
        assert item in doc.limitations
        assert item in doc.text_markdown


def test_synthetic_provenance_is_watermarked_first() -> None:
    doc = _build("en", data_provenance=DataProvenance(audio="synthetic", reference="synthetic"))
    assert doc.text_markdown.splitlines()[0].startswith("> **SYNTHETIC DATA")
    assert "watermark" in doc.provenance
    assert doc.provenance["audio_data_kind"] == "synthetic"


def test_edit_lines_never_claim_proof() -> None:
    doc = _build("en", status="EDIT_INDICATORS")
    text = " ".join(doc.edit_lines).lower()
    assert "not proof of deliberate editing" in text
    assert "tampered" not in text and "authentic" not in text


def test_reason_codes_add_an_explicit_sentence() -> None:
    doc = _build("en", reason_codes=["SYNTHETIC_DATA"])
    assert any("synthetic data" in s.lower() for s in doc.summary_sentences)


def test_missing_match_is_stated_not_invented() -> None:
    doc = build_report(final=_final(empirical_p_value=None, candidate_interval_utc=None),
                       quality=None, extraction=None, match=None, edits=None, reference=None,
                       evidence=None, artifact_hashes={}, lang="en", now=T0)
    assert "—" in " ".join(doc.key_numbers.values())
    assert any("not performed" in line for line in doc.match_lines)
    assert doc.hashes["evidence_sha256"] == MISSING


def test_markdown_contains_every_section() -> None:
    markdown = _build("en").text_markdown
    for heading in ("# SAMAY ENF Analysis Report", "## Summary", "## Key numbers",
                    "## Signal quality", "## Reference match", "## Edit analysis",
                    "## Limitations", "## Provenance", "## Hashes & integrity", "## Method"):
        assert heading in markdown
    assert markdown.endswith("\n")


def test_render_markdown_is_deterministic() -> None:
    doc = _build("en")
    assert render_markdown(doc) == doc.text_markdown
    assert build_report(
        final=_final(), quality=_quality(), extraction=None, match=_match(), edits=_edits(),
        reference=None, evidence=_evidence(), artifact_hashes={"final": "0" * 64},
        lang="en", now=T0,
    ).text_markdown == doc.text_markdown
