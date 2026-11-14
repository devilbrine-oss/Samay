"use client";
import { useCallback, useSyncExternalStore } from "react";

export type Lang = "en" | "ne";
const LANG_KEY = "samay.lang";

// Nepali strings flagged for native-speaker review (see Concerns).
const en = {
  "app.title": "SAMAY",
  "app.subtitle": "ENF Forensic Console",
  "common.localOffline": "LOCAL / OFFLINE",
  "common.loading": "Loading…",
  "common.run": "Run examination",
  "common.pause": "Pause",
  "common.resume": "Resume",
  "common.export": "Export session JSON",
  "common.recent": "Recent analyses",
  "common.none": "No data yet",
  "common.precision": "Precision claim",
  "common.notValidated": "not validated",
  "common.validated": "validated against trusted reference",
  "nav.overview": "Overview",
  "nav.live": "Live Monitor",
  "nav.examine": "Audio Examination",
  "nav.extraction": "Extraction",
  "nav.matching": "Matching",
  "nav.edits": "Edit Detection",
  "nav.reports": "Reports",
  "status.CONSISTENT_WITH_CLAIMED_INTERVAL": "Consistent with claimed interval",
  "status.INCONSISTENT_WITH_CLAIMED_INTERVAL": "Inconsistent with claimed interval",
  "status.EDIT_INDICATORS": "Edit indicators",
  "status.INCONCLUSIVE": "Inconclusive (insufficient evidence)",
  "status.TECHNICAL_FAILURE": "Technical failure",
  "dataKind.live": "LIVE",
  "dataKind.measured": "MEASURED",
  "dataKind.synthetic": "SYNTHETIC",
  "dataKind.placeholder": "PLACEHOLDER / ILLUSTRATIVE",
  "quality.usable": "Usable",
  "quality.weak": "Weak",
  "quality.unusable": "Unusable",
  "quality.insufficient":
    "Insufficient ENF signal — a valid outcome. Missing ENF is not evidence of AI generation or editing.",
  "limitations.title": "Limitations (read before interpreting)",
  "placeholder.banner": "Placeholder data — not a SAMAY measurement",
  "examine.consent": "I have consent to analyse this recording",
  "examine.claimedInterval": "Claimed interval (UTC)",
  "examine.referenceSource": "Reference source",
  "examine.upload": "Upload audio (.wav / .flac)",
  "examine.scenarios": "Demo scenarios",
  "examine.harmonic": "Harmonic",
  "examine.kathmanduHelper": "Kathmandu local (+05:45)",
  "live.deviation": "Show deviation (mHz)",
  "live.estimatorDiff": "Estimator A − B (mHz)",
  "live.health": "Reference health",
  "job.quality_check": "Quality check",
  "job.extraction": "Extraction",
  "job.reference": "Reference",
  "job.reference_search": "Reference search",
  "job.edit_review": "Edit review",
  "job.verdict": "Verdict",
  "nav.evidence": "Evidence",
  "evidence.title": "Evidence",
  "evidence.subtitle": "Stored recordings, hashes and integrity checks",
  "evidence.id": "Evidence ID",
  "evidence.name": "File",
  "evidence.size": "Size",
  "evidence.duration": "Duration",
  "evidence.intake": "Intake (UTC / Kathmandu)",
  "evidence.status": "Status",
  "evidence.verify": "Verify integrity",
  "evidence.verified": "HASH OK",
  "evidence.mismatch": "HASH MISMATCH",
  "evidence.empty": "No evidence has been ingested yet",
  "evidence.hashNote": "A hash proves the bytes match a recorded digest, not when or how the recording was made",
  "run.timeline": "State timeline",
  "run.completed": "completed",
  "run.current": "current",
  "run.skipped": "skipped",
  "reports.tab.client": "Client report",
  "reports.tab.backend": "Backend report",
  "reports.download.md": "Download Markdown",
  "reports.download.json": "Download JSON",
  "reports.manifest": "Report manifest",
  "reports.notReady": "The backend report has not been generated yet",
  "reports.limitations": "Limitations (all)",
  "reports.provenance": "Provenance",
  "reports.hashes": "Hashes & integrity",
  "reports.keyNumbers": "Key numbers",
} as const;

export type TKey = keyof typeof en;

const ne: Record<TKey, string> = {
  "app.title": "SAMAY",
  "app.subtitle": "ENF फरेन्सिक कन्सोल",
  "common.localOffline": "स्थानीय / अफलाइन",
  "common.loading": "लोड हुँदैछ…",
  "common.run": "परीक्षण चलाउनुहोस्",
  "common.pause": "रोक्नुहोस्",
  "common.resume": "जारी राख्नुहोस्",
  "common.export": "सेसन JSON निर्यात",
  "common.recent": "हालका विश्लेषणहरू",
  "common.none": "अहिलेसम्म डाटा छैन",
  "common.precision": "परिशुद्धता दावी",
  "common.notValidated": "प्रमाणित गरिएको छैन",
  "common.validated": "विश्वसनीय सन्दर्भसँग प्रमाणित",
  "nav.overview": "सारांश",
  "nav.live": "प्रत्यक्ष निगरानी",
  "nav.examine": "अडियो परीक्षण",
  "nav.extraction": "निकासी",
  "nav.matching": "मिलान",
  "nav.edits": "सम्पादन पहिचान",
  "nav.reports": "प्रतिवेदनहरू",
  "status.CONSISTENT_WITH_CLAIMED_INTERVAL": "दावी गरिएको समयसँग मेल खाने",
  "status.INCONSISTENT_WITH_CLAIMED_INTERVAL": "दावी गरिएको समयसँग बेमेल",
  "status.EDIT_INDICATORS": "सम्पादनका संकेतहरू",
  "status.INCONCLUSIVE": "निष्कर्षविहीन (अपर्याप्त प्रमाण)",
  "status.TECHNICAL_FAILURE": "प्राविधिक विफलता",
  "dataKind.live": "प्रत्यक्ष",
  "dataKind.measured": "मापन गरिएको",
  "dataKind.synthetic": "सिंथेटिक",
  "dataKind.placeholder": "प्लेसहोल्डर",
  "quality.usable": "प्रयोगयोग्य",
  "quality.weak": "कमजोर",
  "quality.unusable": "अप्रयोगयोग्य",
  "quality.insufficient":
    "अपर्याप्त ENF संकेत — एक वैध नतिजा। ENF नहुनु AI उत्पादन वा सम्पादनको प्रमाण होइन।",
  "limitations.title": "सीमाहरू (व्याख्या गर्नु अघि पढ्नुहोस्)",
  "placeholder.banner": "प्लेसहोल्डर डाटा — SAMAY मापन होइन",
  "examine.consent": "मसँग यो रेकर्डिङ विश्लेषण गर्ने सहमति छ",
  "examine.claimedInterval": "दावी गरिएको अवधि (UTC)",
  "examine.referenceSource": "सन्दर्भ स्रोत",
  "examine.upload": "अडियो अपलोड (.wav / .flac)",
  "examine.scenarios": "डेमो परिदृश्यहरू",
  "examine.harmonic": "हार्मोनिक",
  "examine.kathmanduHelper": "काठमाडौं स्थानीय (+०५:४५)",
  "live.deviation": "विचलन देखाउनुहोस् (mHz)",
  "live.estimatorDiff": "अनुमानक A − B (mHz)",
  "live.health": "सन्दर्भ स्वास्थ्य",
  "job.quality_check": "गुणस्तर जाँच",
  "job.extraction": "निकासी",
  "job.reference": "सन्दर्भ",
  "job.reference_search": "सन्दर्भ खोज",
  "job.edit_review": "सम्पादन समीक्षा",
  "job.verdict": "निर्णय",
  "nav.evidence": "प्रमाण",
  "evidence.title": "प्रमाण",
  "evidence.subtitle": "भण्डारण गरिएका रेकर्डिङ, ह्यास र अखण्डता जाँच",
  "evidence.id": "प्रमाण आईडी",
  "evidence.name": "फाइल",
  "evidence.size": "आकार",
  "evidence.duration": "अवधि",
  "evidence.intake": "भित्र्याइएको (UTC / काठमाडौं)",
  "evidence.status": "स्थिति",
  "evidence.verify": "अखण्डता जाँच",
  "evidence.verified": "ह्यास मिल्यो",
  "evidence.mismatch": "ह्यास मिलेन",
  "evidence.empty": "अझै कुनै प्रमाण भित्र्याइएको छैन",
  "evidence.hashNote": "ह्यासले बाइटहरू रेकर्ड गरिएको डाइजेस्टसँग मिल्छ भन्ने मात्र प्रमाणित गर्छ, रेकर्डिङ कहिले वा कसरी बनियो भन्ने होइन",
  "run.timeline": "स्थिति समयरेखा",
  "run.completed": "सम्पन्न",
  "run.current": "हालको",
  "run.skipped": "छाडिएको",
  "reports.tab.client": "क्लाइन्ट प्रतिवेदन",
  "reports.tab.backend": "ब्याकएन्ड प्रतिवेदन",
  "reports.download.md": "Markdown डाउनलोड",
  "reports.download.json": "JSON डाउनलोड",
  "reports.manifest": "प्रतिवेदन म्यानिफेस्ट",
  "reports.notReady": "ब्याकएन्ड प्रतिवेदन अझै तयार भएको छैन",
  "reports.limitations": "सीमाहरू (सबै)",
  "reports.provenance": "स्रोत विवरण",
  "reports.hashes": "ह्यास र अखण्डता",
  "reports.keyNumbers": "मुख्य अङ्कहरू",
};

export const dictionaries: Record<Lang, Record<TKey, string>> = { en, ne };

function readLang(): Lang {
  if (typeof window === "undefined") return "en";
  return window.localStorage.getItem(LANG_KEY) === "ne" ? "ne" : "en";
}

function subscribe(cb: () => void): () => void {
  if (typeof window === "undefined") return () => undefined;
  const handler = (): void => cb();
  window.addEventListener("samay-lang", handler);
  window.addEventListener("storage", handler);
  return () => {
    window.removeEventListener("samay-lang", handler);
    window.removeEventListener("storage", handler);
  };
}

export function setLang(lang: Lang): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(LANG_KEY, lang);
  window.dispatchEvent(new Event("samay-lang"));
}

export function useT(): { t: (k: TKey) => string; lang: Lang; setLang: (l: Lang) => void } {
  const lang = useSyncExternalStore(subscribe, readLang, () => "en" as Lang);
  const t = useCallback((k: TKey): string => dictionaries[lang][k] ?? dictionaries.en[k] ?? k, [lang]);
  return { t, lang, setLang };
}
