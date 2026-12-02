"""End-to-end verification of the unified SAMAY platform (protocol, ingest, evidence, examiner, reports)."""
from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import scipy.io.wavfile as wav

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND = REPO_ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.acquisition.protocol import FrameParser, RefBlock, encode_ref_block  # noqa: E402
from app.acquisition.reference_ingest import ReferenceIngestor  # noqa: E402
from app.core.paths import reset_data_root_cache  # noqa: E402
from app.database.engine import Database  # noqa: E402
from app.evidence.service import EvidenceService  # noqa: E402
from app.evidence.storage import from_relative  # noqa: E402
from app.reports.service import ReportService  # noqa: E402
from app.schemas.platform import AnalysisStartRequest  # noqa: E402
from app.services.examiner import ScienceExaminer  # noqa: E402
from app.services.result_store import InMemoryResultStore  # noqa: E402


def test_unified_samay_pipeline(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path / "data"))
    reset_data_root_cache()

    # 1. Binary frame CRC integrity & corruption rejection
    raw = bytearray(encode_ref_block(0, 0, [2000, 2050, 2100]))
    parser = FrameParser()
    frames = parser.feed(bytes(raw))
    assert len(frames) == 1 and isinstance(frames[0], RefBlock)
    assert list(frames[0].samples()) == [2000, 2050, 2100]

    raw[-1] ^= 0xFF
    bad_parser = FrameParser()
    assert bad_parser.feed(bytes(raw)) == []
    assert bad_parser.crc_errors == 1

    # 2. Sequence gap & duplicate detection via ReferenceIngestor
    session_dir = tmp_path / "data" / "reference" / "REF-TEST-01"
    ingestor = ReferenceIngestor(
        session_dir,
        session_id="REF-TEST-01",
        device_id="TEST-ESP32",
        firmware_version="0.1",
        fs_nominal_hz=2000.0,
        block_samples=2,
        data_kind="synthetic",
    )
    now_ns = time.time_ns()
    mono_ns = time.monotonic_ns()
    assert ingestor.handle_block(FrameParser().feed(encode_ref_block(0, 0, [2048, 2048]))[0],
                                 host_utc_ns=now_ns, host_monotonic_ns=mono_ns) == "written"
    assert ingestor.handle_block(FrameParser().feed(encode_ref_block(0, 0, [2048, 2048]))[0],
                                 host_utc_ns=now_ns + 1_000_000, host_monotonic_ns=mono_ns + 1_000_000) == "duplicate"
    assert ingestor.handle_block(FrameParser().feed(encode_ref_block(3, 6, [2048, 2048]))[0],
                                 host_utc_ns=now_ns + 3_000_000, host_monotonic_ns=mono_ns + 3_000_000) == "written"
    ingestor.close()
    assert ingestor.stats.duplicates_dropped == 1
    assert ingestor.stats.blocks_lost >= 2

    # 3. Synthetic spliced audio -> EvidenceService -> ScienceExaminer -> ReportService
    fs = 8000
    t = np.linspace(0, 12.0, fs * 12, endpoint=False)
    rng = np.random.default_rng(42)
    sig = 0.2 * np.sin(2 * np.pi * 50.0 * t) + rng.normal(0, 1e-4, len(t))
    sig[fs * 7:] = 0.2 * np.sin(2 * np.pi * 50.8 * t[fs * 7:]) + rng.normal(0, 1e-4, len(t) - fs * 7)
    tmp_wav = tmp_path / "test_splice_sample.wav"
    wav.write(str(tmp_wav), fs, (sig * 32767).astype(np.int16))

    db = Database(f"sqlite:///{tmp_path / 'data' / 'samay.db'}")
    db.create_all()
    ev_service = EvidenceService(db)
    with tmp_wav.open("rb") as fh:
        ev = ev_service.ingest(
            chunks=iter([fh.read()]),
            original_filename="test_splice_sample.wav",
            consent_recorded=True,
            data_kind="synthetic",
            recorder_device="TEST-ESP32",
        )

    store = InMemoryResultStore()
    reports = ReportService(store, db, ev_service)
    examiner = ScienceExaminer(store=store, db=db, evidence=ev_service, report_hook=reports.generate)
    try:
        job = examiner.start(AnalysisStartRequest(evidence_id=ev.evidence_id, reference_source="REF-TEST-01"))
        deadline = time.monotonic() + 30.0
        run = examiner.get_run(job.analysis_id)
        while run.state not in {"REPORT_READY", "CLOSED", "INCONCLUSIVE", "TECHNICAL_FAILURE"} and time.monotonic() < deadline:
            time.sleep(0.05)
            run = examiner.get_run(job.analysis_id)
        assert run.state in {"REPORT_READY", "CLOSED"}
        manifest = reports.manifest(job.analysis_id)
        assert manifest.analysis_id == job.analysis_id
    finally:
        examiner.shutdown()

    # 4. Tamper detection on preserved evidence original
    preserved = from_relative(ev.original_path)
    assert preserved.is_file()
    verified = ev_service.verify(ev.evidence_id)
    assert verified["ok"] is True


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as td:
        class _DummyMonkey:
            @staticmethod
            def setenv(k, v):
                import os
                os.environ[k] = v

        test_unified_samay_pipeline(Path(td), _DummyMonkey())
        print("=== ALL UNIFIED SAMAY TESTS PASSED ===")
