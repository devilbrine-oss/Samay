"""Tests for app.acquisition.controller (the object the API talks to)."""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from app.acquisition.controller import AcquisitionController
from app.acquisition.session_manager import SessionManager
from app.acquisition.simulator import FaultPlan
from app.core import paths
from app.database import Database
from app.database import repositories as repo


@pytest.fixture
def controller(tmp_data_root: Path) -> AcquisitionController:
    db = Database("sqlite+pysqlite:///:memory:")
    db.create_all()
    ctl = AcquisitionController(db=db, sessions=SessionManager(db))
    yield ctl
    ctl.shutdown()


def _wait_closed(controller: AcquisitionController, session_id: str, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if controller._sessions.active() is None:
            return
        time.sleep(0.02)
    raise AssertionError(f"session {session_id} did not close within {timeout} s")


def test_simulator_session_runs_closes_and_is_recorded(controller, tmp_data_root):
    info = controller.start_simulator(duration_s=20.0, speedup=500.0, seed=61)
    assert info.data_kind == "synthetic"
    _wait_closed(controller, info.session_id)

    with controller._sessions._database().session() as session:
        stored = repo.get_reference_session(session, info.session_id)
        from sqlalchemy import select
        from app.database.models import ReferenceBlockRow

        blocks = session.execute(select(ReferenceBlockRow)).scalars().all()
    assert stored is not None and stored.status == "closed"
    assert stored.data_kind == "synthetic"
    assert len(blocks) == stored.n_blocks > 0

    manifest = (tmp_data_root / info.path / "manifest.json").read_text(encoding="utf-8")
    assert '"data_kind": "synthetic"' in manifest
    assert '"raw_file_sha256"' in manifest


def test_status_reports_synthetic_and_warns(controller):
    controller.start_simulator(duration_s=20.0, speedup=500.0, seed=62)
    status = controller.status()
    assert status.data_kind == "synthetic"
    assert status.device is not None and status.device.data_kind == "synthetic"
    assert any("SIMULATED DEVICE" in w for w in status.warnings)
    _wait_closed(controller, status.active_session.session_id if status.active_session else "")


def test_second_start_while_active_raises(controller):
    controller.start_simulator(duration_s=30.0, speedup=200.0, seed=63)
    with pytest.raises(RuntimeError):
        controller.start_simulator(duration_s=10.0, speedup=200.0, seed=64)
    controller.stop()


def test_stop_is_idempotent(controller):
    controller.start_simulator(duration_s=20.0, speedup=500.0, seed=65)
    assert controller.stop() is not None
    assert controller.stop() is None


def test_faulty_simulator_still_produces_a_loadable_session(controller, tmp_data_root):
    faults = FaultPlan(drop_blocks={4, 5}, duplicate_blocks={6},
                       corrupt_blocks={7}, overrun_blocks={8})
    info = controller.start_simulator(duration_s=20.0, speedup=500.0, seed=66, faults=faults)
    _wait_closed(controller, info.session_id)
    folder = tmp_data_root / info.path
    assert (folder / "samples.bin").is_file()
    import json

    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    ingest = manifest["ingest"]
    assert ingest["blocks_lost"] >= 1          # dropped + CRC-corrupted blocks are absent
    assert ingest["duplicates_dropped"] == 1
    assert ingest["overrun_blocks"] == 1
    assert manifest["raw_file_sha256"]


def test_latest_returns_a_readout_or_an_honest_none(controller):
    controller.start_simulator(duration_s=30.0, speedup=1.0, seed=67)
    time.sleep(0.5)
    latest = controller.latest()
    assert latest.data_kind == "synthetic"
    assert latest.frequency_hz is None or 45.0 < latest.frequency_hz < 55.0
    controller.stop()


def test_list_sessions_includes_the_closed_session(controller):
    info = controller.start_simulator(duration_s=10.0, speedup=500.0, seed=68)
    _wait_closed(controller, info.session_id)
    assert info.session_id in {s.session_id for s in controller.list_sessions()}


def test_no_active_session_stop_returns_none(controller):
    assert controller.stop() is None
