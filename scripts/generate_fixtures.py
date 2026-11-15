import os
import time
import json
import numpy as np
import scipy.io.wavfile as wav

from intake_evidence import ingest_audio_evidence
from examiner import ForensicExaminer
from explainer import generate_bilingual_reports
from frame_parser import pack_reference_block
from serial_receiver import ReferenceSessionReceiver

FIXTURE_DIR = os.path.join("data", "fixtures")
os.makedirs(FIXTURE_DIR, exist_ok=True)

def build_exhibition_fixtures():
    fs = 16000
    duration = 16.0
    t = np.linspace(0, duration, int(fs * duration), endpoint=False)
    rng = np.random.default_rng(2026)

    samples_spec = {
        "Sample_A_Clean.wav": (
            # Continuous 50.02 Hz ENF hum + light speech-band noise
            0.25 * np.sin(2 * np.pi * 50.02 * t) + rng.normal(0, 0.005, len(t))
        ),
        "Sample_B_Single_Splice.wav": np.concatenate([
            0.25 * np.sin(2 * np.pi * 50.00 * t[: fs * 9]) + rng.normal(0, 0.004, fs * 9),
            0.25 * np.sin(2 * np.pi * 50.85 * t[fs * 9 :]) + rng.normal(0, 0.004, len(t) - fs * 9),
        ]),
        "Sample_C_Multi_Edit.wav": np.concatenate([
            0.25 * np.sin(2 * np.pi * 49.95 * t[: fs * 6]) + rng.normal(0, 0.004, fs * 6),
            0.25 * np.sin(2 * np.pi * 50.75 * t[fs * 6 : fs * 11]) + rng.normal(0, 0.004, fs * 5),
            0.25 * np.sin(2 * np.pi * 49.85 * t[fs * 11 :]) + rng.normal(0, 0.004, len(t) - fs * 11),
        ]),
    }

    index_manifest = {"audio_fixtures": {}, "reference_fixture": None}

    for filename, signal in samples_spec.items():
        wav_path = os.path.join(FIXTURE_DIR, filename)
        wav.write(wav_path, fs, np.clip(signal * 32767, -32768, 32767).astype(np.int16))

        ev = ingest_audio_evidence(wav_path, device_id="SAMAY-DEMO-FIXTURE")
        time.sleep(1.1)
        ex = ForensicExaminer(ev["evidence_id"])
        ex.run_examination()
        rep = generate_bilingual_reports(ex.analysis_id, use_llm=False)

        index_manifest["audio_fixtures"][filename] = {
            "wav_path": wav_path,
            "evidence_id": ev["evidence_id"],
            "analysis_id": ex.analysis_id,
            "verdict": ex.analysis_record.verdict,
            "reports": rep["files"],
        }
        time.sleep(1.1)

    # Sample E: Reference Logger Session with 1 explicit gap
    rx = ReferenceSessionReceiver(device_id="SAMAY-ESP32-REF-DEMO")
    rx.ingest_frame(pack_reference_block(0, 0, [2048, 2060, 2075, 2040]))
    rx.ingest_frame(pack_reference_block(1, 4, [2045, 2058, 2070, 2038]))
    rx.ingest_frame(pack_reference_block(3, 12, [2050, 2062, 2080, 2042]))  # seq=2 dropped
    ref_manifest = rx.finalize_session()
    index_manifest["reference_fixture"] = ref_manifest

    index_path = os.path.join(FIXTURE_DIR, "fixtures_index.json")
    with open(index_path, "w", encoding="utf-8") as f:
        json.dump(index_manifest, f, indent=2)

    print(f"\n[OK] All Exhibition Demo Fixtures created in: {index_path}")

if __name__ == "__main__":
    build_exhibition_fixtures()