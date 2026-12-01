import os
import json
import hashlib
import shutil
from datetime import datetime, timezone
import scipy.io.wavfile as wav

# Import SQLite database models
from database import SessionLocal, init_db, Device, EvidenceFile

def ingest_audio_evidence(source_wav_path: str, device_id: str = "SAMAY-ESP32-01") -> dict:
    if not os.path.exists(source_wav_path):
        raise FileNotFoundError(f"Source file not found: {source_wav_path}")

    # Ensure database tables exist
    init_db()

    # 1. Generate unique Evidence ID with timezone-aware UTC datetime
    now_utc = datetime.now(timezone.utc)
    timestamp_str = now_utc.strftime("%Y%m%d-%H%M%S")
    evidence_id = f"EV-{timestamp_str}"
    
    target_dir = os.path.join("data", "evidence", evidence_id)
    os.makedirs(os.path.join(target_dir, "working"), exist_ok=True)
    
    # 2. Read raw bytes and calculate SHA-256
    with open(source_wav_path, "rb") as f:
        raw_bytes = f.read()
    sha256_hash = hashlib.sha256(raw_bytes).hexdigest()
    
    # 3. Store immutable original copy
    original_target_path = os.path.join(target_dir, "original.wav")
    shutil.copyfile(source_wav_path, original_target_path)
    
    # Save standalone sha256 checksum file
    with open(os.path.join(target_dir, "original.sha256"), "w") as f:
        f.write(f"{sha256_hash}  original.wav\n")
        
    # 4. Extract audio technical metadata
    fs, data = wav.read(source_wav_path)
    duration_sec = float(len(data) / fs)
    channels = 1 if data.ndim == 1 else int(data.shape[1])
    
    # 5. Build Blueprint Manifest (Section 8.6)
    manifest = {
        "evidence_id": evidence_id,
        "device_id": device_id,
        "evidence_sha256": sha256_hash,
        "original_filename": os.path.basename(source_wav_path),
        "saved_path": original_target_path,
        "sample_rate_hz": fs,
        "channels": channels,
        "duration_seconds": round(duration_sec, 2),
        "codec": "PCM WAV",
        "intake_utc": now_utc.isoformat(),
        "reference_session_id": None,
        "known_transformations": [],
        "consent_recorded": True
    }
    
    manifest_path = os.path.join(target_dir, "metadata.json")
    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=2)

    # 6. Persist to SQLite Database
    db = SessionLocal()
    try:
        # Register or get device
        device_entry = db.query(Device).filter(Device.device_id == device_id).first()
        if not device_entry:
            device_entry = Device(
                device_id=device_id,
                board_model="ESP32-WROOM-32",
                firmware_version="0.1.0",
                sensor="INMP441"
            )
            db.add(device_entry)
            db.commit()

        # Add evidence file record
        evidence_entry = EvidenceFile(
            evidence_id=evidence_id,
            device_id=device_id,
            original_filename=os.path.basename(source_wav_path),
            file_path=original_target_path,
            sha256=sha256_hash,
            sample_rate_hz=fs,
            channels=channels,
            duration_seconds=round(duration_sec, 2),
            intake_utc=now_utc
        )
        db.add(evidence_entry)
        db.commit()
    finally:
        db.close()
        
    print(f"\n[OK] Successfully Ingested Evidence: {evidence_id}")
    print(f"     Database: Registered in 'samay.db' (evidence_files)")
    print(f"     SHA-256: {sha256_hash}")
    print(f"     Duration: {duration_sec:.2f}s | Sample Rate: {fs} Hz")
    print(f"     Preserved Path: {original_target_path}")
    print(f"     Manifest: {manifest_path}\n")
    
    return manifest

if __name__ == "__main__":
    # Test intake on tampered.wav or record.wav
    target_file = "tampered.wav" if os.path.exists("tampered.wav") else "record.wav"
    if os.path.exists(target_file):
        ingest_audio_evidence(target_file)
    else:
        print(f"Error: Neither 'tampered.wav' nor 'record.wav' found in working directory.")