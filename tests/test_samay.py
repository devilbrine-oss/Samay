import os
import time
import json
import numpy as np
import scipy.io.wavfile as wav
from frame_parser import pack_reference_block, parse_reference_block
from serial_receiver import ReferenceSessionReceiver
from intake_evidence import ingest_audio_evidence
from examiner import ForensicExaminer
from explainer import generate_bilingual_reports

def run_all_tests():
    print("=== Running SAMAY Engineer 01 Verification Suite ===")

    # 1. Binary Frame CRC Integrity & Corruption Rejection
    raw_frame = bytearray(pack_reference_block(0, 0, [2000, 2050, 2100]))
    parsed = parse_reference_block(bytes(raw_frame))
    assert parsed.samples == [2000, 2050, 2100]

    raw_frame[-1] ^= 0xFF  # Corrupt payload byte
    try:
        parse_reference_block(bytes(raw_frame))
        raise AssertionError("Corrupted frame should have failed CRC check!")
    except ValueError:
        print("[PASS] 1. Corrupted reference frame rejected via CRC16.")

    # 2. Sequence Gap & Duplicate Detection
    rx = ReferenceSessionReceiver(device_id="TEST-ESP32")
    rx.ingest_frame(pack_reference_block(0, 0, [2048, 2048]))
    dup = rx.ingest_frame(pack_reference_block(0, 0, [2048, 2048]))
    assert dup["accepted"] is False
    rx.ingest_frame(pack_reference_block(3, 6, [2048, 2048]))
    manifest = rx.finalize_session()
    assert len(manifest["gaps"]) == 1
    assert manifest["gaps"][0]["missing_seq_from"] == 1
    assert manifest["gaps"][0]["missing_seq_to"] == 2
    print("[PASS] 2. Duplicate frame ignored and sequence gap (1..2) explicitly logged.")

    # 3. Synthetic Clean vs. Spliced Audio Examiner + Hash Tamper Guard
    fs = 16000
    t = np.linspace(0, 12.0, fs * 12, endpoint=False)
    rng = np.random.default_rng()
    sig = 0.2 * np.sin(2 * np.pi * 50.0 * t) + rng.normal(0, 1e-4, len(t))
    # Inject abrupt frequency step at t = 7.0s
    sig[fs * 7 :] = 0.2 * np.sin(2 * np.pi * 50.8 * t[fs * 7 :]) + rng.normal(0, 1e-4, len(t) - fs * 7)
    tmp_wav = "test_splice_sample.wav"
    wav.write(tmp_wav, fs, (sig * 32767).astype(np.int16))

    try:
        ev_manifest = ingest_audio_evidence(tmp_wav, device_id="TEST-ESP32")
        ev_id = ev_manifest["evidence_id"]

        ex = ForensicExaminer(ev_id)
        ex.run_examination()
        assert ex.state == "REPORT_READY"
        assert ex.analysis_record.verdict == "EDIT_INDICATORS"
        print(f"[PASS] 3. State machine reached REPORT_READY with verdict={ex.analysis_record.verdict}.")

        # 4. Bilingual Offline Explanation Layer
        rep = generate_bilingual_reports(ex.analysis_id, use_llm=False)
        assert os.path.exists(rep["files"]["en"]) and os.path.exists(rep["files"]["ne"])
        print("[PASS] 4. Offline English & Nepali forensic reports generated.")

        # 5. Tamper Detection on Preserved Evidence File
        # Wait 1.1s so the new AnalysisRun gets a distinct UTC second ID
        time.sleep(1.1)
        preserved_wav = ev_manifest.get("file_path") or os.path.join("data", "evidence", ev_id, "original.wav")
        with open(preserved_wav, "r+b") as f:
            f.seek(100)
            f.write(b"\x00\x00\x00\x00")

        ex_tampered = ForensicExaminer(ev_id)
        ex_tampered.run_examination()
        assert ex_tampered.state == "FAILED"
        print("[PASS] 5. Modified preserved evidence caught by SHA-256 check -> FAILED.")
    finally:
        if os.path.exists(tmp_wav):
            os.remove(tmp_wav)

    print("=== ALL ENGINEER 01 TESTS PASSED ===")

if __name__ == "__main__":
    run_all_tests()