import os
import json
import hashlib
import urllib.request
import urllib.error
from datetime import datetime, timezone
from pydantic import BaseModel, Field

OLLAMA_BASE = os.environ.get("SAMAY_OLLAMA_BASE", "http://127.0.0.1:11434")
OLLAMA_URL = f"{OLLAMA_BASE}/api/generate"
DEFAULT_MODEL = os.environ.get("SAMAY_LLM_MODEL", "llama3.2:3b")

# --- Strict Pydantic Schema for LLM Output (Section 9.7) ---
class LLMExplanationOutput(BaseModel):
    english_summary: str = Field(..., min_length=15)
    nepali_summary: str = Field(..., min_length=15)
    preserved_verdict: str

def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

def _detect_ollama_model() -> str:
    """Checks installed Ollama models and picks llama3.2:3b or the first available local LLM."""
    try:
        req = urllib.request.Request(f"{OLLAMA_BASE}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            models = [m.get("name", "") for m in data.get("models", [])]
            if not models:
                return DEFAULT_MODEL
            if DEFAULT_MODEL in models:
                return DEFAULT_MODEL
            for m in models:
                if "llama" in m.lower() or "qwen" in m.lower() or "mistral" in m.lower():
                    return m
            return models[0]
    except Exception:
        return DEFAULT_MODEL

def _build_deterministic_en(report: dict) -> str:
    verdict = report.get("verdict", "INCONCLUSIVE")
    ev_id = report.get("evidence_id", "UNKNOWN")
    an_id = report.get("analysis_id", "UNKNOWN")
    sha256 = report.get("sha256", "UNKNOWN")
    events = report.get("edit_events", [])

    lines = [
        "============================================================",
        "SAMAY (समय) FORENSIC EXAMINATION SUMMARY (ENGLISH)",
        "============================================================",
        f"Analysis ID      : {an_id}",
        f"Evidence ID      : {ev_id}",
        f"Original SHA-256 : {sha256}",
        f"Approved Verdict : {verdict}",
        "------------------------------------------------------------",
    ]
    if events:
        lines.append(f"Discontinuity Events Flagged ({len(events)}):")
        for ev in events:
            t_sec = ev.get("timestamp_seconds", ev.get("timestamp", 0.0))
            score = ev.get("discontinuity_score", ev.get("magnitude", 0.0))
            lines.append(f"  - Timestamp: {t_sec:.2f}s | Discontinuity Magnitude: {score:.3f} Hz")
    else:
        lines.append("Discontinuity Events Flagged: None (0)")

    lines.extend([
        "------------------------------------------------------------",
        "Scientific Scope & Limitations:",
        "  - This report evaluates 50 Hz Electrical Network Frequency (ENF) phase/frequency continuity.",
        "  - It does NOT identify speakers, prove human truthfulness, or pinpoint physical recording location.",
        "============================================================",
    ])
    return "\n".join(lines)

def _build_deterministic_ne(report: dict) -> str:
    verdict = report.get("verdict", "INCONCLUSIVE")
    ev_id = report.get("evidence_id", "UNKNOWN")
    an_id = report.get("analysis_id", "UNKNOWN")
    sha256 = report.get("sha256", "UNKNOWN")
    events = report.get("edit_events", [])

    lines = [
        "============================================================",
        "समय (SAMAY) फरेन्सिक परीक्षण सारांश (नेपाली)",
        "============================================================",
        f"विश्लेषण आईडी (Analysis ID) : {an_id}",
        f"प्रमाण आईडी (Evidence ID)   : {ev_id}",
        f"मूल SHA-256 ह्यास          : {sha256}",
        f"नतिजा (Approved Verdict)    : {verdict}",
        "------------------------------------------------------------",
    ]
    if events:
        lines.append(f"पत्ता लागेका सम्भावित सम्पादन बिन्दुहरू ({len(events)}):")
        for ev in events:
            t_sec = ev.get("timestamp_seconds", ev.get("timestamp", 0.0))
            score = ev.get("discontinuity_score", ev.get("magnitude", 0.0))
            lines.append(f"  - समय: {t_sec:.2f} सेकेन्ड | आवृत्ति विचलन (Discontinuity): {score:.3f} Hz")
    else:
        lines.append("पत्ता लागेका सम्भावित सम्पादन बिन्दुहरू: कुनै पनि छैन (0)")

    lines.extend([
        "------------------------------------------------------------",
        "वैज्ञानिक सीमा र व्याख्या:",
        "  - यो प्रतिवेदनले ५० हर्ट्ज (50 Hz) विद्युत नेटवर्क आवृत्ति (ENF) को निरन्तरता मात्र परीक्षण गर्दछ।",
        "  - यसले वक्ताको पहिचान वा रेकर्डिङको स्थान प्रमाणित गर्दैन।",
        "============================================================",
    ])
    return "\n".join(lines)

def _validate_llm_guardrails(llm_out: LLMExplanationOutput, report: dict) -> bool:
    """Section 9.7 Guardrail: Reject LLM output if it changes verdict or drops timestamps."""
    expected_verdict = report.get("verdict", "INCONCLUSIVE")
    if llm_out.preserved_verdict.strip().upper() != expected_verdict.upper():
        raise ValueError(f"Guardrail violation: LLM changed verdict from {expected_verdict} to {llm_out.preserved_verdict}")

    if expected_verdict not in llm_out.english_summary:
        llm_out.english_summary = f"[Verdict: {expected_verdict}] " + llm_out.english_summary

    for ev in report.get("edit_events", []):
        t_sec = ev.get("timestamp_seconds", ev.get("timestamp", 0.0))
        t_str_1 = f"{t_sec:.2f}"
        t_str_2 = f"{t_sec:.1f}"
        if (t_str_1 not in llm_out.english_summary) and (t_str_2 not in llm_out.english_summary):
            raise ValueError(f"Guardrail violation: LLM omitted detected splice timestamp {t_str_1}s")

    return True

def _query_local_llama(report: dict) -> tuple[str, str, str]:
    """Calls local Ollama model with compact JSON input and verifies guardrails."""
    model_name = _detect_ollama_model()
    verdict = report.get("verdict", "INCONCLUSIVE")
    events = report.get("edit_events", [])

    # Strip large raw signal arrays so Ollama processes the prompt in <2 seconds
    compact_report = {
        "analysis_id": report.get("analysis_id"),
        "evidence_id": report.get("evidence_id"),
        "verdict": verdict,
        "edit_events_count": len(events),
        "edit_events": events,
        "nominal_enf_hz": 50.0,
    }

    prompt = (
        "You are the SAMAY Forensic Audio Assistant. "
        "Write a concise 2-sentence English summary and 2-sentence Nepali summary of this ENF forensic result.\n"
        f"RULES:\n"
        f"1. Include the exact verdict '{verdict}' in english_summary and set preserved_verdict to '{verdict}'.\n"
        "2. Mention any edit_events timestamp_seconds values if present.\n"
        "3. Note that ENF checks 50 Hz power-grid continuity and does not identify speakers.\n"
        "Respond ONLY with JSON having keys: english_summary, nepali_summary, preserved_verdict.\n\n"
        f"DATA: {json.dumps(compact_report, ensure_ascii=False)}"
    )

    payload = json.dumps({
        "model": model_name,
        "prompt": prompt,
        "format": "json",
        "stream": False,
        "options": {
            "temperature": 0.1,
            "num_predict": 220,
        },
    }).encode("utf-8")

    print(f"     [LLM] Querying local Ollama model '{model_name}' (up to 120s for cold load)...")
    req = urllib.request.Request(
        OLLAMA_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        body = json.loads(resp.read().decode("utf-8"))
        raw_response = body.get("response", "{}")

    parsed_json = json.loads(raw_response)
    validated = LLMExplanationOutput(**parsed_json)
    _validate_llm_guardrails(validated, report)

    en_full = _build_deterministic_en(report) + f"\n\n[AI FORENSIC EXPLANATION — {model_name}]\n" + validated.english_summary
    ne_full = _build_deterministic_ne(report) + f"\n\n[एआई फरेन्सिक व्याख्या — {model_name}]\n" + validated.nepali_summary
    return en_full, ne_full, f"local-llm:{model_name}"

def generate_bilingual_reports(analysis_id: str, use_llm: bool = True) -> dict:
    report_dir = os.path.join("data", "reports", analysis_id)
    forensic_json_path = os.path.join(report_dir, "forensic_report.json")
    if not os.path.exists(forensic_json_path):
        raise FileNotFoundError(f"Forensic report not found: {forensic_json_path}")

    with open(forensic_json_path, "r", encoding="utf-8") as f:
        report = json.load(f)

    engine_used = "deterministic-template-v1"
    llm_fallback_reason = None

    if use_llm:
        try:
            en_text, ne_text, engine_used = _query_local_llama(report)
        except Exception as e:
            llm_fallback_reason = str(e)
            en_text = _build_deterministic_en(report)
            ne_text = _build_deterministic_ne(report)
    else:
        en_text = _build_deterministic_en(report)
        ne_text = _build_deterministic_ne(report)

    en_path = os.path.join(report_dir, "report_en.txt")
    ne_path = os.path.join(report_dir, "report_ne.txt")

    with open(en_path, "w", encoding="utf-8") as f:
        f.write(en_text)
    with open(ne_path, "w", encoding="utf-8") as f:
        f.write(ne_text)

    manifest = {
        "analysis_id": analysis_id,
        "evidence_id": report.get("evidence_id"),
        "verdict": report.get("verdict"),
        "explanation_engine": engine_used,
        "llm_fallback_reason": llm_fallback_reason,
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "files": {
            "en": en_path,
            "ne": ne_path,
        },
        "hashes": {
            "report_en_sha256": _sha256_text(en_text),
            "report_ne_sha256": _sha256_text(ne_text),
        },
    }

    manifest_path = os.path.join(report_dir, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    print(f"[OK] Bilingual reports generated ({engine_used}):")
    if llm_fallback_reason and use_llm:
        print(f"     [INFO] LLM fallback triggered -> {llm_fallback_reason}")
    print(f"     {en_path}")
    print(f"     {ne_path}")
    return manifest

if __name__ == "__main__":
    reports_root = os.path.join("data", "reports")
    if os.path.exists(reports_root):
        folders = sorted(os.listdir(reports_root))
        if folders:
            latest_id = folders[-1]
            print(f"Testing explainer on {latest_id} with use_llm=True...")
            res = generate_bilingual_reports(latest_id, use_llm=True)
            print("Engine Used:", res["explanation_engine"])