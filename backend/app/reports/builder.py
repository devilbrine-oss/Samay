"""Deterministic bilingual report builder (batch E4-Q).

Rules that the tests pin down:

* **Numbers, hashes, ids and enum codes are identical in both languages** — only
  prose changes.
* **Every timestamp is followed by its uncertainty** ("± X ms … uncalibrated").
* Missing values print ``—``: never ``None``, ``NaN`` or ``null``.
* **All** limitations are printed, never truncated.
* Synthetic/placeholder provenance puts a watermark on the first line.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional

from app.reports.templates import (
    CLOSING_EN, CLOSING_NE, FIELD_LABELS, HEADINGS, METHOD_EN, METHOD_NE, TEMPLATE_VERSION,
    WATERMARK, reason_label, status_label, template_for,
)
from app.schemas.platform import EvidenceManifest, ReportDocument
from app.schemas.science import (
    EditResult, ExtractionResult, FinalResult, MatchResult, QualityResult, ReferenceResult,
)

KATHMANDU = timezone(timedelta(hours=5, minutes=45))
MISSING = "—"
_SYNTHETIC_KINDS = {"synthetic", "placeholder"}


# --------------------------------------------------------------------------- formatting
def _fmt_dt(dt: Optional[datetime], uncertainty_ms: Optional[float], lang: str) -> str:
    """``2026-11-10 10:07:00 UTC (15:52:00 +05:45) ± 250 ms (…uncalibrated)``."""
    if dt is None:
        return MISSING
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    utc = dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    local = dt.astimezone(KATHMANDU).strftime("%H:%M:%S")
    suffix = _uncertainty(uncertainty_ms)
    return f"{utc} UTC ({local} +05:45){suffix}"


def _uncertainty(ms: Optional[float]) -> str:
    if ms is None:
        return f" {MISSING} (uncertainty budget estimate — uncalibrated)"
    return f" ± {ms:.0f} ms (uncertainty budget estimate — uncalibrated)"


def _fmt_interval(interval, uncertainty_ms: Optional[float]) -> str:
    if not interval:
        return MISSING
    start, end = interval
    return f"{_fmt_dt(start, uncertainty_ms, 'en')} → {_fmt_dt(end, uncertainty_ms, 'en')}"


def _fmt_float(value: Optional[float], digits: int = 3) -> str:
    if value is None:
        return MISSING
    try:
        if value != value:  # NaN
            return MISSING
    except TypeError:  # pragma: no cover
        return MISSING
    return f"{float(value):.{digits}f}"


def _clean(text: Any) -> str:
    """Replace None/NaN/null with the missing marker (the forbidden substrings never appear)."""
    if text is None:
        return MISSING
    out = str(text)
    for token in ("None", "NaN", "nan", "null"):
        out = out.replace(token, MISSING)
    out = re.sub(r"\bnan\b", MISSING, out)
    return out


def _label(key: str, lang: str) -> str:
    entry = FIELD_LABELS.get(key)
    return entry.get(lang, entry["en"]) if entry else key


# --------------------------------------------------------------------------- builder
def build_report(
    *,
    final: FinalResult,
    quality: Optional[QualityResult],
    extraction: Optional[ExtractionResult],
    match: Optional[MatchResult],
    edits: Optional[EditResult],
    reference: Optional[ReferenceResult],
    evidence: Optional[EvidenceManifest],
    artifact_hashes: dict[str, str],
    lang: Literal["en", "ne"],
    now: Optional[datetime] = None,
) -> ReportDocument:
    """Assemble one ``ReportDocument`` from the stored artifacts."""
    created = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if created.tzinfo is None:  # pragma: no cover - defensive
        created = created.replace(tzinfo=timezone.utc)

    sentences = list(template_for(final.status, lang))
    if final.timestamp_assessment and final.timestamp_assessment != final.status:
        if lang == "en":
            sentences.insert(1, "The timestamp assessment is reported separately from the edit "
                                "indicators: the edit flags below do not change it.")
        else:
            sentences.insert(1, "समय-छाप मूल्याङ्कन सम्पादन सूचकहरूभन्दा छुट्टै प्रतिवेदन गरिन्छ: "
                                "तलका सम्पादन सङ्केतहरूले यसलाई परिवर्तन गर्दैनन्।")
    special = {
        "CLAIM_NOT_PROVIDED": (
            "No claimed interval was supplied, so only the edit analysis could be performed.",
            "दावी गरिएको अवधि दिइएको थिएन, त्यसैले सम्पादन विश्लेषण मात्र गर्न सकियो।",
        ),
        "SYNTHETIC_DATA": (
            "This run used synthetic data: the pipeline is demonstrated, not measured.",
            "यो रनमा सिंथेटिक डाटा प्रयोग भयो: पाइपलाइन प्रदर्शन गरिएको हो, मापन गरिएको होइन।",
        ),
        "NULL_UNAVAILABLE": (
            "The null distribution was unavailable, so no empirical p-value is reported.",
            "नल वितरण उपलब्ध भएन, त्यसैले अनुभवजन्य p-मान प्रतिवेदन गरिएको छैन।",
        ),
        "REFERENCE_COVERAGE_INSUFFICIENT": (
            "The reference did not cover the recording, so the comparison is limited.",
            "सन्दर्भले रेकर्डिङ ढाकेन, त्यसैले तुलना सीमित छ।",
        ),
    }
    for code, (en, ne) in special.items():
        if code in (final.reason_codes or []):
            sentences.append(en if lang == "en" else ne)

    # ---- key numbers ---------------------------------------------------------
    p_value: Optional[float] = final.empirical_p_value
    if p_value is None and match is not None:
        p_value = match.empirical_p_value
    null_method = None if match is None else match.null_method
    replicates = 0 if match is None else int(match.null_replicates or 0)
    if p_value is None:
        reason = (match.p_value_unavailable_reason if match is not None else None) or "not computed"
        p_text = f"{MISSING} ({reason})"
    else:
        p_text = f"p = {float(p_value):.3f} (M = {replicates}, {null_method or '—'})"

    uncertainty_ms = final.timestamp_uncertainty_ms
    claimed = final.claimed_interval_utc
    candidate = final.candidate_interval_utc
    offset = None
    if claimed and candidate:
        offset = (candidate[0] - claimed[0]).total_seconds()

    key_numbers = {
        _label("status", lang): status_label(final.status, lang),
        _label("timestamp_assessment", lang): (
            status_label(final.timestamp_assessment, lang) if final.timestamp_assessment else MISSING
        ),
        _label("quality_class", lang): _clean(final.quality_class or (quality.quality_class if quality else None)),
        _label("enf_detected", lang): _clean(final.enf_detected if final.enf_detected is not None
                                            else (quality.enf_detected if quality else None)),
        _label("usable_harmonics", lang): (
            ", ".join(f"{h:.0f} Hz" for h in final.usable_harmonics_hz)
            if final.usable_harmonics_hz else MISSING
        ),
        _label("correlation", lang): _fmt_float(final.correlation),
        _label("p_value", lang): p_text,
        _label("candidate_interval", lang): _fmt_interval(candidate, uncertainty_ms),
        _label("claimed_interval", lang): _fmt_interval(claimed, uncertainty_ms),
        _label("claim_offset", lang): _fmt_float(offset, 1),
        _label("edit_events", lang): str(len(final.edit_events)),
        _label("time_scale", lang): _fmt_float(None if edits is None else edits.time_scale_estimate, 6),
    }

    # ---- sections ------------------------------------------------------------
    if quality is None:
        quality_lines = [("not available (signal-quality gate not reached)" if lang == "en"
                          else "उपलब्ध छैन (संकेत गुणस्तर जाँचसम्म पुगिएन)")]
    else:
        quality_lines = []
        for harmonic in quality.harmonic_quality:
            usable = ("usable" if harmonic.usable else "not usable") if lang == "en" else (
                "प्रयोगयोग्य" if harmonic.usable else "प्रयोगयोग्य छैन")
            quality_lines.append(
                f"Harmonic {harmonic.harmonic}: SNR {_fmt_float(harmonic.snr_db_median, 1)} dB, "
                f"valid {100.0 * float(harmonic.valid_fraction):.0f} %, {usable}"
            )
        quality_lines.append(
            f"Clipping: {100.0 * float(quality.clipping_ratio):.2f} % of samples")
        for code in quality.reason_codes:
            quality_lines.append(f"Reason: {reason_label(code, lang)}")

    if match is None or not match.searched:
        match_lines = [("not performed (signal-quality gate failed or reference unavailable)"
                        if lang == "en" else "गरिएको छैन (संकेत गुणस्तर जाँच असफल वा सन्दर्भ उपलब्ध छैन)")]
    else:
        match_lines = []
        for candidate_row in match.candidates[:3]:
            match_lines.append(
                f"#{candidate_row.rank}: lag {_fmt_float(candidate_row.lag_s, 1)} s, "
                f"ρ = {_fmt_float(candidate_row.correlation)}, "
                f"overlap {candidate_row.overlap_count}, "
                f"valid {100.0 * float(candidate_row.valid_fraction):.0f} %"
            )
        if not match_lines:
            match_lines = ["no candidate intervals found"]

    if edits is None:
        edit_lines = [("not performed (signal-quality gate failed)" if lang == "en"
                       else "गरिएको छैन (संकेत गुणस्तर जाँच असफल)")]
    elif not edits.events:
        edit_lines = ["No flagged discontinuities. This does not prove the recording is unedited."]
    else:
        edit_lines = []
        for event in edits.events:
            start = _mmss(event.time_start_s)
            end = _mmss(event.time_end_s)
            edit_lines.append(
                f"{start}–{end}: detectors {', '.join(event.detectors)}; "
                f"score {_fmt_float(event.score, 2)}; hint {event.class_hint}. "
                "Suspicious signal discontinuity; not proof of deliberate editing."
            )
        if not edits.detector_validated:
            edit_lines.append("Thresholds provisional — false-alarm rate not yet measured.")

    limitations: list[str] = []
    for item in final.limitations:
        text = _clean(item)
        if text not in limitations:
            limitations.append(text)
    if not limitations:
        limitations = ["None recorded by the engine." if lang == "en" else "इन्जिनले कुनै अभिलेख गरेन।"]

    audio_kind = final.data_provenance.audio
    reference_kind = final.data_provenance.reference
    synthetic = audio_kind in _SYNTHETIC_KINDS or reference_kind in _SYNTHETIC_KINDS
    provenance = {
        "audio_data_kind": str(audio_kind),
        "reference_data_kind": str(reference_kind),
        "reference_session_id": _clean(None if reference is None else reference.session_id),
        "reference_source_kind": _clean(None if reference is None else reference.source_kind),
        "evidence_filename": _clean(None if evidence is None else evidence.original_filename),
        "evidence_source": _clean(None if evidence is None else evidence.source),
        "consent_recorded": "yes" if (evidence is not None and evidence.consent_recorded) else "no",
    }
    if synthetic:
        provenance["watermark"] = WATERMARK[lang]

    hashes = {
        "evidence_sha256": _clean(None if evidence is None else evidence.sha256),
        "config_hash": _clean(final.config_hash or None),
        "algorithm_version": str(final.algorithm_version),
    }
    for name, digest in sorted(artifact_hashes.items()):
        hashes[f"artifact:{name}"] = str(digest)
    hashes["evidence_hash_note"] = (
        "A hash shows the file bytes match a recorded digest; it does not show when or how the "
        "recording was made"
    )

    document = ReportDocument(
        report_id=final.analysis_id,
        analysis_id=final.analysis_id,
        evidence_id=final.evidence_id or None,
        language=lang,
        created_utc=created,
        status=final.status,
        timestamp_assessment=final.timestamp_assessment,
        headline=status_label(final.status, lang),
        summary_sentences=sentences,
        key_numbers=key_numbers,
        quality_lines=quality_lines,
        match_lines=match_lines,
        edit_lines=edit_lines,
        limitations=limitations,
        reason_codes=list(final.reason_codes),
        provenance=provenance,
        hashes=hashes,
        algorithm_version=final.algorithm_version,
        template_version=TEMPLATE_VERSION,
        generated_by="deterministic_template",
        text_markdown="",
    )
    document.text_markdown = render_markdown(document, synthetic=synthetic)
    return document


def _mmss(seconds: float) -> str:
    total = max(0, int(round(float(seconds))))
    return f"{total // 60:02d}:{total % 60:02d}"


# --------------------------------------------------------------------------- markdown
def render_markdown(doc: ReportDocument, *, synthetic: Optional[bool] = None) -> str:
    """Render a report as markdown (deterministic; no wall clock)."""
    lang = doc.language
    synthetic = bool(doc.provenance.get("watermark")) if synthetic is None else synthetic
    lines: list[str] = []
    if synthetic:
        lines += [f"> **{WATERMARK[lang]}**", ""]
    lines += [
        f"# {HEADINGS['title'][lang]}",
        f"_{HEADINGS['subtitle'][lang]}_",
        "",
        f"- {HEADINGS['summary'][lang]}: **{doc.headline}**",
        f"- {FIELD_LABELS['status'][lang]}: {doc.headline}",
        f"- Analysis: `{doc.analysis_id}` · {doc.created_utc.strftime('%Y-%m-%d %H:%M:%S')} UTC",
        "",
        f"## {HEADINGS['summary'][lang]}",
        *[f"{i + 1}. {s}" for i, s in enumerate(doc.summary_sentences)],
        "",
        f"## {HEADINGS['key_numbers'][lang]}",
        "",
        "| | |",
        "|---|---|",
        *[f"| {k} | {v} |" for k, v in doc.key_numbers.items()],
        "",
        f"## {HEADINGS['quality'][lang]}",
        *[f"- {line}" for line in doc.quality_lines],
        "",
        f"## {HEADINGS['match'][lang]}",
        *[f"- {line}" for line in doc.match_lines],
        "",
        f"## {HEADINGS['edits'][lang]}",
        *[f"- {line}" for line in doc.edit_lines],
        "",
        f"## {HEADINGS['limitations'][lang]}",
        *[f"- {line}" for line in doc.limitations],
        "",
        f"## {HEADINGS['provenance'][lang]}",
        *[f"- {k}: {v}" for k, v in doc.provenance.items()],
        "",
        f"## {HEADINGS['hashes'][lang]}",
        *[f"- {k}: `{v}`" for k, v in doc.hashes.items()],
        "",
        f"## {HEADINGS['method'][lang]}",
        METHOD_EN if lang == "en" else METHOD_NE,
        "",
        "---",
        CLOSING_EN if lang == "en" else CLOSING_NE,
        "",
    ]
    return "\n".join(lines)
