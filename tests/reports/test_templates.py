"""Report templates: bilingual coverage, closed vocabulary, UI parity (batch E4-Q)."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.reports.templates import (
    FIELD_LABELS, HEADINGS, METHOD_EN, METHOD_NE, REASON_LABELS, STATUS_LABELS,
    STATUS_TEMPLATES, TEMPLATE_VERSION, WATERMARK, reason_label, status_label, template_for,
)

STATUSES = [
    "CONSISTENT_WITH_CLAIMED_INTERVAL", "INCONSISTENT_WITH_CLAIMED_INTERVAL", "EDIT_INDICATORS",
    "INCONCLUSIVE", "TECHNICAL_FAILURE",
]
FORBIDDEN = ["fake", "authentic", "genuine", "forged", "tampered", "proves", "proven"]
REPO = Path(__file__).resolve().parents[2]


def _all_strings():
    for status, langs in STATUS_TEMPLATES.items():
        for lang, sentences in langs.items():
            for sentence in sentences:
                yield f"{status}/{lang}", sentence
    for status, entry in STATUS_LABELS.items():
        for value in entry.values():
            yield f"label/{status}", value
    for table in (HEADINGS, FIELD_LABELS):
        for key, entry in table.items():
            for value in entry.values():
                yield f"heading/{key}", value
    for lang, value in WATERMARK.items():
        yield f"watermark/{lang}", value
    for code, entry in REASON_LABELS.items():
        for value in entry.values():
            yield f"reason/{code}", value
    yield "method/en", METHOD_EN
    yield "method/ne", METHOD_NE


def test_template_version_is_pinned() -> None:
    assert TEMPLATE_VERSION == "1.0"


@pytest.mark.parametrize("status", STATUSES)
def test_every_status_has_five_sentences_in_both_languages(status: str) -> None:
    for lang in ("en", "ne"):
        sentences = template_for(status, lang)
        assert len(sentences) == 5, (status, lang)
        assert all(isinstance(s, str) and s.strip() for s in sentences)


@pytest.mark.parametrize("status", STATUSES)
def test_nepali_differs_from_english(status: str) -> None:
    en, ne = template_for(status, "en"), template_for(status, "ne")
    assert en != ne
    assert any(re.search(r"[\u0900-\u097F]", s) for s in ne)


def test_unknown_status_falls_back_to_technical_failure() -> None:
    assert template_for("NOT_A_STATUS", "en") == template_for("TECHNICAL_FAILURE", "en")


def test_status_and_reason_labels_are_closed() -> None:
    assert status_label("EDIT_INDICATORS", "en") == "Edit indicators flagged"
    assert status_label("NOT_A_STATUS") == "NOT_A_STATUS"
    assert reason_label("LOW_SNR", "ne") == REASON_LABELS["LOW_SNR"]["ne"]
    assert reason_label("NOT_A_CODE") == "NOT_A_CODE"


def test_no_forbidden_conclusion_vocabulary() -> None:
    offenders = []
    for where, text in _all_strings():
        lowered = text.lower()
        for word in FORBIDDEN:
            if re.search(rf"\b{word}\b", lowered):
                offenders.append((where, word, text))
    assert offenders == []


def test_synthetic_watermark_is_explicit() -> None:
    assert "SYNTHETIC DATA" in WATERMARK["en"]
    assert WATERMARK["ne"] != WATERMARK["en"]


def test_report_wording_matches_the_dashboard() -> None:
    """The backend report and ``frontend/lib/i18n_science.ts`` must not diverge."""
    ts = REPO / "frontend" / "lib" / "i18n_science.ts"
    if not ts.is_file():  # pragma: no cover - frontend not present
        pytest.skip("frontend translation file is not in this checkout")
    source = ts.read_text(encoding="utf-8")
    missing = []
    for status in STATUSES:
        for sentence in template_for(status, "en"):
            if sentence not in source:
                missing.append((status, sentence))
    assert missing == []
