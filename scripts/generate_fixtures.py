#!/usr/bin/env python
"""Generate exhibition fixtures using the unified SAMAY platform (app.*)."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
import scipy.io.wavfile as wav

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND = REPO_ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.acquisition.protocol import FrameParser, encode_ref_block  # noqa: E402
from app.acquisition.reference_ingest import ReferenceIngestor  # noqa: E402
from app.api import deps  # noqa: E402
from app.core.paths import ensure_dirs, get_data_root, reference_dir  # noqa: E402
from app.schemas.platform import AnalysisStartRequest  # noqa: E402


def build_exhibition_fixtures() -> Path:
    ensure_dirs()
    fixture_dir = get_data_root() / "fixtures"
    fixture_dir.mkdir(parents=True, exist_ok=True)

    fs = 16000
    duration = 16.0
    t = np.linspace(0, duration, int(fs * duration), endpoint=False)
    rng = np.random.default_rng(2026)

    samples_spec = {
        "Sample_A_Clean.wav": 0.25 * np.sin(2 * np.pi * 50.02 * t) + rng.normal(0, 0.005, len(t)),
        "Sample_B_Single_Splice.wav": np.concatenate([
            0.25 * np.sin(2 * np.pi * 50.00 * t[: fs * 9]) + rng.normal(0, 0.004, fs * 9),
            0.25 * np.sin(2 * np.pi * 50.85 * t[fs * 9:]) + rng.normal(0, 0.004, len(t) - fs * 9),
        ]),
        "Sample_C_Multi_Edit.wav": np.concatenate([
            0.25 * np.sin(2 * np.pi * 49.95 * t[: fs * 6]) + rng.normal(0, 0.004, fs * 6),
            0.25 * np.sin(2 * np.pi * 50.75 * t[fs * 6: fs * 11]) + rng.normal(0, 0.004, fs * 5),
            0.25 * np.sin(2 * np.pi * 49.85 * t[fs * 11:]) + rng.normal(0, 0.004, len(t) - fs * 11),
        ]),
    }

    db = deps.get_db()
    db.create_all()
    ev_service = deps.get_evidence_service()
    examiner = deps.get_examiner()
    reports = deps.get_reports()

    index_manifest: dict = {"audio_fixtures": {}, "reference_fixture": None}

    for filename, signal in samples_spec.items():
        wav_path = fixture_dir / filename
        wav.write(str(wav_path), fs, np.clip(signal * 32767, -32768, 32767).astype(np.int16))

        with wav_path.open("rb") as fh:
            ev = ev_service.ingest(
                chunks=iter([fh.read()]),
                original_filename=filename,
                consent_recorded=True,
                data_kind="synthetic",
                recorder_device="SAMAY-DEMO-FIXTURE",
            )

        job = examiner.start(AnalysisStartRequest(evidence_id=ev.evidence_id))
        run = examiner.get_run(job.analysis_id)
        deadline = time.monotonic() + 30.0
        while run.state not in {"REPORT_READY", "INCONCLUSIVE", "TECHNICAL_FAILURE"} and time.monotonic() < deadline:
            time.sleep(0.05)
            run = examiner.get_run(job.analysis_id)

        rep = reports.get_manifest(job.analysis_id)
        index_manifest["audio_fixtures"][filename] = {
            "wav_path": str(wav_path),
            "evidence_id": ev.evidence_id,
            "analysis_id": job.analysis_id,
            "verdict": run.verdict,
            "reports": {"en": rep.en_path, "ne": rep.ne_path},
        }

    # Reference logger session with 1 explicit gap (seq=2 dropped)
    ref_id = "REF-DEMO-FIXTURE"
    ref_dir = reference_dir() / ref_id
    if not ref_dir.exists():
        ingestor = ReferenceIngestor(
            ref_dir,
            session_id=ref_id,
            device_id="SAMAY-ESP32-REF-DEMO",
            firmware_version="0.1",
            fs_nominal_hz=2000.0,
            block_samples=4,
            data_kind="synthetic",
        )
        now_ns = time.time_ns()
        mono_ns = time.monotonic_ns()
        for idx, raw in enumerate([
            encode_ref_block(0, 0, [2048, 2060, 2075, 2040]),
            encode_ref_block(1, 4, [2045, 2058, 2070, 2038]),
            encode_ref_block(3, 12, [2050, 2062, 2080, 2042]),
        ]):
            blk = FrameParser().feed(raw)[0]
            ingestor.handle_block(blk, host_utc_ns=now_ns + idx * 1_000_000, host_monotonic_ns=mono_ns + idx * 1_000_000)
        ingestor.close()
        index_manifest["reference_fixture"] = {
            "session_id": ref_id,
            "blocks_written": ingestor.stats.blocks_written,
            "blocks_lost": ingestor.stats.blocks_lost,
        }

    index_path = fixture_dir / "fixtures_index.json"
    index_path.write_text(json.dumps(index_manifest, indent=2), encoding="utf-8")
    print(f"[OK] All Exhibition Demo Fixtures created in: {index_path}")
    return index_path


if __name__ == "__main__":
    build_exhibition_fixtures()
