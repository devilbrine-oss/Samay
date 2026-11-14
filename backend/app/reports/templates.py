"""Bilingual deterministic report templates (batch E4-Q), ported from ``frontend/lib/i18n_science.ts``.

The wording is **identical** to the dashboard's client-side report so the two can
never disagree. Nepali strings are flagged for native review: they were carried
over from the UI translation file, not written by a native speaker.

Forbidden wording (enforced by ``tests/reports/test_templates.py``): fake,
authentic, genuine, forged, tampered, "proves that", proven. The word "proof"
appears only inside the closing/limitation sentences that deny proof.
"""
from __future__ import annotations

from typing import Final

from app.schemas.science import ReasonCode, Status

TEMPLATE_VERSION: Final[str] = "1.0"

CLOSING_EN: Final[str] = (
    "This result is evidence for expert review, not proof of when or how the recording was made."
)
CLOSING_NE: Final[str] = (
    "यो नतिजा विशेषज्ञ समीक्षाका लागि सङ्केत मात्र हो; यसले रेकर्डिङ कहिले वा कसरी बनाइयो भन्ने कुरा प्रमाणित गर्दैन।"
)
UNCERTAINTY_EN: Final[str] = (
    "The uncertainty budget is an estimate and has not been calibrated against trusted ground truth."
)
UNCERTAINTY_NE: Final[str] = (
    "अनिश्चितता बजेट एक अनुमान हो र विश्वसनीय आधार-सत्यसँग क्यालिब्रेट गरिएको छैन।"
)

#: First line of every report about synthetic/placeholder material (and a provenance entry).
WATERMARK: Final[dict[str, str]] = {
    "en": "SYNTHETIC DATA — pipeline demonstration, not a SAMAY measurement",
    "ne": "सिंथेटिक डाटा — पाइपलाइन प्रदर्शन, SAMAY मापन होइन",
}

STATUS_LABELS: Final[dict[Status, dict[str, str]]] = {
    "CONSISTENT_WITH_CLAIMED_INTERVAL": {
        "en": "Consistent with the claimed interval",
        "ne": "दावी गरिएको अवधिसँग मेल खान्छ",
    },
    "INCONSISTENT_WITH_CLAIMED_INTERVAL": {
        "en": "Conflicts with the claimed interval",
        "ne": "दावी गरिएको अवधिसँग बाझिन्छ",
    },
    "EDIT_INDICATORS": {
        "en": "Edit indicators flagged",
        "ne": "सम्पादन सूचकहरू चिन्ह लगाइएका छन्",
    },
    "INCONCLUSIVE": {"en": "Inconclusive", "ne": "निष्कर्षविहीन"},
    "TECHNICAL_FAILURE": {"en": "Technical failure", "ne": "प्राविधिक विफलता"},
}

STATUS_TEMPLATES: Final[dict[Status, dict[str, tuple[str, ...]]]] = {
    "CONSISTENT_WITH_CLAIMED_INTERVAL": {
        "en": (
            "The extracted ENF pattern is consistent with the claimed recording interval.",
            "The best correlation peak aligns with the claimed time window within the stated uncertainty.",
            "Signal quality supported a usable comparison against the reference trace.",
            UNCERTAINTY_EN,
            CLOSING_EN,
        ),
        "ne": (
            "निकालिएको ENF ढाँचा दावी गरिएको रेकर्डिङ अवधिसँग मेल खान्छ।",
            "उत्तम सहसम्बन्ध शिखर उल्लेखित अनिश्चितताभित्र दावी गरिएको समय सञ्झ्यालसँग पङ्क्तिबद्ध हुन्छ।",
            "संकेत गुणस्तरले सन्दर्भ ट्रेससँग प्रयोगयोग्य तुलनालाई समर्थन गर्‍यो।",
            UNCERTAINTY_NE,
            CLOSING_NE,
        ),
    },
    "INCONSISTENT_WITH_CLAIMED_INTERVAL": {
        "en": (
            "The extracted ENF pattern does not align with the claimed recording interval.",
            "The best correlation peak falls outside the claimed window beyond the stated uncertainty.",
            "Signal quality supported a usable comparison against the reference trace.",
            UNCERTAINTY_EN,
            CLOSING_EN,
        ),
        "ne": (
            "निकालिएको ENF ढाँचा दावी गरिएको रेकर्डिङ अवधिसँग मेल खाँदैन।",
            "उत्तम सहसम्बन्ध शिखर उल्लेखित अनिश्चितताभन्दा बाहिर दावी गरिएको सञ्झ्यालबाट टाढा पर्छ।",
            "संकेत गुणस्तरले सन्दर्भ ट्रेससँग प्रयोगयोग्य तुलनालाई समर्थन गर्‍यो।",
            UNCERTAINTY_NE,
            CLOSING_NE,
        ),
    },
    "EDIT_INDICATORS": {
        "en": (
            "The analysis flagged signal discontinuities that may indicate editing.",
            "These indicators are candidate events and have not been confirmed as deliberate edits.",
            "Edit-detection thresholds are provisional and the false-alarm rate has not been measured.",
            UNCERTAINTY_EN,
            "This result is evidence for expert review, not proof that editing occurred.",
        ),
        "ne": (
            "विश्लेषणले सम्पादन हुन सक्ने संकेत अवरोधहरू चिन्ह लगायो।",
            "यी सूचकहरू उम्मेदवार घटनाहरू हुन् र जानाजान गरिएको सम्पादनको रूपमा पुष्टि भएका छैनन्।",
            "सम्पादन-पहिचान सीमाहरू अस्थायी छन् र गलत-अलार्म दर मापन गरिएको छैन।",
            UNCERTAINTY_NE,
            "यो नतिजा विशेषज्ञ समीक्षाका लागि सङ्केत मात्र हो; यसले सम्पादन भएको कुरा प्रमाणित गर्दैन।",
        ),
    },
    "INCONCLUSIVE": {
        "en": (
            "The analysis could not reach a reliable conclusion about the claimed interval.",
            "Signal quality, reference coverage, or statistical significance was insufficient.",
            "An inconclusive outcome is a valid result and does not imply the recording was altered.",
            UNCERTAINTY_EN,
            CLOSING_EN,
        ),
        "ne": (
            "विश्लेषणले दावी गरिएको अवधिका बारेमा भरपर्दो निष्कर्षमा पुग्न सकेन।",
            "संकेत गुणस्तर, सन्दर्भ कभरेज, वा सांख्यिकीय महत्त्व अपर्याप्त थियो।",
            "निष्कर्षविहीन नतिजा एक वैध परिणाम हो र यसले रेकर्डिङ परिवर्तन गरिएको भन्ने जनाउँदैन।",
            UNCERTAINTY_NE,
            CLOSING_NE,
        ),
    },
    "TECHNICAL_FAILURE": {
        "en": (
            "A technical failure prevented the analysis from completing.",
            "Partial artifacts may be available, but no reliable verdict was produced.",
            "The failure code and logs should be reviewed before re-running the examination.",
            "No uncertainty budget can be relied upon for a failed run.",
            CLOSING_EN,
        ),
        "ne": (
            "प्राविधिक विफलताले विश्लेषण पूरा हुनबाट रोक्यो।",
            "आंशिक कलाकृतिहरू उपलब्ध हुन सक्छन्, तर कुनै भरपर्दो निर्णय उत्पादन भएन।",
            "परीक्षण पुन: चलाउनु अघि विफलता कोड र लगहरू समीक्षा गर्नुपर्छ।",
            "असफल रनका लागि कुनै अनिश्चितता बजेटमा भर पर्न सकिँदैन।",
            CLOSING_NE,
        ),
    },
}

REASON_LABELS: Final[dict[ReasonCode, dict[str, str]]] = {
    "DECODE_FAILURE": {"en": "Audio could not be decoded", "ne": "अडियो डिकोड गर्न सकिएन"},
    "INVALID_INPUT": {"en": "Invalid input", "ne": "अमान्य इनपुट"},
    "NO_USABLE_ENF": {"en": "No usable ENF signal", "ne": "प्रयोगयोग्य ENF संकेत छैन"},
    "LOW_SNR": {"en": "Low signal-to-noise ratio", "ne": "कम संकेत-देखि-शोर अनुपात"},
    "SHORT_DURATION": {"en": "Recording too short", "ne": "रेकर्डिङ धेरै छोटो"},
    "HARMONIC_DISAGREEMENT": {"en": "Harmonics disagree", "ne": "हार्मोनिकहरू बीच असहमति"},
    "REFERENCE_MISSING": {"en": "Reference unavailable", "ne": "सन्दर्भ उपलब्ध छैन"},
    "REFERENCE_COVERAGE_INSUFFICIENT": {"en": "Reference coverage insufficient", "ne": "सन्दर्भ कभरेज अपर्याप्त"},
    "REFERENCE_QUALITY_FAILED": {"en": "Reference quality checks failed", "ne": "सन्दर्भ गुणस्तर जाँच असफल"},
    "REFERENCE_CLOCK_UNCERTAIN": {"en": "Reference clock uncertain", "ne": "सन्दर्भ घडी अनिश्चित"},
    "SEARCH_NOT_RUN": {"en": "Reference search not run", "ne": "सन्दर्भ खोज चलाइएको छैन"},
    "NULL_UNAVAILABLE": {"en": "Null distribution unavailable", "ne": "नल वितरण उपलब्ध छैन"},
    "NOT_SIGNIFICANT": {"en": "Not statistically significant", "ne": "सांख्यिकीय रूपमा महत्त्वपूर्ण छैन"},
    "AMBIGUOUS_CANDIDATES": {"en": "Ambiguous candidates", "ne": "अस्पष्ट उम्मेदवारहरू"},
    "MATCH_SIGNIFICANT": {"en": "Match is statistically significant", "ne": "मिलान सांख्यिकीय रूपमा महत्त्वपूर्ण छ"},
    "CLAIM_NOT_PROVIDED": {"en": "No claimed interval provided", "ne": "दावी गरिएको अवधि दिइएको छैन"},
    "CLAIM_CONSISTENT": {"en": "Consistent with claimed interval", "ne": "दावी गरिएको अवधिसँग मेल खान्छ"},
    "CLAIM_CONFLICT": {"en": "Conflicts with claimed interval", "ne": "दावी गरिएको अवधिसँग बाझिन्छ"},
    "EDIT_EVENTS_FLAGGED": {"en": "Discontinuities flagged", "ne": "अवरोधहरू चिन्ह लगाइएका छन्"},
    "EDIT_DETECTOR_UNVALIDATED": {"en": "Edit detector not validated", "ne": "सम्पादन पहिचानकर्ता प्रमाणित छैन"},
    "TIME_SCALE_ANOMALY": {"en": "Time-scale anomaly", "ne": "समय-मापन विसंगति"},
    "UNCERTAINTY_UNCALIBRATED": {"en": "Uncertainty not calibrated", "ne": "अनिश्चितता क्यालिब्रेट गरिएको छैन"},
    "SYNTHETIC_DATA": {"en": "Synthetic / illustrative data", "ne": "सिंथेटिक / उदाहरणात्मक डाटा"},
    "INTERNAL_ERROR": {"en": "Internal error", "ne": "आन्तरिक त्रुटि"},
}

HEADINGS: Final[dict[str, dict[str, str]]] = {
    "title": {"en": "SAMAY ENF Analysis Report", "ne": "SAMAY ENF विश्लेषण प्रतिवेदन"},
    "subtitle": {"en": "Deterministic template — evidence for expert review",
                 "ne": "निर्धारक टेम्प्लेट — विशेषज्ञ समीक्षाका लागि प्रमाण"},
    "summary": {"en": "Summary", "ne": "सारांश"},
    "key_numbers": {"en": "Key numbers", "ne": "मुख्य अङ्कहरू"},
    "quality": {"en": "Signal quality", "ne": "संकेत गुणस्तर"},
    "match": {"en": "Reference match", "ne": "सन्दर्भ मिलान"},
    "edits": {"en": "Edit analysis", "ne": "सम्पादन विश्लेषण"},
    "limitations": {"en": "Limitations", "ne": "सीमाहरू"},
    "provenance": {"en": "Provenance", "ne": "स्रोत विवरण"},
    "hashes": {"en": "Hashes & integrity", "ne": "ह्यास र अखण्डता"},
    "method": {"en": "Method", "ne": "विधि"},
    "verify": {"en": "Verification", "ne": "प्रमाणीकरण"},
}

#: Labels used as keys of ``ReportDocument.key_numbers`` (numbers identical in both languages).
FIELD_LABELS: Final[dict[str, dict[str, str]]] = {
    "status": {"en": "Verdict", "ne": "निर्णय"},
    "timestamp_assessment": {"en": "Timestamp assessment", "ne": "समय-छाप मूल्याङ्कन"},
    "quality_class": {"en": "Quality class", "ne": "गुणस्तर वर्ग"},
    "enf_detected": {"en": "ENF detected", "ne": "ENF फेला पर्यो"},
    "usable_harmonics": {"en": "Usable harmonics", "ne": "प्रयोगयोग्य हार्मोनिकहरू"},
    "correlation": {"en": "Best correlation", "ne": "उत्तम सहसम्बन्ध"},
    "p_value": {"en": "Empirical p-value", "ne": "अनुभवजन्य p-मान"},
    "candidate_interval": {"en": "Candidate interval", "ne": "उम्मेदवार अवधि"},
    "claimed_interval": {"en": "Claimed interval", "ne": "दावी गरिएको अवधि"},
    "claim_offset": {"en": "Offset claim − best (s)", "ne": "फरक दावी − उत्तम (से)"},
    "edit_events": {"en": "Flagged discontinuities", "ne": "चिन्ह लगाइएका अवरोधहरू"},
    "time_scale": {"en": "Time-scale estimate", "ne": "समय-मापन अनुमान"},
}

METHOD_EN: Final[str] = (
    "ENF is extracted from the audio harmonics (mostly the 100 Hz component) and converted to a "
    "fundamental-equivalent frequency; it is compared with a reference trace from the same nominal "
    "grid, and significance comes from an empirical null test that repeats the full search. "
    "Timestamp uncertainty is a budget estimate and is uncalibrated, and the edit detectors' "
    "thresholds are provisional. SAMAY is an experimental prototype: it produces evidence for "
    "expert review, never a statement about whether a recording is real or altered."
)
METHOD_NE: Final[str] = (
    "अडियो हार्मोनिकहरू (मुख्यतः १०० Hz घटक) बाट ENF निकालिन्छ र आधारभूत-समतुल्य आवृत्तिमा "
    "रूपान्तरण गरिन्छ; यसलाई त्यही नाममात्र ग्रिडको सन्दर्भ ट्रेससँग तुलना गरिन्छ, र "
    "सांख्यिकीय महत्त्व पूरा खोज दोहोर्याउने अनुभवजन्य नल परीक्षणबाट आउँछ। समय-छाप "
    "अनिश्चितता एक अनुमानित बजेट हो र क्यालिब्रेट गरिएको छैन; सम्पादन पहिचानका सीमाहरू "
    "अस्थायी छन्। SAMAY एक प्रयोगात्मक प्रोटोटाइप हो: यसले विशेषज्ञ समीक्षाका लागि प्रमाण "
    "दिन्छ, रेकर्डिङ असली वा परिवर्तित भएको भन्ने कथन कहिल्यै दिँदैन।"
)


def status_label(status: str, lang: str = "en") -> str:
    """Localised verdict label (falls back to the raw status for an unknown value)."""
    entry = STATUS_LABELS.get(status)  # type: ignore[arg-type]
    if entry is None:
        return str(status)
    return entry.get(lang, entry["en"])


def reason_label(code: str, lang: str = "en") -> str:
    """Localised reason-code label (falls back to the raw code)."""
    entry = REASON_LABELS.get(code)  # type: ignore[arg-type]
    if entry is None:
        return str(code)
    return entry.get(lang, entry["en"])


def template_for(status: str, lang: str = "en") -> tuple[str, ...]:
    """The fixed sentences for a status, in the requested language."""
    entry = STATUS_TEMPLATES.get(status)  # type: ignore[arg-type]
    if entry is None:
        return STATUS_TEMPLATES["TECHNICAL_FAILURE"].get(lang, STATUS_TEMPLATES["TECHNICAL_FAILURE"]["en"])
    return entry.get(lang, entry["en"])
