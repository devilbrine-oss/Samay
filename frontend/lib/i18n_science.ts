"use client";
// Science-page translations that build on the B7-A i18n store without
// modifying it: reason-code chips, report headings, and the deterministic
// five-sentence report templates. Nepali strings flagged for native review.
import { useCallback } from "react";
import { useT, type Lang } from "@/lib/i18n";
import type { ReasonCode, Status } from "@/lib/schemas";

export const reasonLabels: Record<ReasonCode, Record<Lang, string>> = {
  DECODE_FAILURE: { en: "Audio could not be decoded", ne: "अडियो डिकोड गर्न सकिएन" },
  INVALID_INPUT: { en: "Invalid input", ne: "अमान्य इनपुट" },
  NO_USABLE_ENF: { en: "No usable ENF signal", ne: "प्रयोगयोग्य ENF संकेत छैन" },
  LOW_SNR: { en: "Low signal-to-noise ratio", ne: "कम संकेत-देखि-शोर अनुपात" },
  SHORT_DURATION: { en: "Recording too short", ne: "रेकर्डिङ धेरै छोटो" },
  HARMONIC_DISAGREEMENT: { en: "Harmonics disagree", ne: "हार्मोनिकहरू बीच असहमति" },
  REFERENCE_MISSING: { en: "Reference unavailable", ne: "सन्दर्भ उपलब्ध छैन" },
  REFERENCE_COVERAGE_INSUFFICIENT: { en: "Reference coverage insufficient", ne: "सन्दर्भ कभरेज अपर्याप्त" },
  REFERENCE_QUALITY_FAILED: { en: "Reference quality checks failed", ne: "सन्दर्भ गुणस्तर जाँच असफल" },
  REFERENCE_CLOCK_UNCERTAIN: { en: "Reference clock uncertain", ne: "सन्दर्भ घडी अनिश्चित" },
  SEARCH_NOT_RUN: { en: "Reference search not run", ne: "सन्दर्भ खोज चलाइएको छैन" },
  NULL_UNAVAILABLE: { en: "Null distribution unavailable", ne: "नल वितरण उपलब्ध छैन" },
  NOT_SIGNIFICANT: { en: "Not statistically significant", ne: "सांख्यिकीय रूपमा महत्त्वपूर्ण छैन" },
  AMBIGUOUS_CANDIDATES: { en: "Ambiguous candidates", ne: "अस्पष्ट उम्मेदवारहरू" },
  MATCH_SIGNIFICANT: { en: "Match is statistically significant", ne: "मिलान सांख्यिकीय रूपमा महत्त्वपूर्ण छ" },
  CLAIM_NOT_PROVIDED: { en: "No claimed interval provided", ne: "दावी गरिएको अवधि दिइएको छैन" },
  CLAIM_CONSISTENT: { en: "Consistent with claimed interval", ne: "दावी गरिएको अवधिसँग मेल खान्छ" },
  CLAIM_CONFLICT: { en: "Conflicts with claimed interval", ne: "दावी गरिएको अवधिसँग बाझिन्छ" },
  EDIT_EVENTS_FLAGGED: { en: "Discontinuities flagged", ne: "अवरोधहरू चिन्ह लगाइएका छन्" },
  EDIT_DETECTOR_UNVALIDATED: { en: "Edit detector not validated", ne: "सम्पादन पहिचानकर्ता प्रमाणित छैन" },
  TIME_SCALE_ANOMALY: { en: "Time-scale anomaly", ne: "समय-मापन विसंगति" },
  UNCERTAINTY_UNCALIBRATED: { en: "Uncertainty not calibrated", ne: "अनिश्चितता क्यालिब्रेट गरिएको छैन" },
  SYNTHETIC_DATA: { en: "Synthetic / illustrative data", ne: "सिंथेटिक / उदाहरणात्मक डाटा" },
  INTERNAL_ERROR: { en: "Internal error", ne: "आन्तरिक त्रुटि" },
};

const CLOSING_EN =
  "This result is evidence for expert review, not proof of when or how the recording was made.";
const CLOSING_NE =
  "यो नतिजा विशेषज्ञ समीक्षाका लागि सङ्केत मात्र हो; यसले रेकर्डिङ कहिले वा कसरी बनाइयो भन्ने कुरा प्रमाणित गर्दैन।";
const UNCERTAINTY_EN =
  "The uncertainty budget is an estimate and has not been calibrated against trusted ground truth.";
const UNCERTAINTY_NE =
  "अनिश्चितता बजेट एक अनुमान हो र विश्वसनीय आधार-सत्यसँग क्यालिब्रेट गरिएको छैन।";

export const reportTemplates: Record<Status, Record<Lang, readonly string[]>> = {
  CONSISTENT_WITH_CLAIMED_INTERVAL: {
    en: [
      "The extracted ENF pattern is consistent with the claimed recording interval.",
      "The best correlation peak aligns with the claimed time window within the stated uncertainty.",
      "Signal quality supported a usable comparison against the reference trace.",
      UNCERTAINTY_EN,
      CLOSING_EN,
    ],
    ne: [
      "निकालिएको ENF ढाँचा दावी गरिएको रेकर्डिङ अवधिसँग मेल खान्छ।",
      "उत्तम सहसम्बन्ध शिखर उल्लेखित अनिश्चितताभित्र दावी गरिएको समय सञ्झ्यालसँग पङ्क्तिबद्ध हुन्छ।",
      "संकेत गुणस्तरले सन्दर्भ ट्रेससँग प्रयोगयोग्य तुलनालाई समर्थन गर्‍यो।",
      UNCERTAINTY_NE,
      CLOSING_NE,
    ],
  },
  INCONSISTENT_WITH_CLAIMED_INTERVAL: {
    en: [
      "The extracted ENF pattern does not align with the claimed recording interval.",
      "The best correlation peak falls outside the claimed window beyond the stated uncertainty.",
      "Signal quality supported a usable comparison against the reference trace.",
      UNCERTAINTY_EN,
      CLOSING_EN,
    ],
    ne: [
      "निकालिएको ENF ढाँचा दावी गरिएको रेकर्डिङ अवधिसँग मेल खाँदैन।",
      "उत्तम सहसम्बन्ध शिखर उल्लेखित अनिश्चितताभन्दा बाहिर दावी गरिएको सञ्झ्यालबाट टाढा पर्छ।",
      "संकेत गुणस्तरले सन्दर्भ ट्रेससँग प्रयोगयोग्य तुलनालाई समर्थन गर्‍यो।",
      UNCERTAINTY_NE,
      CLOSING_NE,
    ],
  },
  EDIT_INDICATORS: {
    en: [
      "The analysis flagged signal discontinuities that may indicate editing.",
      "These indicators are candidate events and have not been confirmed as deliberate edits.",
      "Edit-detection thresholds are provisional and the false-alarm rate has not been measured.",
      UNCERTAINTY_EN,
      "This result is evidence for expert review, not proof that editing occurred.",
    ],
    ne: [
      "विश्लेषणले सम्पादन हुन सक्ने संकेत अवरोधहरू चिन्ह लगायो।",
      "यी सूचकहरू उम्मेदवार घटनाहरू हुन् र जानाजान गरिएको सम्पादनको रूपमा पुष्टि भएका छैनन्।",
      "सम्पादन-पहिचान सीमाहरू अस्थायी छन् र गलत-अलार्म दर मापन गरिएको छैन।",
      UNCERTAINTY_NE,
      "यो नतिजा विशेषज्ञ समीक्षाका लागि सङ्केत मात्र हो; यसले सम्पादन भएको कुरा प्रमाणित गर्दैन।",
    ],
  },
  INCONCLUSIVE: {
    en: [
      "The analysis could not reach a reliable conclusion about the claimed interval.",
      "Signal quality, reference coverage, or statistical significance was insufficient.",
      "An inconclusive outcome is a valid result and does not imply the recording was altered.",
      UNCERTAINTY_EN,
      CLOSING_EN,
    ],
    ne: [
      "विश्लेषणले दावी गरिएको अवधिका बारेमा भरपर्दो निष्कर्षमा पुग्न सकेन।",
      "संकेत गुणस्तर, सन्दर्भ कभरेज, वा सांख्यिकीय महत्त्व अपर्याप्त थियो।",
      "निष्कर्षविहीन नतिजा एक वैध परिणाम हो र यसले रेकर्डिङ परिवर्तन गरिएको भन्ने जनाउँदैन।",
      UNCERTAINTY_NE,
      CLOSING_NE,
    ],
  },
  TECHNICAL_FAILURE: {
    en: [
      "A technical failure prevented the analysis from completing.",
      "Partial artifacts may be available, but no reliable verdict was produced.",
      "The failure code and logs should be reviewed before re-running the examination.",
      "No uncertainty budget can be relied upon for a failed run.",
      CLOSING_EN,
    ],
    ne: [
      "प्राविधिक विफलताले विश्लेषण पूरा हुनबाट रोक्यो।",
      "आंशिक कलाकृतिहरू उपलब्ध हुन सक्छन्, तर कुनै भरपर्दो निर्णय उत्पादन भएन।",
      "परीक्षण पुन: चलाउनु अघि विफलता कोड र लगहरू समीक्षा गर्नुपर्छ।",
      "असफल रनका लागि कुनै अनिश्चितता बजेटमा भर पर्न सकिँदैन।",
      CLOSING_NE,
    ],
  },
};

const reportEn = {
  "report.title": "SAMAY ENF Analysis Report",
  "report.subtitle": "Deterministic template — evidence for expert review",
  "report.analysisId": "Analysis ID",
  "report.created": "Created (UTC)",
  "report.verdict": "Verdict",
  "report.timestampAssessment": "Timestamp assessment",
  "report.keyNumbers": "Key numbers",
  "report.correlation": "Correlation ρ",
  "report.pValue": "Empirical p-value",
  "report.uncertainty": "Uncertainty",
  "report.qualityClass": "Quality class",
  "report.usableHarmonics": "Usable harmonics (Hz)",
  "report.claimedInterval": "Claimed interval",
  "report.candidateInterval": "Candidate interval",
  "report.qualitySummary": "Quality summary",
  "report.enfDetected": "ENF detected",
  "report.validFraction": "Valid windows",
  "report.clipping": "Clipping ratio",
  "report.editSummary": "Edit events summary",
  "report.eventCount": "Flagged events",
  "report.provisional": "Thresholds provisional",
  "report.figures": "Key figures",
  "report.figureOverlay": "Reference / audio overlay",
  "report.figureCorrelation": "Correlation vs lag",
  "report.figureCusum": "Residual & CUSUM",
  "report.limitations": "Limitations",
  "report.algorithm": "Algorithm version",
  "report.configHash": "Config hash",
  "report.provenance": "Data provenance",
  "report.audio": "Audio",
  "report.reference": "Reference",
  "report.referenceSession": "Reference session",
  "report.healthSummary": "Reference health",
  "report.passed": "Health checks",
  "report.gaps": "Gaps",
  "report.clockUncertainty": "Clock uncertainty",
  "report.fsEst": "Estimated fs (Hz)",
  "report.summary": "Plain-language summary",
  "report.templateTab": "Deterministic template",
  "report.agentTab": "Agent report",
  "report.agentUnavailable": "Agent report not available from the backend.",
  "report.manifest": "Evidence manifest",
  "report.artifact": "Artifact",
  "report.sha256": "SHA-256",
  "report.configHashCol": "Config hash",
  "report.size": "Size",
  "report.copyHashes": "Copy hashes",
  "report.copied": "Copied",
  "report.downloadJson": "Download result JSON",
  "report.print": "Print / Save as PDF",
  "report.watermark": "SYNTHETIC DATA",
  "report.expertReview": "Evidence for expert review — not proof.",
  "report.language": "Report language",
  "report.evidenceHash": "Evidence file SHA-256",
  "report.noFinal": "No final result to report yet.",
  "report.printNote": "Printed from the validated client-side result bundle.",
  "report.notMeasured": "not measured",
  "report.yes": "Yes",
  "report.no": "No",
  "report.pass": "pass",
  "report.check": "check",
} as const;

export type ReportKey = keyof typeof reportEn;

const reportNe: Record<ReportKey, string> = {
  "report.title": "SAMAY ENF विश्लेषण प्रतिवेदन",
  "report.subtitle": "निर्धारक टेम्प्लेट — विशेषज्ञ समीक्षाका लागि सङ्केत",
  "report.analysisId": "विश्लेषण ID",
  "report.created": "सिर्जना (UTC)",
  "report.verdict": "निर्णय",
  "report.timestampAssessment": "समय-छाप मूल्याङ्कन",
  "report.keyNumbers": "मुख्य सङ्ख्याहरू",
  "report.correlation": "सहसम्बन्ध ρ",
  "report.pValue": "अनुभवजन्य p-मान",
  "report.uncertainty": "अनिश्चितता",
  "report.qualityClass": "गुणस्तर वर्ग",
  "report.usableHarmonics": "प्रयोगयोग्य हार्मोनिक (Hz)",
  "report.claimedInterval": "दावी गरिएको अवधि",
  "report.candidateInterval": "उम्मेदवार अवधि",
  "report.qualitySummary": "गुणस्तर सारांश",
  "report.enfDetected": "ENF पत्ता लाग्यो",
  "report.validFraction": "वैध सञ्झ्यालहरू",
  "report.clipping": "क्लिपिङ अनुपात",
  "report.editSummary": "सम्पादन घटना सारांश",
  "report.eventCount": "चिन्ह लगाइएका घटनाहरू",
  "report.provisional": "सीमाहरू अस्थायी",
  "report.figures": "मुख्य चित्रहरू",
  "report.figureOverlay": "सन्दर्भ / अडियो ओभरले",
  "report.figureCorrelation": "ल्याग विरुद्ध सहसम्बन्ध",
  "report.figureCusum": "अवशेष र CUSUM",
  "report.limitations": "सीमाहरू",
  "report.algorithm": "एल्गोरिदम संस्करण",
  "report.configHash": "कन्फिग ह्यास",
  "report.provenance": "डाटा उत्पत्ति",
  "report.audio": "अडियो",
  "report.reference": "सन्दर्भ",
  "report.referenceSession": "सन्दर्भ सेसन",
  "report.healthSummary": "सन्दर्भ स्वास्थ्य",
  "report.passed": "स्वास्थ्य जाँच",
  "report.gaps": "अन्तरालहरू",
  "report.clockUncertainty": "घडी अनिश्चितता",
  "report.fsEst": "अनुमानित fs (Hz)",
  "report.summary": "सरल भाषाको सारांश",
  "report.templateTab": "निर्धारक टेम्प्लेट",
  "report.agentTab": "एजेन्ट प्रतिवेदन",
  "report.agentUnavailable": "ब्याकइन्डबाट एजेन्ट प्रतिवेदन उपलब्ध छैन।",
  "report.manifest": "प्रमाण सूची",
  "report.artifact": "कलाकृति",
  "report.sha256": "SHA-256",
  "report.configHashCol": "कन्फिग ह्यास",
  "report.size": "आकार",
  "report.copyHashes": "ह्यासहरू प्रतिलिपि",
  "report.copied": "प्रतिलिपि भयो",
  "report.downloadJson": "नतिजा JSON डाउनलोड",
  "report.print": "प्रिन्ट / PDF मा बचत",
  "report.watermark": "SYNTHETIC DATA",
  "report.expertReview": "विशेषज्ञ समीक्षाका लागि सङ्केत — प्रमाणित तथ्य होइन।",
  "report.language": "प्रतिवेदन भाषा",
  "report.evidenceHash": "प्रमाण फाइल SHA-256",
  "report.noFinal": "अहिलेसम्म प्रतिवेदनका लागि अन्तिम नतिजा छैन।",
  "report.printNote": "प्रमाणित क्लाइन्ट-साइड नतिजा बन्डलबाट प्रिन्ट गरिएको।",
  "report.notMeasured": "मापन गरिएको छैन",
  "report.yes": "हो",
  "report.no": "होइन",
  "report.pass": "उत्तीर्ण",
  "report.check": "जाँच",
};

export const reportDictionaries: Record<Lang, Record<ReportKey, string>> = {
  en: reportEn,
  ne: reportNe,
};

export function useReportT(): { t: (k: ReportKey) => string; lang: Lang } {
  const { lang } = useT();
  const t = useCallback((k: ReportKey): string => reportDictionaries[lang][k], [lang]);
  return { t, lang };
}
