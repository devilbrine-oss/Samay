"""Tests for app.acquisition.session_manager."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.acquisition import protocol as p
from app.acquisition.session_manager import SessionManager
from app.core import paths
from app.database import Database
from app.database import repositories as repo


@pytest.fixture
def manager(tmp_data_root: Path) -> SessionManager:
    db = Database("sqlite+pysqlite:///:memory:")
    db.create_all()
    return SessionManager(db)


def _feed(manager: SessionManager, ingestor, n: int = 4) -> None:
    for seq in range(n):
        block = p.RefBlock(seq=seq, sample_index=seq * 100, n_samples=100, flags=0,
                           ticks_us_start=seq * 50_000, ticks_us_end=(seq + 1) * 50_000 - 1,
                           samples_le=bytes(200))
        ingestor.handle_block(block, host_utc_ns=1_700_000_000_000_000_000, host_monotonic_ns=0)


def test_start_and_stop_write_the_directory_and_the_database(manager, tmp_data_root):
    info, ingestor = manager.start_session(
        source="simulator", device_id="SAMAY-SIM-01", firmware_version="sim-0.1",
        fs_nominal_hz=2000.0, block_samples=100, data_kind="synthetic",
    )
    assert info.status == "active"
    assert info.path.startswith("reference/")
    assert (tmp_data_root / info.path / "manifest.json").is_file()
    assert manager.active().session_id == info.session_id

    _feed(manager, ingestor)
    manager.heartbeat()
    assert (tmp_data_root / info.path / "heartbeat.json").is_file()

    closed = manager.stop_session()
    assert closed.status == "closed"
    assert closed.n_blocks == 4
    assert closed.n_samples == 400
    assert manager.active() is None

    with manager._database().session() as session:
        stored = repo.get_reference_session(session, info.session_id)
        from sqlalchemy import select
        from app.database.models import ReferenceBlockRow
        blocks = session.execute(select(ReferenceBlockRow)).scalars().all()
        audit = repo.list_audit(session, object_id=info.session_id)
    assert stored.status == "closed" and stored.data_kind == "synthetic"
    assert len(blocks) == 4
    assert {e.action for e in audit} == {"reference.session.start", "reference.session.stop"}


def test_only_one_session_may_be_active(manager):
    manager.start_session(source="simulator", device_id="D1", firmware_version="fw",
                          fs_nominal_hz=2000.0, block_samples=100, data_kind="synthetic")
    with pytest.raises(RuntimeError):
        manager.start_session(source="simulator", device_id="D2", firmware_version="fw",
                              fs_nominal_hz=2000.0, block_samples=100, data_kind="synthetic")
    manager.stop_session()


def test_stop_refuses_when_nothing_is_active(manager):
    with pytest.raises(RuntimeError):
        manager.stop_session()


def test_low_disk_space_refuses_a_session(manager, monkeypatch):
    class Usage:
        free = 1024

    monkeypatch.setattr("app.acquisition.session_manager.shutil.disk_usage", lambda _p: Usage())
    with pytest.raises(RuntimeError, match="free disk"):
        manager.start_session(source="simulator", device_id="D", firmware_version="fw",
                              fs_nominal_hz=2000.0, block_samples=100, data_kind="synthetic")


def test_aborted_status_for_a_non_operator_stop(manager):
    manager.start_session(source="serial", device_id="D", firmware_version="fw",
                          fs_nominal_hz=2000.0, block_samples=100, data_kind="measured")
    assert manager.stop_session(reason="shutdown").status == "aborted"


def test_list_sessions_merges_disk_only_sessions(manager, tmp_data_root):
    folder = paths.reference_dir() / "REF-20261110-001"
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({
        "session_id": "REF-20261110-001", "device_id": "SAMAY-SYNTH", "data_kind": "synthetic",
        "start_utc": "2026-11-10T10:00:00Z", "end_utc": "2026-11-10T10:10:00Z",
        "fs_nominal_hz": 2000.0, "clock_sync_source": "ntp", "clock_uncertainty_ms": 50.0,
        "calibration_id": "SYNTH-NONE", "ingest": {"blocks_written": 5, "samples_written": 5000,
                                                   "blocks_lost": 0},
    }), encoding="utf-8")

    info, _ = manager.start_session(source="simulator", device_id="D", firmware_version="fw",
                                    fs_nominal_hz=2000.0, block_samples=100, data_kind="synthetic")
    ids = {s.session_id for s in manager.list_sessions()}
    assert "REF-20261110-001" in ids and info.session_id in ids
    manager.stop_session()


def test_unparsable_disk_session_is_skipped(manager, tmp_data_root):
    folder = paths.reference_dir() / "REF-broken"
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text("{not json", encoding="utf-8")
    assert all(s.session_id != "REF-broken" for s in manager.list_sessions())


def test_orphan_recovery_marks_active_sessions_aborted(manager):
    info, _ingestor = manager.start_session(source="simulator", device_id="D", firmware_version="fw",
                                            fs_nominal_hz=2000.0, block_samples=100,
                                            data_kind="synthetic")
    # A second manager (a restarted process) sees the row as an orphan.
    restarted = SessionManager(manager._database())
    recovered = restarted.recover_orphans()
    assert info.session_id in recovered
    with manager._database().session() as session:
        assert repo.get_reference_session(session, info.session_id).status == "aborted"
    manager.stop_session()
